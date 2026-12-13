from ._context import Decimal, Mapping, batch, params, trigger

trigger("candle", "1h")

DEFAULTS = {"lookback_hours": 24, "threshold_bps": 50}


def settings(params: Mapping[str, object] | None) -> dict[str, int]:
    values = dict(DEFAULTS)
    for key, value in (params or {}).items():
        if key not in DEFAULTS:
            raise ValueError(f"unknown param {key!r}; allowed: {sorted(DEFAULTS)}")
        if type(value) is not int or value < 0 or (key == "lookback_hours" and value < 1):
            raise ValueError(f"param {key!r} must be a non-negative integer, lookback_hours at least 1")
        values[key] = value
    return values


config = settings(params)
candles = batch.candles
lookback = config["lookback_hours"]
target = 0
if len(candles) > lookback:
    threshold = Decimal(config["threshold_bps"]) / 10_000
    change = candles[-1].close / candles[-1 - lookback].close - 1
    target = 1 if change > threshold else -1 if change < -threshold else 0
