"""Headless Chromium fallback for JS-rendered / bot-blocked sites. Same rules as net.Fetcher: honest UA, robots.txt,
SSRF check on every request, per-host rate limit. No stealth tricks."""
import asyncio
from urllib.parse import urlsplit

from .net import UA, Blocked, Fetcher, Result, check_url

_SKIP_TYPES = {"image", "media", "font"}


class BrowserFetcher:
    def __init__(self, fetcher: Fetcher, concurrency=2, timeout_ms=25000):
        self.f, self.timeout = fetcher, timeout_ms
        self.sem = asyncio.Semaphore(concurrency)
        self._pw = self._browser = None
        self.available = None  # None = not tried yet

    async def start(self):
        if self.available is not None:
            return self.available
        try:
            from playwright.async_api import async_playwright
            self._pw = await async_playwright().start()
            self._browser = await self._pw.chromium.launch(headless=True)
            self.available = True
        except Exception as e:
            print(f"  browser fallback unavailable ({type(e).__name__}: {str(e)[:100]})")
            self.available = False
        return self.available

    async def close(self):
        try:
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass

    async def fetch(self, url) -> Result:
        if not await self.start():
            return Result(url, error="browser unavailable")
        try:
            await check_url(url)
            if not await self.f._robots_ok(url):
                return Result(url, error="robots_disallowed")
        except Blocked as e:
            return Result(url, error=f"blocked: {e}")
        async with self.sem:
            ctx = await self._browser.new_context(user_agent=UA, java_script_enabled=True,
                                                  viewport={"width": 1280, "height": 900},
                                                  service_workers="block", accept_downloads=False)
            robots_hit = []
            start_host = urlsplit(url).hostname
            try:
                async def route(r):
                    req = r.request
                    if req.resource_type in _SKIP_TYPES:
                        return await r.abort()
                    try:
                        await check_url(req.url)  # every request incl. redirects + subresources
                        if req.is_navigation_request() and req.resource_type == "document":
                            host = urlsplit(req.url).hostname
                            if host != start_host:  # redirected/framed to another site: its robots + rate limit apply
                                if not await self.f._robots_ok(req.url):
                                    robots_hit.append(req.url)
                                    return await r.abort()
                                await self.f._wait(host)
                    except Exception:
                        return await r.abort()
                    await r.continue_()

                await ctx.route("**/*", route)
                page = await ctx.new_page()
                await self.f._wait(urlsplit(url).hostname)
                resp = await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout)
                try:
                    await page.wait_for_load_state("networkidle", timeout=7000)
                except Exception:
                    pass
                final = page.url
                if final != url and not await self.f._robots_ok(final):
                    return Result(final, error="robots_disallowed")
                status = resp.status if resp else None
                if status and status >= 400:
                    return Result(final, status, error=f"http {status}")
                html = await page.content()
                hdrs = dict(await resp.all_headers()) if resp else {}
                return Result(final, status, html, "text/html", headers=hdrs)
            except Blocked as e:
                return Result(url, error=f"blocked: {e}")
            except Exception as e:
                if robots_hit:
                    return Result(robots_hit[0], error="robots_disallowed")
                return Result(url, error=f"browser {type(e).__name__}: {str(e)[:100]}")
            finally:
                await ctx.close()
