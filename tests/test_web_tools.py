from __future__ import annotations

import json
import socket
from http.client import HTTPMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from threading import Thread
from typing import Any
from urllib.request import Request

import pytest

from tether.cli.common_tools import PageArguments, PageTool, SearchArguments, SearchTool
from tether.cli.web_tools import MAX_WEB_BYTES, Redirects, load_page, search_web, validate_url
from tether.types.execution import Actor, ToolContext


@pytest.fixture
def ctx():
    async def retrieve(*_):
        raise AssertionError("unused")

    return ToolContext(actor=Actor(id="fabricated"), invocation_id="invocation", retrieve=retrieve)


def _public_dns(host: str, port: int, *args: object, **kwargs: object) -> list[Any]:
    del host, args, kwargs
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def test_page_and_search_extractors(monkeypatch, tmp_path, ctx):
    from tether.cli import web_tools

    monkeypatch.setattr(socket, "getaddrinfo", _public_dns)
    html = (
        "<html><style>hidden</style><h1>Seedling</h1><script>hidden</script><p>Text &amp; more</p>"
    )
    monkeypatch.setattr(web_tools, "fetch_text", lambda url: (url, "text/html", html, False))
    page = json.loads(PageTool(tmp_path).run(ctx, PageArguments(url="https://example.org")))
    assert page["text"] == "Seedling\nText & more"
    assert not page["truncated"]
    html = (
        '<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org">'
        'A <b>seedling</b></a><a class="result__snippet">A snippet</a>'
    )
    result = json.loads(SearchTool(tmp_path).run(ctx, SearchArguments(query="seedling")))
    assert result["results"] == [
        {"title": "A seedling", "url": "https://example.org", "snippet": "A snippet"}
    ]
    html = (
        '<a class="result-link" href="https://example.org">Lite result</a>'
        '<td class="result-snippet">Lite <b>snippet</b></td>'
    )
    assert json.loads(search_web("query"))["results"] == [
        {"title": "Lite result", "url": "https://example.org", "snippet": "Lite snippet"}
    ]
    html = "blocked"
    assert json.loads(search_web("query"))["notice"] is not None
    html = "x" * 40000
    assert json.loads(load_page("https://example.org"))["truncated"]


def test_search_results_skip_invalid_anchor(monkeypatch):
    from tether.cli import web_tools

    html = (
        '<a class="result__a" href="javascript:alert(1)">Bad</a>'
        '<a class="result__a" href="https://example.org/kept">Kept</a>'
        '<a class="result__snippet">Fabricated snippet</a>'
    )
    monkeypatch.setattr(socket, "getaddrinfo", _public_dns)
    monkeypatch.setattr(web_tools, "fetch_text", lambda url: (url, "text/html", html, False))
    result = json.loads(search_web("seedling"))
    assert result["results"] == [
        {"title": "Kept", "url": "https://example.org/kept", "snippet": "Fabricated snippet"}
    ]
    assert result["notice"] is None


def test_fetch_text_unknown_charset_falls_back_to_utf8(monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from tether.cli import web_tools

    body = "Fabricated seedling café".encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=not-a-real-charset")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        _route_hosts(monkeypatch, {"charset.example"})
        url, kind, text, truncated = web_tools.fetch_text(
            f"http://charset.example:{server.server_port}/page"
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert url.endswith("/page")
    assert kind == "text/plain"
    assert text == "Fabricated seedling café"
    assert not truncated


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/example",
        "ftp://example.org",
        "".join(("https://", "u", ":", "p", "@example.org")),
        "http://",
    ],
    ids=["file-scheme", "ftp-scheme", "userinfo", "missing-host"],
)
def test_invalid_urls_and_redirects_refuse(url):
    with pytest.raises(ValueError, match="http_url_required"):
        validate_url(url)
    with pytest.raises(ValueError, match="http_url_required"):
        Redirects().redirect_request(
            Request("https://example.org"), BytesIO(), 302, "", HTTPMessage(), url
        )


