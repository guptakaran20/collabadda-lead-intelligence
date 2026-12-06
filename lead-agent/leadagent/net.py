"""Polite, SSRF-safe async fetcher: robots.txt, per-domain rate limit, manual redirects."""
import asyncio
import ipaddress
import socket
import time
from dataclasses import dataclass
from dataclasses import field
from typing import Optional
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

UA = "LeadAgentBot/0.1 (public-data research; respects robots.txt)"
ROBOT_NAME = "LeadAgentBot"
MAX_REDIRECTS = 5


NEVER_FETCH = ("linkedin.com", "instagram.com", "instagr.am")  # platform ToS: official APIs / manual use only


class Blocked(Exception):
    pass


def _ip_ok(ip_str):
    ip = ipaddress.ip_address(ip_str.split("%")[0])
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def check_url(url):
    """Reject non-http(s), odd ports, and hosts resolving to non-public IPs."""
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise Blocked("bad scheme/host")
    host = p.hostname.lower().rstrip(".")
    if any(host == h or host.endswith("." + h) for h in NEVER_FETCH):
        raise Blocked("platform pages are never fetched")
    if p.port not in (None, 80, 443):
        raise Blocked("port not allowed")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(p.hostname, p.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise Blocked(f"dns: {e}")
    if not infos:
        raise Blocked("dns: no result")
    for info in infos:
        if not _ip_ok(info[4][0]):
            raise Blocked(f"non-public address {info[4][0]}")


@dataclass
class Result:
    url: str
    status: Optional[int] = None
    text: str = ""
    content_type: str = ""
    error: Optional[str] = None
    headers: dict = field(default_factory=dict)


class Fetcher:
    def __init__(self, min_delay=1.0, timeout=15.0, max_bytes=1_500_000):
        self.min_delay, self.max_bytes = min_delay, max_bytes
        self.client = httpx.AsyncClient(
            follow_redirects=False, timeout=timeout,
            headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8,*/*;q=0.5",
                     "Accept-Encoding": "gzip, deflate"})
        self._locks, self._last, self._robots = {}, {}, {}

    async def close(self):
        await self.client.aclose()

    async def _wait(self, host):
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            gap = time.monotonic() - self._last.get(host, 0.0)
            if gap < self.min_delay:
                await asyncio.sleep(self.min_delay - gap)
            self._last[host] = time.monotonic()

    async def _get(self, url, want_body=True):
        """One hop: SSRF check, rate-limit, GET. Returns (response-ish tuple)."""
        await check_url(url)
        await self._wait(urlsplit(url).hostname)
        async with self.client.stream("GET", url) as r:
            body = b""
            if r.status_code < 300 or r.status_code >= 400:
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > self.max_bytes:
                        break
            return r.status_code, dict(r.headers), body[: self.max_bytes], r.encoding or "utf-8"

    async def _robots_ok(self, url):
        p = urlsplit(url)
        key = f"{p.scheme}://{p.netloc}"
        if key not in self._robots:
            rp = RobotFileParser()
            try:
                url_r = key + "/robots.txt"
                for _ in range(MAX_REDIRECTS + 1):
                    status, hdrs, body, enc = await self._get(url_r)
                    if status in (301, 302, 303, 307, 308) and hdrs.get("location"):
                        url_r = urljoin(url_r, hdrs["location"])
                        continue
                    break
                if status >= 500:
                    rp.disallow_all = True
                elif status >= 400:
                    rp.allow_all = True
                else:
                    rp.parse(body.decode(enc, "replace").splitlines())
            except Exception:
                rp.allow_all = True
            self._robots[key] = rp
        return self._robots[key].can_fetch(ROBOT_NAME, url)

    async def fetch(self, url) -> Result:
        cur = url
        try:
            for _ in range(MAX_REDIRECTS + 1):
                await check_url(cur)  # also re-checked on every redirect hop
                if not await self._robots_ok(cur):
                    return Result(cur, error="robots_disallowed")
                status, hdrs, body, enc = await self._get(cur)
                if status in (301, 302, 303, 307, 308) and hdrs.get("location"):
                    cur = urljoin(cur, hdrs["location"])
                    continue
                ctype = hdrs.get("content-type", "")
                if status >= 400:
                    return Result(cur, status, error=f"http {status}", content_type=ctype, headers=hdrs)
                if ctype and not any(t in ctype for t in ("html", "text", "xml")):
                    return Result(cur, status, error="non-text content", content_type=ctype)
                try:
                    text = body.decode(enc, "replace")
                except LookupError:
                    text = body.decode("utf-8", "replace")
                return Result(cur, status, text, ctype, headers=hdrs)
            return Result(cur, error="too many redirects")
        except Blocked as e:
            return Result(cur, error=f"blocked: {e}")
        except httpx.HTTPError as e:
            return Result(cur, error=f"{type(e).__name__}: {str(e)[:120]}")
        except Exception as e:  # keep crawl alive
            return Result(cur, error=f"{type(e).__name__}: {str(e)[:120]}")
