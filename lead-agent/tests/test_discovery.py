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
