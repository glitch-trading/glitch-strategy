from __future__ import annotations

from array import array
from collections.abc import Mapping
from decimal import Decimal

from glitch.techniques._inputs import Batch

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


class Momentum:
    def signal(self, batch: Batch, params: Mapping[str, object] | None, /) -> array[int]:
        batch.validate_closes()
        config = settings(params)
        lookback = config["lookback_hours"]
        threshold = Decimal(config["threshold_bps"]) / 10_000
        candles = batch.candles
        signals = array("b")
        for index, candle in enumerate(candles):
            if index < lookback:
                signals.append(0)
                continue
            change = candle.close / candles[index - lookback].close - 1
            signals.append(1 if change > threshold else -1 if change < -threshold else 0)
        return signals
