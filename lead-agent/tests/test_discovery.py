import unittest
from argparse import Namespace
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from leadagent import db, discovery
from leadagent.discovery import classify
from leadagent.web import jobs
from leadagent.sources.commoncrawl import rev_to_domain


def page(head="", body=""):
    return f"<html><head>{head}</head><body>{body}</body></html>"


class T(unittest.TestCase):
    def test_shopify(self):
        h = page('<title>Glow Co | Clean Skincare</title><script src="https://cdn.shopify.com/s/x.js"></script>',
                 '<button>Add to cart</button> ₹499')
        r = classify("glowco.in", h)
        self.assertTrue(r["qualified"])
        self.assertEqual((r["platform"], r["category"], r["name"]), ("shopify", "beauty/skincare", "Glow Co"))

    def test_woocommerce_with_category(self):
        h = page("<title>Kurtas and sarees</title>",
                 '<link href="/wp-content/plugins/woocommerce/a.css"><a class="add_to_cart_button">x</a>')
        r = classify("shop.in", h)
        self.assertTrue(r["qualified"])
        self.assertEqual((r["platform"], r["category"]), ("woocommerce", "fashion/apparel"))

    def test_nav_and_jsonld_category(self):
        h = page("<title>Welcome</title>", '<nav><a>Skincare</a><a>Hair care</a></nav>'
                 '<script type="application/ld+json">{"@type": "Product"}</script>')
        r = classify("brand.co.in", h)
        self.assertTrue(r["qualified"])
        self.assertEqual(r["category"], "beauty/skincare")

    def test_store_without_category_needs_ai(self):
        h = page("<title>Welcome</title>", '<link href="/wp-content/plugins/woocommerce/a.css">')
        r = classify("thing.in", h)
        self.assertFalse(r["qualified"])
        self.assertEqual(r["reason"], "needs_ai")

    def test_category_without_store_needs_ai(self):
        r = classify("chai.in", page("<title>Heritage Tea and coffee - premium tea, loose leaf</title>"))
        self.assertFalse(r["qualified"])
        self.assertEqual(r["reason"], "needs_ai")

    def test_rejects(self):
        shop = "<script src='https://cdn.shopify.com/x.js'></script>Add to cart"
        self.assertFalse(classify("x.gov.in", page("<title>Fashion dept</title>"))["qualified"])
        self.assertFalse(classify("flipkart.in", page("<title>Fashion</title>"))["qualified"])
        self.assertFalse(classify("daily.in", page("<title>Breaking news: fashion week</title>"))["qualified"])
        self.assertFalse(classify("steelco.in", page("<title>Clothing manufacturer and exporter</title>"))["qualified"])
        self.assertFalse(classify("casino.in", page("<title>Online casino</title>", "Buy now"))["qualified"])
        self.assertFalse(classify("plain.in", page("<title>Welcome</title>"))["qualified"])
        for t in ("IELTS coaching for skincare", "Web design and SEO agency", "Law firm", "Skin clinic and hospital",
                  "Mod APK fitness", "Holiday packages tours"):
            r = classify("svc.in", page(f"<title>{t}</title>", shop))
            self.assertFalse(r["qualified"], t)
            self.assertNotEqual(r["reason"], "needs_ai", t)

    def test_com_needs_india_signals(self):
        shop = page("<title>Organic snacks</title><script src='https://cdn.shopify.com/x.js'></script>", "Add to cart")
        self.assertFalse(classify("snacks.com", shop)["qualified"])
        r = classify("snacks.com", shop.replace("Add to cart", "Add to cart ₹299 Call +91 98765 43210"))
        self.assertTrue(r["qualified"])
        self.assertIn("india", r["reason"])
        r = classify("snacks.com", shop.replace("Add to cart", "Add to cart 400001 Mumbai"))
        self.assertTrue(r["qualified"])
        r = classify("snacks.com", shop.replace("Add to cart", "Add to cart <script src='https://checkout.razorpay.com/v1.js'>"))
        self.assertTrue(r["qualified"])

    def test_rev(self):
        self.assertEqual(rev_to_domain("in.co.brand"), "brand.co.in")


