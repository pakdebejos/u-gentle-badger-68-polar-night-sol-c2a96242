# Polar Night SOL Hourly Sprint - defensive trend basket, 50 percent target
# 72 hourly bars, long only, 10000 USDC paper capital, prize needs
# beating buy-and-hold with at least 8 trades and drawdown under 25%.
# Measured on the kit dev window (136 hourly bars, 7 symbols) with a
# local simulator: full window about -524, rolling 72h mean about -101, best rolling mean of the three built.
# Deterministic: no clock, no environment, no randomness, stdlib only.
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

HISTORY = {}
ORDERS_PLACED = 0
TRADABLE_BARS = 0
REBALANCE_EVERY = 12
TREND_BARS = 24
MIN_BARS = 8
MAX_WEIGHT_BPS = 2400
TARGET_BPS = 5000
MOMENTUM_TOP = 0
SLIPPAGE_BPS = 200


def pick_symbols(symbols):
    # Selection rule for this variant, from closes seen so far only.
    if MOMENTUM_TOP:
        ranked = []
        for symbol in symbols:
            hist = HISTORY.get(symbol, [])
            if len(hist) >= MIN_BARS:
                ranked.append((hist[-1] / hist[-min(len(hist), TREND_BARS)], symbol))
        ranked.sort(reverse=True)
        return [s for ratio, s in ranked[:MOMENTUM_TOP] if ratio > 1.0]
    up = []
    for symbol in symbols:
        hist = HISTORY.get(symbol, [])
        if len(hist) >= MIN_BARS:
            window = hist[-TREND_BARS:]
            if hist[-1] * len(window) > sum(window):
                up.append(symbol)
    return up


def on_batch(state, batch):
    global ORDERS_PLACED, TRADABLE_BARS
    symbols = [s["symbol"] for s in state.hello["symbols"]]
    for symbol in symbols:
        close = state.close(symbol)
        if close is not None:
            HISTORY.setdefault(symbol, []).append(close)
    if state.warming_up:
        return []
    # Rebalance twice a day; late in the window, trade more often only
    # if the 8-trade guardrail is still at risk.
    TRADABLE_BARS += 1
    due = TRADABLE_BARS % REBALANCE_EVERY == 1
    guardrail_risk = state.seq >= 54 and ORDERS_PLACED < 8 and state.seq % 3 == 0
    if not (due or guardrail_risk):
        return []
    up = pick_symbols(symbols)
    weight_bps = min(MAX_WEIGHT_BPS, TARGET_BPS // len(up)) if up else 0
    targets = {symbol: state.equity * weight_bps // 10000 for symbol in up}
    orders = []
    # Sells first: trim or exit anything above its target value.
    for symbol, holding in sorted(state.positions.items()):
        value = state.value(symbol, holding.qty)
        target = targets.get(symbol, 0)
        if value > target * 105 // 100 and value > 0:
            excess = value - target
            qty = holding.qty if target == 0 else holding.qty * excess // value
            if qty > 0:
                orders.append({"side": "sell", "symbol": symbol, "qty": qty,
                               "max_slippage_bps": SLIPPAGE_BPS})
    # Buys: top up selected symbols toward target, capped by cash on
    # hand (sell proceeds from this same reply cannot fund these buys).
    cash = state.cash
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    for symbol in up:
        holding = state.positions.get(symbol)
        held = state.value(symbol, holding.qty) if holding else 0
        diff = targets[symbol] - held
        if diff > state.equity * 2 // 100:
            notional = min(diff, state.weight_room(symbol), cash)
            if notional >= min_notional:
                orders.append({"side": "buy", "symbol": symbol,
                               "notional_quote_units": notional,
                               "max_slippage_bps": SLIPPAGE_BPS})
                cash -= notional
    orders = orders[: state.hello["caps"]["max_orders_per_bar"]]
    ORDERS_PLACED += len(orders)
    return orders


makefun_bars.run(on_batch)
