from glitch.techniques._inputs import Batch

from ._fixtures import candles, check_causal, walk
from .momentum import Momentum


def test_dead_band_keeps_small_moves_flat() -> None:
    closes = ["100", "100.3", "102", "100.4", "98"]
    signals = Momentum().signal(Batch(candles(closes), ()), {"lookback_hours": 1, "threshold_bps": 50})
    assert list(signals) == [0, 0, 1, -1, -1]


def test_no_lookahead() -> None:
    check_causal(lambda batch: Momentum().signal(batch, {}), walk(200, seed=4))