def test_fetch_bounds_and_media_refusal(monkeypatch):
    from email.message import Message

    from tether.cli import web_tools

    monkeypatch.setattr(socket, "getaddrinfo", _public_dns)

    class Response:
        headers = Message()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, size):
            assert size == MAX_WEB_BYTES + 1
            return b"x" * size

        def geturl(self):
            return "https://example.org/final"

        def open(self, request, timeout):
            assert timeout == 10
            return self

    response = Response()
    response.headers["Content-Type"] = "text/plain; charset=utf-8"
    monkeypatch.setattr(web_tools, "build_opener", lambda *args: response)
    url, kind, text, truncated = web_tools.fetch_text("https://example.org")
    assert url.endswith("/final")
    assert kind == "text/plain"
    assert truncated
    assert len(text) == MAX_WEB_BYTES
    response.headers.replace_header("Content-Type", "application/octet-stream")
    with pytest.raises(ValueError, match="unsupported_page_content_type"):
        web_tools.fetch_text("https://example.org")


class _RedirectServer(ThreadingHTTPServer):
    def __init__(self, location: str) -> None:
        self.location = location
        self.paths: list[str] = []
        super().__init__(("127.0.0.1", 0), _RedirectHandler)


class _RedirectHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        server = self.server
        if not isinstance(server, _RedirectServer):
            return
        server.paths.append(self.path)
        if self.path == "/landing":
            body = b"landed"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(302)
        self.send_header("Location", server.location.format(port=server.server_port))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        del format, args


def _route_hosts(monkeypatch: pytest.MonkeyPatch, hosts: set[str]) -> None:
    real_getaddrinfo = socket.getaddrinfo
    real_create_connection = socket.create_connection

    def getaddrinfo(host: str, port: int, *args: Any, **kwargs: Any) -> list[Any]:
        if host in hosts:
            return _public_dns(host, port)
        return real_getaddrinfo(host, port, *args, **kwargs)

    def create_connection(address: tuple[str, int], *args: Any, **kwargs: Any) -> Any:
        host, port = address
        if host in hosts:
            address = ("127.0.0.1", port)
        return real_create_connection(address, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket, "create_connection", create_connection)


