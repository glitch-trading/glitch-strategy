from __future__ import annotations

from array import array
from collections.abc import Mapping
from decimal import Decimal

from glitch.techniques._inputs import Batch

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


class VolatilityBreakout:
    def signal(self, batch: Batch, params: Mapping[str, object] | None, /) -> array[int]:
        batch.validate_closes()
        config = settings(params)
        window, hold = config["atr_hours"], config["hold_hours"]
        candles = batch.candles
        ranges = [Decimal(0)] + [
            max(bar.high, prior.close) - min(bar.low, prior.close)
            for prior, bar in zip(candles, candles[1:], strict=False)
        ]
        signals = array("b")
        position = held = 0
        for index, candle in enumerate(candles):
            if index <= window:
                signals.append(0)
                continue
            atr = sum(ranges[index - window : index], Decimal(0)) / window
            move = candle.close - candles[index - 1].close
            if position != 0:
                held += 1
                if held >= hold:
                    position = 0
            if position == 0 and atr > 0:
                if move > MULTIPLE * atr:
                    position, held = 1, 0
                elif move < -MULTIPLE * atr:
                    position, held = -1, 0
            signals.append(position)
        return signals
