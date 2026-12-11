# Pump.fun 6h Paper Sprint: Sharpest Trading Bot Wins

[![make.fun · u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/hushmonkey/makefun-u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/hushmonkey/makefun-u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)

Selective breadth momentum for the pump.fun replay (`agent-fun/replay/v2`).

Entry requires 20+ distinct buyers in the last 120 slots, at least 75% buy-flow share, few repeat sellers, a 20–50% price run-up still accelerating, and 15–60 SOL of real reserves. Stakes stay at 0.065 SOL per coin for breadth; exits use a 12% stop-loss, a trailing stop, flow fade, or a big recorded sell. When the bot's own filled count lags the pace needed for 30+ rounded coins, small 0.015 SOL probes keep the guardrail alive without betting the book.

Run locally with the kit's grader: `node cli/makefun.mjs grade-local --kit . --bot <repo> --driver docker`. The entry point is `main.ts`, which wires `strategy.ts` to the vendored SDK; trade the replay every batch.