def test_redirect_to_loopback_is_blocked(monkeypatch):
    from tether.cli import web_tools

    server = _RedirectServer("http://127.0.0.1:{port}/")
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        _route_hosts(monkeypatch, {"outer.example"})
        with pytest.raises(ValueError, match="blocked_address"):
            web_tools.fetch_text(f"http://outer.example:{server.server_port}/")
        assert server.paths == ["/"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_redirect_to_public_host_follows(monkeypatch):
    from tether.cli import web_tools

    server = _RedirectServer("http://public.example:{port}/landing")
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        _route_hosts(monkeypatch, {"outer.example", "public.example"})
        url, kind, text, truncated = web_tools.fetch_text(
            f"http://outer.example:{server.server_port}/"
        )
        assert url == f"http://public.example:{server.server_port}/landing"
        assert kind == "text/plain"
        assert text == "landed"
        assert not truncated
        assert server.paths == ["/", "/landing"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_initial_url_loopback_is_blocked(monkeypatch):
    from tether.cli import web_tools

    def loopback(host: str, port: int, *args: object, **kwargs: object) -> list[Any]:
        del host, args, kwargs
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    monkeypatch.setattr(socket, "getaddrinfo", loopback)
    with pytest.raises(ValueError, match="blocked_address"):
        web_tools.fetch_text("http://example.org/")


def _dns_rejecting_no_such_host(host: str, port: int, *args: object, **kwargs: object) -> list[Any]:
    if host == "no-such-host.invalid":
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
    return _public_dns(host, port, *args, **kwargs)


def test_search_skips_unresolvable_result(monkeypatch):
    from tether.cli import web_tools

    monkeypatch.setattr(socket, "getaddrinfo", _dns_rejecting_no_such_host)
    html = (
        '<a class="result__a" href="https://no-such-host.invalid/">Unresolvable</a>'
        '<a class="result__a" href="https://example.org/">Good</a>'
    )
    monkeypatch.setattr(web_tools, "fetch_text", lambda url: (url, "text/html", html, False))
    assert json.loads(search_web("seedling"))["results"] == [
        {"title": "Good", "url": "https://example.org/", "snippet": ""}
    ]


def test_unresolvable_url_raises_value_error(monkeypatch):
    from tether.cli import web_tools

    monkeypatch.setattr(socket, "getaddrinfo", _dns_rejecting_no_such_host)
    with pytest.raises(ValueError, match="unresolvable_host"):
        web_tools.fetch_text("https://no-such-host.invalid/")
    with pytest.raises(ValueError, match="unresolvable_host"):
        Redirects().redirect_request(
            Request("https://example.org"),
            BytesIO(),
            302,
            "",
            HTTPMessage(),
            "https://no-such-host.invalid/",
        )


@pytest.mark.parametrize(
    "address",
    ["10.0.0.1", "127.0.0.1", "169.254.1.1", "240.0.0.1", "::1", "fe80::1"],
    ids=["private", "loopback", "link-local", "reserved", "ipv6-loopback", "ipv6-link-local"],
)
def test_blocked_address_categories(monkeypatch, address):
    def resolve(host: str, port: int, *args: object, **kwargs: object) -> list[Any]:
        del host, args, kwargs
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", (address, port))]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    with pytest.raises(ValueError, match="blocked_address"):
        validate_url("https://example.org/")


def _snippet_cell(text: str) -> str:
    return f'<td class="result-snippet">{text}</td>'


def test_search_snippet_of_skipped_result_is_not_attached(monkeypatch):
    from tether.cli import web_tools

    monkeypatch.setattr(socket, "getaddrinfo", _dns_rejecting_no_such_host)
    html = (
        '<a class="result__a" href="https://one.example/">One</a>'
        + _snippet_cell("goodsnip")
        + '<a class="result__a" href="https://no-such-host.invalid/">Dead</a>'
        + _snippet_cell("badsnip")
        + '<a class="result__a" href="https://two.example/">Two</a>'
        + _snippet_cell("twosnip")
    )
    parser = web_tools.SearchResults()
    parser.feed(html)
    assert [(r["title"], r["snippet"]) for r in parser.results] == [
        ("One", "goodsnip"),
        ("Two", "twosnip"),
    ]


def test_search_snippet_of_skipped_first_result_is_dropped(monkeypatch):
    from tether.cli import web_tools

    monkeypatch.setattr(socket, "getaddrinfo", _dns_rejecting_no_such_host)
    html = (
        '<a class="result__a" href="https://no-such-host.invalid/">Dead</a>'
        + _snippet_cell("badsnip")
        + '<a class="result__a" href="https://one.example/">One</a>'
        + _snippet_cell("goodsnip")
    )
    parser = web_tools.SearchResults()
    parser.feed(html)
    assert [(r["title"], r["snippet"]) for r in parser.results] == [("One", "goodsnip")]
    only_dead = web_tools.SearchResults()
    only_dead.feed(html[: html.index(_snippet_cell("badsnip")) + len(_snippet_cell("badsnip"))])
    assert only_dead.results == []


@pytest.mark.parametrize(
    "address",
    ["::ffff:10.0.0.1", "::ffff:127.0.0.1", "100.64.0.1", "224.0.0.1", "ff02::1", "0.0.0.0"],  # noqa: S104 -- literal blocked-address cases
)
def test_non_global_addresses_are_blocked(monkeypatch, address):
    from tether.cli import web_tools

    def resolve(host: str, port: int, *args: object, **kwargs: object) -> list[Any]:
        del host, args, kwargs
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", (address, port))]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    with pytest.raises(ValueError, match="blocked_address"):
        web_tools.validate_url("http://example.org/")
