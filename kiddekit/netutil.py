"""Network helpers. kiddekit binds to loopback or a private LAN address
only, and never opens a tunnel. These helpers enforce that choice.
"""

from __future__ import annotations

import ipaddress
import socket

LOOPBACK = "127.0.0.1"


def lan_ip() -> str:
    """Best-effort primary LAN IP of this machine, or loopback if offline.

    Uses a UDP socket that is never actually sent on; it just makes the OS
    pick the interface it would route through.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return LOOPBACK
    finally:
        s.close()


def is_local_bind(host: str) -> bool:
    """True only for loopback or an RFC1918 / link-local private address.

    A public address is rejected: this tool is for your own machine and LAN,
    not the open internet.
    """
    if host in ("localhost", ""):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


def resolve_bind(host: str) -> str:
    """Normalise a requested bind host, defaulting to loopback."""
    if host in ("", "localhost"):
        return LOOPBACK
    if host == "lan":
        return lan_ip()
    return host
