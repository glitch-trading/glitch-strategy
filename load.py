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
CONTEXT_NAMES = frozenset(
    "array Decimal deque math Batch Candle Funding FundingEvent Mapping batch params event candle history candles "
    "i state position long short trigger risk".split()
)


class LoadError(RuntimeError):
    pass


def strategy_files(directory: Path) -> list[Path]:
    files = sorted(
        path for path in directory.glob("*.py") if not path.name.startswith("_") and not path.stem.endswith("_test")
    )
    if not files:
        raise LoadError(f"no strategy files in {directory}")
    return files


def without_context_import(source: str, tree: ast.Module) -> str:
    first = tree.body[0] if tree.body else None
    if not (isinstance(first, ast.ImportFrom) and first.level == 1 and first.module == "_context"):
        return source
    if any(alias.asname is not None or alias.name not in CONTEXT_NAMES for alias in first.names):
        return source
    last_line = first.end_lineno
    if last_line is None or (len(tree.body) > 1 and tree.body[1].lineno <= last_line):
        return source
    lines = source.splitlines(keepends=True)
    return "".join(lines[: first.lineno - 1]) + "".join(lines[last_line:]).lstrip("\n")


def is_call(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name


def check_declarations(path: Path, tree: ast.Module) -> None:
    body = list(tree.body)
    if not body or not isinstance(body[0], ast.Expr) or not is_call(body[0].value, "trigger"):
        raise LoadError(f"{path.name} must start with one trigger")
    body.pop(0)
    while body and isinstance(body[0], ast.Expr) and is_call(body[0].value, "risk"):
        body.pop(0)
    if any(is_call(node, "trigger") or is_call(node, "risk") for statement in body for node in ast.walk(statement)):
        raise LoadError(f"{path.name} must use one trigger followed by optional risk limits")


def strategy_source(path: Path) -> str:
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source)
        payload = without_context_import(source, tree)
        if len(payload.encode("utf-8")) > MAX_SOURCE_BYTES:
            raise LoadError(
                f"{path.name} is over the {MAX_SOURCE_BYTES}-byte server limit; shorten the strategy source"
            )
        if payload != source:
            tree = ast.parse(payload)
    except SyntaxError as exc:
        raise LoadError(f"{path.name} line {exc.lineno}: {exc.msg}") from exc
    if any(isinstance(node, (ast.Import, ast.ImportFrom)) for node in ast.walk(tree)):
        raise LoadError(f"{path.name} must use only the preloaded strategy context")
    check_declarations(path, tree)
    return payload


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
    sources = [(path.stem, strategy_source(path)) for path in files]
    listing = api.call("GET", "/api/strategies")["strategies"]
    existing: dict[str, dict[str, Any]] = {}
    for entry in listing:
        if entry["name"] in existing:
            raise LoadError(f"two dashboard strategies are named {entry['name']!r}; delete one, then rerun")
        existing[entry["name"]] = entry
    for name, source in sources:
        current = existing.get(name)
        if current is None:
            created = api.call("POST", "/api/strategies", {"name": name, "source": source})
            print(f"created  {name:<22} {created['id']}  {created['version'][:12]}")
            continue
        if current["read_only"]:
            raise LoadError(f"{name!r} is a read-only starter strategy; rename {name}.py")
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
    parser.add_argument(
        "--dry-run", action="store_true", help="validate strategy sources locally without contacting the API"
    )
    args = parser.parse_args()
    try:
        files = strategy_files(STRATEGY_DIR)
        if args.dry_run:
            for path in files:
                strategy_source(path)
            print(f"Validated strategy sources locally ({len(files)} checked).")
            return
        load(Api(args.api), files)
    except LoadError as failure:
        sys.exit(f"load.py: {failure}")


if __name__ == "__main__":
    main()
