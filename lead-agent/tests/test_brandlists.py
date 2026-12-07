import tempfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from leadagent import brandfinder, db
from leadagent.net import Result
from leadagent.sources import brandlists

SHARK = """<html><body><table class="wikitable">
<tr><th>Pitch No.</th><th>Company</th><th>Product</th><th>City</th><th>Ask</th></tr>
<tr><td colspan="6">Episode 1</td></tr>
<tr><td>1</td><td>Glow Naturals[12]</td><td>Herbal skincare serum</td><td>Pune</td><td>50</td></tr>
<tr><td>2</td><td>Tiffin Rides Pvt Ltd</td><td>B2B logistics platform</td><td>Mumbai</td><td>80</td></tr>
<tr><td>3</td><td>Mystery Co</td><td>Gadget thing</td><td>Nowhere</td><td>10</td></tr>
<tr><th>Pitch No.</th><th>Company</th></tr>
</table></body></html>"""
SITEMAP = """<urlset><url><loc>https://www.purplle.com/brand/vaadi-herbals</loc></url>
<url><loc>https://www.purplle.com/brand/vaadi-herbals</loc></url>
<url><loc>https://www.purplle.com/brand/sugar</loc></url></urlset>"""


def home(title, desc="", body="", extra=""):
    return (f"<html><head><title>{title}</title><meta name='description' content='{desc}'>{extra}</head>"
            f"<body><h1>{title}</h1>{body}</body></html>")


class FakeFetcher:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    async def fetch(self, url):
        self.calls.append(url)
        host = url.split("//")[1].split("/")[0]
        if host in self.pages:
            return Result(url, 200, self.pages[host])
        return Result(url, error="blocked: dns: nope")

    async def close(self):
        pass


class Parsing(unittest.TestCase):
    def test_sharktank_rows(self):
        rows = brandlists.parse_sharktank(SHARK)
        self.assertEqual([r["name"] for r in rows], ["Glow Naturals", "Tiffin Rides Pvt Ltd", "Mystery Co"])
        self.assertEqual(rows[0]["description"], "Herbal skincare serum")
        self.assertEqual(rows[0]["city"], "Pune")
        self.assertEqual(rows[2]["city"], "")  # unknown city cell is not taken

    def test_sharktank_status(self):
        self.assertEqual(brandlists.sharktank_status("Herbal skincare serum")[:2], ("beauty/skincare", "new"))
        cat, status, reason = brandlists.sharktank_status("B2B logistics platform")
        self.assertEqual((cat, status), (None, "skipped"))
        self.assertTrue(reason)
        self.assertEqual(brandlists.sharktank_status("Gadget thing")[1], "new")

    def test_purplle(self):
        rows = brandlists.parse_purplle_sitemap(SITEMAP)
        self.assertEqual([r["name"] for r in rows], ["Vaadi Herbals", "Sugar"])
        self.assertEqual(rows[0]["source_url"], "https://www.purplle.com/brand/vaadi-herbals")

    def test_file_import(self):
        with TemporaryDirectory() as d:
            t, c = Path(d, "a.txt"), Path(d, "a.csv")
            t.write_text("# hi\nBoAt\n\nWow Skin Science\n", encoding="utf-8")
            c.write_text("Name,Website,City\nSugar Cosmetics,https://www.sugarcosmetics.com/x,Mumbai\n", encoding="utf-8")
            self.assertEqual([r["name"] for r in brandlists.load_file(t)], ["BoAt", "Wow Skin Science"])
            r = brandlists.load_file(c)[0]
            self.assertEqual((r["name"], r["website"], r["city"]), ("Sugar Cosmetics", "https://www.sugarcosmetics.com/x", "Mumbai"))

    def test_clean_name(self):
        self.assertEqual(brandlists.clean_name("Foo Bar Pvt. Ltd. (Delhi) by Acme"), "Foo Bar")
        self.assertEqual(brandlists.clean_name("Zed Brand India"), "Zed Brand")

    def test_candidates(self):
        c = brandfinder.candidates("Glow Naturals Pvt Ltd")
        self.assertEqual(c[:3], ["glownaturals.in", "glownaturals.com", "glownaturals.co.in"])
        self.assertIn("glow-naturals.com", c)
        self.assertIn("getglownaturals.com", c)
        self.assertLessEqual(len(c), 8)
        self.assertIn("foobar.com", brandfinder.candidates("Foo Bar Baz"))
        self.assertEqual(brandfinder.candidates("x", hint="https://www.mybrand.com/p"), ["mybrand.com"])
        self.assertEqual([d for d in brandfinder.candidates("Nykaa") if d.startswith("nykaa.")], [])


