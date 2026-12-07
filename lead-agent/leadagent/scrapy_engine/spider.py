"""Scrapy spider: homepage + the crawler's priority internal pages per lead. Page selection and extraction are the
builtin crawler's (crawler.pick_links / extract.extract_from_html / crawler.save_extraction), results go through the
same db functions, so people/company/scoring/dashboard work unchanged."""
import scrapy
from scrapy.exceptions import IgnoreRequest
from scrapy.http import TextResponse

from .. import crawler, db
from ..extract import extract_from_html


def _headers(response):
    out = {}
    for k, vals in response.headers.items():
        out[k.decode("latin-1").lower()] = ", ".join(v.decode("latin-1") for v in vals)
    return out


class LeadSpider(scrapy.Spider):
    name = "leadagent"

    def __init__(self, conn, leads, region, mode="full", **kw):
        super().__init__(**kw)
        self.conn, self.leads, self.region, self.mode = conn, list(leads), region, mode
        self.state = {}
        self.ok = self.failed = self.pages = 0
        self.items = {}  # lead_id -> number of extracted emails/phones/socials (for benchmarking)

    async def start(self):
        for lead in self.leads:
            self.state[lead["id"]] = {"lead": lead, "pending": 1, "collected": [], "upd": {}, "home_ok": False}
            yield self._home_request(lead, lead["website"])

    def _home_request(self, lead, url, alt=False):
        return scrapy.Request(url, callback=self.parse_home, errback=self.home_failed, dont_filter=True,
                              meta={"lead_id": lead["id"], "alt": alt})

    # ---- bookkeeping ----
    def _done(self, lead_id):
        st = self.state[lead_id]
        st["pending"] -= 1
        if st["pending"] <= 0 and not st.get("final"):
            self._finalize(lead_id)
        else:
            # Release the database writer while the remaining requests are in flight.
            self.conn.commit()

    def _finalize(self, lead_id):
        st = self.state[lead_id]
        st["final"] = True
        lead = st["lead"]
        if st["home_ok"]:
            crawler.finalize_lead(self.conn, lead, self.mode, st["collected"], st["upd"])
            self.ok += 1
        else:
            if self.mode == "full":
                db.update_lead(self.conn, lead_id, status="failed", last_crawled_at=db.now())
            self.conn.commit()
            self.failed += 1
        print(f"  [{self.ok + self.failed}/{len(self.leads)}] {lead['domain']}: {'ok' if st['home_ok'] else 'failed'}")

    def _log(self, lead_id, url, status, error):
        db.log_crawl(self.conn, lead_id, url, status, error)

    def _save(self, lead_id, ex, url):
        crawler.save_extraction(self.conn, lead_id, ex, url, "website")
        self.items[lead_id] = self.items.get(lead_id, 0) + len(ex["emails"]) + len(ex["phones"]) + len(ex["socials"])

    # ---- callbacks ----
    def parse_home(self, response):
        lid = response.meta["lead_id"]
        st = self.state[lid]
        lead = st["lead"]
        self.pages += 1
        if not isinstance(response, TextResponse):
            self._log(lid, response.url, response.status, "non-text content")
            self._done(lid)
            return
        self._log(lid, response.url, response.status, None)
        ex = extract_from_html(response.text, response.url, self.region)
        self._save(lid, ex, response.url)
        st["home_ok"] = True
        st["collected"].append((response.url, response.text, _headers(response)))
        if self.mode == "full":
            st["upd"] = crawler.home_updates(ex, lead, lead["domain"])
            urls = crawler.pick_links(ex["links"], lead["domain"], response.url)
        elif self.mode == "people":
            urls = crawler.pick_people_links(ex["links"], lead["domain"], response.url)
        else:
            urls = []
        st["pending"] += len(urls)
        self._done(lid)
        for u in urls:
            yield scrapy.Request(u, callback=self.parse_page, errback=self.page_failed, meta={"lead_id": lid})

    def parse_page(self, response):
        lid = response.meta["lead_id"]
        st = self.state[lid]
        self.pages += 1
        if not isinstance(response, TextResponse):
            self._log(lid, response.url, response.status, "non-text content")
        else:
            self._log(lid, response.url, response.status, None)
            self._save(lid, extract_from_html(response.text, response.url, self.region), response.url)
            st["collected"].append((response.url, response.text, _headers(response)))
        self._done(lid)

    @staticmethod
    def _describe(failure):
        v = failure.value
        resp = getattr(v, "response", None)
        if resp is not None:
            return resp.status, f"http {resp.status}"
        if isinstance(v, IgnoreRequest):
            msg = str(v)
            return None, "robots_disallowed" if "robots" in msg.lower() else (msg or "blocked")[:120]
        return None, f"{type(v).__name__}: {str(v)[:120]}"

    def home_failed(self, failure):
        req = failure.request
        lid = req.meta["lead_id"]
        status, err = self._describe(failure)
        self._log(lid, req.url, status, err)
        self.pages += 1
        if status is None and not req.meta.get("alt") and not err.startswith(("robots", "blocked")):
            url = req.url  # network-level failure: try the other scheme once, like the builtin crawler
            alt = url.replace("https://", "http://", 1) if url.startswith("https://") else url.replace("http://", "https://", 1)
            self.conn.commit()
            return self._home_request(self.state[lid]["lead"], alt, alt=True)
        self._done(lid)

    def page_failed(self, failure):
        req = failure.request
        lid = req.meta["lead_id"]
        status, err = self._describe(failure)
        self._log(lid, req.url, status, err)
        self.pages += 1
        self._done(lid)

    def closed(self, reason):
        for lid, st in self.state.items():  # anything left unresolved (e.g. shutdown) is finalised as-is
            if not st.get("final"):
                st["pending"] = 0
                self._finalize(lid)
