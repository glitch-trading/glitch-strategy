from __future__ import annotations

import ast
import json
import sys
import threading
import urllib.request
from collections.abc import Iterator
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from typing import Any, cast

import pytest

import load as loader
from load import CONTEXT_NAMES, MAX_SOURCE_BYTES, Api, LoadError, load, strategy_files, strategy_source


class CoreServer(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), FakeCore)
        self.strategies: dict[str, dict[str, Any]] = {}
        self.status: int | None = None
        self.proxy_tokens: list[str | None] = []


class FakeCore(BaseHTTPRequestHandler):
    @property
    def core(self) -> CoreServer:
        return cast(CoreServer, self.server)

    def reply(self, code: int, body: object) -> None:
        payload = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        self.core.proxy_tokens.append(self.headers.get("X-Glitch-Proxy-Token"))
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/api/strategies")
            self.end_headers()
            return
        if self.core.status is not None:
            return self.reply(self.core.status, {"error": "refused"})
        store = self.core.strategies
        if self.path == "/api/strategies":
            listing = [{k: v for k, v in entry.items() if k != "source"} for entry in store.values()]
            return self.reply(200, {"strategies": listing})
        return self.reply(200, store[self.path.rsplit("/", 1)[1]])

    def write(self) -> dict[str, Any] | None:
        self.core.proxy_tokens.append(self.headers.get("X-Glitch-Proxy-Token"))
        host = self.headers["Host"]
        if self.headers["Origin"] != f"http://{host}" or self.headers["Content-Type"] != "application/json":
            self.reply(403, {"error": "request not authorized"})
            return None
        body: dict[str, Any] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        return body

    def do_POST(self) -> None:
        body = self.write()
        if body is not None:
            store = self.core.strategies
            entry = {"id": f"strategy-{len(store)}", "read_only": False, **body}
            entry["version"] = sha256(body["source"].encode("utf-8")).hexdigest()
            store[entry["id"]] = entry
            self.reply(201, entry)

    def do_PUT(self) -> None:
        body = self.write()
        if body is not None:
            entry = self.core.strategies[self.path.rsplit("/", 1)[1]]
            entry.update(source=body["source"], version=sha256(body["source"].encode("utf-8")).hexdigest())
            self.reply(200, entry)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[CoreServer]:
    monkeypatch.delenv("GLITCH_FEEDS_PROXY_TOKEN", raising=False)
    with CoreServer() as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield httpd
        finally:
            httpd.shutdown()
            thread.join()


def api(server: CoreServer) -> Api:
    return Api(f"http://127.0.0.1:{server.server_address[1]}")


@pytest.mark.parametrize("token", [None, "a" * 64])
def test_creates_then_skips_then_updates(
    server: CoreServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, token: str | None
) -> None:
    if token is not None:
        monkeypatch.setenv("GLITCH_FEEDS_PROXY_TOKEN", token)
    source = tmp_path / "demo.py"
    source.write_text("trigger('candle', '1h')\ntarget = 0\n")
    load(api(server), [source])
    load(api(server), [source])
    source.write_text("trigger('candle', '1h')\ntarget = 1\n")
    load(api(server), [source])
    store = server.strategies
    assert [(s["name"], s["source"]) for s in store.values()] == [("demo", "trigger('candle', '1h')\ntarget = 1\n")]
    assert store["strategy-0"]["version"] == sha256(b"trigger('candle', '1h')\ntarget = 1\n").hexdigest()
    assert server.proxy_tokens == [token] * 7


def test_proxy_token_is_omitted_on_redirect(server: CoreServer, monkeypatch: pytest.MonkeyPatch) -> None:
    token = "a" * 64
    monkeypatch.setenv("GLITCH_FEEDS_PROXY_TOKEN", token)
    api(server).call("GET", "/redirect")
    assert server.proxy_tokens == [token, None]


