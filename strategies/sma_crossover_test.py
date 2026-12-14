from glitch.techniques._inputs import Batch

from ._fixtures import candles, check_causal, strategy, walk

evaluate = strategy("sma_crossover")


def test_follows_the_cross() -> None:
    closes = [100, 101, 102, 103, 104, 103, 101, 99, 97]
    signals = evaluate(Batch(candles(closes), ()), {"fast": 2, "slow": 4})
    assert list(signals) == [0, 0, 0, 1, 1, 1, -1, -1, -1]


def test_no_lookahead() -> None:
    check_causal(lambda batch: evaluate(batch, {}), walk(200, seed=1))
