from glitch.techniques._inputs import Batch

from ._fixtures import candles, strategy

evaluate = strategy("momentum")


def test_dead_band_keeps_small_moves_flat() -> None:
    closes = ["100", "100.3", "102", "100.4", "98"]
    signals = evaluate(Batch(candles(closes), ()), {"lookback_hours": 1, "threshold_bps": 50})
    assert list(signals) == [0, 0, 1, -1, -1]
