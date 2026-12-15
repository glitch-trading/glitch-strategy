from array import array
from collections.abc import Mapping
from decimal import Decimal

import pytest
from glitch.techniques._inputs import Batch

from ._fixtures import Event, candles, check_causal, run_source, strategy, walk


@pytest.mark.parametrize(
    ("name", "params", "seed"),
    [
        pytest.param("sma_crossover", {}, 1, id="sma-crossover"),
        pytest.param("rsi_reversion", None, 2, id="rsi-reversion"),
        pytest.param("volatility_breakout", {}, 3, id="volatility-breakout"),
        pytest.param("momentum", {}, 4, id="momentum"),
    ],
)
def test_no_lookahead(name: str, params: Mapping[str, object] | None, seed: int) -> None:
    evaluate = strategy(name)
    check_causal(lambda batch: evaluate(batch, params), walk(200, seed=seed))


def test_causal_check_catches_a_peek_at_the_next_close() -> None:
    def leaky(batch: Batch) -> array[int]:
        candles = batch.candles
        return array("b", (int(i + 1 < len(candles) and candles[i + 1].close > c.close) for i, c in enumerate(candles)))

    with pytest.raises(AssertionError):
        check_causal(leaky, walk(50, seed=6))


VALID = "trigger('candle', '1h')\ntarget = 0\n"
ROWS = Batch(walk(3, seed=1), ())


def run(body: str, header: str = "trigger('candle', '1h')\n") -> list[int]:
    return list(run_source(header + body + "\n")(ROWS, {}))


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
        run(body)


@pytest.mark.parametrize(
    "body",
    [
        "match 1:\n    case __builtins__:\n        pass\ntarget = 0",
        "match [1]:\n    case [*__s]:\n        pass\ntarget = 0",
        "match {}:\n    case {**__r}:\n        pass\ntarget = 0",
        "try:\n    pass\nexcept ValueError as __builtins__:\n    pass\ntarget = 0",
        "def f(__class__):\n    return 1\ntarget = 0",
        "f = lambda __x: 1\ntarget = 0",
        "def f(a):\n    return a\ntarget = f(__a=1) and 0",
        "def __f():\n    pass\ntarget = 0",
    ],
)
def test_replica_reserves_every_double_underscore_binder(body: str) -> None:
    with pytest.raises(ValueError, match=r"Strategy line \d+\. Names starting with two underscores are reserved"):
        run(body)


@pytest.mark.parametrize(
    ("body", "error", "message"),
    [
        ("candles.clear()\ntarget = 0", AttributeError, "clear"),
        ("candles.append(1)\ntarget = 0", AttributeError, "append"),
        ("history.pop()\ntarget = 0", AttributeError, "pop"),
        ("history.append(1)\ntarget = 0", AttributeError, "append"),
        ("batch.candles.clear()\ntarget = 0", AttributeError, "clear"),
        ("candles[0] = 1\ntarget = 0", TypeError, "item assignment"),
        ("del candles[0]\ntarget = 0", ValueError, "Strategy line"),
    ],
)
def test_replica_hands_the_strategy_a_read_only_view(body: str, error: type[Exception], message: str) -> None:
    with pytest.raises(error, match=message):
        run(body)


def test_replica_view_reads_like_a_sequence() -> None:
    assert run("target = 1 if len(history) == len(candles) == i + 1 and candles[-1] is event else 0") == [1, 1, 1]


@pytest.mark.parametrize(
    "body",
    [
        "try:\n    target = 1\nexcept Exception as e:\n    target = 0",
        "try:\n    raise ValueError('x')\nexcept Exception:\n    target = 1",
    ],
)
def test_replica_allows_exception_handlers(body: str) -> None:
    assert run(body) == [1, 1, 1]