def test_https_api_uses_https_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    def open_request(request: urllib.request.Request, *, timeout: float) -> BytesIO:
        assert request.full_url == "https://feeds.example.net/api/strategies"
        assert request.get_header("Origin") == "https://feeds.example.net"
        return BytesIO(b"{}")

    monkeypatch.delenv("GLITCH_FEEDS_PROXY_TOKEN", raising=False)
    monkeypatch.setattr(urllib.request, "urlopen", open_request)
    Api("https://FEEDS.example.net").call("POST", "/api/strategies", {})


def test_rejects_invalid_proxy_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GLITCH_FEEDS_PROXY_TOKEN", "a\nb")
    with pytest.raises(LoadError):
        Api("https://feeds.example.net")


@pytest.mark.parametrize("status", [429, 451, 500])
def test_stops_on_error_status(server: CoreServer, tmp_path: Path, status: int) -> None:
    server.status = status
    (tmp_path / "demo.py").write_text("trigger('candle', '1h')\ntarget = 0\n")
    with pytest.raises(LoadError, match=f"HTTP {status}"):
        load(api(server), [tmp_path / "demo.py"])


def test_uploads_only_strategy_sources() -> None:
    names = [path.name for path in strategy_files(Path(__file__).parent / "strategies")]
    assert names == ["momentum.py", "rsi_reversion.py", "sma_crossover.py", "volatility_breakout.py"]


@pytest.mark.parametrize("base", ["ftp://127.0.0.1:8080", "http://127.0.0.1:8080/api", "127.0.0.1:8080"])
def test_rejects_malformed_api_url(base: str) -> None:
    with pytest.raises(LoadError):
        Api(base)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("target = 1", "must start with one trigger"),
        ("target = 1\ntrigger('candle', '1h')", "must start with one trigger"),
        ("x = 1\ntrigger('candle', '1h')\ntarget = 0", "must start with one trigger"),
        ("trigger('candle', '1h')\ntrigger('candle', '1h')\ntarget = 0", "one trigger followed by optional risk"),
        ("trigger('candle', '1h')\ntarget = 0\nrisk('max_hold', 1)", "one trigger followed by optional risk"),
        ("trigger('candle', '1h')\nrisk('max_hold', 1)\ntrigger('candle', '1h')", "one trigger followed by optional"),
        ("def run(:", "demo.py line 1"),
        ("class Demo: pass", "must start with one trigger"),
        ("trigger('candle', '1h')\ntarget = 0\nif False: import os", "preloaded strategy context"),
        ("import os\ntrigger('candle', '1h')\ntarget = 0", "preloaded strategy context"),
        ("from . import x\ntrigger('candle', '1h')\ntarget = 0", "preloaded strategy context"),
        ("from ._context import trigger\nfrom os import path\ntrigger('candle', '1h')", "preloaded strategy context"),
        ("from _context import trigger\ntrigger('candle', '1h')\ntarget = 0", "preloaded strategy context"),
        ("from .._context import trigger\ntrigger('candle', '1h')\ntarget = 0", "preloaded strategy context"),
        ("from ._context import trigr\ntrigger('candle', '1h')\ntarget = 0", "preloaded strategy context"),
        ("from ._context import trigger as t\ntrigger('candle', '1h')\ntarget = 0", "preloaded strategy context"),
        ("from ._context import *\ntrigger('candle', '1h')\ntarget = 0", "preloaded strategy context"),
        ("trigger('candle', '1h')\nfrom ._context import state\ntarget = 0", "preloaded strategy context"),
        ("from ._context import trigger; trigger('candle', '1h')\ntarget = 0", "preloaded strategy context"),
        ("x" * 9000, "byte server limit"),
    ],
)
def test_invalid_strategy_source(tmp_path: Path, source: str, message: str) -> None:
    path = tmp_path / "demo.py"
    path.write_text(source)
    with pytest.raises(LoadError, match=message):
        strategy_source(path)


BODY = "trigger('candle', '1h')\ntarget = 0\n"


def test_source_limit_applies_to_the_upload_payload(tmp_path: Path) -> None:
    path = tmp_path / "demo.py"
    prefix = BODY + "# é "
    payload = prefix + "x" * (MAX_SOURCE_BYTES - len(prefix.encode("utf-8")))
    editor_import = "from ._context import trigger\n\n"
    path.write_text(editor_import + payload, encoding="utf-8")
    assert strategy_source(path) == payload

    path.write_text(editor_import + payload + "é", encoding="utf-8")
    with pytest.raises(LoadError, match=r"demo\.py.*shorten the strategy source"):
        strategy_source(path)


