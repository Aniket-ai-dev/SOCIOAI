"""SSRF protection with CGNAT/mapped-IPv6/numeric-alias checks and single-resolution IP pinning."""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlsplit, urlunsplit

import httpx

ALLOWED_SCHEMES = {"http", "https"}
# Blocks RFC 6598 CGNAT (100.64.0.0/10), RFC 2544 benchmarking (198.18.0.0/15), and 0.0.0.0/8.
_EXTRA_BLOCKED_V4 = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("198.18.0.0/15"),
)
_NUMERIC_HOST_ALIAS_RE = re.compile(
    r"^(?:0x[0-9a-f]+|[0-9]+|0[0-7]+\..*|[0-9]+\.[0-9]+|[0-9]+\.[0-9]+\.[0-9]+)$",
    re.IGNORECASE,
)


class SSRFError(ValueError):
    """Raised when an outbound URL violates SSRF safety rules."""


def _is_forbidden_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address, allow_loopback: bool
) -> bool:
    # Always inspect IPv4-mapped IPv6 addresses (e.g. ::ffff:169.254.169.254) as IPv4.
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return _is_forbidden_ip(ip_obj.ipv4_mapped, allow_loopback)
    if ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified or ip_obj.is_reserved:
        return True
    if ip_obj.is_loopback:
        return not allow_loopback
    if isinstance(ip_obj, ipaddress.IPv4Address) and any(
        ip_obj in net for net in _EXTRA_BLOCKED_V4
    ):
        return True
    return bool(ip_obj.is_private)


def _resolve_and_validate(url: str, *, allow_loopback: bool) -> tuple[str, str, str, int]:
    """Validate URL & resolve once; return (raw_url, host_header, pinned_ip, port)."""
    raw = (url or "").strip()
    parsed = urlsplit(raw)
    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise SSRFError(f"Disallowed URL scheme: {parsed.scheme!r}. Use http or https.")
    if not parsed.hostname:
        raise SSRFError("URL must include a hostname.")
    if parsed.username or parsed.password:
        raise SSRFError("URL credentials (userinfo) are not allowed.")

    host = parsed.hostname.strip().lower()
    if host in ("metadata.google.internal", "metadata.goog"):
        raise SSRFError("Cloud metadata hostnames are blocked.")

    port = parsed.port or (443 if scheme == "https" else 80)
    host_header = f"{host}:{port}" if parsed.port else host

    # Check literal canonical IPs directly first.
    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_forbidden_ip(literal_ip, allow_loopback):
            raise SSRFError(f"Disallowed target IP address: {literal_ip}.")
        return raw, host_header, str(literal_ip), port

    # Reject alternate numeric IP notations (decimal, hex, octal, short dotted-quad).
    if _NUMERIC_HOST_ALIAS_RE.match(host):
        raise SSRFError(f"Disallowed alternate numeric IP hostname: {host!r}.")

    if host in ("localhost", "localhost.localdomain") and not allow_loopback:
        raise SSRFError("Loopback hostname is blocked in this environment.")

    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFError(f"Could not resolve hostname {host!r}: {exc}") from exc

    if not infos:
        raise SSRFError(f"Hostname {host!r} did not resolve to any address.")

    pinned_ip: str | None = None
    for info in infos:
        addr_str = str(info[4][0]).split("%", 1)[0]
        ip_obj = ipaddress.ip_address(addr_str)
        if _is_forbidden_ip(ip_obj, allow_loopback):
            raise SSRFError(f"Hostname {host!r} resolved to disallowed IP address {ip_obj}.")
        if pinned_ip is None:
            pinned_ip = str(ip_obj)
    assert pinned_ip is not None
    return raw, host_header, pinned_ip, port


def validate_outbound_url(url: str, *, allow_loopback: bool = False) -> str:
    """Validate URL scheme, host, and resolved IP addresses against SSRF targets."""
    raw, _, _, _ = _resolve_and_validate(url, allow_loopback=allow_loopback)
    return raw


def _build_pinned_url(raw_url: str, pinned_ip: str, port: int) -> str:
    parsed = urlsplit(raw_url)
    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    default_port = 443 if parsed.scheme.lower() == "https" else 80
    netloc = ip_host if port == default_port else f"{ip_host}:{port}"
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, ""))


async def safe_fetch_json(
    url: str,
    *,
    allow_loopback: bool = False,
    timeout: float = 5.0,
    max_bytes: int = 256_000,
    max_redirects: int = 2,
) -> tuple[int, dict]:
    """Fetch JSON safely by pinning the single validated resolved IP (prevents DNS rebinding)."""
    current = url
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        for _ in range(max_redirects + 1):
            raw_url, host_header, pinned_ip, port = _resolve_and_validate(
                current, allow_loopback=allow_loopback
            )
            parsed = urlsplit(raw_url)
            pinned_url = _build_pinned_url(raw_url, pinned_ip, port)
            extensions: dict[str, object] = {}
            if parsed.scheme.lower() == "https" and parsed.hostname:
                extensions["sni_hostname"] = parsed.hostname
            resp = await client.get(
                pinned_url,
                headers={"Host": host_header},
                extensions=extensions,
            )
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("location", "").strip()
                if not loc:
                    raise SSRFError("Redirect missing Location header.")
                current = str(httpx.URL(raw_url).join(loc))
                continue
            if len(resp.content) > max_bytes:
                raise SSRFError(f"Response exceeds max allowed size ({max_bytes} bytes).")
            return resp.status_code, resp.json()
    raise SSRFError("Too many redirects while fetching AgentCard.")
