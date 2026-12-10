"""Long when the fast simple moving average of closes is above the slow one, short when below."""

from __future__ import annotations

from array import array
from collections.abc import Mapping
from decimal import Decimal

from glitch.techniques._inputs import Batch

DEFAULTS = {"fast": 12, "slow": 48}


def settings(params: Mapping[str, object] | None) -> dict[str, int]:
    # The dashboard submits {} by default. A typo'd key must fail the trial, not run the defaults.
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


class SmaCrossover:
    def signal(self, batch: Batch, params: Mapping[str, object] | None, /) -> array[int]:
        batch.validate_closes()
        config = settings(params)
        fast, slow = config["fast"], config["slow"]
        closes = [candle.close for candle in batch.candles]
        signals = array("b")
        fast_sum = slow_sum = Decimal(0)
        for index, close in enumerate(closes):
            # Rolling sums over closes[..=index]; Decimal addition of prices is exact.
            fast_sum += close
            slow_sum += close
            if index >= fast:
                fast_sum -= closes[index - fast]
            if index >= slow:
                slow_sum -= closes[index - slow]
            if index + 1 < slow:
                signals.append(0)
                continue
            # Compare fast_sum / fast with slow_sum / slow without dividing.
            difference = fast_sum * slow - slow_sum * fast
            signals.append(1 if difference > 0 else -1 if difference < 0 else 0)
        return signals
