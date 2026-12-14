from glitch.techniques._inputs import Batch

from ._fixtures import candles, strategy

evaluate = strategy("rsi_reversion")


def test_buys_the_selloff_and_exits_at_the_midline() -> None:
    closes = [100, 101, 100, 99, 97, 98, 99, 100]
    signals = evaluate(Batch(candles(closes), ()), {"period": 3})
    assert list(signals) == [0, 0, 0, 0, 1, 1, 0, -1]
