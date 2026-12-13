from ._context import Decimal, Mapping, batch, params, trigger

trigger("candle", "1h")

DEFAULTS = {"fast": 12, "slow": 48}


def settings(params: Mapping[str, object] | None) -> dict[str, int]:
    values = dict(DEFAULTS)
    for key, value in (params or {}).items():
        if key not in DEFAULTS:
            raise ValueError(f"unknown param {key!r}; allowed: {sorted(DEFAULTS)}")
        if type(value) is not int or value < 1:
            raise ValueError(f"param {key!r} must be a positive integer")
        values[key] = value
    if values["fast"] >= values["slow"]:
        raise ValueError("fast must be shorter than slow")
    return values


config = settings(params)
candles = batch.candles
fast, slow = config["fast"], config["slow"]
target = 0
if len(candles) >= slow:
    fast_sum = sum((bar.close for bar in candles[-fast:]), Decimal(0))
    slow_sum = sum((bar.close for bar in candles[-slow:]), Decimal(0))
    difference = fast_sum * slow - slow_sum * fast
    target = 1 if difference > 0 else -1 if difference < 0 else 0
