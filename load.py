from __future__ import annotations

import argparse
import ast
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

STRATEGY_DIR = Path(__file__).resolve().parent / "strategies"
MAX_SOURCE_BYTES = 8 * 1024
TIMEOUT_SECONDS = 15


class LoadError(RuntimeError):
    pass


def strategy_files(directory: Path) -> list[Path]:
    files = sorted(
        path for path in directory.glob("*.py") if not path.name.startswith("_") and not path.stem.endswith("_test")
    )
    if not files:
        raise LoadError(f"no strategy files in {directory}")
    return files


LOCAL_CONTEXT = {
    "from ._context import Decimal, Mapping, batch, params, position, state, trigger",
    "from ._context import Decimal, Mapping, batch, params, position, trigger",
    "from ._context import Decimal, Mapping, batch, params, trigger",
}


def strategy_source(path: Path) -> str:
    source = path.read_text(encoding="utf-8")
    if len(source.encode()) > MAX_SOURCE_BYTES:
        raise LoadError(f"{path.name} is over the {MAX_SOURCE_BYTES}-byte server limit")
    header, _, body = source.partition("\n")
    if header in LOCAL_CONTEXT:
        source = body.lstrip("\n")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise LoadError(f"{path.name} line {exc.lineno}: {exc.msg}") from exc
    if any(isinstance(node, (ast.Import, ast.ImportFrom)) for node in ast.walk(tree)):
        raise LoadError(f"{path.name} must use only the preloaded strategy context")
    triggers = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "trigger"
    ]
    if len(triggers) != 1 or not isinstance(tree.body[0], ast.Expr) or tree.body[0].value is not triggers[0]:
        raise LoadError(f"{path.name} must start with one trigger")
    if not any(
        isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "target" for target in node.targets)
        for node in tree.body
    ):
        raise LoadError(f"{path.name} must assign target at the top level")
    return source


class Api:
    def __init__(self, base: str) -> None:
        parts = urlsplit(base)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.path not in ("", "/") or parts.query:
            raise LoadError(f"--api must be an HTTP or HTTPS base URL, got {base!r}")
        self.origin = f"{parts.scheme}://{parts.netloc.lower()}"
        self.proxy_token = os.environ.get("GLITCH_FEEDS_PROXY_TOKEN")
        if self.proxy_token and (
            not self.proxy_token.isascii()
            or not self.proxy_token.isprintable()
            or self.proxy_token != self.proxy_token.strip()
        ):
            raise LoadError("GLITCH_FEEDS_PROXY_TOKEN must contain printable ASCII without surrounding whitespace")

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
        if self.proxy_token:
            request.add_unredirected_header("X-Glitch-Proxy-Token", self.proxy_token)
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
                detail += " (check --api against the server's allowed Host/Origin and check GLITCH_FEEDS_PROXY_TOKEN)"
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
        name, source = path.stem, strategy_source(path)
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
    parser = argparse.ArgumentParser(
        description="Upload strategies/*.py to a running glitch feeds server through its strategy API."
    )
    parser.add_argument(
        "--api",
        default="http://127.0.0.1:8080",
        help="feeds server base URL (set GLITCH_FEEDS_PROXY_TOKEN in the environment when required)",
    )
    args = parser.parse_args()
    try:
        load(Api(args.api), strategy_files(STRATEGY_DIR))
    except LoadError as failure:
        sys.exit(f"load.py: {failure}")


if __name__ == "__main__":
    main()
