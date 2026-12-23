"""Fabricated local effects and bounded web responses for reference tools."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import signal
import socket
import sys
from contextlib import suppress
from http.client import HTTPMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from threading import Thread
from typing import Any
from urllib.request import Request

import pytest
from selected_profiles_process import await_retained, wait_for_process_group_exit

from tether.cli.common_tools import (
    BashArguments,
    BashTool,
    PageArguments,
    PageTool,
    ReadArguments,
    ReadFileTool,
    SearchArguments,
    SearchTool,
    WriteArguments,
    WriteFileTool,
    common_tools,
)
from tether.cli.web_tools import MAX_WEB_BYTES, Redirects, load_page, search_web, validate_url
from tether.types.execution import Actor, ToolContext


async def _await_event_or_owner(event: asyncio.Event, owner: asyncio.Task) -> None:
    waiting = asyncio.create_task(event.wait())
    try:
        done, _ = await asyncio.wait({waiting, owner}, return_when=asyncio.FIRST_COMPLETED)
        if waiting not in done:
            await owner
            raise AssertionError("bash_owner_finished_before_descendant_ready")
    finally:
        if not waiting.done():
            waiting.cancel()

        async def drain() -> None:
            await asyncio.gather(waiting, return_exceptions=True)

        await await_retained(asyncio.create_task(drain()))


async def _settle_tasks(*tasks: asyncio.Future[Any]) -> None:
    async def drain() -> None:
        await asyncio.gather(*tasks, return_exceptions=True)

    await await_retained(asyncio.create_task(drain()))


def _assert_owned_group_absent(pgid: int) -> None:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return
    except PermissionError as error:
        raise AssertionError("owned_bash_group_absence_unconfirmed") from error
    raise AssertionError("owned_bash_group_still_present")


def _signal_owned_group(pgid: int) -> None:
    # Callers retain the freshly spawned process and verify its new session.
    # A permission probe can fail before the owned group receives its signal.
    with suppress(ProcessLookupError):
        os.killpg(pgid, signal.SIGKILL)


def test_owned_group_signal_does_not_require_a_permission_probe(monkeypatch):
    calls = []

    def killpg(pgid, sig):
        calls.append((pgid, sig))
        if sig == 0:
            raise PermissionError

    monkeypatch.setattr(os, "killpg", killpg)
    _signal_owned_group(4242)
    assert calls == [(4242, signal.SIGKILL)]


def test_owned_group_signal_permission_failure_is_not_absence(monkeypatch):
    def killpg(pgid, sig):
        raise PermissionError

    monkeypatch.setattr(os, "killpg", killpg)
    with pytest.raises(PermissionError):
        _signal_owned_group(4242)
    with pytest.raises(AssertionError, match="owned_bash_group_absence_unconfirmed"):
        _assert_owned_group_absent(4242)


class _FragmentedReadiness:
    def __init__(self, stream, ready, child_facts, fragments, nonce):
        self.original_read = stream.read
        self.ready = ready
        self.child_facts = child_facts
        self.fragments = fragments
        self.nonce = nonce
        self.transport = bytearray()
        self.pending_line = bytearray()

    async def read(self, n: int = -1) -> bytes:
        if not self.transport:
            self.transport.extend(await self.original_read(n))
        chunk = bytes(self.transport[:3])
        del self.transport[:3]
        if not chunk:
            return chunk
        self.fragments.append(len(chunk))
        self.pending_line.extend(chunk)
        if len(self.pending_line) > 4096:
            raise AssertionError("bash_ready_line_exceeded_fixture_cap")
        while b"\n" in self.pending_line:
            line, _, remainder = self.pending_line.partition(b"\n")
            self.pending_line[:] = remainder
            fields = line.decode("utf-8", errors="replace").split()
            if len(fields) == 4 and fields[0] == self.nonce:
                self.child_facts.append((int(fields[2]), int(fields[3])))
                self.ready.set()
        return chunk


async def _retained_test_spawn(spawn, args, kwargs):
    spawning = asyncio.create_task(spawn(*args, **kwargs))
    cancelled = False
    while not spawning.done():
        try:
            await asyncio.shield(spawning)
        except asyncio.CancelledError:
            cancelled = True
    return spawning.result(), cancelled


def _capture_bash_descendant(
    monkeypatch,
    ready,
    child_facts,
    launched,
    fragments,
    nonce,
    spawn_started=None,
    release_spawn=None,
):
    original_spawn = asyncio.create_subprocess_exec

    async def capture_owned_process(*args, **kwargs):
        if spawn_started is not None:
            spawn_started.set()
        if release_spawn is not None:
            await release_spawn.wait()
        process, cancelled = await _retained_test_spawn(original_spawn, args, kwargs)
        launched.append(process)
        assert os.getpgid(process.pid) == process.pid
        assert process.stdout is not None
        process.stdout.read = _FragmentedReadiness(
            process.stdout, ready, child_facts, fragments, nonce
        ).read
        if cancelled:
            _signal_owned_group(process.pid)
            await await_retained(asyncio.create_task(process.communicate()))
            await await_retained(
                asyncio.create_task(asyncio.to_thread(wait_for_process_group_exit, process.pid))
            )
            raise asyncio.CancelledError
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", capture_owned_process)


def _bash_descendant_command(nonce: str) -> str:
    marker = f"{nonce} {os.getpid()}"
    return (
        f"{shlex.quote(sys.executable)} -c 'import os,signal,time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        f'print("{marker} ", os.getpid(), os.getpgrp(), flush=True); '
        "signal.pause()' & wait"
    )


async def _cleanup_bash_process(task, launched) -> None:
    if not task.done():
        task.cancel()
    if launched:
        _signal_owned_group(launched[0].pid)
    await _settle_tasks(task)
    if not launched:
        return
    process = launched[0]
    pgid = process.pid
    # Some platforms report EPERM, not absence, for a group whose killed leader has
    # not been reaped yet; the group was SIGKILLed above, so reaping cannot block.
    await await_retained(asyncio.create_task(process.wait()))
    _signal_owned_group(pgid)
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()
    capture = asyncio.create_task(process.communicate())
    await await_retained(capture)
    await await_retained(asyncio.create_task(asyncio.to_thread(wait_for_process_group_exit, pgid)))


@pytest.fixture
def ctx():
    async def retrieve(*_):
        raise AssertionError("unused")

    return ToolContext(actor=Actor(id="fabricated"), invocation_id="invocation", retrieve=retrieve)


def test_file_tools_roundtrip_bounds_and_escape(tmp_path, ctx):
    writer, reader = WriteFileTool(tmp_path), ReadFileTool(tmp_path)
    result = json.loads(writer.run(ctx, WriteArguments(path="sample.txt", content="seedling 🌱")))
    assert result["bytes_written"] == len("seedling 🌱".encode())
    assert reader.run(ctx, ReadArguments(path="sample.txt")) == "seedling 🌱"
    writer.run(ctx, WriteArguments(path="sample.txt", content="replacement"))
    assert (tmp_path / "sample.txt").read_text() == "replacement"
    with pytest.raises(ValueError, match="path_outside_workspace"):
        writer.run(ctx, WriteArguments(path="../escape", content="refused"))
    (tmp_path / "link").symlink_to(tmp_path.parent, target_is_directory=True)
    with pytest.raises(ValueError, match="path_outside_workspace"):
        reader.run(ctx, ReadArguments(path="link/escape"))
    (tmp_path / "large").write_bytes(b"x" * 65537)
    with pytest.raises(ValueError, match="file_bytes_exceeded"):
        reader.run(ctx, ReadArguments(path="large"))
    with pytest.raises(ValueError, match="file_bytes_exceeded"):
        writer.run(ctx, WriteArguments(path="large", content="🌱" * 20000))
    assert (tmp_path / "large").stat().st_size == 65537


def test_tools_are_pinned_and_always_require_approval(tmp_path, ctx):
    tools = common_tools(tmp_path)
    assert [tool.name for tool in tools] == [
        "bash",
        "read_file",
        "write_file",
        "web_search",
        "web_page_load",
    ]
    for tool in tools:
        assert tool.always_ask
        assert tool.asks_first(ctx, ReadArguments(path="example"))
        assert tool.traits == {"workspace": str(tmp_path)}
    assert tools[0].replay == tools[2].replay == "unsafe"
    assert tools[1].effect == tools[3].effect == tools[4].effect == "read_only"


@pytest.mark.anyio
async def test_bash_cwd_errors_deadline_and_output_cap(tmp_path, ctx):
    tool = BashTool(tmp_path)
    result = json.loads(await tool.run(ctx, BashArguments(command="pwd; printf error >&2; exit 7")))
    assert result["status"] == "complete"
    assert result["exit_code"] == 7
    assert str(tmp_path) in result["output"]
    assert "error" in result["output"]
    result = json.loads(await tool.run(ctx, BashArguments(command="sleep 10", timeout_seconds=1)))
    assert result["status"] == "timeout"
    result = json.loads(await tool.run(ctx, BashArguments(command="yes seedling")))
    assert result["status"] == "output_limit"
    assert len(result["output"].encode()) == 65536


@pytest.mark.anyio
async def test_bash_cancellation_stops_descendant(tmp_path, ctx, monkeypatch):
    tool = BashTool(tmp_path)
    ready = asyncio.Event()
    launched: list[asyncio.subprocess.Process] = []
    child_facts: list[tuple[int, int]] = []
    fragments: list[int] = []
    nonce = f"bash-ready-{id(ready)}"
    _capture_bash_descendant(monkeypatch, ready, child_facts, launched, fragments, nonce)
    task = asyncio.create_task(
        tool.run(ctx, BashArguments(command=_bash_descendant_command(nonce)))
    )
    process: asyncio.subprocess.Process | None = None
    cleanup_complete = False
    try:
        await _await_event_or_owner(ready, task)
        assert len(launched) == 1
        process = launched[0]
        assert len(child_facts) == 1
        child_pid, child_pgid = child_facts[0]
        assert child_pid != process.pid
        assert child_pgid == process.pid
        assert len(fragments) > 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert process.returncode is not None
        _assert_owned_group_absent(process.pid)
        cleanup_complete = True
    finally:
        if not cleanup_complete:
            await await_retained(asyncio.create_task(_cleanup_bash_process(task, launched)))


@pytest.mark.anyio
async def test_bash_cancellation_during_held_spawn_retains_new_process(tmp_path, ctx, monkeypatch):
    tool = BashTool(tmp_path)
    spawn_started, release_spawn, unused_ready = asyncio.Event(), asyncio.Event(), asyncio.Event()
    launched: list[asyncio.subprocess.Process] = []
    child_facts: list[tuple[int, int]] = []
    fragments: list[int] = []
    nonce = f"bash-spawn-{id(release_spawn)}"
    _capture_bash_descendant(
        monkeypatch,
        unused_ready,
        child_facts,
        launched,
        fragments,
        nonce,
        spawn_started,
        release_spawn,
    )
    task = asyncio.create_task(
        tool.run(ctx, BashArguments(command=_bash_descendant_command(nonce)))
    )
    cleanup_complete = False
    try:
        await _await_event_or_owner(spawn_started, task)
        task.cancel()
        yielded = asyncio.Event()
        asyncio.get_running_loop().call_soon(yielded.set)
        await yielded.wait()
        assert not task.done()
        release_spawn.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(launched) == 1
        assert launched[0].returncode is not None
        _assert_owned_group_absent(launched[0].pid)
        cleanup_complete = True
    finally:
        release_spawn.set()
        if not cleanup_complete:
            await await_retained(asyncio.create_task(_cleanup_bash_process(task, launched)))


@pytest.mark.anyio
async def test_bash_cleanup_kills_owned_group_before_waiting_for_owner_terminal():
    nonce = f"bash-owned-cleanup-{os.getpid()}"
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        "import os,signal,sys; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "print(sys.argv[1], os.getpid(), os.getpgrp(), flush=True); signal.pause()",
        nonce,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    launched = [process]
    cleanup_complete = False
    try:
        assert os.getpgid(process.pid) == process.pid
        assert process.stdout is not None
        facts = (await process.stdout.readline()).decode("ascii").split()
        assert facts == [nonce, str(process.pid), str(process.pid)]

        async def wait_for_owned_group_exit() -> None:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await asyncio.to_thread(wait_for_process_group_exit, process.pid)
                raise

        owner = asyncio.create_task(wait_for_owned_group_exit())
        await _cleanup_bash_process(owner, launched)
        _assert_owned_group_absent(process.pid)
        cleanup_complete = True
        assert owner.cancelled()
    finally:
        if not cleanup_complete:
            await _cleanup_bash_process(asyncio.create_task(asyncio.Event().wait()), launched)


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


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("approved", [True, False])
async def test_real_client_gates_common_write_with_scripted_model(tmp_path, monkeypatch, approved):
    from test_reference_model_profile import write_profile

    from tether.cli import demo
    from tether.cli.profile import load_profile
    from tether.context.testing import fabricated_context
    from tether.models.testing import ScriptedModel
    from tether.types import ModelResponse, ToolCall
    from tether.types.execution import AgentSpec, Answer

    class Model(ScriptedModel):
        async def aclose(self):
            pass

    async def configure(profile, limits, names):
        context = fabricated_context()
        model = Model(
            [
                ModelResponse(
                    tool_calls=(
                        ToolCall(
                            id="fabricated-write",
                            name="write_file",
                            arguments={"path": "seedling.txt", "content": "fabricated"},
                        ),
                    ),
                    finish_reason="tool_calls",
                ),
                ModelResponse(content="Finished the fabricated turn.", finish_reason="stop"),
            ]
        )
        spec = AgentSpec(
            id="common-tools",
            version="1",
            title="Common tools",
            instructions="Fabricated fixture",
            model="demo",
            tools=names,
        )
        return model, context["context_config"], context["estimator"], Actor(id="demo"), spec

    monkeypatch.setattr(demo, "configured_model", configure)
    config = write_profile(tmp_path, 1)
    settings = json.loads(config.read_text())
    settings["workspace"] = "."
    config.write_text(json.dumps(settings))
    profile = await load_profile(config)
    assert profile.workspace == tmp_path
    async with demo.open_demo(tmp_path / "journal", profile=profile) as (app, actor, _):
        client = app.client(actor)
        session = await client.create(ref=profile.session_ref)
        result = await (await client.send(session.id, "Write fabricated data")).result()
        assert result.stop_reason == "confirmation_required"
        assert not (tmp_path / "seedling.txt").exists()
        pending = await client.pending(session.id)
        assert pending is not None
        assert pending.arguments == {"path": "seedling.txt", "content": "fabricated"}
        handle = await client.confirm(session.id, pending.invocation_id, Answer(approved=approved))
        assert handle is not None
        assert (await handle.result()).stop_reason == "final"
        assert (tmp_path / "seedling.txt").exists() == approved


@pytest.mark.anyio
async def test_workspace_selection_changes_identity_and_refuses_missing_directory(tmp_path):
    from test_reference_model_profile import write_profile

    from tether.cli.demo import open_demo
    from tether.cli.profile import load_profile

    config = write_profile(tmp_path, 1)
    offline_tools_profile = await load_profile(config)
    settings = json.loads(config.read_text())
    settings["workspace"] = "missing"
    config.write_text(json.dumps(settings))
    profile = await load_profile(config)
    assert profile.session_ref != offline_tools_profile.session_ref
    with pytest.raises(ValueError, match="workspace_directory_required"):
        async with open_demo(tmp_path / "journal", profile=profile):
            pytest.fail("Missing workspace must refuse before model setup")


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
