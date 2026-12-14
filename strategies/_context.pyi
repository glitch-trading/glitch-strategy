import math as math
from array import array as array
from collections import deque as deque
from collections.abc import Mapping as Mapping
from collections.abc import Sequence
from decimal import Decimal as Decimal

from glitch.techniques._inputs import Batch as Batch
from glitch.techniques._inputs import FundingEvent as FundingEvent

class Candle:
    start_ms: int
    end_ms: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal

class Funding:
    time_ms: int
    rate: Decimal

class Event:
    time_ns: int
    kind: str
    detail: str
    price: Decimal
    size: Decimal | None
    bid: Decimal | None
    ask: Decimal | None
    order_id: str | None
    @property
    def open(self) -> Decimal: ...
    @property
    def high(self) -> Decimal: ...
    @property
    def low(self) -> Decimal: ...
    @property
    def close(self) -> Decimal: ...
    @property
    def start_ms(self) -> int: ...
    @property
    def end_ms(self) -> int: ...

batch: Batch
params: Mapping[str, object] | None
position: int
state: dict[str, object]
event: Event
candle: Event
candles: Sequence[Event]
history: Sequence[Event]
i: int
long: bool
short: bool

def trigger(kind: str, value: str, warmup: int = 0) -> None: ...
def risk(key: str, value: float) -> None: ...
