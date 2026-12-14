from ._context import Decimal, Mapping, batch, params, position, trigger

trigger("candle", "1h")

DEFAULTS = {"period": 14, "oversold": 30, "overbought": 70}
MIDLINE = Decimal(50)


def settings(params: Mapping[str, object] | None) -> dict[str, int]:
    values = dict(DEFAULTS)
    for key, value in (params or {}).items():
        if key not in DEFAULTS:
            raise ValueError(f"unknown param {key!r}; allowed: {sorted(DEFAULTS)}")
        if type(value) is not int or value < 1:
            raise ValueError(f"param {key!r} must be a positive integer")
        values[key] = value
    if not values["oversold"] < MIDLINE < values["overbought"] <= 100:
        raise ValueError("thresholds must satisfy oversold < 50 < overbought <= 100")
    return values


def rsi(gains: Decimal, losses: Decimal) -> Decimal:
    if gains + losses == 0:
        return MIDLINE
    return 100 * gains / (gains + losses)


config = settings(params)
candles = batch.candles
period = config["period"]
target = position
if len(candles) > period:
    closes = [bar.close for bar in candles[-period - 1 :]]
    changes = [b - a for a, b in zip(closes, closes[1:], strict=False)]
    value = rsi(sum((c for c in changes if c > 0), Decimal(0)), -sum((c for c in changes if c < 0), Decimal(0)))
    if (position > 0 and value >= MIDLINE) or (position < 0 and value <= MIDLINE):
        target = 0
    if target == 0:
        if value < config["oversold"]:
            target = 1
        elif value > config["overbought"]:
            target = -1
