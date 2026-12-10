from glitch.techniques._inputs import Batch

from ._fixtures import candles, check_causal, walk
from .sma_crossover import SmaCrossover


def test_follows_the_cross() -> None:
    closes = [100, 101, 102, 103, 104, 103, 101, 99, 97]
    signals = SmaCrossover().signal(Batch(candles(closes), ()), {"fast": 2, "slow": 4})
    assert list(signals) == [0, 0, 0, 1, 1, 1, -1, -1, -1]


def test_no_lookahead() -> None:
    check_causal(lambda batch: SmaCrossover().signal(batch, {}), walk(200, seed=1))
