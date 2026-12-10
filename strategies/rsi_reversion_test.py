from glitch.techniques._inputs import Batch

from ._fixtures import candles, check_causal, walk
from .rsi_reversion import RsiReversion


def test_buys_the_selloff_and_exits_at_the_midline() -> None:
    closes = [100, 101, 100, 99, 97, 98, 99, 100]
    signals = RsiReversion().signal(Batch(candles(closes), ()), {"period": 3})
    # RSI(3): 33 at index 3, 0 at 4 (long), 25 at 5 (hold), 50 at 6 (exit), 100 at 7 (short).
    assert list(signals) == [0, 0, 0, 0, 1, 1, 0, -1]


def test_no_lookahead() -> None:
    check_causal(lambda batch: RsiReversion().signal(batch, None), walk(200, seed=2))
