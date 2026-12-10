from array import array

import pytest
from glitch.techniques._inputs import Batch

from ._fixtures import check_causal, walk


def test_causal_check_catches_a_peek_at_the_next_close() -> None:
    def leaky(batch: Batch) -> array[int]:
        candles = batch.candles
        return array("b", (int(i + 1 < len(candles) and candles[i + 1].close > c.close) for i, c in enumerate(candles)))

    with pytest.raises(AssertionError):
        check_causal(leaky, walk(50, seed=6))