class Verify(unittest.TestCase):
    def test_accepts_brand_page(self):
        h = home("Glow Naturals | Skincare", "Herbal skincare made in India")
        ok, why, cls = brandfinder.verify("glownaturals.in", h, "Glow Naturals")
        self.assertTrue(ok, why)
        self.assertIsNotNone(cls)

    def test_rejects_parked(self):
        ok, why, _ = brandfinder.verify("glownaturals.in", home("Glow Naturals", body="This domain may be for sale"),
                                        "Glow Naturals")
        self.assertEqual((ok, why), (False, "parked"))

    def test_rejects_mismatch(self):
        ok, why, _ = brandfinder.verify("glownaturals.in", home("Totally Other Shop"), "Glow Naturals")
        self.assertEqual((ok, why), (False, "mismatch"))

    def test_com_needs_india_signal(self):
        h = home("Glow Naturals", "Herbal skincare")
        self.assertEqual(brandfinder.verify("glownaturals.com", h, "Glow Naturals", "purplle")[:2], (False, "not-india"))
        self.assertTrue(brandfinder.verify("glownaturals.com", h + " ₹499", "Glow Naturals", "purplle")[0])
        # Shark Tank names collide with foreign .com sites (zoff.com, atmosphere.com): no exemption
        self.assertEqual(brandfinder.verify("glownaturals.com", h, "Glow Naturals", "sharktank")[:2], (False, "not-india"))

    def test_joined_in_text(self):
        h = home("Welcome", "Hello there friend", body="<p>Glow Naturals is our name</p>")
        self.assertTrue(brandfinder.verify("glownaturals.in", h, "Glow Naturals")[0])
        self.assertFalse(brandfinder.verify("other.in", h, "Glow Naturals")[0])

    def test_excluded(self):
        h = home("Glow Naturals", "Digital marketing agency")
        self.assertFalse(brandfinder.verify("glownaturals.in", h, "Glow Naturals")[0])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.conn = db.connect(Path(self.tmp.name) / "t.db")
        self.conn.executescript(brandlists.TABLE)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def names(self, **kw):
        return [dict(r) for r in self.conn.execute("SELECT * FROM brand_names ORDER BY id")]


