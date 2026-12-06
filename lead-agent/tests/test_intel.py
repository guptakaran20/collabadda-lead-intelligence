import socketserver
import threading
import unittest

from leadagent import emailfinder as ef
from leadagent import smtpverify as sv
from leadagent.people import classify_title, extract_people, valid_person_name
from leadagent.roles import classify_role
from leadagent.tech import detect_tech, has_ecommerce, platform_of


class Roles(unittest.TestCase):
    def test_roles(self):
        c = lambda e: classify_role(e)[0]
        self.assertEqual(c("partnerships@glowco.in"), "partnerships")
        self.assertEqual(c("collabs@glowco.in"), "collab")
        self.assertEqual(c("marketing@glowco.in"), "marketing")
        self.assertEqual(c("hello@glowco.in"), "hello")
        self.assertEqual(c("info@glowco.in"), "info")
        self.assertEqual(c("contact@glowco.in"), "contact")
        self.assertEqual(c("customercare@glowco.in"), "care")
        self.assertEqual(c("support@glowco.in"), "support")
        self.assertEqual(c("careers@glowco.in"), "careers")
        self.assertEqual(c("grievance.officer@glowco.in"), "grievance")
        self.assertEqual(c("privacy@glowco.in"), "privacy")
        self.assertEqual(c("rahul@glowco.in"), "personal")
        self.assertEqual(c("priya.nair@glowco.in"), "personal")
        self.assertEqual(c("glowco@glowco.in"), "other")

    def test_priority_order(self):
        p = lambda e: classify_role(e)[1]
        self.assertGreater(p("partnerships@x.in"), p("hello@x.in"))
        self.assertGreater(p("hello@x.in"), p("support@x.in"))
        self.assertGreater(p("support@x.in"), p("careers@x.in"))
        self.assertGreater(p("rahul@x.in"), p("info@x.in"))
        self.assertLessEqual(p("grievance@x.in"), p("legal@x.in"))


