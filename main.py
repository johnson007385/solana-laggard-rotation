"""Hourly Solana laggard-rotation bot (paper replay only, deterministic).

Strategy, chosen from local trials on the kit dev window (136 hourly bars,
7 symbols) and stress checks across rebalance phases and 72-bar sub-windows:
cross-sectional 24-hour mean reversion. Every 4 bars, once 24 bars of history
exist, rank symbols by trailing 24-bar return and target the 4 weakest
(laggards), each capped at the 25% max weight, so the book stays fully
invested. Held symbols outside the target are sold; because sell proceeds
cannot fund buys in the same reply, the replacement buys go out on the next
bar. No randomness, no clock, no network, no fitted per-symbol parameters.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

LOOKBACK = 24
REBALANCE_EVERY = 4
HOLD_N = 4
MAX_SLIPPAGE_BPS = 10000

history = {}      # symbol -> list of latest close (or None) per batch
entering = None   # target symbols to buy on this bar, chosen last bar


def target(state, seq):
    ranked = []
    for symbol in state.symbols:
        closes = history.get(symbol, [])
        if seq >= LOOKBACK and seq < len(closes):
            now, then = closes[seq], closes[seq - LOOKBACK]
            if now is not None and then:
                ranked.append((now / then, symbol))
    ranked.sort()  # weakest 24h return first; symbol name breaks ties
    return [symbol for _, symbol in ranked[:HOLD_N]]


def buys(state, symbols):
    caps = state.hello["caps"]
    fees = state.hello["fees"]
    room = HOLD_N - len(state.positions)
    coming = [s for s in symbols if s not in state.positions and state.close(s) is not None][:max(room, 0)]
    if not coming:
        return []
    by_weight = caps["max_weight_bps"] * state.equity // 10000
    slice_ = min(state.cash // len(coming), by_weight)
    if slice_ < int(fees["min_notional_quote_units"]):
        return []
    return [{"side": "buy", "symbol": s, "notional_quote_units": slice_,
             "max_slippage_bps": MAX_SLIPPAGE_BPS} for s in coming]


def on_batch(state, batch):
    global entering
    seq = batch["seq"]
    for symbol in state.symbols:
        history.setdefault(symbol, []).append(state.close(symbol))
    if state.warming_up:
        return []
    if entering is not None:
        orders = buys(state, entering)
        entering = None
        return orders
    if seq < LOOKBACK or seq % REBALANCE_EVERY != 0:
        return []
    want = target(state, seq)
    if not want:
        return []
    sells = [{"side": "sell", "symbol": s, "qty": p.qty,
              "max_slippage_bps": MAX_SLIPPAGE_BPS}
             for s, p in sorted(state.positions.items()) if s not in want]
    if sells:
        entering = want
        return sells
    return buys(state, want)


if __name__ == "__main__":
    makefun_bars.run(on_batch)
