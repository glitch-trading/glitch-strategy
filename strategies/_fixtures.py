"""Synthetic hourly candles for tests. load.py never uploads underscore modules."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from random import Random

from glitch.techniques._inputs import Batch
from glitch.techniques.lookahead import assert_causal

HOUR_MS = 3_600_000


@dataclass(frozen=True, slots=True)
class Candle:
    start_ms: int
    end_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


def candles(closes: Sequence[Decimal | int | str]) -> tuple[Candle, ...]:
    """One candle per close, opening at the prior close, with a 0.1% wick each side."""
    result = []
    prior = Decimal(closes[0])
    for index, raw in enumerate(closes):
        close = Decimal(raw)
        wick = max(prior, close) * Decimal("0.001")
        start = index * HOUR_MS
        result.append(Candle(start, start + HOUR_MS, prior, max(prior, close) + wick, min(prior, close) - wick, close))
        prior = close
    return tuple(result)


def walk(count: int, seed: int) -> tuple[Candle, ...]:
    """A seeded random walk with occasional large moves, so every strategy changes position."""
    rng = Random(seed)
    price = Decimal(100)
    closes = []
    for _ in range(count):
        step = Decimal(rng.randint(-150, 150)) / 10_000
        if rng.random() < 0.05:
            step *= 8
        price = (price * (1 + step)).quantize(Decimal("0.0001"))
        closes.append(price)
    return candles(closes)


type Signal = Callable[[Batch], Sequence[int]]


def check_causal(signal: Signal, rows: Sequence[Candle]) -> None:
    """Fail if any signal changes when later candles are removed or altered."""

    def scale(candle: Candle) -> Candle:
        factor = Decimal("1.07")
        return replace(
            candle,
            open=candle.open * factor,
            high=candle.high * factor,
            low=candle.low * factor,
            close=candle.close * factor,
        )

    assert_causal(lambda prefix: tuple(signal(Batch(prefix, ()))), rows, scale)
