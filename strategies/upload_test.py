from __future__ import annotations

from array import array
from decimal import Decimal
from pathlib import Path

import pytest
from glitch.sandbox._worker import Candle, _signals
from glitch.techniques._inputs import Batch

from load import strategy_files, strategy_source

from ._fixtures import strategy, walk

FILES = strategy_files(Path(__file__).parent)


@pytest.mark.parametrize("path", FILES, ids=[path.stem for path in FILES])
def test_uploaded_sources_match_the_core_event_evaluator(path: Path) -> None:
    rows = walk(10_000, seed=7)
    batch = Batch(
        tuple(Candle(row.start_ms, row.end_ms, row.open, row.high, row.low, row.close) for row in rows),
        (),
    )

    result = _signals(strategy_source(path), batch, {})

    assert type(result) is array and result.typecode == "b"
    assert result == strategy(path.stem)(Batch(rows, ()), {})
    assert 0 in result and set(result) & {-1, 1}


def test_core_event_evaluator_rejects_an_invalid_target(tmp_path: Path) -> None:
    path = tmp_path / "invalid_target.py"
    path.write_text("trigger('candle', '1h')\ntarget = 2\n", encoding="utf-8")
    price = Decimal("100")
    batch = Batch((Candle(0, 3_600_000, price, price, price, price),), ())

    with pytest.raises(ValueError, match="Set target to -1, 0 or 1 on every trigger"):
        _signals(strategy_source(path), batch, {})
