import asyncio
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock

from scrapy.exceptions import IgnoreRequest
from scrapy.http import HtmlResponse, Request

from leadagent import __main__ as cli
from leadagent import crawler, db
from leadagent.scrapy_engine import runner
from leadagent.scrapy_engine.middleware import SSRFGuardMiddleware
from leadagent.scrapy_engine.spider import LeadSpider
from leadagent.web import jobs


class SSRF(unittest.TestCase):
    def _blocked(self, url):
        mw = SSRFGuardMiddleware()
        with self.assertRaises(IgnoreRequest):
            asyncio.run(mw.process_request(Request(url)))

    def test_private_and_special_ips(self):
        for u in ("http://127.0.0.1/", "http://localhost/", "http://10.0.0.5/x", "http://192.168.1.1/",
                  "http://169.254.169.254/latest/meta-data", "http://[::1]/", "http://0.0.0.0/",
                  "http://172.16.0.1/"):
            self._blocked(u)

    def test_platform_hosts_and_schemes(self):
        for u in ("https://www.linkedin.com/company/x", "https://instagram.com/x", "https://l.instagram.com/",
                  "ftp://example.com/", "file:///etc/passwd", "http://example.com:8080/"):
            self._blocked(u)

    def test_public_ip_allowed(self):
        mw = SSRFGuardMiddleware()
        self.assertIsNone(asyncio.run(mw.process_request(Request("https://93.184.216.34/"))))


class Settings(unittest.TestCase):
    def test_politeness_settings(self):
        s = runner.build_settings(30, 1.0)
        self.assertTrue(s["ROBOTSTXT_OBEY"])
        self.assertTrue(s["AUTOTHROTTLE_ENABLED"])
        self.assertEqual(s["CONCURRENT_REQUESTS_PER_DOMAIN"], 1)
        self.assertEqual(s["CONCURRENT_REQUESTS"], 30)
        self.assertEqual(s["DOWNLOAD_DELAY"], 1.0)
        self.assertIn("LeadAgentBot", s["USER_AGENT"])
        self.assertNotIn("PROXY", " ".join(s))
        self.assertIn("leadagent.scrapy_engine.middleware.SSRFGuardMiddleware", s["DOWNLOADER_MIDDLEWARES"])


class CrawlTransactions(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "leads.db"
        self.conn = self.enterContext(closing(db.connect(path)))
        self.writer = self.enterContext(closing(sqlite3.connect(path, timeout=0)))
        self.home = "https://example.com/"
        self.lead_id, _ = db.upsert_lead(self.conn, "example.com", website=self.home)
        self.lead = self.conn.execute("SELECT * FROM leads WHERE id=?", (self.lead_id,)).fetchone()
        self.html = '<html><body><a href="/contact">Contact</a></body></html>'

    def write_discovery_result(self):
        self.writer.execute("UPDATE leads SET country='India' WHERE id=?", (self.lead_id,))
        self.writer.commit()

    def test_builtin_releases_writer_before_followup_fetch(self):
        async def fetch(url):
            if url != self.home:
                self.write_discovery_result()
            return SimpleNamespace(url=url, text=self.html, status=200, error=None, headers={})

        fetcher = SimpleNamespace(fetch=AsyncMock(side_effect=fetch))
        self.assertTrue(asyncio.run(crawler.crawl_lead(self.conn, fetcher, self.lead, "IN")))
        self.assertGreater(fetcher.fetch.await_count, 1)

    def test_scrapy_releases_writer_while_followups_are_pending(self):
        spider = LeadSpider(self.conn, [self.lead], "IN")
        home_request = asyncio.run(anext(spider.start()))
        home = HtmlResponse(self.home, body=self.html.encode(), encoding="utf-8", request=home_request)
        followups = list(spider.parse_home(home))
        self.assertGreater(len(followups), 1)
        self.write_discovery_result()

        response = HtmlResponse(followups[0].url, body=b"<html></html>", request=followups[0])
        spider.parse_page(response)
        self.write_discovery_result()


class EngineSelection(unittest.TestCase):
    def test_jobs_engine_validation(self):
        self.assertEqual(jobs.build_args("crawl", {})[0], ["crawl"])
        argv, clean = jobs.build_args("crawl", {"engine": "scrapy", "limit": 5})
        self.assertEqual(argv, ["crawl", "--engine", "scrapy", "--limit", "5"])
        self.assertEqual(clean["engine"], "scrapy")
        for bad in ("evil", "scrapy; rm -rf", ["scrapy"], {"a": 1}, 5, True):
            with self.assertRaises(jobs.JobError) as cm:
                jobs.build_args("crawl", {"engine": bad})
            self.assertEqual(cm.exception.status, 400)
        # other agents ignore the param
        self.assertEqual(jobs.build_args("company", {"engine": "scrapy"})[0], ["enrich-company"])

    def test_cli_choices(self):
        with self.assertRaises(SystemExit):
            cli.main(["crawl", "--engine", "bogus"])


if __name__ == "__main__":
    unittest.main()
