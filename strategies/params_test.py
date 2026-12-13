from collections.abc import Callable, Mapping

import pytest
from glitch.techniques._inputs import Batch

from ._fixtures import strategy, walk

momentum = strategy("momentum")
rsi_reversion = strategy("rsi_reversion")
sma_crossover = strategy("sma_crossover")
volatility_breakout = strategy("volatility_breakout")

type Signal = Callable[[Batch, Mapping[str, object] | None], object]

BATCH = Batch(walk(60, seed=5), ())
STRATEGIES: list[tuple[Signal, str]] = [
    (sma_crossover, "fast"),
    (rsi_reversion, "period"),
    (volatility_breakout, "atr_hours"),
    (momentum, "lookback_hours"),
]


@pytest.mark.parametrize(("signal", "key"), STRATEGIES)
def test_accepts_dashboard_default_and_null(signal: Signal, key: str) -> None:
    assert signal(BATCH, {}) == signal(BATCH, None)


@pytest.mark.parametrize(("signal", "key"), STRATEGIES)
def test_rejects_unknown_param(signal: Signal, key: str) -> None:
    with pytest.raises(ValueError):
        signal(BATCH, {key + "s": 3})


@pytest.mark.parametrize(("signal", "key"), STRATEGIES)
@pytest.mark.parametrize("value", ["3", True, 0])
def test_rejects_non_positive_integer(signal: Signal, key: str, value: object) -> None:
    with pytest.raises(ValueError):
        signal(BATCH, {key: value})


@pytest.mark.parametrize(
    ("signal", "params"),
    [
        (sma_crossover, {"fast": 48, "slow": 12}),
        (rsi_reversion, {"oversold": 60}),
        (rsi_reversion, {"overbought": 101}),
    ],
)
def test_rejects_inconsistent_params(signal: Signal, params: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        signal(BATCH, params)
