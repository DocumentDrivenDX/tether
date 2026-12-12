"""Literal loopback targets. Host names are refused before any resolver runs."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import SplitResult, urlsplit

_PATHS = frozenset({"/v1/traces", "/"})


@dataclass(frozen=True)
class LoopbackEndpoint:
    ip: str
    port: int
    path: str

    @property
    def url(self) -> str:
        host = f"[{self.ip}]" if ":" in self.ip else self.ip
        return f"http://{host}:{self.port}{self.path}"


def parse_loopback(value: str) -> LoopbackEndpoint:
    """Accept only http:// to 127.0.0.0/8 or ::1, and return that literal address."""
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ValueError("local_otlp_endpoint_invalid") from None
    host = parsed.hostname
    if _rejected(parsed, port, host) or host is None or port is None:
        raise ValueError("local_otlp_endpoint_invalid")
    ip = _loopback_ip(host)
    if ip is None:
        raise ValueError("local_otlp_endpoint_invalid")
    return LoopbackEndpoint(ip, port, parsed.path)


def _rejected(parsed: SplitResult, port: int | None, host: str | None) -> bool:
    if parsed.scheme != "http" or parsed.path not in _PATHS or host is None:
        return True
    if port is None or not 1 <= port <= 65535:
        return True
    return bool(parsed.username or parsed.password or parsed.query or parsed.fragment)


def _loopback_ip(host: str) -> str | None:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    if address.version == 4 and address.is_loopback:
        return str(address)
    if address.version == 6 and address == ipaddress.ip_address("::1"):
        return "::1"
    return None
