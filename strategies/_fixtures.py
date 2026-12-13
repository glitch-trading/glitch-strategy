from __future__ import annotations

from array import array
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from random import Random

from glitch.techniques._inputs import Batch
from glitch.techniques.lookahead import assert_causal

from load import strategy_source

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


def strategy(name: str) -> Callable[[Batch, Mapping[str, object] | None], array[int]]:
    path = Path(__file__).with_name(name + ".py")
    declaration, body = strategy_source(path).split("\n", 1)
    assert declaration == 'trigger("candle", "1h")'
    code = compile(body, path.name, "exec")

    def evaluate(batch: Batch, params: Mapping[str, object] | None) -> array[int]:
        signals = array("b")
        state: dict[str, int] = {}
        history = []
        for bar in batch.candles:
            history.append(bar)
            scope: dict[str, object] = dict(
                Decimal=Decimal,
                Mapping=Mapping,
                batch=Batch(history, ()),
                params=params,
                position=signals[-1] if signals else 0,
                state=state,
            )
            exec(code, scope)
            target = scope["target"]
            assert type(target) is int and target in (-1, 0, 1)
            signals.append(target)
        return signals

    return evaluate
