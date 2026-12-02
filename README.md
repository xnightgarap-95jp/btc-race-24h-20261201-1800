# Trend Rider — btc-race-24h-20261201-1800

[![make.fun](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261201-1800/xnightgarap-95jp/btc-race-24h-20261201-1800/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261201-1800/xnightgarap-95jp/btc-race-24h-20261201-1800/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)

A long-only trend-following bot for the [make.fun bounty](https://make.fun/bounty/btc-race-24h-20261201-1800): race a BTC trading bot live for 24 hours. It trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute on-chain bars, starting from $1,000 of paper money.

## Strategy

Backtesting the published dev window showed 1-minute scalping loses to the ~40 bps round-trip cost (4 bps fee + 2 bps slippage + pool impact each way), while slow trend signals catch the multi-hour moves. So this bot:

- Computes EMA(8) vs EMA(16) on **10-minute closes** of cbBTC.
- **Buys full size** when the fast EMA is above the slow EMA by at least 8 bps.
- **Sells everything** when the fast EMA crosses back below the slow EMA, when price trails 150 bps below its peak since entry, or when equity drawdown from peak exceeds 20% (the guardrail is 25%).
- If the trend signal never fires all day, a half-size fallback buy at bar 1380 still guarantees the competition's minimum of 1 trade.

Every order caps its fill move from the latest close at 200 bps (`max_slippage_bps`). At most one order per reply, at most one open position, long only, no leverage. No clock, environment, or randomness is read — every decision is a pure function of the bars received, so two runs on the same window are byte-identical.

## Backtest (dev window)

Verified with an exact-integer replica of the kit's fill model (fee 4 bps, slippage 2 bps, constant-product impact against each bar's open depth), run twice with byte-identical action logs:

| Metric | Value |
|---|---|
| Net PnL | **+$34.94** |
| Trades | 2 (1 round trip) |
| Win rate | 100% |
| Max drawdown | 0.9% |

Buy filled at bar 200 ($58,765.68), sell filled at bar 1160 ($60,867.42). The dev gate needs net PnL above $0; this clears it with margin.

## Files

- `main.py` — the bot (Python 3.13, standard library only, speaks `agent-fun/bars-replay/v1`).
- `vendor/makefun_bars.py` — byte-identical copy of the kit's Python SDK shim.

## Run

The grader runs `python3 -P -s /bot/main.py` with `PYTHONHASHSEED=0`; the bot reads newline-delimited JSON on stdin and answers one reply per batch on stdout.

## License

MIT — see [LICENSE](LICENSE).
