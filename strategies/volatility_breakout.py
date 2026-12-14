from ._context import Decimal, Mapping, batch, params, position, state, trigger

trigger("candle", "1h")

DEFAULTS = {"atr_hours": 24, "hold_hours": 6}
MULTIPLE = Decimal("1.5")


def settings(params: Mapping[str, object] | None) -> dict[str, int]:
    values = dict(DEFAULTS)
    for key, value in (params or {}).items():
        if key not in DEFAULTS:
            raise ValueError(f"unknown param {key!r}; allowed: {sorted(DEFAULTS)}")
        if type(value) is not int or value < 1:
            raise ValueError(f"param {key!r} must be a positive integer")
        values[key] = value
    return values


config = settings(params)
candles = batch.candles
window, hold = config["atr_hours"], config["hold_hours"]
target = position
if len(candles) > window + 1:
    prior_bars = candles[-window - 2 : -1]
    ranges = [
        max(bar.high, prior.close) - min(bar.low, prior.close)
        for prior, bar in zip(prior_bars, prior_bars[1:], strict=False)
    ]
    atr = sum(ranges, Decimal(0)) / window
    move = candles[-1].close - candles[-2].close
    entry = state.get("entry")
    if position and isinstance(entry, int) and len(candles) - entry >= hold:
        target = 0
    if target == 0 and atr > 0 and abs(move) > MULTIPLE * atr:
        target = 1 if move > 0 else -1
        state["entry"] = len(candles)