class Resolve(Base):
    def seed(self):
        brandlists.store(self.conn, "sharktank", [
            {"name": "Glow Naturals", "source_url": "https://en.wikipedia.org/wiki/Shark_Tank_India_season_1",
             "category": "beauty/skincare", "city": "Pune", "description": "Herbal skincare serum"},
            {"name": "Ghost Brand", "source_url": "u"}])

    def test_store_skips_existing_leads_and_dupes(self):
        from leadagent import dedupe
        dedupe.add_lead(self.conn, "sugar.in", "csv", "x", name="Sugar")
        ins, skip = brandlists.store(self.conn, "purplle", [{"name": "Sugar"}, {"name": "Ola Foods"}, {"name": "Ola Foods"}])
        self.assertEqual((ins, skip), (1, 1))
        self.assertEqual(brandlists.store(self.conn, "purplle", [{"name": "Ola Foods"}])[0], 0)

    def test_resolve_adds_lead_and_marks_status(self):
        self.seed()
        ff = FakeFetcher({"glownaturals.in": home("Glow Naturals | Skincare", "Herbal skincare made in India")})
        quiet = lambda *a, **k: None  # noqa: E731
        st = brandfinder.resolve(self.conn, 10, fetcher=ff, cfg_={}, log=quiet)
        self.assertEqual((st["found"], st["added"], st["not_found"]), (1, 1, 1))
        lead = self.conn.execute("SELECT * FROM leads WHERE domain='glownaturals.in'").fetchone()
        self.assertEqual((lead["name"], lead["country"], lead["city"], lead["industry"]),
                         ("Glow Naturals", "India", "Pune", "beauty/skincare"))
        src = self.conn.execute("SELECT * FROM sources WHERE lead_id=?", (lead["id"],)).fetchone()
        self.assertEqual((src["source_name"], src["source_ref"]),
                         ("sharktank", "https://en.wikipedia.org/wiki/Shark_Tank_India_season_1"))
        rows = {r["name"]: r for r in self.names()}
        self.assertEqual((rows["Glow Naturals"]["status"], rows["Glow Naturals"]["domain"],
                          rows["Glow Naturals"]["lead_id"]), ("found", "glownaturals.in", lead["id"]))
        self.assertEqual(rows["Ghost Brand"]["status"], "not_found")
        self.assertIn("no candidate verified", rows["Ghost Brand"]["reason"])
        self.assertIn("dns", rows["Ghost Brand"]["reason"])

    def test_redirect_must_verify(self):
        self.seed()

        class Redir(FakeFetcher):
            async def fetch(self, url):
                if "glownaturals.in" in url:
                    return Result("https://other-shop.com/", 200, home("Unrelated Store"))
                return await super().fetch(url)
        brandfinder.resolve(self.conn, 10, fetcher=Redir({}), cfg_={}, log=lambda *a: None)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0], 0)

    def test_dry_run_writes_nothing(self):
        self.seed()
        ff = FakeFetcher({"glownaturals.in": home("Glow Naturals", "Herbal skincare made in India")})
        out = []
        st = brandfinder.resolve(self.conn, 10, dry_run=True, fetcher=ff, cfg_={}, log=out.append)
        self.assertEqual(st["found"], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0], 0)
        self.assertTrue(all(r["status"] == "new" for r in self.names()))
        self.assertTrue(any("glownaturals.in" in str(o) for o in out))

    def test_tavily_fallback_respects_cap(self):
        brandlists.store(self.conn, "brandfile", [{"name": "Alpha Wear"}, {"name": "Beta Wear"}, {"name": "Gamma Wear"}])
        pages = {"alphawear-official.in": home("Alpha Wear", "Clothing made in India"),
                 "betawear-official.in": home("Beta Wear", "Clothing made in India")}
        ff = FakeFetcher(pages)
        queries = []

        def http(url, body, headers):
            queries.append(body)
            label = body["query"].split('"')[1].replace(" ", "").lower()
            return 200, {"results": [{"title": body["query"].split('"')[1], "content": "", "url": f"https://www.{label}-official.in/"}]}
        env = {"TAVILY_API_KEY": "k", "BRAND_SEARCH_DAILY_CAP": "2"}
        st = brandfinder.resolve(self.conn, 10, search_budget=5, fetcher=ff, http=http, env=env, cfg_={},
                                 log=lambda *a: None)
        self.assertEqual(len(queries), 2)
        self.assertEqual(brandfinder.search_used_today(self.conn), 2)
        self.assertNotIn("include_domains", queries[0])
        self.assertIn("amazon.com", queries[0]["exclude_domains"])
        self.assertEqual((st["via_search"], st["not_found"]), (2, 1))
        # cap already used up: no more queries on a second run
        brandfinder.resolve(self.conn, 10, search_budget=5, fetcher=ff, http=http, env=env, cfg_={}, log=lambda *a: None)
        self.assertEqual(len(queries), 2)


if __name__ == "__main__":
    unittest.main()
