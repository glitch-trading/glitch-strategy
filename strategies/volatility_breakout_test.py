from glitch.techniques._inputs import Batch

from ._fixtures import candles, check_causal, walk
from .volatility_breakout import VolatilityBreakout


def test_follows_a_large_move_for_the_hold_period() -> None:
    closes = [100, 101, 100, 101, 100, 104, 104, 104, 104, 104]
    signals = VolatilityBreakout().signal(Batch(candles(closes), ()), {"atr_hours": 4, "hold_hours": 2})
    assert list(signals) == [0, 0, 0, 0, 0, 1, 1, 0, 0, 0]


def test_no_lookahead() -> None:
    check_causal(lambda batch: VolatilityBreakout().signal(batch, {}), walk(200, seed=3))