@pytest.fixture
def dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(loader, "STRATEGY_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["load.py", "--dry-run", "--api", "unused"])
    return tmp_path


def test_dry_run_checks_sources_without_configuring_api(dry_run: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (dry_run / "demo.py").write_text(f"from ._context import trigger\n\n{BODY}")

    loader.main()

    assert capsys.readouterr().out == "Validated strategy sources locally (1 checked).\n"


def test_dry_run_rejects_invalid_source(dry_run: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (dry_run / "a.py").write_text(BODY)
    (dry_run / "b.py").write_text("target = 0\n")

    with pytest.raises(SystemExit, match=r"b\.py must start with one trigger"):
        loader.main()

    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "header",
    [
        "from ._context import Decimal, Mapping, batch, params, position, state, trigger",
        "from ._context import Decimal, Mapping, batch, params, position, trigger",
        "from ._context import Decimal, Mapping, batch, params, trigger",
        "from ._context import trigger, params, Decimal",
        "from ._context import trigger ",
        "from ._context import (\n    Decimal,\n    trigger,\n)",
        "from ._context import trigger, risk",
    ],
)
def test_strips_the_local_context_import(tmp_path: Path, header: str) -> None:
    path = tmp_path / "demo.py"
    path.write_text(f"{header}\n\n{BODY}")
    assert strategy_source(path) == BODY


def test_load_preserves_source_before_and_after_editor_import(
    server: CoreServer, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "demo.py"
    prefix = "# Paper example · synthetic prices\n"
    declarations = (
        "trigger('candle', '1h')\nrisk('max_hold', 24)\ngroup_id = 'pair'\nleg_ids = ('spot', 'hedge')\ntarget = 0\n"
    )
    path.write_text(f"{prefix}from ._context import (\n    trigger,\n    risk,\n)\n\n{declarations}")

    load(api(server), [path])
    load(api(server), [path])

    [(strategy_id, entry)] = server.strategies.items()
    assert entry["source"] == prefix + declarations
    expected_version = sha256((prefix + declarations).encode("utf-8")).hexdigest()
    assert entry["version"] == expected_version
    assert [line.split() for line in capsys.readouterr().out.splitlines()] == [
        ["created", "demo", strategy_id, expected_version[:12]],
        ["skipped", "demo", strategy_id, expected_version[:12], "unchanged"],
    ]


@pytest.mark.parametrize(
    "source",
    [
        BODY,
        "trigger('candle', '1h')\nrisk('stop_loss', 5)\nrisk('max_hold', 24)\ntarget = 0\n",
        "trigger('candle', '1h')\ntarget: int = 0\n",
        "trigger('candle', '1h')\ntarget, other = 0, 1\n",
        "trigger('candle', '1h')\n",
    ],
)
def test_defers_target_rules_to_core(tmp_path: Path, source: str) -> None:
    path = tmp_path / "demo.py"
    path.write_text(source)
    assert strategy_source(path) == source


def test_invalid_file_stops_the_run_before_any_upload(server: CoreServer, tmp_path: Path) -> None:
    good, bad = tmp_path / "a.py", tmp_path / "b.py"
    good.write_text(BODY)
    bad.write_text("target = 1")
    with pytest.raises(LoadError, match="b.py must start with one trigger"):
        load(api(server), [good, bad])
    assert server.strategies == {}


def test_every_injected_context_name_is_typed_in_the_stub() -> None:
    stub = ast.parse((Path(__file__).parent / "strategies" / "_context.pyi").read_text())
    typed: set[str] = set()
    for node in stub.body:
        if isinstance(node, ast.ImportFrom | ast.Import):
            typed.update((alias.asname or alias.name) for alias in node.names)
        elif isinstance(node, ast.ClassDef | ast.FunctionDef):
            typed.add(node.name)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            typed.add(node.target.id)
    assert CONTEXT_NAMES <= typed