def test_replica_catches_with_exception() -> None:
    assert run("try:\n    1 / 0\nexcept Exception as e:\n    target = -1") == [-1, -1, -1]


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("target = 0\n", "Start the strategy with one trigger"),
        ("trigger('candle', '1h')\ntrigger('candle', '1h')\ntarget = 0\n", "one trigger followed by optional risk"),
        ("trigger('candle', '1h')\nrisk('max_hold', 0)\ntarget = 0\n", "Invalid or duplicate risk limit"),
        ("trigger('candle', '1h')\nrisk('stop_loss', 5)\nrisk('stop_loss', 6)\ntarget = 0\n", "duplicate risk limit"),
        ("trigger('candle', '1h')\nrisk('stop_loss', 0.001)\ntarget = 0\n", "Invalid or duplicate risk limit"),
        ("trigger('candle', '1h')\nrisk(key='max_hold', value=1)\ntarget = 0\n", "Expected risk name and limit"),
        ("trigger('candle', '1h', warmup=1)\ntarget = 0\n", "Expected literal trigger settings"),
        ("trigger('candle', '1h', 10001)\ntarget = 0\n", "0 to 10000 prior events"),
        ("trigger('candle', '1h', -1)\ntarget = 0\n", "Expected literal trigger settings"),
        ("trigger('candle', '1h', True)\ntarget = 0\n", "Expected trigger name"),
        ("trigger('candle')\ntarget = 0\n", "Expected literal trigger settings"),
        ("trigger('candle', '2h')\ntarget = 0\n", "valid setting"),
        ("trigger('quote', 'any')\ntarget = 0\n", "requires an event stream"),
        ("class S:\n    def signal(self, batch, params):\n        return []\n", "no longer supported"),
    ],
)
def test_replica_rejects_other_declarations(source: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        run_source(source)(ROWS, {})


@pytest.mark.parametrize("target", ["2", "'x'", "True", "None", "1.0"])
def test_replica_rejects_a_bad_target_like_core(target: str) -> None:
    with pytest.raises(ValueError, match="Set target to -1, 0 or 1"):
        run(f"target = {target}")


def test_replica_rejects_a_missing_target_like_core() -> None:
    with pytest.raises(ValueError, match="Set target to -1, 0 or 1"):
        run("pass")


def test_replica_accepts_a_valid_risk_call_and_applies_it() -> None:
    source = "trigger('candle', '1h')\nrisk('stop_loss', 1)\ntarget = 1\n"
    batch = Batch(candles(["100", "100", "98", "98"]), ())
    assert list(run_source(source)(batch, {})) == [1, 1, 0, 0]
    flat = Batch(candles(["100"] * 4), ())
    held = "trigger('candle', '1h')\nrisk('max_hold', 2)\ntarget = 1\n"
    assert list(run_source(held)(flat, {})) == [1, 1, 0, 0]
    loose = "trigger('candle', '1h')\nrisk('max_hold', 5)\nrisk('take_profit', 5.5)\ntarget = 1\n"
    assert list(run_source(loose)(flat, {})) == [1, 1, 1, 1]


def test_replica_reads_the_trigger_from_the_syntax_tree() -> None:
    signals = run_source('trigger(  "candle",\n  "1h",\n  2)\ntarget = 1\n')(Batch(walk(5, seed=1), ()), {})
    assert list(signals) == [0, 0, 1, 1, 1]


def test_replica_runs_valid_source() -> None:
    assert list(run_source(VALID)(Batch(walk(3, seed=1), ()), {})) == [0, 0, 0]


def test_hourly_archive_uses_one_hour_candles_and_whole_hour_intervals() -> None:
    assert run("target = 1 if event.end_ms - event.start_ms == 3600000 else -1") == [1, 1, 1]
    assert run("target = 1", "trigger('interval', '3600000')\n") == [1, 1, 1]
    assert run("target = 1", "trigger('interval', '7200000')\n") == [0, 1, 1]
    with pytest.raises(ValueError, match="hourly boundaries"):
        run("target = 1", "trigger('interval', '1800000')\n")


def test_replica_passes_events_with_kind_detail_and_price() -> None:
    source = (
        "trigger('trade', 'buy')\n"
        "target = 1 if event.kind == 'trade' and event.detail == 'buy' and event.price == 100 else -1\n"
    )
    events = [
        Event(1, "trade", "buy", Decimal(100), Decimal(1)),
        Event(2, "trade", "sell", Decimal(100), Decimal(1)),
        Event(3, "quote", "", Decimal(100), bid=Decimal(99), ask=Decimal(101)),
        Event(4, "trade", "buy", Decimal(100), Decimal(1)),
    ]
    assert list(run_source(source, events=events)(Batch((), ()), {})) == [1, 2, 2, 1]


def test_replica_rejects_unordered_events() -> None:
    events = [Event(2, "trade", "buy", Decimal(1)), Event(1, "trade", "buy", Decimal(1))]
    with pytest.raises(ValueError, match="chronological"):
        run_source("trigger('trade', 'any')\ntarget = 0\n", events=events)(Batch((), ()), {})
