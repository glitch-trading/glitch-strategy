from __future__ import annotations

from array import array
from pathlib import Path

import pytest
from glitch.techniques._inputs import Batch

from load import strategy_files

from ._fixtures import strategy, walk

FILES = strategy_files(Path(__file__).parent)


@pytest.mark.parametrize("path", FILES, ids=[path.stem for path in FILES])
def test_runs_under_the_replicated_sandbox_rules(path: Path) -> None:
    rows = walk(10_000, seed=7)
    result = strategy(path.stem)(Batch(rows, ()), {})
    assert type(result) is array and result.typecode == "b" and len(result) == len(rows)
    assert set(result) <= {-1, 0, 1}
