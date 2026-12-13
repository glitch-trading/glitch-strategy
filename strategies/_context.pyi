from collections.abc import Mapping as Mapping
from decimal import Decimal as Decimal

from glitch.techniques._inputs import Batch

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
candles: list[Event]
history: list[Event]
i: int
long: bool
short: bool

def trigger(kind: str, value: str, warmup: int = 0) -> None: ...
def risk(key: str, value: float) -> None: ...
