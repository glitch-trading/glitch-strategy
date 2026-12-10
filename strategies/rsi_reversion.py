"""Fade stretched moves: long below RSI 30, short above RSI 70, flat once RSI crosses 50."""

from __future__ import annotations

from array import array
from collections.abc import Mapping
from decimal import Decimal

from glitch.techniques._inputs import Batch

DEFAULTS = {"period": 14, "oversold": 30, "overbought": 70}
MIDLINE = Decimal(50)


def settings(params: Mapping[str, object] | None) -> dict[str, int]:
    # The dashboard submits {} by default. A typo'd key must fail the trial, not run the defaults.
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
    """Cutler's RSI from summed gains and losses over the same window."""
    if gains + losses == 0:
        return MIDLINE
    return 100 * gains / (gains + losses)


class RsiReversion:
    def signal(self, batch: Batch, params: Mapping[str, object] | None, /) -> array[int]:
        batch.validate_closes()
        config = settings(params)
        period = config["period"]
        closes = [candle.close for candle in batch.candles]
        signals = array("b")
        position = 0
        for index in range(len(closes)):
            if index < period:
                signals.append(0)
                continue
            changes = [closes[i] - closes[i - 1] for i in range(index - period + 1, index + 1)]
            value = rsi(sum((c for c in changes if c > 0), Decimal(0)), -sum((c for c in changes if c < 0), Decimal(0)))
            if (position > 0 and value >= MIDLINE) or (position < 0 and value <= MIDLINE):
                position = 0
            if position == 0:
                if value < config["oversold"]:
                    position = 1
                elif value > config["overbought"]:
                    position = -1
            signals.append(position)
        return signals
