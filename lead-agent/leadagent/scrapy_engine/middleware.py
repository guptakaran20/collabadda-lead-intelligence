"""Downloader middleware: applies net.check_url (SSRF guard + never-fetch hosts + port/scheme rules) to EVERY
request, including redirects (RedirectMiddleware re-issues them through the downloader chain) and robots.txt."""
from scrapy.exceptions import IgnoreRequest

from .. import net


class SSRFGuardMiddleware:
    def __init__(self):
        self.blocked = 0

    async def process_request(self, request):
        try:
            await net.check_url(request.url)
        except net.Blocked as e:
            self.blocked += 1
            raise IgnoreRequest(f"blocked: {e}")
        return None
