import json
import os
import sqlite3
import unittest
from unittest import mock

import httpx

from leadagent import ai

KEY = "AIzaSyFAKEKEYFORTESTING1234567890abcd"
GOOD = {"category": "beauty_skincare", "is_consumer_brand": True, "fits_influencer_marketing": True, "fit_score": 88,
        "one_line_summary": "x" * 300, "reason": "r", "suggested_pitch": "Influencer campaign"}


def gem_ok(payload=GOOD):
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]})


def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    return c


def make(handler, per_min=100, per_day=450, c=None):
    c = c or conn()
    lim = ai.Limiter(c, "gemini", per_min, per_day)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return ai.Gemini(KEY, lim, client=client), c


LEAD = {"name": "Glow", "domain": "glow.in", "industry": None, "description": "skincare", "page_text": ""}


class T(unittest.TestCase):
    def setUp(self):
        self.sleeps = []
        p = mock.patch.object(ai, "_sleep", self.sleeps.append)
        p.start()
        self.addCleanup(p.stop)

    def test_gemini_parse_header_and_schema(self):
        seen = {}

        def h(req):
            seen["key"], seen["url"], seen["body"] = req.headers.get("x-goog-api-key"), str(req.url), json.loads(req.content)
            return gem_ok()
        g, _ = make(h)
        r = g.classify(LEAD)
        self.assertEqual(seen["key"], KEY)
        self.assertNotIn(KEY, seen["url"])
        self.assertIn("gemini-2.5-flash-lite:generateContent", seen["url"])
        gc = seen["body"]["generationConfig"]
        self.assertEqual(gc["responseMimeType"], "application/json")
        self.assertIn("responseSchema", gc)
        self.assertEqual(r["category"], "beauty_skincare")
        self.assertEqual(r["fit_score"], 88)
        self.assertEqual(len(r["one_line_summary"]), 160)

    def test_normalize_bad_values(self):
        r = ai.normalize({"category": "weird", "fit_score": 250, "is_consumer_brand": "true"})
        self.assertEqual((r["category"], r["fit_score"], r["is_consumer_brand"]), ("other", 100, True))

    def test_model_fallback_on_404(self):
        urls = []

        def h(req):
            urls.append(str(req.url))
            return httpx.Response(404, json={"error": {"message": "not found"}}) if len(urls) == 1 else gem_ok()
        g, _ = make(h)
        g.classify(LEAD)
        self.assertIn("gemini-2.0-flash-lite", urls[1])

    def test_429_backoff_uses_retry_delay(self):
        n = []

        def h(req):
            n.append(1)
            if len(n) == 1:
                return httpx.Response(429, json={"error": {"details": [
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "34s"}]}})
            return gem_ok()
        g, _ = make(h)
        self.assertEqual(g.classify(LEAD)["fit_score"], 88)
        self.assertEqual(len(n), 2)
        self.assertTrue(any(34 <= s <= 36 for s in self.sleeps))

    def test_429_gives_up(self):
        g, _ = make(lambda req: httpx.Response(429, json={"error": {"message": "slow down"}}))
        with self.assertRaises(ai.AIError):
            g.classify(LEAD)

    def test_daily_429_is_quota(self):
        body = {"error": {"details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}
        g, _ = make(lambda req: httpx.Response(429, json=body))
        with self.assertRaises(ai.QuotaExhausted):
            g.classify(LEAD)

    def test_daily_cap_client_side(self):
        g, c = make(lambda req: gem_ok(), per_day=2)
        g.classify(LEAD)
        g.classify(LEAD)
        with self.assertRaises(ai.QuotaExhausted):
            g.classify(LEAD)
        self.assertEqual(ai.used_today(c, "gemini"), 2)
        self.assertEqual(g.limiter.remaining_today(), 0)

    def test_per_minute_limiter_sleeps(self):
        clock = [0.0]

        def fake_sleep(sec):
            self.sleeps.append(sec)
            clock[0] += sec
        with mock.patch.object(ai, "_monotonic", lambda: clock[0]), mock.patch.object(ai, "_sleep", fake_sleep):
            g, _ = make(lambda req: gem_ok(), per_min=2)
            g.classify(LEAD)
            g.classify(LEAD)
            g.classify(LEAD)
        self.assertTrue(self.sleeps and self.sleeps[0] >= 59)

    def test_auth_error_does_not_leak_key(self):
        g, _ = make(lambda req: httpx.Response(403, text=f"bad key {KEY}"))
        with self.assertRaises(ai.AuthError) as cm:
            g.classify(LEAD)
        self.assertNotIn(KEY, str(cm.exception))

    def test_mask(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "customsecretvalue99"}):
            self.assertNotIn("customsecretvalue99", ai.mask("err customsecretvalue99 here"))
        self.assertNotIn(KEY, ai.mask(f"url?key={KEY}&x=1"))
        self.assertNotIn("sk-ant-abcdefghijk123", ai.mask("sk-ant-abcdefghijk123"))

    def test_status_has_no_key(self):
        env = {"GEMINI_API_KEY": KEY, "AI_PROVIDER": "gemini"}
        st = ai.status(conn(), env=env)
        self.assertEqual(st["provider"], "gemini")
        self.assertNotIn(KEY, json.dumps(st))
        self.assertIn("Gemini (free tier)", st["text"])
        self.assertFalse(ai.status(conn(), env={})["enabled"])

    def test_ollama_parse(self):
        def h(req):
            return httpx.Response(200, json={"message": {"content": "<think>x</think>" + json.dumps(GOOD)}})
        o = ai.Ollama(client=httpx.Client(transport=httpx.MockTransport(h)))
        self.assertEqual(o.classify(LEAD)["category"], "beauty_skincare")


if __name__ == "__main__":
    unittest.main()
