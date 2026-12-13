from collections.abc import Mapping as Mapping
from decimal import Decimal as Decimal

from glitch.techniques._inputs import Batch

batch: Batch
params: Mapping[str, object] | None
position: int
state: dict[str, int]

def trigger(kind: str, value: str) -> None: ...
