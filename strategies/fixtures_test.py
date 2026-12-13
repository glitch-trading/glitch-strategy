from array import array

import pytest
from glitch.techniques._inputs import Batch

from ._fixtures import check_causal, run_source, walk


def test_causal_check_catches_a_peek_at_the_next_close() -> None:
    def leaky(batch: Batch) -> array[int]:
        candles = batch.candles
        return array("b", (int(i + 1 < len(candles) and candles[i + 1].close > c.close) for i, c in enumerate(candles)))

    with pytest.raises(AssertionError):
        check_causal(leaky, walk(50, seed=6))


VALID = "trigger('candle', '1h')\ntarget = 0\n"


@pytest.mark.parametrize(
    "body",
    [
        "target = 'x'.upper() and 0",
        "target = ','.join([]) and 0",
        "with open('x') as f:\n    target = 0",
        "del params\ntarget = 0",
        "global target\ntarget = 0",
        "def f():\n    yield 1\ntarget = 0",
        "target = candle.__class__ and 0",
        "target = __import__('os') and 0",
        "target = open('x') and 0",
        "import os\ntarget = 0",
        "candle.close = 1\ntarget = 0",
        "target = [x for x in state.__dict__]",
    ],
)
def test_replica_rejects_what_core_rejects(body: str) -> None:
    with pytest.raises(ValueError):
        run_source("trigger('candle', '1h')\n" + body + "\n")


@pytest.mark.parametrize(
    "source",
    [
        "target = 0\n",
        "trigger('candle', '1h')\ntrigger('candle', '1h')\ntarget = 0\n",
        "trigger('candle', '1h')\nrisk('max_hold', 1)\ntarget = 0\n",
    ],
)
def test_replica_rejects_other_declarations(source: str) -> None:
    with pytest.raises(ValueError):
        run_source(source)


def test_replica_reads_the_trigger_from_the_syntax_tree() -> None:
    signals = run_source('trigger(  "candle",\n  "1h",\n  2)\ntarget = 1\n')(Batch(walk(5, seed=1), ()), {})
    assert list(signals) == [0, 0, 1, 1, 1]


def test_replica_runs_valid_source() -> None:
    assert list(run_source(VALID)(Batch(walk(3, seed=1), ()), {})) == [0, 0, 0]
