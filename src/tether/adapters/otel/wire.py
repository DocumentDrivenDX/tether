"""One HTTP/1.1 POST to an already validated address.

The socket timeout is the time left on a single deadline. The response body
is never read: the client stops at the header block and closes.
"""

from __future__ import annotations

import socket
import time

from tether.adapters.otel.endpoint import LoopbackEndpoint

_HEADER_LIMIT = 8192


def post_status(endpoint: LoopbackEndpoint, body: bytes, timeout: float) -> int:
    deadline = time.monotonic() + timeout
    sock = _connect(endpoint.ip, endpoint.port, _remaining(deadline))
    try:
        _send(sock, _request_bytes(endpoint, body), deadline)
        return _status(_read_headers(sock, deadline))
    finally:
        sock.close()


def _request_bytes(endpoint: LoopbackEndpoint, body: bytes) -> bytes:
    host = f"[{endpoint.ip}]" if ":" in endpoint.ip else endpoint.ip
    head = (
        f"POST {endpoint.path} HTTP/1.1\r\n"
        f"Host: {host}:{endpoint.port}\r\n"
        "Content-Type: application/x-protobuf\r\n"
        f"Content-Length: {len(body)}\r\n"
        "Connection: close\r\n\r\n"
    )
    return head.encode("ascii") + body


def _connect(ip: str, port: int, timeout: float) -> socket.socket:
    sock = _open_socket(ip)
    try:
        sock.settimeout(timeout)
        _connect_literal(sock, ip, port)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except BaseException:
        sock.close()
        raise
    return sock


def _open_socket(ip: str) -> socket.socket:
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    return socket.socket(family, socket.SOCK_STREAM)


def _connect_literal(sock: socket.socket, ip: str, port: int) -> None:
    socket.inet_pton(sock.family, ip)
    if sock.family == socket.AF_INET6:
        sock.connect((ip, port, 0, 0))
        return
    sock.connect((ip, port))


def _send(sock: socket.socket, payload: bytes, deadline: float) -> None:
    view = memoryview(payload)
    while view:
        sock.settimeout(_remaining(deadline))
        sent = sock.send(view)
        if sent <= 0:
            raise OSError
        view = view[sent:]


def _read_headers(sock: socket.socket, deadline: float) -> bytes:
    data = bytearray()
    while b"\r\n\r\n" not in data:
        if len(data) >= _HEADER_LIMIT:
            raise OSError
        sock.settimeout(_remaining(deadline))
        chunk = sock.recv(_HEADER_LIMIT - len(data))
        if not chunk:
            break
        data.extend(chunk)
    if b"\r\n\r\n" not in data:
        raise OSError
    return bytes(data)


def _status(header: bytes) -> int:
    line = header.split(b"\r\n", 1)[0]
    parts = line.split(b" ")
    if len(parts) < 2 or not parts[1].isdigit():
        return 0
    return int(parts[1])


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining
