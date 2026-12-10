"""Upload strategies/*.py to a running glitch feeds server through its strategy API.

Each file becomes one dashboard strategy named after the file stem. A strategy
with the same name and source is skipped; changed source is saved as a new
version. Uses only the standard library and sends no credentials.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

STRATEGY_DIR = Path(__file__).resolve().parent / "strategies"
# Server limit in crates/glitch-feeds/src/strategies.rs (MAX_SOURCE_BYTES).
MAX_SOURCE_BYTES = 8 * 1024
TIMEOUT_SECONDS = 15


class LoadError(RuntimeError):
    pass


def strategy_files(directory: Path) -> list[Path]:
    """Uploadable sources: skip packages, test files and underscore helpers."""
    files = sorted(
        path for path in directory.glob("*.py") if not path.name.startswith("_") and not path.stem.endswith("_test")
    )
    if not files:
        raise LoadError(f"no strategy files in {directory}")
    return files


class Api:
    def __init__(self, base: str) -> None:
        parts = urlsplit(base)
        if parts.scheme != "http" or not parts.hostname or parts.path not in ("", "/") or parts.query:
            raise LoadError(f"--api must look like http://127.0.0.1:8080, got {base!r}")
        # The server accepts writes only when Origin equals http://<Host> and Host is
        # the exact address it bound, so --api must match the serve address.
        self.origin = f"http://{parts.netloc}"

    def call(self, method: str, path: str, body: dict[str, str] | None = None) -> Any:
        headers = {"Accept": "application/json"}
        data = None
        if method != "GET":
            headers["Origin"] = self.origin
        if body is not None:
            data = json.dumps(body).encode()
            # Exact match required: a charset parameter gets HTTP 415.
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.origin + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return json.load(response)
        except urllib.error.HTTPError as failure:
            detail = failure.read().decode(errors="replace")[:500]
            if failure.code == 429:
                raise LoadError(f"{method} {path}: HTTP 429 rate limited, stopping: {detail}") from None
            if failure.code == 451:
                raise LoadError(f"{method} {path}: HTTP 451 geographically blocked, stopping: {detail}") from None
            if failure.code == 403:
                detail += " (Host/Origin rejected: use the exact address the server bound, e.g. 127.0.0.1:8080)"
            raise LoadError(f"{method} {path}: HTTP {failure.code}: {detail}") from None
        except urllib.error.URLError as failure:
            raise LoadError(f"{method} {path}: cannot reach {self.origin}: {failure.reason}") from None


def load(api: Api, files: list[Path]) -> None:
    listing = api.call("GET", "/api/strategies")["strategies"]
    existing: dict[str, dict[str, Any]] = {}
    for entry in listing:
        if entry["name"] in existing:
            raise LoadError(f"two dashboard strategies are named {entry['name']!r}; delete one, then rerun")
        existing[entry["name"]] = entry
    for path in files:
        name, source = path.stem, path.read_text()
        if len(source.encode()) > MAX_SOURCE_BYTES:
            raise LoadError(f"{path.name} is over the {MAX_SOURCE_BYTES}-byte server limit")
        current = existing.get(name)
        if current is None:
            created = api.call("POST", "/api/strategies", {"name": name, "source": source})
            print(f"created  {name:<22} {created['id']}  {created['version'][:12]}")
            continue
        if current["read_only"]:
            raise LoadError(f"{name!r} is a read-only starter strategy; rename {path.name}")
        if api.call("GET", f"/api/strategies/{current['id']}")["source"] == source:
            print(f"skipped  {name:<22} {current['id']}  {current['version'][:12]}  unchanged")
            continue
        updated = api.call("PUT", f"/api/strategies/{current['id']}", {"source": source})
        print(f"updated  {name:<22} {updated['id']}  {updated['version'][:12]}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://127.0.0.1:8080", help="feeds server base URL")
    args = parser.parse_args()
    try:
        load(Api(args.api), strategy_files(STRATEGY_DIR))
    except LoadError as failure:
        sys.exit(f"load.py: {failure}")


if __name__ == "__main__":
    main()
