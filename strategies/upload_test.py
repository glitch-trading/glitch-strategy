"""Run each uploadable file the way core's sandbox worker does (python/src/glitch/sandbox/_worker.py)."""

from array import array
from pathlib import Path
from types import ModuleType

import pytest
from glitch.techniques._inputs import Batch

from load import strategy_files

from ._fixtures import walk

FILES = strategy_files(Path(__file__).parent)


@pytest.mark.parametrize("path", FILES, ids=[path.stem for path in FILES])
def test_runs_as_uploaded_source(path: Path) -> None:
    module = ModuleType("authored_strategy")
    exec(compile(path.read_text(), "<strategy>", "exec"), module.__dict__)
    classes = [
        value
        for value in module.__dict__.values()
        if isinstance(value, type) and value.__module__ == module.__name__ and callable(getattr(value, "signal", None))
    ]
    assert len(classes) == 1, "the worker requires exactly one class with a signal method"
    rows = walk(10_000, seed=7)  # the sandbox's candle limit
    result = classes[0]().signal(Batch(rows, ()), {})
    assert type(result) is array and result.typecode == "b" and len(result) == len(rows)
    assert set(result) <= {-1, 0, 1}
