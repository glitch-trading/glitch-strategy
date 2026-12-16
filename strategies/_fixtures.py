from __future__ import annotations

import ast
import builtins
import math
import re
from array import array
from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from random import Random
from types import SimpleNamespace
from typing import Any

from glitch.techniques._inputs import Batch, FundingEvent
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


@dataclass(frozen=True, slots=True)
class Funding:
    time_ms: int
    rate: Decimal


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
        "object range reversed round set sorted str sum tuple zip ArithmeticError AssertionError Exception IndexError "
        "KeyError TypeError ValueError ZeroDivisionError"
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
MS = 1_000_000
MINUTE = 60_000 * MS
HOUR = HOUR_MS * MS
FRAMES = {"1s": 1000, "1m": 60000, "5m": 300000, "15m": 900000, "1h": HOUR_MS, "4h": 14400000, "1d": 86400000}
ORDERS = {"accepted", "partial", "filled", "cancelled", "rejected"}
OPTIONS = {"order": ORDERS | {"any"}, "trade": {"any", "buy", "sell"}, "quote": {"any"}, "candle": set(FRAMES)}
LEGACY_FORMAT = (
    "Class-based strategies with a signal method are no longer supported. "
    "Rewrite the strategy to start with trigger(...) and assign target to -1, 0 or 1 on every trigger."
)


@dataclass(frozen=True, slots=True)
class Event:
    time_ns: int
    kind: str
    detail: str
    price: Decimal
    size: Decimal | None = None
    bid: Decimal | None = None
    ask: Decimal | None = None
    order_id: str | None = None
    opening: Decimal | None = None
    peak: Decimal | None = None
    trough: Decimal | None = None

    @property
    def open(self) -> Decimal:
        return self.opening if self.opening is not None else self.price

    @property
    def high(self) -> Decimal:
        return self.peak if self.peak is not None else self.price

    @property
    def low(self) -> Decimal:
        return self.trough if self.trough is not None else self.price

    @property
    def close(self) -> Decimal:
        return self.price

    @property
    def end_ms(self) -> int:
        return self.time_ns // MS

    @property
    def start_ms(self) -> int:
        return self.end_ms - FRAMES[self.detail] if self.kind == "candle" else self.end_ms


def cron_field(text: str, low: int, high: int) -> set[int]:
    values: set[int] = set()
    for item in text.split(","):
        match = re.fullmatch(r"(\*|[0-9]{1,2})(?:-([0-9]{1,2}))?(?:/([0-9]{1,2}))?", item)
        if not match:
            raise ValueError("Invalid UTC cron field")
        first, last, stride = match.groups()
        start = low if first == "*" else int(first)
        end = high if first == "*" or stride and not last else int(last or first)
        step = int(stride or 1)
        if first == "*" and last or not low <= start <= end <= high or not 1 <= step <= high - low + 1:
            raise ValueError("Invalid UTC cron range or step")
        values.update(range(start, end + 1, step))
    return values


@dataclass(frozen=True, slots=True)
class Trigger:
    kind: str
    value: str
    warmup: int
    fields: tuple[set[int], ...] = ()
    period: int = 0

    def due(self, time_ns: int) -> bool:
        if self.period:
            return time_ns % self.period == 0
        if self.kind != "cron":
            raise ValueError("Expected a clock trigger")
        if time_ns % MINUTE:
            return False
        date = datetime.fromtimestamp(time_ns // 1_000_000_000, UTC)
        minute, hour, days, months, weekdays = self.fields
        day = date.day in days
        weekday = date.isoweekday() % 7 in weekdays
        calendar = day and weekday if len(days) == 31 or len(weekdays) == 7 else day or weekday
        return calendar and date.month in months and date.hour in hour and date.minute in minute

    def matches(self, event: Event) -> bool:
        if self.kind in ("cron", "interval"):
            return event.kind == "clock" and self.due(event.time_ns)
        return event.kind == self.kind and self.value in ("any", event.detail)

    def check_hourly(self) -> None:
        if self.kind == "candle" and self.value == "1h":
            return
        if (self.kind == "cron" and self.fields[0] == {0}) or (self.period and self.period % HOUR == 0):
            return
        raise ValueError("This trigger requires an event stream. Hourly archives only support hourly boundaries.")


def trigger(kind: str, value: str, warmup: int = 0) -> Trigger:
    if (
        not isinstance(kind, str)
        or type(warmup) is not int
        or not 0 <= warmup <= 10000
        or not isinstance(value, str)
        or len(value) > 128
    ):
        raise ValueError("Expected a trigger setting and 0 to 10000 prior events")
    if kind == "cron":
        parts = value.split()
        if len(parts) != 5:
            raise ValueError("Expected five UTC cron fields")
        limits = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 6)]
        return Trigger(
            kind, value, warmup, tuple(cron_field(part, *bounds) for part, bounds in zip(parts, limits, strict=True))
        )
    if kind == "interval" and re.fullmatch("[1-9][0-9]{0,7}", value) and int(value) <= 86400000:
        return Trigger(kind, value, warmup, period=int(value) * MS)
    if kind in OPTIONS and value in OPTIONS[kind]:
        return Trigger(kind, value, warmup)
    raise ValueError("Expected candle, cron, interval, order, trade or quote and a valid setting")


