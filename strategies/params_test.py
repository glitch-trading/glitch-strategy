from collections.abc import Callable, Mapping

import pytest
from glitch.techniques._inputs import Batch

from ._fixtures import walk
from .momentum import Momentum
from .rsi_reversion import RsiReversion
from .sma_crossover import SmaCrossover
from .volatility_breakout import VolatilityBreakout

type Signal = Callable[[Batch, Mapping[str, object] | None], object]

BATCH = Batch(walk(60, seed=5), ())
# Each strategy carries its own copy of the params guard, because the dashboard
# stores one self-contained source file per strategy. So each copy gets tested.
STRATEGIES: list[tuple[Signal, str]] = [
    (SmaCrossover().signal, "fast"),
    (RsiReversion().signal, "period"),
    (VolatilityBreakout().signal, "atr_hours"),
    (Momentum().signal, "lookback_hours"),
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
        (SmaCrossover().signal, {"fast": 48, "slow": 12}),
        (RsiReversion().signal, {"oversold": 60}),
        (RsiReversion().signal, {"overbought": 101}),
    ],
)
def test_rejects_inconsistent_params(signal: Signal, params: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        signal(BATCH, params)
