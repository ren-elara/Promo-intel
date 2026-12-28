"""SSRF guard for fetching public offer pages.

Only http/https, and the hostname must resolve exclusively to public IPs.
Redirects are re-checked hop by hop. Residual risk: DNS rebinding between
check and connect (TOCTOU) is not fully closed by stdlib urllib; this stops
the straightforward internal-address fetch, which is the realistic threat
from attacker-controlled listing URLs.

Fake-IP DNS: some environments (proxy/TUN setups) answer every hostname
with an address from the benchmarking range 198.18.0.0/15 and do the real
resolution inside the proxy. Locally those answers look non-public, so a
plain is_global check blocks every fetch. When *all* local answers fall in
that range, the real addresses are verified over DNS-over-HTTPS instead and
must all be public. Literal IPs and any other non-public answer stay
blocked, and a failed DoH check fails closed.
"""
from __future__ import annotations

import ipaddress
import json
import socket
import urllib.parse
import urllib.request
from urllib.parse import urlparse

_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")
_DOH_URL = "https://cloudflare-dns.com/dns-query"
_doh_cache: dict[str, list[ipaddress.IPv4Address | ipaddress.IPv6Address]] = {}


def _doh_addresses(host: str) -> list:
    """Real A/AAAA addresses for host via DoH; [] when unknown/unreachable."""
    if host in _doh_cache:
        return _doh_cache[host]
    addresses = []
    for record_type, type_id in (("A", 1), ("AAAA", 28)):
        query = urllib.parse.urlencode({"name": host, "type": record_type})
        req = urllib.request.Request(
            f"{_DOH_URL}?{query}", headers={"Accept": "application/dns-json"})
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                payload = json.load(resp)
        except Exception:
            addresses = []
            break
        for answer in payload.get("Answer", []):
            if answer.get("type") == type_id:
                try:
                    addresses.append(ipaddress.ip_address(answer["data"]))
                except ValueError:
                    pass
    _doh_cache[host] = addresses
    return addresses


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
    ips = [ipaddress.ip_address(info[4][0]) for info in infos]
    non_public = [ip for ip in ips if not ip.is_global]
    if not non_public:
        return
    # Fake-IP DNS environment: verify the real addresses over DoH instead.
    if all(ip in _FAKE_IP_NET for ip in ips):
        real = _doh_addresses(host)
        if real and all(ip.is_global for ip in real):
            return
        raise ValueError(
            f"host {host} di balik fake-IP DNS dan alamat aslinya "
            f"tidak terverifikasi publik")
    raise ValueError(f"host {host} mengarah ke IP non-publik {non_public[0]}")


class _GuardedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        assert_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_GuardedRedirect)


def safe_urlopen(req: urllib.request.Request, timeout: int = 15):
    assert_public_url(req.full_url)
    return _OPENER.open(req, timeout=timeout)
