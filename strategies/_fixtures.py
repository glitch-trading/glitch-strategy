from __future__ import annotations

import ast
import builtins
import math
from array import array
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from random import Random
from types import SimpleNamespace

from glitch.techniques._inputs import Bar, Batch
from glitch.techniques.lookahead import assert_causal

from load import strategy_source

HOUR_MS = 3_600_000


@dataclass(frozen=True, slots=True)
class Candle:
    start_ms: int
    end_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


def candles(closes: Sequence[Decimal | int | str]) -> tuple[Candle, ...]:
    result = []
    prior = Decimal(closes[0])
    for index, raw in enumerate(closes):
        close = Decimal(raw)
        wick = max(prior, close) * Decimal("0.001")
        start = index * HOUR_MS
        result.append(Candle(start, start + HOUR_MS, prior, max(prior, close) + wick, min(prior, close) - wick, close))
        prior = close
    return tuple(result)


def walk(count: int, seed: int) -> tuple[Candle, ...]:
    rng = Random(seed)
    price = Decimal(100)
    closes = []
    for _ in range(count):
        step = Decimal(rng.randint(-150, 150)) / 10_000
        if rng.random() < 0.05:
            step *= 8
        price = (price * (1 + step)).quantize(Decimal("0.0001"))
        closes.append(price)
    return candles(closes)


type Signal = Callable[[Batch], Sequence[int]]


def check_causal(signal: Signal, rows: Sequence[Candle]) -> None:
    def scale(candle: Candle) -> Candle:
        factor = Decimal("1.07")
        return replace(
            candle,
            open=candle.open * factor,
            high=candle.high * factor,
            low=candle.low * factor,
            close=candle.close * factor,
        )

    assert_causal(lambda prefix: tuple(signal(Batch(prefix, ()))), rows, scale)


SAFE_BUILTINS = {
    name: vars(builtins)[name]
    for name in (
        "__build_class__ abs all any bool dict enumerate filter float int isinstance iter len list map max min next "
        "object range reversed round set sorted str sum tuple zip ArithmeticError AssertionError IndexError KeyError "
        "TypeError ValueError ZeroDivisionError"
    ).split()
}
MATH = "ceil floor sqrt exp log log10 isfinite isclose fabs fsum pi e".split()
SYNTAX = tuple(
    getattr(ast, name)
    for name in (
        "Module FunctionDef ClassDef Return Assign AugAssign AnnAssign For While If Match Raise Try Assert Expr Pass "
        "Break Continue BoolOp NamedExpr BinOp UnaryOp Lambda IfExp Dict Set ListComp SetComp DictComp GeneratorExp "
        "Compare Call FormattedValue JoinedStr Constant Attribute Subscript Starred Name List Tuple Slice expr_context "
        "boolop operator unaryop cmpop comprehension ExceptHandler arguments arg keyword match_case MatchValue "
        "MatchSingleton MatchSequence MatchMapping MatchStar MatchAs MatchOr"
    ).split()
)
MEMBERS = set(MATH) | set(
    "time_ns kind detail price size bid ask order_id "
    "asset venue candles funding validate_closes start_ms end_ms time_ms rate open high low close "
    "append appendleft extend extendleft pop popleft clear copy count index reverse sort add discard remove "
    "get items keys values update setdefault is_finite is_nan sqrt quantize to_integral_value".split()
)
VALUE_TYPES = (bool, int, float, str, list, dict, Decimal, type(None))


def value_type(value: object) -> type[object]:
    if type(value) not in VALUE_TYPES:
        raise ValueError("Expected a parameter value or price")
    return type(value)


def violation(node: ast.AST, allowed: set[str]) -> str:
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return "imports are disabled"
    if not isinstance(node, SYNTAX):
        return f"{type(node).__name__} is outside the strategy context"
    if isinstance(node, ast.Name) and (
        node.id.startswith("__") or (node.id in vars(builtins) and node.id not in SAFE_BUILTINS and node.id != "type")
    ):
        return f"{node.id} is not a supplied helper"
    if isinstance(node, ast.Attribute) and (
        node.attr.startswith("_") or node.attr not in allowed or not isinstance(node.ctx, ast.Load)
    ):
        return f".{node.attr} is not a public strategy method or data field"
    if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and (
        node.name.startswith("__") or node.decorator_list or node.type_params
    ):
        return "use plain classes and functions"
    if isinstance(node, ast.ClassDef) and (node.bases or node.keywords):
        return "class inheritance and metaclasses are disabled"
    return ""


def declared(tree: ast.Module) -> tuple[str, str, int]:
    first = tree.body.pop(0) if tree.body else None
    call = first.value if isinstance(first, ast.Expr) else None
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "trigger"):
        raise ValueError("start the strategy with one trigger")
    kind, value, *rest = (ast.literal_eval(arg) for arg in call.args)
    return kind, value, rest[0] if rest else 0


def compile_strategy(source: str, filename: str = "<strategy>") -> tuple[tuple[str, str, int], ast.Module]:
    tree = ast.parse(source, filename)
    methods = {
        method.name
        for cls in ast.walk(tree)
        if isinstance(cls, ast.ClassDef)
        for method in cls.body
        if isinstance(method, ast.FunctionDef) and method.name not in MEMBERS
    }
    for node in ast.walk(tree):
        problem = violation(node, MEMBERS | methods)
        if problem:
            raise ValueError(f"{filename} line {getattr(node, 'lineno', 1)}: {problem}")
    schedule = declared(tree)
    if any(
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("trigger", "risk")
        for node in ast.walk(tree)
    ):
        raise ValueError(f"{filename}: the fixture models one trigger and no risk limits")
    return schedule, tree


def run_source(source: str, filename: str = "<strategy>") -> Callable[[Batch, Mapping[str, object] | None], array[int]]:
    schedule, tree = compile_strategy(source, filename)
    assert schedule[:2] == ("candle", "1h")
    warmup = schedule[2]
    code = compile(tree, filename, "exec")

    def evaluate(batch: Batch, params: Mapping[str, object] | None) -> array[int]:
        signals = array("b")
        state: dict[str, object] = {}
        history: list[Bar] = []
        for bar in batch.candles:
            index = len(history)
            history.append(bar)
            if index < warmup:
                signals.append(0)
                continue
            position = signals[-1] if signals else 0
            scope: dict[str, object] = dict(
                __name__="authored_strategy",
                __builtins__=SAFE_BUILTINS.copy(),
                array=array,
                Decimal=Decimal,
                deque=deque,
                math=SimpleNamespace(**{name: vars(math)[name] for name in MATH}),
                type=value_type,
                Batch=Batch,
                Mapping=Mapping,
                batch=Batch(history, ()),
                params=params,
                event=bar,
                candle=bar,
                history=history,
                candles=history,
                i=index,
                state=state,
                position=position,
                long=False,
                short=False,
            )
            exec(code, scope)
            target = scope.get("target")
            assert type(target) is int and target in (-1, 0, 1)
            signals.append(target)
        return signals

    return evaluate


def strategy(name: str) -> Callable[[Batch, Mapping[str, object] | None], array[int]]:
    path = Path(__file__).with_name(name + ".py")
    return run_source(strategy_source(path), path.name)
