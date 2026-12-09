import os
import tempfile
import unittest
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from leadagent import creator_discovery as cd, creators as cr, db
from leadagent.web import creators_api

A, B, C, D = ("UC" + x * 22 for x in "abcd")
ENV = {"YOUTUBE_API_KEY": "K"}


class FakeYT:
    """Answers search.list + channels.list. Never touches the network."""

    def __init__(self):
        self.calls = []

    def __call__(self, url, params):
        self.calls.append((url, dict(params)))
        if url.endswith("/search"):
            return cr.Resp(200, {"items": [{"id": {"channelId": x}} for x in (A, B, C, D)]})
        if url.endswith("/channels"):
            def ch(i, title, subs, hidden=False, handle=None):
                return {"id": i, "snippet": {"title": title, "customUrl": handle, "description": "d" * 300, "country": "IN",
                                             "thumbnails": {"default": {"url": "https://yt3.ggpht.com/x"}}},
                        "statistics": {"subscriberCount": str(subs), "hiddenSubscriberCount": hidden,
                                       "viewCount": "1000000", "videoCount": "100"}}
            return cr.Resp(200, {"items": [ch(A, "Big", 500000, handle="@big"), ch(B, "Small", 2000, handle="@small"),
                                           ch(C, "Hidden", 0, hidden=True), ch(D, "Mid", 90000, handle="@mid")]})
        raise AssertionError(url)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "t.db")
        self._env = mock.patch.dict(os.environ, {"LEADAGENT_DB": self.path}, clear=False)
        self._env.start()
        for k in ("YOUTUBE_API_KEY", "YOUTUBE_DAILY_UNIT_CAP"):
            os.environ.pop(k, None)
        self.conn = db.connect(self.path)
        cr.ensure_schema(self.conn)

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        self.tmp.cleanup()


class TestSearch(Base):
    def test_missing_key(self):
        with self.assertRaises(cr.ApiNotConfigured) as ctx:
            cd.search_youtube(self.conn, "skincare", http=FakeYT(), env={})
        self.assertIn(".env", str(ctx.exception))

    def test_units_and_fields(self):
        http = FakeYT()
        r = cd.search_youtube(self.conn, "skincare reviews", language="hi", http=http, env=ENV)
        self.assertEqual(len(http.calls), 2)  # one search + ONE batched channels call
        self.assertEqual(http.calls[0][1]["regionCode"], "IN")
        self.assertEqual(http.calls[0][1]["relevanceLanguage"], "hi")
        self.assertEqual(http.calls[1][1]["id"], ",".join((A, B, C, D)))
        self.assertEqual(cr.yt_quota(self.conn, ENV).used(), 101)
        self.assertEqual(r["units_spent"], 101)
        self.assertEqual(r["units_remaining"], 8000 - 101)
        big = next(c for c in r["candidates"] if c["channel_id"] == A)
        self.assertEqual((big["subscribers"], big["avg_views"], big["handle"], big["country"]), (500000, 10000, "@big", "IN"))
        self.assertEqual(len(big["description"]), 200)
        hid = next(c for c in r["candidates"] if c["channel_id"] == C)
        self.assertIsNone(hid["subscribers"])

    def test_min_subscribers_keeps_hidden(self):
        r = cd.search_youtube(self.conn, "x", min_subscribers=50000, http=FakeYT(), env=ENV)
        ids = {c["channel_id"] for c in r["candidates"]}
        self.assertEqual(ids, {A, C, D})

    def test_quota_refusal_before_calling(self):
        http = FakeYT()
        env = {**ENV, "YOUTUBE_DAILY_UNIT_CAP": "150"}
        cd.search_youtube(self.conn, "x", http=http, env=env)
        n = len(http.calls)
        with self.assertRaises(cr.QuotaExceeded):
            cd.search_youtube(self.conn, "x", http=http, env=env)
        self.assertEqual(len(http.calls), n)
        self.assertEqual(cr.yt_quota(self.conn, env).used(), 101)

    def test_duplicate_marking(self):
        cid = cr.create(self.conn, {"name": "Big", "youtube_channel_id": A})
        hid = cr.create(self.conn, {"name": "Mid", "youtube_handle": "@MID"})
        r = {c["channel_id"]: c for c in cd.search_youtube(self.conn, "x", http=FakeYT(), env=ENV)["candidates"]}
        self.assertEqual(r[A]["existing_creator_id"], cid)
        self.assertEqual(r[D]["existing_creator_id"], hid)
        self.assertIsNone(r[B]["existing_creator_id"])

    def test_empty_query(self):
        with self.assertRaises(cr.CreatorError):
            cd.search_youtube(self.conn, "  ", http=FakeYT(), env=ENV)


class TestAdd(Base):
    def cands(self):
        return cd.search_youtube(self.conn, "x", http=FakeYT(), env=ENV)["candidates"]

    def test_add_skips_duplicates(self):
        cr.create(self.conn, {"name": "Big", "youtube_channel_id": A})
        res = cd.add_candidates(self.conn, self.cands(), niche="beauty")
        self.assertEqual((res["added"], res["skipped"]), (3, 1))
        row = self.conn.execute("SELECT * FROM creators WHERE youtube_channel_id=?", (B,)).fetchone()
        self.assertEqual((row["primary_platform"], row["followers_yt"], row["niche"], row["source"], row["youtube_handle"]),
                         ("youtube", 2000, "beauty", "youtube_search", "@small"))
        again = cd.add_candidates(self.conn, self.cands())
        self.assertEqual((again["added"], again["skipped"]), (0, 4))

    def test_bad_input(self):
        with self.assertRaises(cr.CreatorError):
            cd.add_candidates(self.conn, [])
        res = cd.add_candidates(self.conn, [{"channel_id": "nope"}, "x"])
        self.assertEqual((res["added"], res["skipped"]), (0, 1))


class TestApi(Base):
    def setUp(self):
        super().setUp()
        app = FastAPI()
        app.include_router(creators_api.router, prefix="/api")
        self.c = TestClient(app, headers={"X-Requested-With": "leadagent"})
        self.http = FakeYT()
        self._p = mock.patch.object(cr, "default_http", self.http)
        self._p.start()

    def tearDown(self):
        self._p.stop()
        super().tearDown()

    def test_no_key(self):
        r = self.c.post("/api/creators/discover/youtube", json={"query": "skincare"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("YOUTUBE_API_KEY", r.json()["detail"])
        self.assertEqual(self.http.calls, [])

    def test_discover_and_add(self):
        with mock.patch.dict(os.environ, ENV):
            r = self.c.post("/api/creators/discover/youtube", json={"query": "skincare", "min_subscribers": 50000})
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(len(d["candidates"]), 3)
        self.assertEqual(d["units_spent"], 101)
        r = self.c.post("/api/creators/discover/add", json={"candidates": d["candidates"], "niche": "beauty"})
        self.assertEqual((r.json()["added"], r.json()["skipped"]), (3, 0))
        self.assertEqual(self.c.get("/api/creators?q=Big").json()["total"], 1)
        r = self.c.post("/api/creators/discover/add", json={"candidates": d["candidates"]})
        self.assertEqual((r.json()["added"], r.json()["skipped"]), (0, 3))
        self.assertEqual(self.c.post("/api/creators/discover/add", json={"candidates": []}).status_code, 400)

    def test_quota_429(self):
        with mock.patch.dict(os.environ, {**ENV, "YOUTUBE_DAILY_UNIT_CAP": "50"}):
            r = self.c.post("/api/creators/discover/youtube", json={"query": "x"})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(self.http.calls, [])


if __name__ == "__main__":
    unittest.main()