class Names(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(valid_person_name("Priya Nair"), "Priya Nair")
        self.assertEqual(valid_person_name("RAHUL SHARMA"), "Rahul Sharma")
        self.assertEqual(valid_person_name("Dr. Anil K. Rao"), "Anil K. Rao")

    def test_invalid(self):
        for bad in ["Our Team", "Read More", "Contact Us", "Privacy Policy", "Glow", "Founder CEO", "Shop Now",
                    "Priya", "Skincare Collection", "Terms And Conditions", "Head Of Marketing", "A B", "Rahul 2"]:
            self.assertIsNone(valid_person_name(bad), bad)
        self.assertIsNone(valid_person_name("Glow Co", brand="Glow Co", domain="glowco.in"))
        self.assertIsNone(valid_person_name("Glowco Beauty", brand="Glowco", domain="glowco.in"))

    def test_titles(self):
        self.assertEqual(classify_title("Co-founder & CEO"), ("founder", "founders"))
        self.assertEqual(classify_title("Chief Marketing Officer"), ("c_level", "marketing"))
        self.assertEqual(classify_title("Head of Partnerships"), ("head", "partnerships"))
        self.assertEqual(classify_title("Brand Manager"), ("manager", "brand"))
        self.assertIsNone(classify_title("Head of Logistics"))
        self.assertIsNone(classify_title("Happy Customer"))

    def test_extract_page(self):
        html = """<html><body><h1>Meet the team</h1>
        <div><h3>Priya Nair</h3><p>Co-founder &amp; CEO</p><a href="https://www.linkedin.com/in/priya-nair-123/">in</a></div>
        <div><h3>Arjun Mehta</h3><p>Head of Marketing</p></div>
        <div><h3>Our Mission</h3><p>Manager of nothing</p></div>
        <p>Rohan Das, Head of Growth at OtherCo said great</p></body></html>"""
        people, li = extract_people(html, "https://glowco.in/pages/team", "Glowco", "glowco.in")
        names = {p["name"]: p for p in people}
        self.assertIn("Priya Nair", names)
        self.assertEqual(names["Priya Nair"]["seniority"], "founder")
        self.assertEqual(names["Arjun Mehta"]["department"], "marketing")
        self.assertNotIn("Our Mission", names)
        self.assertNotIn("Rohan Das", names)
        self.assertEqual(li, ["https://www.linkedin.com/in/priya-nair-123/"])

    def test_jsonld(self):
        html = ('<script type="application/ld+json">{"@context":"https://schema.org","@type":"Organization",'
                '"name":"Glowco","founder":{"@type":"Person","name":"Sana Khan"}}</script>')
        people, _ = extract_people(html, "https://glowco.in/", "Glowco", "glowco.in")
        self.assertEqual([p["name"] for p in people], ["Sana Khan"])


class Pattern(unittest.TestCase):
    def test_infer_with_names(self):
        pat, n = ef.infer_domain_pattern(["priya.nair@glowco.in", "info@glowco.in"], [{"name": "Priya Nair"}])
        self.assertEqual((pat, n), ("first.last", 1))
        pat, _ = ef.infer_domain_pattern(["pnair@glowco.in"], [{"name": "Priya Nair"}])
        self.assertEqual(pat, "flast")
        pat, _ = ef.infer_domain_pattern(["priyanair@glowco.in"], [{"name": "Priya Nair"}])
        self.assertEqual(pat, "firstlast")

    def test_infer_ignores_roles(self):
        self.assertEqual(ef.infer_domain_pattern(["hello@glowco.in", "support@glowco.in"], []), (None, 0))

    def test_guess(self):
        c = ef.candidates("Priya Nair", "glowco.in")
        self.assertEqual(c[0][:2], ("priya@glowco.in", "first"))
        self.assertTrue(30 <= c[0][2] <= 40)
        c = ef.candidates("Priya Nair", "glowco.in", "first.last", 2)
        self.assertEqual(c[0], ("priya.nair@glowco.in", "first.last", 90))
        self.assertEqual(ef.guess_email("Priya Nair", "glowco.in", "f.last", 1)[0], "p.nair@glowco.in")

    def test_person_match(self):
        self.assertEqual(ef.person_match_in(["rahul.d@x.in", "priya.nair@x.in"], "Priya Nair"), "priya.nair@x.in")
        self.assertIsNone(ef.person_match_in(["info@x.in"], "Priya Nair"))


class Tech(unittest.TestCase):
    def test_detect(self):
        html = """<script src="https://cdn.shopify.com/s/files/x.js"></script>
        <script src="https://www.googletagmanager.com/gtag/js?id=G-ABC123"></script>
        <script>fbq('init','123');</script><script src="https://checkout.razorpay.com/v1/checkout.js"></script>
        <script src="https://static.klaviyo.com/onsite/js/klaviyo.js"></script><a href="https://wa.me/919876543210">chat</a>"""
        t = detect_tech(html, {"X-ShopId": "1"})
        for x in ("Shopify", "GA4", "Meta Pixel", "Razorpay", "Klaviyo", "WhatsApp Widget"):
            self.assertIn(x, t)
        self.assertEqual(platform_of(t), "shopify")
        self.assertTrue(has_ecommerce(t))

    def test_negative_and_others(self):
        self.assertEqual(detect_tech("<html><body>hello</body></html>"), [])
        t = detect_tech('<script src="/_next/static/chunks/a.js"></script><script src="//static.hotjar.com/c/hotjar-1.js">')
        for x in ("Next.js", "React", "Hotjar"):
            self.assertIn(x, t)
        self.assertEqual(platform_of([], ""), None)
        self.assertIn("WooCommerce", detect_tech('<link href="/wp-content/plugins/woocommerce/a.css">'))


# ---------------- SMTP stub (local socket server; no real mail servers) ----------------
class _H(socketserver.StreamRequestHandler):
    def handle(self):
        srv = self.server

        def w(s):
            self.wfile.write((s + "\r\n").encode())
            self.wfile.flush()

        w("220 stub ESMTP")
        for raw in self.rfile:
            line = raw.decode().strip()
            srv.log.append(line)
            u = line.upper()
            if u.startswith(("EHLO", "HELO")):
                w("250-stub")
                w("250 OK")
            elif u.startswith("MAIL FROM"):
                w("250 ok")
            elif u.startswith("RCPT TO"):
                local = line.split("<", 1)[1].rstrip(">").lower().split("@")[0]
                if srv.mode == "catch_all":
                    w("250 ok")
                elif srv.mode == "greylist":
                    w("450 4.2.0 greylisted, try later")
                elif srv.mode == "blocked":
                    w("554 5.7.1 blocked by policy spamhaus")
                elif srv.mode == "421":
                    w("421 too many connections")
                elif local in ("priya", "valid"):
                    w("250 ok")
                else:
                    w("550 5.1.1 user unknown")
            elif u.startswith("QUIT"):
                w("221 bye")
                return
            else:
                w("502 no")


class _Srv(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class Smtp(unittest.TestCase):
    def run_mode(self, mode, addrs, **kw):
        srv = _Srv(("127.0.0.1", 0), _H)
        srv.mode, srv.log = mode, []
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            cfg = {"smtp_verify": {"port": srv.server_address[1], "global_interval": 0, "helo": "test.local"}}
            r = sv.verify_domain("example.test", addrs, cfg, mx_lookup=lambda d: "127.0.0.1", **kw)
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertFalse(any(l.upper().startswith("DATA") for l in srv.log), "DATA must never be sent")
        self.assertEqual(srv.log[-1].upper(), "QUIT")
        self.assertIn("mail from:<>", [l.lower() for l in srv.log])
        return r

    def test_valid_invalid(self):
        r = self.run_mode("normal", ["priya@example.test", "ghost@example.test"])
        self.assertEqual(r["domain_status"], "ok")
        self.assertEqual(r["results"]["priya@example.test"], ("valid", 250))
        self.assertEqual(r["results"]["ghost@example.test"], ("invalid", 550))

    def test_catch_all(self):
        r = self.run_mode("catch_all", ["priya@example.test"])
        self.assertEqual(r["domain_status"], "catch_all")
        self.assertEqual(r["results"]["priya@example.test"][0], "catch_all")

    def test_greylist_unknown(self):
        r = self.run_mode("greylist", ["priya@example.test"])
        self.assertEqual(r["results"]["priya@example.test"][0], "unknown")

    def test_blocked_and_421(self):
        self.assertEqual(self.run_mode("blocked", ["a@example.test"])["results"]["a@example.test"][0], "unknown")
        self.assertEqual(self.run_mode("421", ["a@example.test"])["domain_status"], "blocked")

    def test_rcpt_cap(self):
        r = self.run_mode("normal", [f"u{i}@example.test" for i in range(9)])
        self.assertLessEqual(r["rcpts"], 5)

    def test_no_mx(self):
        r = sv.verify_domain("nomx.test", ["a@nomx.test"], None, mx_lookup=lambda d: None)
        self.assertEqual(r["domain_status"], "no_mx")

    def test_classify(self):
        self.assertEqual(sv.classify_rcpt(550, "5.1.1 user unknown")[0], "invalid")
        self.assertEqual(sv.classify_rcpt(550, "5.7.1 blocked")[0], "unknown")
        self.assertEqual(sv.classify_rcpt(451, "try later")[0], "unknown")
        self.assertTrue(sv.classify_rcpt(421, "")[1])

    def test_disabled_by_default(self):
        self.assertFalse(sv.smtp_cfg({})["enabled"])


if __name__ == "__main__":
    unittest.main()
