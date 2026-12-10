# glitch-strategy

Four demo strategies for the Strategies section of the [glitch](https://github.com/glitch-trading/glitch-core) dashboard, and a script that loads them into a running core server. Paper only. Nothing here signs, holds keys or submits orders.

| File | Rule | Params (defaults) |
| --- | --- | --- |
| `strategies/sma_crossover.py` | Long while the fast SMA of closes is above the slow SMA, short while below | `fast` 12, `slow` 48 |
| `strategies/rsi_reversion.py` | Long under RSI 30, short over RSI 70, flat once RSI reaches 50 | `period` 14, `oversold` 30, `overbought` 70 |
| `strategies/volatility_breakout.py` | Follow a one-hour move larger than 1.5 average true ranges, hold for a fixed time | `atr_hours` 24, `hold_hours` 6 |
| `strategies/momentum.py` | Sign of the 24-hour return, flat inside a ±0.5% band | `lookback_hours` 24, `threshold_bps` 50 |

These are examples of the interface. None of them has shown an edge after costs.

## Writing a strategy

A strategy is one self-contained Python file. The dashboard stores the file as source and core's sandbox runs it, so it can import only the standard library and `glitch.techniques._inputs`.

```python
from array import array
from collections.abc import Mapping

from glitch.techniques._inputs import Batch


class Rising:
    def signal(self, batch: Batch, params: Mapping[str, object] | None, /) -> array[int]:
        batch.validate_closes()
        candles = batch.candles
        return array("b", (int(i > 0 and c.close > candles[i - 1].close) for i, c in enumerate(candles)))
```

Rules the sandbox enforces or checks:

- Define exactly one class with a `signal` method and a no-argument constructor.
- Return `array("b")` with one value per hourly candle: `1` long, `0` flat, `-1` short.
- Signal `i` may use `candles[0..=i]` only. It takes effect at the next open. The server reruns the strategy on shorter prefixes and fails the trial if an earlier signal changes.
- Prices are `Decimal`. Compare them as `Decimal`, never as `float`.
- `params` is the JSON object from the backtest form (`{}` by default) or `None`. Reject unknown keys rather than ignore them.
- Budget: 2 CPU seconds, 128 MiB, at most 10,000 candles, 8 KiB of source.

Files starting with `_` and files ending in `_test.py` are never uploaded.

## Tests

Needs [uv](https://docs.astral.sh/uv/) and a Rust toolchain. The dev dependency `glitch` builds core's native extension from the git source pinned in `uv.lock`.

```sh
uv sync --locked
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

Each strategy has a behaviour case on hand-written closes and a look-ahead check using core's `glitch.techniques.lookahead.assert_causal`: signals on every prefix must equal the prefix of the full run, and altering later candles must not change them. `strategies/upload_test.py` runs each file the way the sandbox worker loads it, on 10,000 candles.

To test against a local core checkout instead of the pinned commit:

```sh
uv venv && uv pip install ../glitch-core/python pytest==9.0.3 ruff==0.13.0 mypy==1.18.1
.venv/bin/pytest
```

## Loading into the dashboard

Start core's feeds server, then:

```sh
uv run python load.py                          # http://127.0.0.1:8080
uv run python load.py --api http://127.0.0.1:9000
```

`load.py` uses only the standard library. Each file becomes a strategy named after its stem. Unchanged sources are skipped and changed ones are saved as a new version of the same strategy. Any non-2xx response stops the run, and so does HTTP 429 or 451.

`--api` must be the exact address the server bound. The server compares the `Host` header with that address and requires `Origin: http://<host>` on writes, so `localhost:8080` is refused when the server listens on `127.0.0.1:8080`. Servers behind core's reverse proxy also require a proxy token, which this script does not send.

Loading adds strategies only. To run one, open **Strategies** in the dashboard, pick the strategy and version, and run a backtest on an hourly feed. Every submitted backtest counts as a trial, including failures.

## License

[Business Source License 1.1](LICENSE), same as core.