class RelaxedBrandRules(unittest.TestCase):
    def test_marketplace_only(self):
        h = page("<title>Glow Co | Clean Skincare</title>", '<a href="https://www.amazon.in/dp/B0ABC123">Buy on Amazon</a>')
        r = classify("glowco.in", h)
        self.assertTrue(r["qualified"])
        self.assertEqual(r["platform"], "marketplace-only")
        self.assertTrue(r["reason"].startswith("brand (no own store): beauty/skincare + marketplace"))
        self.assertTrue(classify("glowco.in", h.replace("amazon.in/dp/B0ABC123", "nykaa.com/glow-serum/p/1"))["qualified"])
        self.assertTrue(classify("glowco.in", h.replace("https://www.amazon.in/dp/B0ABC123", "https://amzn.to/3xyz"))["qualified"])

    def test_instagram_with_dot_in(self):
        h = page("<title>Glow Co | Clean Skincare</title>", '<a href="https://www.instagram.com/glowco.official/">IG</a>')
        r = classify("glowco.in", h)
        self.assertTrue(r["qualified"])
        self.assertEqual(r["platform"], "brand-site")
        self.assertIn("+ instagram", r["reason"])
        for bad in ("https://www.instagram.com/p/Cabc123/", "https://www.instagram.com/reel/x1/",
                    "https://www.instagram.com/share?url=x"):
            self.assertFalse(classify("glowco.in", h.replace("https://www.instagram.com/glowco.official/", bad))["qualified"], bad)

    def test_com_without_india_signals_rejected(self):
        h = page("<title>Glow Co | Clean Skincare</title>",
                 '<a href="https://www.amazon.in/dp/B0ABC123">x</a><a href="https://instagram.com/glowco">ig</a>')
        r = classify("glowco.com", h)
        self.assertFalse(r["qualified"])
        self.assertTrue(r["reason"].startswith("not indian"))
        self.assertTrue(classify("glowco.com", h + "Pay via checkout.razorpay.com")["qualified"])

    def test_instagram_com_needs_payment_signal(self):
        h = page("<title>Glow Co | Clean Skincare</title>",
                 '<a href="https://instagram.com/glowco">ig</a> ₹499 cash on delivery')
        self.assertTrue(classify("glowco.com", h)["qualified"])

    def test_bare_category_still_rejected(self):
        r = classify("chai.in", page("<title>Tea</title>"))
        self.assertFalse(r["qualified"])
        self.assertEqual(r["reason"], "no store signal or consumer keywords")
        self.assertFalse(classify("agency.in", page("<title>Digital marketing agency skincare</title>",
                                                    '<a href="https://www.amazon.in/dp/B0ABC123">x</a>'))["qualified"])

    def test_needs_browser(self):
        for e in ("http 403", "http 429", "http 503", "ReadTimeout: x", "ConnectError: refused"):
            self.assertTrue(discovery.needs_browser(e), e)
        for e in ("blocked: dns: x", "robots_disallowed", "http 404", "ConnectError: getaddrinfo failed", None):
            self.assertFalse(discovery.needs_browser(e), e)