@dataclass(slots=True)
class Limits:
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    max_hold: int | None = None
    blocked: int = 0
    entry: Decimal | None = None
    started: int = 0

    def apply(self, event: Event, position: int, target: int) -> int:
        if self.stop_loss is None and self.take_profit is None and self.max_hold is None:
            return target
        if target != self.blocked:
            self.blocked = 0
        if position:
            if self.entry is None:
                self.entry = event.open or event.price
            move = position * (event.price - self.entry) * 100 / self.entry
            if (
                self.stop_loss is not None
                and move <= -self.stop_loss
                or self.take_profit is not None
                and move >= self.take_profit
                or self.max_hold is not None
                and event.time_ns - self.started >= self.max_hold * HOUR
            ):
                self.blocked = position
                target = 0
        if target == self.blocked:
            target = 0
        if target != position:
            self.started = event.time_ns
            self.entry = None if event.kind == "candle" else event.price
        return target


def is_call(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name


def trigger_call(tree: ast.Module) -> ast.Call | None:
    first = tree.body[0] if tree.body else None
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Call) and is_call(first.value, "trigger"):
        return first.value
    return None


def reject_legacy_format(tree: ast.Module) -> None:
    if trigger_call(tree) is None and any(
        isinstance(node, ast.ClassDef)
        and any(isinstance(method, ast.FunctionDef) and method.name == "signal" for method in node.body)
        for node in tree.body
    ):
        raise ValueError(LEGACY_FORMAT)


def declarations(tree: ast.Module) -> tuple[Trigger, Limits]:
    call = trigger_call(tree)
    if call is None:
        raise ValueError("Start the strategy with one trigger")
    if call.keywords or len(call.args) not in (2, 3) or not all(isinstance(arg, ast.Constant) for arg in call.args):
        raise ValueError("Expected literal trigger settings")
    args = [arg.value for arg in call.args if isinstance(arg, ast.Constant)]
    warmup = args[2] if len(args) == 3 else 0
    if not isinstance(args[0], str) or not isinstance(args[1], str) or type(warmup) is not int:
        raise ValueError("Expected trigger name")
    schedule = trigger(args[0], args[1], warmup)
    tree.body.pop(0)
    limits = Limits()
    while tree.body and isinstance(tree.body[0], ast.Expr) and is_call(tree.body[0].value, "risk"):
        rule = tree.body[0].value
        assert isinstance(rule, ast.Call)
        if rule.keywords or len(rule.args) != 2 or not all(isinstance(arg, ast.Constant) for arg in rule.args):
            raise ValueError("Expected risk name and limit")
        key, value = [arg.value for arg in rule.args if isinstance(arg, ast.Constant)]
        if key == "max_hold" and limits.max_hold is None and type(value) is int and 1 <= value <= 10000:
            limits.max_hold = value
        elif (
            isinstance(key, str)
            and key in ("stop_loss", "take_profit")
            and getattr(limits, key) is None
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and 0.01 <= value <= 100
            and round(value, 2) == value
        ):
            setattr(limits, key, Decimal(str(value)))
        else:
            raise ValueError("Invalid or duplicate risk limit")
        tree.body.pop(0)
    if any(is_call(node, "trigger") or is_call(node, "risk") for node in ast.walk(tree)):
        raise ValueError("Use one trigger followed by optional risk limits")
    return schedule, limits


class _View(Sequence[Any]):
    __slots__ = ("_items",)

    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def __getitem__(self, index: Any) -> Any:
        return self._items[index]

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self) -> Iterator[Any]:
        return iter(self._items)


def value_type(value: object) -> type[object]:
    if type(value) not in VALUE_TYPES:
        raise ValueError("Expected a parameter value or price")
    return type(value)


def binder(node: ast.AST) -> str | None:
    if isinstance(node, (ast.MatchAs, ast.MatchStar, ast.ExceptHandler, ast.FunctionDef, ast.ClassDef)):
        return node.name
    if isinstance(node, ast.MatchMapping):
        return node.rest
    if isinstance(node, (ast.arg, ast.keyword)):
        return node.arg
    return None


