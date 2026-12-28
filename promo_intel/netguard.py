"""SSRF guard for fetching public offer pages.

Only http/https, and the hostname must resolve exclusively to public IPs.
Redirects are re-checked hop by hop. Residual risk: DNS rebinding between
check and connect (TOCTOU) is not fully closed by stdlib urllib; this stops
the straightforward internal-address fetch, which is the realistic threat
from attacker-controlled listing URLs.
"""
from __future__ import annotations

import ipaddress
import socket
import urllib.request
from urllib.parse import urlparse


def assert_public_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"skema URL tidak diizinkan: {parsed.scheme!r}")
    host = parsed.hostname
    if not host:
        raise ValueError("URL tanpa host")
    if host in ("localhost",) or host.endswith(".local"):
        raise ValueError(f"host lokal ditolak: {host}")
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError(f"DNS gagal untuk {host}: {exc}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ValueError(f"host {host} mengarah ke IP non-publik {ip}")


class _GuardedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        assert_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_GuardedRedirect)


def safe_urlopen(req: urllib.request.Request, timeout: int = 15):
    assert_public_url(req.full_url)
    return _OPENER.open(req, timeout=timeout)
