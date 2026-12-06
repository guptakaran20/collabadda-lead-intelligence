import asyncio, os, tempfile, unittest
from leadagent import db
from leadagent.net import Result
from leadagent.sources import instagram


class FakeFetcher:
    async def fetch(self, url):
        html = ('<a href="mailto:collab@glowco.in">e</a><a href="https://wa.me/919812345678">w</a>'
                '<a href="https://www.facebook.com/glowco">f</a><a href="https://shop.glowco.in/x">shop</a>')
        return Result(url, 200, html, "text/html")


class T(unittest.TestCase):
    def test_process_bio_and_linkinbio(self):
        conn = db.connect(os.path.join(tempfile.mkdtemp(), "t.db"))
        bd = {"name": "Glow Co", "website": "https://linktr.ee/glowco",
              "biography": "Skincare | biz: hello@glowco.in +91 98765 43210 youtube.com/@glowco"}
        lead_id = asyncio.run(instagram.process(conn, FakeFetcher(), "IN", "glowco", None, bd))
        emails = {r["value"]: r["source"] for r in conn.execute("SELECT * FROM contacts WHERE type='email'")}
        self.assertEqual(emails["hello@glowco.in"], "instagram_bio")
        self.assertEqual(emails["collab@glowco.in"], "linkinbio")
        plats = {(r["platform"], r["handle"]) for r in conn.execute("SELECT * FROM socials")}
        self.assertIn(("instagram", "glowco"), plats)
        self.assertIn(("youtube", "@glowco"), plats)
        self.assertIn(("whatsapp", "919812345678"), plats)
        # real brand website found behind the link-in-bio -> separate lead queued for crawl
        r = conn.execute("SELECT status FROM leads WHERE domain='glowco.in'").fetchone()
        self.assertEqual(r["status"], "new")

    def test_no_token(self):
        os.environ.pop("IG_USER_ID", None); os.environ.pop("IG_ACCESS_TOKEN", None)
        conn = db.connect(os.path.join(tempfile.mkdtemp(), "t.db"))
        self.assertEqual(asyncio.run(instagram.run(conn, {}, ["x"])), 0)


if __name__ == "__main__":
    unittest.main()
