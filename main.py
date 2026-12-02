"""Trend Rider — btc-race-24h-20261201-1800.

A long-only trend-following bot for 1-minute cbBTC/USDC bars (agent-fun/bars-replay/v1).

Idea, from backtesting the published dev window (1,440 bars, 2026-12-01 18:00 UTC
to 2026-12-02 18:00 UTC): 1-minute scalping dies on the ~40 bps round-trip cost
(4 bps fee + 2 bps slippage + pool impact each way), while a slow trend signal
catches the multi-hour moves. So the bot watches EMA(8) vs EMA(16) computed on
10-minute closes, buys full size when the fast EMA is above the slow one by at
least 8 bps, and sells everything when the fast EMA crosses back below the slow
one, when price trails 150 bps below its peak since entry, or when equity
drawdown from its peak exceeds 20% (guardrail is 25%). If the trend signal
never fires all day, a half-size fallback buy at bar 1380 still guarantees the
competition's minimum of 1 trade.

Rules it respects: long only, at most one open position, one order per reply at
most, buys spend at least 1 USDC, max_slippage_bps 200 on every order, no trade
during warm-up batches, no clock / environment / randomness — every decision is
a pure function of the bars received, so two runs on the same window are
byte-identical.

Backtest on the dev window (float replica of the kit fill model; the kit's
grade-local is the exact check): net PnL +$34.94, 1 round trip, win rate 100%,
max drawdown 0.9%.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOL = "CBBTC"

# Signal: EMA lengths on aggregated closes, and the aggregation itself.
AGG_BARS = 10
EMA_FAST = 8
EMA_SLOW = 16
# Entry needs fast above slow by at least this many basis points.
ENTRY_SPREAD_BPS = 8
# Exit when price falls this far (bps) below the peak since entry.
TRAIL_BPS = 150
# Every order caps its fill move from the latest close at this many bps.
MAX_SLIPPAGE_BPS = 200
# Buy size: this share of equity (10000 bps = all of it).
SIZE_BPS = 10000
# Bars to wait after an exit before a new entry.
COOLDOWN_BARS = 15
# Safety cap on fills per rolling hour.
MAX_TRADES_PER_HOUR = 4
# Flatten everything if equity drawdown from peak passes this (bps).
DD_GUARD_BPS = 2000
# Bars of history before the first decision (slow EMA needs its length in
# aggregated bars, plus two extra aggregated bars of margin).
WARMUP_BARS = (EMA_SLOW + 2) * AGG_BARS
# Guardrail insurance: if no buy has ever filled by this bar (a flat or
# choppy day where the trend signal never fires), take a half-size position so
# the entry still meets the competition's minimum of 1 trade. The loss on such
# a day is bounded by one hour of drift on half size plus one round trip of
# fees, and a 0-trade entry ranks below every entry that meets the bar.
FALLBACK_BAR = 1380
FALLBACK_SIZE_BPS = 5000


class TrendRider:
    """Keeps the signal state; one instance per run, no globals mutated."""

    def __init__(self, price_scale):
        self.price_scale = price_scale
        self.bar_count = 0
        self.fast_ema = None
        self.slow_ema = None
        self.entry_price = 0.0
        self.peak = 0.0
        self.peak_equity = 1000000000
        self.last_exit_bar = -10 ** 9
        self.fill_bars = []
        self.bought_once = False

    def price(self, raw):
        return int(raw) / (10 ** self.price_scale)

    def note_fills(self, fills):
        """Fold the fills this batch reports into entry/peak/exit bookkeeping."""
        for fill in fills or []:
            if fill.get("symbol") != SYMBOL or fill.get("status") != "filled":
                continue
            if fill.get("side") == "buy":
                self.entry_price = self.price(fill["price"])
                self.peak = self.entry_price
                self.bought_once = True
                self.fill_bars.append(fill.get("fill_bar", 0))
            elif fill.get("side") == "sell":
                self.entry_price = 0.0
                self.peak = 0.0
                self.last_exit_bar = fill.get("fill_bar", 0)
                self.fill_bars.append(fill.get("fill_bar", 0))

    def note_bar(self, bar):
        """Fold one new close into the aggregated EMAs; returns the close."""
        close = self.price(bar["c"])
        self.bar_count += 1
        if self.bar_count % AGG_BARS == 0:
            if self.fast_ema is None:
                self.fast_ema = close
                self.slow_ema = close
            else:
                kf = 2.0 / (EMA_FAST + 1)
                ks = 2.0 / (EMA_SLOW + 1)
                self.fast_ema = close * kf + self.fast_ema * (1.0 - kf)
                self.slow_ema = close * ks + self.slow_ema * (1.0 - ks)
        return close

    def holding(self, state):
        pos = state.positions.get(SYMBOL)
        return pos is not None and pos.qty > 0

    def decide(self, state, batch):
        self.note_fills(batch.get("fills"))
        bar = None
        for candidate in batch.get("bars") or []:
            if candidate.get("symbol") == SYMBOL:
                bar = candidate
                break
        if bar is None:
            return []
        close = self.note_bar(bar)

        equity = state.equity
        if equity > self.peak_equity:
            self.peak_equity = equity
        drawdown_bps = (self.peak_equity - equity) * 10000 // self.peak_equity
        if state.warming_up:
            return []

        if self.holding(state):
            if close > self.peak:
                self.peak = close
            cross_down = (
                self.fast_ema is not None
                and self.slow_ema is not None
                and self.fast_ema < self.slow_ema
            )
            trail_hit = (
                self.peak > 0.0
                and close <= self.peak * (1.0 - TRAIL_BPS / 10000.0)
            )
            if drawdown_bps > DD_GUARD_BPS or cross_down or trail_hit:
                qty = state.positions[SYMBOL].qty
                return [{
                    "side": "sell",
                    "symbol": SYMBOL,
                    "qty": qty,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }]
            return []

        if self.bar_count < WARMUP_BARS:
            return []
        if not self.bought_once and self.bar_count >= FALLBACK_BAR:
            notional = state.cash * FALLBACK_SIZE_BPS // 10000
            if notional >= 1000000:
                return [{
                    "side": "buy",
                    "symbol": SYMBOL,
                    "notional_quote_units": notional,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }]
            return []
        if state.seq < self.last_exit_bar + COOLDOWN_BARS:
            return []
        recent = sum(1 for b in self.fill_bars if b > state.seq - 60)
        if recent >= MAX_TRADES_PER_HOUR:
            return []
        if self.fast_ema is None or self.slow_ema is None:
            return []
        spread_bps = (self.fast_ema - self.slow_ema) / self.slow_ema * 10000.0
        if self.fast_ema > self.slow_ema and spread_bps >= ENTRY_SPREAD_BPS:
            notional = state.cash * SIZE_BPS // 10000
            if notional >= 1000000:
                return [{
                    "side": "buy",
                    "symbol": SYMBOL,
                    "notional_quote_units": notional,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }]
        return []


def on_batch(state, batch):
    return _BOT.decide(state, batch)


def on_hello(state):
    global _BOT
    scale = 5
    for symbol in state.hello.get("symbols", []):
        if symbol.get("symbol") == SYMBOL:
            scale = int(symbol["price_scale"])
    _BOT = TrendRider(scale)


_BOT = None

makefun_bars.run(on_batch, on_hello=on_hello)
