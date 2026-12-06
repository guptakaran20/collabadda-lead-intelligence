import unittest
from leadagent.extract import extract_from_text, extract_from_html, normalize_social, clean_email
from leadagent.sources.instagram import parse_username, usage_pct


class T(unittest.TestCase):
    def test_bio(self):
        bio = ("Clean skincare for India. Collabs: hello@glowco.in | WhatsApp +91 98765 43210\n"
               "https://wa.me/919876543210 youtube.com/@glowco https://www.linkedin.com/company/glowco/ "
               "https://instagram.com/p/abc img@2x.png noreply@glowco.in")
        r = extract_from_text(bio, "IN")
        self.assertEqual(r["emails"], ["hello@glowco.in"])
        self.assertIn("+919876543210", r["phones"])
        plats = {(p, h) for p, h, _ in r["socials"]}
        self.assertIn(("whatsapp", "919876543210"), plats)
        self.assertIn(("youtube", "@glowco"), plats)
        self.assertIn(("linkedin", "glowco"), plats)
        self.assertFalse([p for p in plats if p[0] == "instagram"])  # /p/ post link rejected

    def test_linkinbio_html(self):
        html = ('<html><title>glowco</title><a href="mailto:biz@glowco.in?subject=x">m</a>'
                '<a href="tel:+919812345678">call</a><a href="https://wa.me/919812345678">wa</a>'
                '<a href="https://www.instagram.com/glowco/">ig</a><a href="https://glowco.in">shop</a></html>')
        r = extract_from_html(html, "https://linktr.ee/glowco", "IN")
        self.assertEqual(r["emails"], ["biz@glowco.in"])
        self.assertEqual(r["phones"], ["+919812345678"])
        self.assertIn(("instagram", "glowco"), {(p, h) for p, h, _ in r["socials"]})

    def test_misc(self):
        self.assertIsNone(clean_email("x@example.com"))
        self.assertEqual(normalize_social("https://x.com/intent/tweet"), None)
        self.assertEqual(parse_username("https://www.instagram.com/Glow.Co/?hl=en"), "glow.co")
        self.assertEqual(parse_username("@brand  # note"), "brand")
        self.assertIsNone(parse_username("# comment"))
        self.assertEqual(usage_pct({"x-app-usage": '{"call_count": 91, "total_time": 5}'}), 91)
        self.assertEqual(usage_pct({"x-business-use-case-usage": '{"123":[{"call_count":12,"total_time":85}]}'}), 85)


if __name__ == "__main__":
    unittest.main()
