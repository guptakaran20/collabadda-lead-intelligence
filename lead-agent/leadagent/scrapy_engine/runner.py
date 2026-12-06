"""Run LeadSpider in-process (blocking). Settings enforce the same politeness rules as net.Fetcher."""
from scrapy.crawler import CrawlerProcess

from .. import net
from .spider import LeadSpider


def build_settings(concurrency, min_delay):
    return {
        "USER_AGENT": net.UA,
        "ROBOTSTXT_OBEY": True,
        "ROBOTSTXT_USER_AGENT": net.ROBOT_NAME,
        "AUTOTHROTTLE_ENABLED": True,          # only ever slows down: DOWNLOAD_DELAY is the floor
        "AUTOTHROTTLE_START_DELAY": float(min_delay),
        "AUTOTHROTTLE_TARGET_CONCURRENCY": 1.0,
        "DOWNLOAD_DELAY": float(min_delay),
        "RANDOMIZE_DOWNLOAD_DELAY": False,
        "CONCURRENT_REQUESTS": int(concurrency),
        "CONCURRENT_REQUESTS_PER_DOMAIN": 1,
        "DOWNLOAD_MAXSIZE": 6_000_000,  # abort (not truncate) above this decompressed size
        "DOWNLOAD_WARNSIZE": 3_000_000,
        "MEMUSAGE_ENABLED": False,
        "LOG_INSTALL_ROOT_HANDLER": False,
        "DOWNLOAD_TIMEOUT": 15,
        "RETRY_ENABLED": True,
        "RETRY_TIMES": 1,
        "RETRY_HTTP_CODES": [500, 502, 504, 522, 524, 408],  # never re-hammer 429/503 (builtin falls back to a browser)
        "REDIRECT_MAX_TIMES": net.MAX_REDIRECTS,
        "COOKIES_ENABLED": False,
        "TELNETCONSOLE_ENABLED": False,
        "DOWNLOAD_HANDLERS": {"file": None, "ftp": None, "s3": None, "data": None},
        "DEFAULT_REQUEST_HEADERS": {"Accept": "text/html,application/xhtml+xml,text/plain;q=0.8,*/*;q=0.5"},
        "DOWNLOADER_MIDDLEWARES": {"leadagent.scrapy_engine.middleware.SSRFGuardMiddleware": 50},
        "LOG_LEVEL": "WARNING",
        "HTTPCACHE_ENABLED": False,
    }


def crawl_all(conn, leads, region, concurrency=10, min_delay=1.0, mode="full"):
    """-> (ok, failed). Blocks until the crawl finishes; the DB is written from the reactor thread (this one)."""
    process = CrawlerProcess(build_settings(concurrency, min_delay))
    crawler = process.create_crawler(LeadSpider)
    process.crawl(crawler, conn=conn, leads=leads, region=region, mode=mode)
    process.start()
    sp = crawler.spider
    crawl_all.last = {"pages": sp.pages, "items": dict(sp.items)}  # for benchmarks
    return sp.ok, sp.failed
