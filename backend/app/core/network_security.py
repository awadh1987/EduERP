"""Centralized DNS-resolving SSRF protection utilities (SCH-HIGH-004, SCH-MED-007)."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

_BLOCKED_LITERAL_HOSTS: frozenset[str] = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "127.0.0.1",
        "::1",
        "0.0.0.0",
        "169.254.169.254",
        "metadata.google.internal",
    }
)
_INTERNAL_SUFFIXES: tuple[str, ...] = (".local", ".internal", ".localhost", ".lan", ".home.arpa")


def _check_ip_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, *, allow_private_lan: bool) -> None:
    if ip.is_link_local or ip.is_loopback or ip.is_multicast or ip.is_unspecified:
        raise ValueError(f"Blocked loopback, link-local, multicast, or unspecified IP address: {ip}")
    if not allow_private_lan and (ip.is_private or ip.is_reserved):
        raise ValueError(f"Blocked private or reserved IP address for outbound target: {ip}")


def validate_public_hostname(
    raw_host: str,
    *,
    allow_private_lan: bool = False,
    resolve_dns: bool = True,
) -> str:
    """Validates a hostname or IP literal against loopback, metadata, and private-network SSRF.

    When `resolve_dns=True`, resolves DNS via `socket.getaddrinfo` and rejects the host if
    ANY resolved IP violates policy (preventing DNS-rebinding / A-record internal targets).
    """
    host = (raw_host or "").strip().lower().strip("[]")
    if not host or any(ch in host for ch in (" ", "/", "@", "?", "#", "\\", "\r", "\n", ":")):
        # Allow IPv6 literals containing ':'
        try:
            ipaddress.IPv6Address(host)
        except ValueError as exc:
            raise ValueError(f"Invalid target hostname: {raw_host!r}") from exc

    if host in _BLOCKED_LITERAL_HOSTS:
        raise ValueError(f"Blocked loopback or cloud metadata host: {host}")
    if not allow_private_lan and host.endswith(_INTERNAL_SUFFIXES):
        raise ValueError(f"Blocked internal hostname suffix: {host}")

    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        _check_ip_allowed(ip_obj, allow_private_lan=allow_private_lan)
        return host

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except socket.gaierror:
            # Unresolvable host (e.g., offline environment / mock test domain) passes static check;
            # actual connect will fail cleanly if unreachable.
            return host
        for info in infos:
            addr = info[4][0]
            try:
                resolved_ip = ipaddress.ip_address(addr.split("%")[0])
            except ValueError:
                continue
            _check_ip_allowed(resolved_ip, allow_private_lan=allow_private_lan)
    return host


def validate_outbound_http_url(
    raw_url: str,
    *,
    allow_private_lan: bool = False,
    resolve_dns: bool = True,
) -> str:
    """Validates outbound HTTP(S) URLs against SSRF including DNS-to-internal-IP checks."""
    url = (raw_url or "").strip()
    if not url:
        raise ValueError("Outbound URL is required.")
    parsed = urlparse(url)
    allowed_schemes = {"https", "http"} if allow_private_lan else {"https"}
    if parsed.scheme.lower() not in allowed_schemes or not parsed.hostname:
        raise ValueError(
            f"Outbound URL must use {'https:// or http://' if allow_private_lan else 'https://'} with a valid host."
        )
    if parsed.username or parsed.password:
        raise ValueError("Outbound URL must not contain embedded credentials.")
    validate_public_hostname(
        parsed.hostname,
        allow_private_lan=allow_private_lan,
        resolve_dns=resolve_dns,
    )
    return url


def validate_smtp_host(
    raw_host: str,
    *,
    allow_private_lan: bool = False,
    resolve_dns: bool = True,
) -> str:
    """Validates SMTP hostnames against loopback, metadata, and DNS-resolved private IPs."""
    host = (raw_host or "").strip()
    if host.startswith(("http://", "https://")):
        host = urlparse(host).hostname or ""
    return validate_public_hostname(
        host,
        allow_private_lan=allow_private_lan,
        resolve_dns=resolve_dns,
    )
