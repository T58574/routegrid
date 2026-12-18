"""Network utilities for LAN IP detection and Web UI URL formatting."""

import ipaddress
import logging

import psutil

logger = logging.getLogger(__name__)

# Ranges to skip: loopback, link-local, VPN/benchmark (198.18.0.0/15)
_SKIP_NETWORKS = [
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
]


def get_lan_ip() -> str | None:
    """Return the best LAN IP by scanning real network interfaces.

    Prefers 192.168.x.x > 10.x.x.x > 172.16-31.x.x.
    Skips loopback, link-local, and VPN/virtual adapter ranges.
    """
    candidates: list[tuple[int, str]] = []  # (priority, ip)

    for _name, addrs in psutil.net_if_addrs().items():
        for addr in addrs:
            if addr.family.name != "AF_INET":
                continue
            try:
                ip = ipaddress.ip_address(addr.address)
            except ValueError:
                continue

            if any(ip in net for net in _SKIP_NETWORKS):
                continue
            if not ip.is_private:
                continue

            # Priority: lower = better
            first_octet = int(str(ip).split(".")[0])
            if first_octet == 192:
                priority = 0  # 192.168.x.x most common home LAN
            elif first_octet == 10:
                priority = 1
            elif first_octet == 172:
                priority = 2
            else:
                priority = 3

            candidates.append((priority, str(ip)))

    if not candidates:
        return None

    candidates.sort()
    return candidates[0][1]


def _resolve_public_host(host: str, public_host: str = "") -> str:
    """Resolve host for user-facing URL (explicit > bind host > LAN IP > localhost)."""
    explicit = (public_host or "").strip()
    if explicit:
        return explicit

    bind_host = (host or "").strip()
    if bind_host and bind_host not in {"0.0.0.0", "::", "127.0.0.1", "localhost"}:
        return bind_host

    lan_ip = get_lan_ip()
    if lan_ip:
        return lan_ip
    return "localhost"


def format_web_urls(host: str, port: int, token: str = "") -> list[str]:
    """Build a single Web UI URL suitable for both desktop and phone in LAN."""
    return format_web_urls_with_public_host(host, port, token, public_host="")


def format_web_urls_with_public_host(
    host: str,
    port: int,
    token: str = "",
    public_host: str = "",
) -> list[str]:
    """Build a single Web UI URL and optionally force a specific public host."""
    suffix = f"?token={token}" if token else ""
    resolved_host = _resolve_public_host(host, public_host)
    return [f"http://{resolved_host}:{port}/{suffix}"]
