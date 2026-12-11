// Selective breadth momentum entrypoint for the pump.fun replay (agent-fun/replay/v2).
// Waits for hello, then trades every batch through the strategy in strategy.ts.
// The vendor shim owns the wire; this file only wires the strategy to runBot.

import { runBot } from './vendor/makefun-bot.ts';
import { createStrategy, DEFAULT_PARAMS } from './strategy.ts';

await runBot(createStrategy(DEFAULT_PARAMS));
