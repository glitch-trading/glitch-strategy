from __future__ import annotations

import json
import threading
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from typing import Any, cast

import pytest

from load import Api, LoadError, load, strategy_files, strategy_source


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
            entry = {"id": f"strategy-{len(store)}", "version": "v1" * 32, "read_only": False, **body}
            store[entry["id"]] = entry
            self.reply(201, entry)

    def do_PUT(self) -> None:
        body = self.write()
        if body is not None:
            entry = self.core.strategies[self.path.rsplit("/", 1)[1]]
            entry.update(source=body["source"], version="v2" * 32)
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
    "source",
    [
        "trigger('candle', '1h')",
        "target = 1",
        "def run(:",
        "class Demo: pass",
        "trigger('candle', '1h')\ntarget = 0\nif False: import os",
        "def run(): pass\ndef run(): pass",
    ],
)
def test_invalid_strategy_source(tmp_path: Path, source: str) -> None:
    path = tmp_path / "demo.py"
    path.write_text(source)
    with pytest.raises(LoadError):
        strategy_source(path)
