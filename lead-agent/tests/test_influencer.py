import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from leadagent import db, people_search as ps
from leadagent.crawler import save_signals
from leadagent.people import classify_title, persona_score
from leadagent.roles import classify_role
from leadagent.tech import detect_tech, influencer_page_signals


class Titles(unittest.TestCase):
    def test_influencer_titles(self):
        self.assertEqual(classify_title("Influencer Marketing Manager"), ("manager", "influencer"))
        self.assertEqual(classify_title("Social Media Manager"), ("manager", "influencer"))
        self.assertEqual(classify_title("Community Lead"), ("manager", "influencer"))
        self.assertEqual(classify_title("Brand Manager"), ("manager", "brand"))
        for t in ("Executive", "Associate", "Specialist"):
            self.assertEqual(classify_title(f"Creator Partnerships {t}"), ("manager", "influencer"))

    def test_noise_still_rejected(self):
        self.assertIsNone(classify_title("Head of HR"))
        self.assertIsNone(classify_title("Finance Executive"))  # executive only counts for influencer/brand
        self.assertIsNone(classify_title("Operations Associate"))

    def test_persona_order(self):
        s = persona_score
        self.assertEqual(s("manager", "influencer"), 100)
        self.assertEqual(s("head", "influencer"), 100)
        self.assertGreater(s("manager", "influencer"), s("manager", "brand"))
        self.assertGreater(s("manager", "brand"), s("c_level", "marketing"))
        self.assertGreater(s("c_level", "marketing"), s("founder", "founders", 200))
        self.assertEqual(s("founder", "founders", 20), 92)
        self.assertGreater(s("founder", "founders", 20), s("c_level", "marketing"))
        self.assertGreater(s("founder", "founders", None), s("c_level", "other"))
        self.assertGreater(s("c_level", "other"), s("manager", "sales"))


