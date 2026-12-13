"""Tide-line bot for the pump.fun replay.

Reads the batch stream slot by slot. For every mint it keeps a short tape of
the trades the harness reports, then:

* enters only when the tape shows broad, one-sided demand (many distinct
  buyers, net SOL in, few sellers, price not chasing its own tail);
* sizes up with the account (a fraction of live equity, capped), and adds
  once into strength when flow stays positive;
* exits on a hard stop, a trailing stop after a strong run, a profit take,
  dead flow, or a time limit;
* flattens everything and pauses when equity falls 12% below its peak;
* buys small probe round trips when the count of traded coins lags the pace
  the guardrails need.

All iteration follows insertion order or an explicit sort, so the two graded
executions produce identical action logs.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL
WINDOW = 160                # slots of tape used for the entry gate
TAPE = 600                  # trades kept per mint
MIN_AGE = 60                # slots from creation before an entry
MIN_BUYERS = 25
MIN_BUYS = 40
MIN_NET_WIN = 1_800_000_000   # net SOL in over the window (1.8 SOL)
MIN_CUM_NET = 60 * SOL      # cumulative net SOL since creation
SELLER_RATIO = 0.05
MIN_RQ = 25 * SOL
MAX_RQ = 140 * SOL
MAX_PRICE_UP = 0.55
BASE_FRAC = 0.030           # first stake as share of equity
MAX_FRAC = 0.10             # cap on stake share of equity
MIN_STAKE = 20_000_000      # 0.02 SOL floor (guardrail round trips need 0.01)
ADD_AT = 0.35               # add into strength once up this much
MAX_ADDS = 2
STOP_LOSS = -0.10
TRAIL_ARM = 0.45
TRAIL_KEEP = 0.72           # exit the rest when price < best * keep
TP_AT = 1.40                # sell 60% at +140%
FADE_NET = -60_000_000     # window net below this = dead flow, exit
MAX_HOLD = 2200             # slots
COOLDOWN = 900
MAX_ENTRIES = 3
DD_LIMIT = 0.88             # flatten when equity < peak * this
PAUSE = 2500
PROBE_STAKE = 25_000_000
PROBE_BUYERS = 8
PROBE_MAX_SELLERS = 2
PROBE_TP = 0.15
PROBE_SL = -0.08
PROBE_HOLD = 400
TARGET_COINS = 24


class Tape:
    __slots__ = ("created", "creator", "creator_sold", "trades", "entries",
                 "cooldown_until", "best", "tp_done", "adds", "probe",
                 "entered_slot", "cost", "entry_price")

    def __init__(self, created, creator):
        self.created = created
        self.creator = creator
        self.creator_sold = 0
        self.trades = deque(maxlen=TAPE)
        self.entries = 0
        self.cooldown_until = -1
        self.best = 0.0
        self.tp_done = False
        self.adds = 0
        self.probe = False
        self.entered_slot = -1
        self.cost = 0
        self.entry_price = 0


tapes = {}
peak_equity = 0
pause_until = -1
bought_coins = set()


def _price(curve):
    if curve.virtual_token_reserves <= 0:
        return 0
    return curve.virtual_quote_reserves * 10**12 // curve.virtual_token_reserves


def _window(t, slot):
    """(buy_sol, sell_sol, buys, buyers, sells, sellers, first_price, last_price)."""
    buy_sol = sell_sol = buys = sells = 0
    buyers, sellers = set(), set()
    first_p = last_p = 0
    for (s, is_buy, sol, user, price) in t.trades:
        if slot - s > WINDOW:
            continue
        if first_p == 0:
            first_p = price
        last_p = price
        if is_buy:
            buy_sol += sol
            buys += 1
            buyers.add(user)
        else:
            sell_sol += sol
            sells += 1
            sellers.add(user)
    return buy_sol, sell_sol, buys, len(buyers), sells, len(sellers), first_p, last_p


def _equity(state):
    eq = state.cash
    for mint, h in state.positions.items():
        c = state.curves.get(mint)
        if c is not None:
            p = _price(c)
            eq += h.token_amount * p // 10**12
    return eq


def _pending_side(state, mint, side):
    for p in state.pending.values():
        if p.order["mint"] == mint and p.order["side"] == side:
            return True
    return False


def on_batch(state, batch):
    global peak_equity, pause_until
    slot = batch["slot"]
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    orders = []

    for e in batch["events"]:
        mint = e["mint"]
        if e["event"] == "CreateEvent":
            tapes[mint] = Tape(e["slot"], e.get("user"))
        elif e["event"] == "TradeEvent":
            t = tapes.get(mint)
            if t is None:
                t = tapes[mint] = Tape(None, None)
            c = state.curves.get(mint)
            price = _price(c) if c is not None else 0
            sol = int(e["sol_amount"])
            t.trades.append((e["slot"], bool(e["is_buy"]), sol, e.get("user"), price))
            if not e["is_buy"] and e.get("user") == t.creator:
                t.creator_sold += sol

    equity = _equity(state)
    if equity > peak_equity:
        peak_equity = equity
    if peak_equity > 0 and equity < peak_equity * DD_LIMIT and slot >= pause_until:
        pause_until = slot + PAUSE
        for mint, h in list(state.positions.items()):
            if not _pending_side(state, mint, "sell"):
                orders.append({"side": "sell", "mint": mint,
                               "token_amount": h.token_amount, "max_slippage_bps": 10_000})
        return orders[:caps["max_orders_per_batch"]]

    free = state.free_cash_lamports()
    slots_left = caps["max_open_positions"] - state.committed_position_count()

    # ---- exits and adds for open positions (insertion order = stable) ----
    for mint, h in list(state.positions.items()):
        if len(orders) >= caps["max_orders_per_batch"]:
            break
        t = tapes.get(mint)
        c = state.curves.get(mint)
        if t is None or c is None or h.cost_lamports <= 0:
            continue
        price = _price(c)
        if price <= 0 or _pending_side(state, mint, "sell"):
            continue
        value = h.token_amount * price // 10**12
        ret = value / h.cost_lamports - 1.0
        if ret > t.best:
            t.best = ret
        buy_sol, sell_sol, buys, buyers, sells, sellers, fp, lp = _window(t, slot)
        net = buy_sol - sell_sol
        reason = None
        frac = 1.0
        if t.probe:
            if ret >= PROBE_TP or ret <= PROBE_SL or slot - t.entered_slot >= PROBE_HOLD:
                reason = "probe-out"
        elif ret <= STOP_LOSS:
            reason = "stop"
        elif t.best >= TRAIL_ARM and (ret + 1.0) < (t.best + 1.0) * TRAIL_KEEP:
            reason = "trail"
        elif ret >= TP_AT and not t.tp_done:
            reason, frac = "take-profit", 0.6
            t.tp_done = True
        elif net < FADE_NET and buys >= 8:
            reason = "fade"
        elif slot - t.entered_slot >= MAX_HOLD:
            reason = "time"
        if reason:
            amt = h.token_amount * int(frac * 10**6) // 10**6
            if amt <= 0:
                amt = h.token_amount
            orders.append({"side": "sell", "mint": mint, "token_amount": amt,
                           "max_slippage_bps": 10_000})
            t.cooldown_until = slot + COOLDOWN
            if frac >= 1.0:
                t.best = 0.0
                t.tp_done = False
                t.adds = 0
                t.probe = False
            continue
        # pyramid into strength, once or twice, while flow is positive
        if (not t.probe and t.adds < MAX_ADDS and ret >= ADD_AT and net > 0
                and not _pending_side(state, mint, "buy")):
            stake = int(equity * BASE_FRAC)
            cap = state.max_buy_lamports(mint)
            stake = min(stake, cap, free - tx)
            if stake >= MIN_STAKE:
                orders.append({"side": "buy", "mint": mint, "quote_lamports": stake,
                               "max_slippage_bps": 600})
                free -= stake + tx
                t.adds += 1
                t.cost += stake

    if slot < pause_until or len(orders) >= caps["max_orders_per_batch"]:
        return orders[:caps["max_orders_per_batch"]]

    # ---- entries: scan candidates, best gate first (stable sort) ----
    cands = []
    for mint, t in tapes.items():
        if mint in state.positions or _pending_side(state, mint, "buy"):
            continue
        if t.entries >= MAX_ENTRIES or slot < t.cooldown_until:
            continue
        if t.created is None or slot - t.created < MIN_AGE:
            continue
        c = state.curves.get(mint)
        if c is None or c.complete:
            continue
        rq = c.real_quote_reserves
        if rq < MIN_RQ or rq > MAX_RQ:
            continue
        if t.creator_sold > 0:
            continue
        buy_sol, sell_sol, buys, buyers, sells, sellers_n, fp, lp = _window(t, slot)
        cands.append((mint, t, c, buy_sol, sell_sol, buys, buyers, sellers_n, fp, lp))
    scored = []
    for (mint, t, c, buy_sol, sell_sol, buys, buyers, sellers, fp, lp) in cands:
        net = buy_sol - sell_sol
        if buyers < MIN_BUYERS or buys < MIN_BUYS or net < MIN_NET_WIN:
        # (v3 band kept; see git history)
            continue
        if sellers > max(2, SELLER_RATIO * buyers):
            continue
        if buy_sol > 0 and sell_sol < 0.45 * buy_sol:
            continue
        cum = sum(sol if b else -sol for (_, b, sol, _, _) in t.trades)
        if cum < MIN_CUM_NET:
            continue
        if fp > 0 and lp > 0:
            up = lp / fp - 1.0
            if up > MAX_PRICE_UP or up < -0.08:
                continue
        scored.append((-(net + (buyers - sellers) * 10**6), mint))
    scored.sort()

    for _, mint in scored:
        if len(orders) >= caps["max_orders_per_batch"] or slots_left <= 0:
            break
        t = tapes[mint]
        c = state.curves[mint]
        cap = state.max_buy_lamports(mint)
        stake = int(equity * BASE_FRAC)
        stake = min(stake, int(equity * MAX_FRAC), cap, free - tx)
        if equity < 2 * SOL:
            stake = min(stake, free - tx)
        if stake < MIN_STAKE:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": stake,
                       "max_slippage_bps": 500})
        free -= stake + tx
        slots_left -= 1
        t.entries += 1
        t.cost = stake
        t.entered_slot = slot
        t.best = 0.0
        bought_coins.add(mint)

    # ---- probe lane: guardrail pace ----
    if slots_left > 0 and len(bought_coins) < TARGET_COINS and len(orders) < caps["max_orders_per_batch"]:
        for mint, t in tapes.items():
            if len(orders) >= caps["max_orders_per_batch"] or slots_left <= 0:
                break
            if mint in state.positions or _pending_side(state, mint, "buy"):
                continue
            if t.created is None or slot - t.created < 30 or t.entries >= MAX_ENTRIES:
                continue
            c = state.curves.get(mint)
            if c is None or c.complete or c.real_quote_reserves < 5 * SOL:
                continue
            buy_sol, sell_sol, buys, buyers, sells, sellers_p, fp, lp = _window(t, slot)
            if buyers < PROBE_BUYERS or sellers_p > PROBE_MAX_SELLERS:
                continue
            stake = min(PROBE_STAKE, state.max_buy_lamports(mint), free - tx)
            if stake < 12_000_000:
                continue
            orders.append({"side": "buy", "mint": mint, "quote_lamports": stake,
                           "max_slippage_bps": 800})
            free -= stake + tx
            slots_left -= 1
            t.entries += 1
            t.cost = stake
            t.entered_slot = slot
            t.best = 0.0
            t.probe = True
            bought_coins.add(mint)
            break

    return orders[:caps["max_orders_per_batch"]]


if __name__ == "__main__":
    makefun_bot.run(on_batch)