def strategy_tree(source: str, filename: str) -> ast.Module:
    if not isinstance(source, str) or len(source) > 65536:
        raise ValueError("Expected strategy source up to 65536 characters")
    tree = ast.parse(source, filename)
    reject_legacy_format(tree)
    methods = {
        method.name
        for cls in ast.walk(tree)
        if isinstance(cls, ast.ClassDef)
        for method in cls.body
        if isinstance(method, ast.FunctionDef) and method.name not in MEMBERS
    }
    allowed = MEMBERS | methods
    for node in ast.walk(tree):
        problem = ""
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            problem = "Imports are disabled. Use the supplied strategy context."
        elif not isinstance(node, SYNTAX):
            problem = f"{type(node).__name__} is outside the strategy context."
        elif (name := binder(node)) is not None and name.startswith("__"):
            problem = "Names starting with two underscores are reserved."
        elif isinstance(node, ast.Name) and (
            node.id.startswith("__")
            or (node.id in vars(builtins) and node.id not in SAFE_BUILTINS and node.id != "type")
        ):
            problem = "Use only supplied helpers and local variables."
        elif isinstance(node, ast.Attribute) and (
            node.attr.startswith("_") or node.attr not in allowed or not isinstance(node.ctx, ast.Load)
        ):
            problem = "Use public strategy methods and supplied data fields."
        elif isinstance(node, (ast.ClassDef, ast.FunctionDef)) and (
            node.name.startswith("__") or node.decorator_list or node.type_params
        ):
            problem = "Use plain classes and functions."
        elif isinstance(node, ast.ClassDef) and (node.bases or node.keywords):
            problem = "Class inheritance and metaclasses are disabled."
        if problem:
            raise ValueError(f"Strategy line {getattr(node, 'lineno', 1)}. {problem}")
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for method in node.body:
                if isinstance(method, ast.FunctionDef) and method.name in methods:
                    method.name = "_strategy_" + method.name
        elif isinstance(node, ast.Attribute) and node.attr in methods:
            node.attr = "_strategy_" + node.attr
    return tree


type Evaluate = Callable[[Batch, Mapping[str, object] | None], array[int]]


def run_source(source: str, filename: str = "<strategy>", events: Sequence[Event] | None = None) -> Evaluate:
    tree = strategy_tree(source, filename)
    schedule, limits = declarations(tree)
    code = compile(tree, filename, "exec")

    def evaluate(batch: Batch, params: Mapping[str, object] | None) -> array[int]:
        hourly = events is None
        stream: Sequence[Event]
        if events is None:
            schedule.check_hourly()
            batch.validate_closes()
            stream = [
                Event(bar.end_ms * MS, "candle", "1h", bar.close, opening=bar.open, peak=bar.high, trough=bar.low)
                for bar in batch.candles
                if isinstance(bar, Candle)
            ]
            if len(stream) != len(batch.candles):
                raise ValueError("Expected hourly candles")
        else:
            stream = events
        history: list[Event] = []
        known: list[FundingEvent] = []
        visible = Batch(_View(history), _View(known))
        state: dict[str, object] = {}
        position = 0
        result = array("b")
        scope: dict[str, object] = {
            "__name__": "authored_strategy",
            "__builtins__": SAFE_BUILTINS.copy(),
            "array": array,
            "Decimal": Decimal,
            "deque": deque,
            "math": SimpleNamespace(**{name: vars(math)[name] for name in MATH}),
            "type": value_type,
            "Batch": Batch,
            "Candle": Candle,
            "Funding": Funding,
            "FundingEvent": FundingEvent,
            "Mapping": Mapping,
            "batch": visible,
            "params": params,
        }
        previous = -1
        last_tick = -1
        for event in stream:
            if event.time_ns < previous:
                raise ValueError("Expected chronological events")
            if hourly and schedule.kind != "candle":
                matched = schedule.due(event.time_ns)
                event = Event(event.time_ns, "clock", "", event.price)
            else:
                matched = schedule.matches(event)
            if matched and schedule.kind in ("cron", "interval"):
                matched = event.time_ns != last_tick
                last_tick = event.time_ns
            previous = event.time_ns
            if not matched:
                result.append(position if hourly else 2)
                continue
            while len(known) < len(batch.funding) and batch.funding[len(known)].time_ms * MS < event.time_ns:
                known.append(batch.funding[len(known)])
            index = len(history)
            history.append(event)
            if index < schedule.warmup:
                result.append(0 if hourly else 2)
                continue
            local = scope.copy()
            local.update(
                event=event,
                candle=event,
                history=visible.candles,
                candles=visible.candles,
                i=index,
                state=state,
                position=position,
                long=False,
                short=False,
            )
            exec(code, local)
            target = local.get("target")
            if type(target) is not int or target not in (-1, 0, 1):
                raise ValueError("Set target to -1, 0 or 1 on every trigger")
            position = limits.apply(event, position, target)
            result.append(position)
        return result

    return evaluate


def strategy(name: str) -> Callable[[Batch, Mapping[str, object] | None], array[int]]:
    path = Path(__file__).with_name(name + ".py")
    return run_source(strategy_source(path), path.name)