class Roles(unittest.TestCase):
    def test_agency_vs_personal(self):
        self.assertEqual(classify_role("amrutha.moorthy@adfactorspr.com", lead_domain="tataconsumer.com")[0], "agency")
        self.assertEqual(classify_role("amrutha.moorthy@adfactorspr.com", lead_domain="tataconsumer.com")[1], 50)
        self.assertEqual(classify_role("amrutha.moorthy@tataconsumer.com", lead_domain="tataconsumer.com")[0], "personal")
        self.assertEqual(classify_role("priya.nair@mail.tataconsumer.com", lead_domain="tataconsumer.com")[0], "personal")
        self.assertEqual(classify_role("priya.nair@gmail.com", lead_domain="tataconsumer.com")[0], "personal")
        self.assertEqual(classify_role("priya.nair@yahoo.co.in", lead_domain="tataconsumer.com")[0], "personal")
        self.assertEqual(classify_role("rahul@glowco.in")[0], "personal")  # no lead domain: unchanged behaviour

    def test_priorities(self):
        p = lambda e: classify_role(e)[1]
        self.assertGreater(p("collab@x.in"), p("partnerships@x.in"))
        self.assertGreater(p("partnerships@x.in"), p("marketing@x.in"))
        self.assertEqual((p("collab@x.in"), p("partnerships@x.in"), p("marketing@x.in")), (96, 95, 92))
        self.assertGreater(50, p("support@x.in"))

    def test_add_contact_uses_lead_domain(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            conn = db.connect(os.path.join(d, "t.db"))
            lid, _ = db.upsert_lead(conn, "tataconsumer.com", name="Tata Consumer")
            db.add_contact(conn, lid, "email", "amrutha.moorthy@adfactorspr.com", "u")
            db.add_contact(conn, lid, "email", "info@tataconsumer.com", "u")
            conn.commit()
            roles = {r["value"]: r["role"] for r in conn.execute("SELECT value, role FROM contacts")}
            self.assertEqual(roles["amrutha.moorthy@adfactorspr.com"], "agency")
            self.assertEqual(roles["info@tataconsumer.com"], "info")
            conn.close()


class Signals(unittest.TestCase):
    def test_tool_fingerprints(self):
        html = ('<script src="https://cdn.wishlink.com/w.js"></script><a href="https://collabs.shopify.com/x">'
                '<script>var r=1</script><script src="https://api.goaffpro.com/loader.js"></script>')
        t = detect_tech(html)
        for name in ("Wishlink", "Shopify Collabs", "GoAffPro"):
            self.assertIn(name, t)
        self.assertNotIn("Grin", detect_tech('<a href="https://origin.com/login.co">'))

    def test_page_signals(self):
        links = [("https://b.in/pages/become-an-ambassador", "Become an Ambassador"),
                 ("https://b.in/collections/all", "Shop")]
        s = influencer_page_signals(["https://b.in/collab"], links)
        self.assertIn("page:/collab", s)
        self.assertIn("page:/ambassador", s)
        self.assertFalse(any("collections" in x for x in s))

    def test_crawl_sets_hot_lead(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            conn = db.connect(os.path.join(d, "t.db"))
            lid, _ = db.upsert_lead(conn, "glow.in", name="Glow", website="https://glow.in")
            html = '<html><body><a href="/pages/influencer-program">Influencer program</a><script src="//wishlink.com/a.js"></script></body></html>'
            save_signals(conn, {"id": lid, "domain": "glow.in", "name": "Glow"}, [("https://glow.in/", html, {})])
            row = conn.execute("SELECT hot_lead, influencer_signals FROM leads WHERE id=?", (lid,)).fetchone()
            self.assertEqual(row["hot_lead"], 1)
            sigs = json.loads(row["influencer_signals"])
            self.assertIn("Wishlink", sigs)
            self.assertIn("page:/influencer", sigs)
            conn.close()


class Parsing(unittest.TestCase):
    P = staticmethod(lambda t, u="https://in.linkedin.com/in/riya-shah-123", s="", b="Mamaearth", d="mamaearth.in":
                     ps.parse_result(t, s, u, b, d))

    def test_accepts_dash_and_at_formats(self):
        p = self.P("Riya Shah - Influencer Marketing Manager - Mamaearth | LinkedIn")
        self.assertEqual((p["name"], p["department"], p["source"]), ("Riya Shah", "influencer", "search"))
        self.assertEqual(p["linkedin_url"], "https://www.linkedin.com/in/riya-shah-123/")
        p = self.P("Riya Shah – Social Media Manager at Mamaearth")
        self.assertEqual(p["title"], "Social Media Manager")

    def test_rejects_other_company(self):
        self.assertIsNone(self.P("Riya Shah - Influencer Marketing Manager - Nykaa | LinkedIn"))

    def test_rejects_non_profile_url(self):
        self.assertIsNone(self.P("Riya Shah - Brand Manager - Mamaearth | LinkedIn", u="https://www.linkedin.com/company/mamaearth"))
        self.assertIsNone(self.P("Riya Shah - Brand Manager - Mamaearth | LinkedIn", u="https://example.com/in/riya-shah"))

    def test_rejects_bad_name_or_title(self):
        self.assertIsNone(self.P("Mamaearth - Brand Manager - Mamaearth | LinkedIn"))
        self.assertIsNone(self.P("Riya Shah - Head of HR - Mamaearth | LinkedIn"))

    def test_whole_word_company_match(self):
        m = ps.company_matches
        self.assertTrue(m("Mamaearth (Honasa Consumer Ltd)", "Mamaearth", "mamaearth.in"))
        self.assertTrue(m("Tata Consumer Products Limited", "Tata Consumer Products", "tataconsumer.com"))
        self.assertTrue(m("boAt Lifestyle", "boAt", "boat-lifestyle.com"))
        self.assertTrue(m("boAt", "boAt", "boat-lifestyle.com"))
        self.assertFalse(m("Boatsetter", "boAt", "boat-lifestyle.com"))
        self.assertFalse(m("Boat House Media", "boAt", "boat-lifestyle.com"))
        self.assertFalse(m("Plum Creek Timber", "Plum", "plumgoodness.com"))
        self.assertFalse(m("Mamaearthly Designs", "Mamaearth", "mamaearth.in"))

    def test_short_brand_needs_india_signal(self):
        boat = dict(b="boAt", d="boat-lifestyle.com")
        t = "Kayla Henderson - Associate Brand Manager - boAt | LinkedIn"
        us = "https://www.linkedin.com/in/kayla-henderson"
        self.assertIsNone(self.P(t, u=us, s="Miami, Florida. Experience: boAt", **boat))
        self.assertIsNotNone(self.P(t, u=us, s="Mumbai, Maharashtra. Experience: boAt", **boat))
        self.assertIsNotNone(self.P(t, u="https://in.linkedin.com/in/kayla-h", s="", **boat))
        # long brand names do not need the extra signal
        self.assertIsNotNone(self.P("Riya Shah - Brand Manager - Mamaearth | LinkedIn", u=us))

    def test_snippet_fallback_is_whole_word(self):
        t = "Riya Shah - Influencer Marketing Manager | LinkedIn"
        self.assertIsNone(self.P(t, s="Worked at Mamaearthly Designs, Mumbai"))
        self.assertIsNotNone(self.P(t, s="Experience: Mamaearth, Gurugram"))


class FakeHttp:
    def __init__(self, status=200):
        self.calls, self.status = [], status

    def __call__(self, url, params, headers):
        self.calls.append((url, params))
        if self.status != 200:
            return self.status, {}
        return 200, {"web": {"results": [
            {"title": "Riya Shah - Influencer Marketing Manager - Glow | LinkedIn",
             "url": "https://in.linkedin.com/in/riya-shah-9", "description": ""},
            {"title": "Amit Rao - Brand Manager - Other Co | LinkedIn",
             "url": "https://in.linkedin.com/in/amit-rao-9", "description": ""},
            {"title": "Neha Jain - Brand Manager - Glow", "url": "https://glow.in/team", "description": ""}]}}


class Search(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.conn = db.connect(os.path.join(self.tmp.name, "t.db"))
        self.hot, _ = db.upsert_lead(self.conn, "glow.in", name="Glow", website="https://glow.in")
        self.cold, _ = db.upsert_lead(self.conn, "snack.in", name="Snack", website="https://snack.in")
        self.conn.execute("UPDATE leads SET hot_lead=1, score=10 WHERE id=?", (self.hot,))
        self.conn.execute("UPDATE leads SET score=90 WHERE id=?", (self.cold,))
        self.conn.commit()
        self.env = {"BRAVE_SEARCH_KEY": "k"}

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def run_ps(self, **kw):
        with contextlib.redirect_stdout(io.StringIO()),                 mock.patch("leadagent.emailfinder.find_emails_for_people", return_value={}) as m:
            out = ps.run(self.conn, env=self.env, **kw)
            self.finder = m
            return out

    def test_no_key_exits_cleanly(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertIsNone(ps.run(self.conn, env={}))
        self.assertIn("GOOGLE_CSE_KEY", buf.getvalue())
        self.assertIn("BRAVE_SEARCH_KEY", buf.getvalue())
        self.assertIn("TAVILY_API_KEY", buf.getvalue())

    def test_tavily_provider(self):
        calls = []

        def http(url, body, headers):
            calls.append((url, body, headers))
            return 200, {"results": [
                {"title": "Riya Shah - Influencer Marketing Manager - Glow | LinkedIn",
                 "url": "https://in.linkedin.com/in/riya-shah-9", "content": "Glow, Mumbai"},
                {"title": "Amit Rao - Brand Manager - OtherCo | LinkedIn",
                 "url": "https://www.linkedin.com/in/amit-rao", "content": ""}]}
        self.env = {"TAVILY_API_KEY": "tvly-x", "BRAVE_SEARCH_KEY": "k"}
        self.assertEqual(ps.pick_provider(env=self.env)[0], "tavily")  # preferred when several keys are set
        out = self.run_ps(limit=1, http=http)
        self.assertEqual(calls[0][0], ps.TAVILY_URL)
        self.assertEqual(calls[0][1]["include_domains"], ["linkedin.com"])
        self.assertIn('"Glow"', calls[0][1]["query"])
        self.assertEqual(calls[0][2]["Authorization"], "Bearer tvly-x")
        self.assertEqual(out["people_added"], 1)
        out = self.run_ps(http=lambda u, b, h: (432, {}))
        self.assertIn("credit limit", out["stopped"])

    def test_saves_people_and_orders_hot_first(self):
        http = FakeHttp()
        out = self.run_ps(limit=1, http=http)
        self.assertEqual(out["searched"], 1)
        self.assertIn('"Glow"', http.calls[0][1]["q"])  # hot lead first despite lower score
        self.assertEqual(out["people_added"], 1)
        p = self.conn.execute("SELECT * FROM people WHERE lead_id=?", (self.hot,)).fetchone()
        self.assertEqual((p["name"], p["source"], p["persona_score"]), ("Riya Shah", "search", 100))
        self.assertEqual(p["source_url"], "https://www.linkedin.com/in/riya-shah-9/")
        self.assertEqual(p["linkedin_url"], p["source_url"])
        self.assertIsNotNone(self.conn.execute("SELECT people_searched_at FROM leads WHERE id=?",
                                               (self.hot,)).fetchone()[0])
        # searched within 90 days: not queried again
        http2 = FakeHttp()
        self.run_ps(limit=1, http=http2)
        self.assertIn('"Snack"', http2.calls[0][1]["q"])

    def test_dry_run_makes_no_calls(self):
        http = FakeHttp()
        out = self.run_ps(dry_run=True, http=http)
        self.assertEqual(http.calls, [])
        self.assertEqual(out["searched"], 2)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM people").fetchone()[0], 0)

    def test_daily_cap_and_429(self):
        self.env["PEOPLE_SEARCH_DAILY_CAP"] = "1"
        http = FakeHttp()
        out = self.run_ps(http=http)
        self.assertEqual(len(http.calls), 1)
        self.assertIn("cap", out["stopped"])
        self.env.pop("PEOPLE_SEARCH_DAILY_CAP")
        out = self.run_ps(http=FakeHttp(429))
        self.assertIn("429", out["stopped"])
        self.assertEqual(out["searched"], 0)


if __name__ == "__main__":
    unittest.main()
