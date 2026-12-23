from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress

import pytest

from tether.client.remote import RemoteClientSettings
from tether.client.remote.base import RemoteOperations
from tether.client.remote.errors import RemoteTransportError

pytestmark = pytest.mark.anyio

Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Credential:
    async def authorization(self) -> str:
        return "Bearer fabricated"


async def credentials() -> Credential:
    return Credential()


@asynccontextmanager
async def listener(handler: Handler) -> AsyncIterator[int]:
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1]
    finally:
        server.close()
        await server.wait_closed()


async def read_head(reader: asyncio.StreamReader) -> None:
    await reader.readuntil(b"\r\n\r\n")


async def test_environment_proxy_is_never_used_for_the_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proxied: list[bytes] = []
    origin_seen: list[bytes] = []

    async def proxy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        proxied.append(b"connection")
        writer.close()

    async def origin(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await read_head(reader)
        origin_seen.append(b"request")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}")
        await writer.drain()
        writer.close()

    async with listener(proxy) as proxy_port, listener(origin) as origin_port:
        for name in ("NO_PROXY", "no_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{proxy_port}")
        monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{proxy_port}")
        settings = RemoteClientSettings(f"http://127.0.0.1:{origin_port}", credentials)
        with suppress(Exception):
            client = await RemoteOperations.open(settings)
            await client.aclose()
    assert origin_seen
    assert proxied == []


@pytest.mark.parametrize("framing", ["content_length", "chunked"])
async def test_response_above_the_cap_is_refused(framing: str) -> None:
    body = b"[" + b"1," * 5_000 + b"1]"

    async def origin(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await read_head(reader)
        if framing == "content_length":
            head = f"Content-Length: {len(body)}\r\n".encode()
            payload = body
        else:
            head = b"Transfer-Encoding: chunked\r\n"
            payload = f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n"
        writer.write(b"HTTP/1.1 200 OK\r\n" + head + b"Connection: close\r\n\r\n" + payload)
        with suppress(ConnectionError):
            await writer.drain()
        writer.close()

    async with listener(origin) as port:
        settings = RemoteClientSettings(
            f"http://127.0.0.1:{port}", credentials, max_response_bytes=1_024
        )
        with pytest.raises(RemoteTransportError, match="remote_response_too_large"):
            await RemoteOperations.open(settings)


def test_response_cap_defaults_to_four_mebibytes_and_must_be_positive() -> None:
    assert RemoteClientSettings("http://127.0.0.1:1", credentials).max_response_bytes == 4_194_304
    with pytest.raises(ValueError, match="remote_response_limit_must_be_positive"):
        RemoteClientSettings("http://127.0.0.1:1", credentials, max_response_bytes=0)