class Recheck(unittest.TestCase):
    REASONS = {
        "b403.in": "fetch failed: http 403", "b429.in": "fetch failed: http 429", "bto.in": "fetch failed: ReadTimeout: x",
        "dns.in": "fetch failed: blocked: dns: nope", "rob.in": "fetch failed: robots_disallowed",
        "ns.in": "no store signal or consumer keywords", "ni.com": "not indian (no India signals)",
        "ai.in": "needs_ai", "news.in": "excluded keyword 'news'",
    }

    def _conn(self, directory):
        conn = db.connect(Path(directory) / "leads.db")
        conn.executescript(discovery.TABLE)
        for i, (d, r) in enumerate(self.REASONS.items()):
            conn.execute("INSERT INTO discovery_candidates(domain,source,rank,checked_at,qualified,reason) "
                         "VALUES(?,?,?,?,0,?)", (d, "commoncrawl", i, "2026-01-01", r))
        conn.execute("INSERT INTO discovery_candidates(domain,source,rank) VALUES('new.in','commoncrawl',99)")
        conn.commit()
        return conn

    def test_bucket_selection(self):
        with TemporaryDirectory() as directory, closing(self._conn(directory)) as conn:
            sel = lambda k: sorted(r["domain"] for r in discovery.recheck_rows(conn, k, 100))
            self.assertEqual(sel("blocked"), ["b403.in", "b429.in", "bto.in"])
            self.assertEqual(sel("nostore"), ["ns.in"])
            self.assertEqual(sel("notindian"), ["ni.com"])
            self.assertEqual(sorted(sel("all")), ["b403.in", "b429.in", "bto.in", "ni.com", "ns.in"])
            self.assertEqual(len(discovery.recheck_rows(conn, "all", 2)), 2)

    def test_reject_bucket(self):
        got = {d: discovery.reject_bucket(r) for d, r in self.REASONS.items()}
        self.assertEqual(got["dns.in"], "dns dead")
        self.assertEqual(got["b403.in"], "blocked")
        self.assertEqual(got["ns.in"], "no store")
        self.assertEqual(got["ni.com"], "not indian")
        self.assertEqual(got["news.in"], "excluded keyword")
        self.assertEqual(got["ai.in"], "needs_ai")

    def test_dry_run_writes_nothing(self):
        html = page("<title>Glow Co | Clean Skincare</title>", '<a href="https://www.amazon.in/dp/B0ABC123">x</a>')

        async def fake_check(fetcher, domain, sem, browser=None):
            return type("R", (), {"text": html, "url": f"https://{domain}/", "error": None})()

        with TemporaryDirectory() as directory, closing(self._conn(directory)) as conn:
            before = conn.execute("SELECT domain,reason,qualified,checked_at FROM discovery_candidates ORDER BY domain").fetchall()
            leads_before = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
            with patch.object(discovery, "_check", fake_check), patch.object(discovery, "cfg", return_value={}):
                st = discovery.recheck(conn, "nostore", 10, dry_run=True, use_browser=False)
                self.assertEqual(st["qualified"], 1)
                after = conn.execute("SELECT domain,reason,qualified,checked_at FROM discovery_candidates ORDER BY domain").fetchall()
                self.assertEqual([tuple(r) for r in before], [tuple(r) for r in after])
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0], leads_before)
                st = discovery.recheck(conn, "nostore", 10, use_browser=False)
                self.assertEqual(st["added"], 1)
                row = conn.execute("SELECT qualified,platform,lead_id FROM discovery_candidates WHERE domain='ns.in'").fetchone()
                self.assertEqual((row[0], row[1]), (1, "marketplace-only"))
                self.assertIsNotNone(row[2])


class CommonCrawlImport(unittest.TestCase):
    def test_jobs_use_fixed_import_source_and_validate_options(self):
        argv, clean = jobs.build_args("cc_import", {"top": 50000, "tld": "in"})
        self.assertEqual(argv, ["commoncrawl", "--top", "50000", "--tld", "in"])
        self.assertEqual(clean, {"top": 50000, "tld": "in"})
        self.assertEqual(jobs.AGENTS["cc_import"]["module"], "leadagent.discovery")
        for params in ({"top": 0}, {"top": 1000001}, {"tld": "example.org"}):
            with self.assertRaises(jobs.JobError):
                jobs.build_args("cc_import", params)

    def test_import_counts_existing_candidates_for_selected_tlds(self):
        with TemporaryDirectory() as directory, closing(db.connect(Path(directory) / "leads.db")) as conn:
            self.assertEqual(jobs._stats(conn, "cc_import")["candidate domains"], 0)
            conn.executescript(discovery.TABLE)
            discovery.save_candidates(conn, [("first.in", 1), ("first.com", 2), ("second.com", 3)], "commoncrawl")
            before = jobs._stats(conn, "cc_import")
            args = Namespace(top=2, tld="in", refresh=False, qualify=0, release=None)
            ranked = [("first.in", 1), ("second.in", 9)]
            report = {"bytes": 20, "seconds": 1, "rows_scanned": 3}
            with patch.object(discovery.db, "connect", return_value=conn), \
                 patch.object(discovery, "CACHE", Path(directory)), \
                 patch.object(discovery.commoncrawl, "stream_top", return_value=(ranked, report)) as stream:
                discovery.cmd_commoncrawl(args)
                discovery.cmd_commoncrawl(args)
            self.assertEqual(stream.call_count, 1)
            after = jobs._stats(conn, "cc_import")
            self.assertEqual(jobs._summary(before, after, 0)["headline"], "+1 candidate domains")
            self.assertEqual(conn.execute("SELECT rank FROM discovery_candidates WHERE domain='first.in'").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
