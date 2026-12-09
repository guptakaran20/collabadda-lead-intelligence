import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from leadagent import campaigns as cp, creators as cr, db
from leadagent.web import campaigns_api, creators_api

CH_ID = "UC" + "a" * 22
UPLOADS = "UU" + "a" * 22


class FakeHttp:
    """Records calls; answers YouTube + Instagram endpoints. Never touches the network."""

    def __init__(self, yt_status=200, ig_status=200, ig_error=None):
        self.calls, self.yt_status, self.ig_status, self.ig_error = [], yt_status, ig_status, ig_error

    def __call__(self, url, params):
        self.calls.append((url, dict(params)))
        if "googleapis.com/youtube" in url:
            if self.yt_status != 200:
                return cr.Resp(self.yt_status, {"error": {"message": "quota", "errors": [{"reason": "quotaExceeded"}]}})
            if url.endswith("/channels"):
                return cr.Resp(200, {"items": [{"id": CH_ID, "snippet": {"title": "Tech Guru"},
                                                "statistics": {"subscriberCount": "250000"},
                                                "contentDetails": {"relatedPlaylists": {"uploads": UPLOADS}}}]})
            if url.endswith("/playlistItems"):
                return cr.Resp(200, {"items": [{"contentDetails": {"videoId": "v1"}}, {"contentDetails": {"videoId": "v2"}}]})
            if url.endswith("/videos"):
                return cr.Resp(200, {"items": [{"statistics": {"viewCount": "10000", "likeCount": "500", "commentCount": "50"}},
                                               {"statistics": {"viewCount": "20000", "likeCount": "1500", "commentCount": "150"}}]})
        if "graph.facebook.com" in url:
            if self.ig_status != 200:
                return cr.Resp(self.ig_status, {"error": self.ig_error or {"code": 190, "message": "bad token"}})
            return cr.Resp(200, {"business_discovery": {"username": "x", "name": "Glow Girl", "followers_count": 50000,
                                                        "media": {"data": [{"like_count": 1000, "comments_count": 100},
                                                                           {"like_count": 2000, "comments_count": 200},
                                                                           {"comments_count": 5}]}}})
        raise AssertionError("unexpected url " + url)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "t.db")
        self._env = mock.patch.dict(os.environ, {"LEADAGENT_DB": self.path}, clear=False)
        self._env.start()
        for k in ("YOUTUBE_API_KEY", "IG_USER_ID", "IG_ACCESS_TOKEN", "YOUTUBE_DAILY_UNIT_CAP", "GEMINI_API_KEY",
                  "ANTHROPIC_API_KEY", "AI_PROVIDER"):
            os.environ.pop(k, None)
        # never probe a local Ollama / any provider from tests
        self._ai = mock.patch("leadagent.ai.get_provider", return_value=(None, "no AI provider available"))
        self._ai.start()
        self.conn = db.connect(self.path)
        cp.ensure_schema(self.conn)

    def tearDown(self):
        self.conn.close()
        self._ai.stop()
        self._env.stop()
        self.tmp.cleanup()

    def mk(self, name="Riya", **kw):
        return cr.create(self.conn, {"name": name, **kw})


class TestCreators(Base):
    def test_tier_boundaries(self):
        for f, t in ((0, "nano"), (9999, "nano"), (10000, "micro"), (99999, "micro"), (100000, "mid"), (499999, "mid"),
                     (500000, "macro"), (999999, "macro"), (1000000, "mega"), (None, None)):
            self.assertEqual(cr.tier_for(f), t, f)

    def test_parse_numbers_and_handles(self):
        self.assertEqual(cr.parse_int("85.4K"), 85400)
        self.assertEqual(cr.parse_int("1.2M"), 1200000)
        self.assertEqual(cr.parse_int("₹12,500"), 12500)
        self.assertEqual(cr.parse_int("2 lakh"), 200000)
        self.assertIsNone(cr.parse_int("abc"))
        self.assertEqual(cr.norm_ig_handle("https://www.instagram.com/Glow.Girl/?hl=en"), "glow.girl")
        self.assertEqual(cr.norm_ig_handle("@Glow_Girl"), "glow_girl")
        self.assertEqual(cr.norm_yt("https://youtube.com/channel/" + CH_ID), (CH_ID, None))
        self.assertEqual(cr.norm_yt("@TechGuru"), (None, "@TechGuru"))

    def test_create_derives_tier_er_and_unique(self):
        cid = self.mk("Glow", instagram_handle="@glow", followers_ig="50K", avg_likes=1500, avg_comments=500, niche="Beauty, Fashion")
        c = cr.get(self.conn, cid)
        self.assertEqual((c["tier"], c["followers"], c["engagement_rate"]), ("micro", 50000, 4.0))
        self.assertEqual(c["niche"], "beauty,fashion")
        with self.assertRaises(cr.Duplicate):
            self.mk("Glow 2", instagram_handle="glow")
        self.mk("NoHandle")  # NULL handles do not collide
        self.mk("NoHandle2")

    def test_update_recomputes(self):
        cid = self.mk("A", instagram_handle="a", followers_ig=200000, avg_likes=2000, avg_comments=0)
        self.assertEqual(cr.get(self.conn, cid)["tier"], "mid")
        c = cr.update(self.conn, cid, {"followers_ig": 1500000, "avg_likes": 15000, "avg_comments": 0})
        self.assertEqual((c["tier"], c["engagement_rate"]), ("mega", 1.0))
        c = cr.update(self.conn, cid, {"engagement_rate": 7.5, "status": "active"})
        self.assertEqual((c["engagement_rate"], c["status"]), (7.5, "active"))
        with self.assertRaises(cr.CreatorError):
            cr.update(self.conn, cid, {"status": "bogus"})

    def test_quality_flags(self):
        base = {"followers": 200000, "tier": "mid", "email": "a@b.co", "rate_reel": 5000, "stats_updated_at": db.now()}
        self.assertEqual(cr.quality_flags({**base, "engagement_rate": 2.5, "avg_views": 60000}), [])
        self.assertIn("low_engagement", cr.quality_flags({**base, "engagement_rate": 0.2}))
        self.assertIn("engagement_unusually_high", cr.quality_flags({**base, "engagement_rate": 20}))
        self.assertIn("views_far_below_followers", cr.quality_flags({**base, "engagement_rate": 2, "avg_views": 1000}))
        self.assertIn("views_far_above_followers", cr.quality_flags({**base, "engagement_rate": 2, "avg_views": 900000}))
        f = cr.quality_flags({"followers": 20000, "tier": "micro"})
        self.assertIn("no_contact", f)
        self.assertIn("no_rates", f)
        old = cr.quality_flags({**base, "stats_updated_at": "2020-01-01T00:00:00+00:00"}, now=datetime.now(timezone.utc))
        self.assertIn("stale_stats", old)

    def test_csv_import_mapping_and_dedupe(self):
        csv_text = ("Creator Name,Instagram,Followers,Engagement Rate,Category,City,Language,Email,Reel Rate,Mystery\n"
                    "Glow Girl,https://instagram.com/glowgirl,50K,3.2%,\"Beauty, Skincare\",Mumbai,Hindi; English,glow@x.com,15000,zzz\n"
                    "Fit Dev,@fitdev,1.2M,,fitness,Delhi,Hindi,,₹80000,\n"
                    ",,,,,,,,,\n"
                    "No Handle,,,,,,,,,\n")
        r = cr.import_csv(self.conn, csv_text)
        self.assertEqual((r["created"], r["merged"]), (3, 0))
        self.assertIn("Mystery", r["ignored_columns"])
        g = cr.search(self.conn, {"q": "glow"})["rows"][0]
        self.assertEqual((g["instagram_handle"], g["followers_ig"], g["engagement_rate"], g["rate_reel"], g["tier"]),
                         ("glowgirl", 50000, 3.2, 15000, "micro"))
        self.assertEqual(g["niche"], "beauty,skincare")
        self.assertEqual(g["languages"], "hindi,english")
        # re-import: same handles merge (fill blanks only, never overwrite), no new rows
        r2 = cr.import_csv(self.conn, "name,instagram,followers,email,niche,city\n"
                                      "Glow G,glowgirl,999,new@x.com,makeup,Pune\n"
                                      "Fit Dev,fitdev,1,fit@x.com,,\n")
        self.assertEqual((r2["created"], r2["merged"]), (0, 2))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM creators").fetchone()[0], 3)
        g = cr.search(self.conn, {"q": "glowgirl"})["rows"][0]
        self.assertEqual((g["name"], g["followers_ig"], g["email"], g["city"]), ("Glow Girl", 50000, "glow@x.com", "Mumbai"))
        self.assertEqual(g["niche"], "beauty,skincare,makeup")
        fit = cr.search(self.conn, {"q": "fitdev"})["rows"][0]
        self.assertEqual(fit["email"], "fit@x.com")

    def test_csv_import_rejects_bad_files(self):
        with self.assertRaises(cr.CreatorError):
            cr.import_csv(self.conn, "foo,bar\n1,2\n")
        with self.assertRaises(cr.CreatorError):
            cr.import_csv(self.conn, "")
        with self.assertRaises(cr.CreatorError):
            cr.check_upload_bytes(b"a" * (cr.MAX_IMPORT_BYTES + 1))
        with self.assertRaises(cr.CreatorError):
            cr.check_upload_bytes(b"a,b\x00")
        with self.assertRaises(cr.CreatorError):
            cr.check_upload_bytes(b"\xff\xfe\x00bad")

    def test_youtube_only_row_puts_followers_on_youtube(self):
        cr.import_csv(self.conn, "name,youtube,followers\nTG,@techguru,300K\n")
        c = cr.search(self.conn, {"q": "techguru"})["rows"][0]
        self.assertEqual((c["primary_platform"], c["followers_yt"], c["followers_ig"], c["tier"]), ("youtube", 300000, None, "mid"))

    def test_export_neutralises_formulas(self):
        self.mk("=HYPERLINK(\"http://x\")", instagram_handle="evil", notes="@cmd")
        out = cr.export_csv(self.conn)
        self.assertIn("'=HYPERLINK", out)
        self.assertIn("'@cmd", out)

    def test_youtube_refresh_parses_and_counts_quota(self):
        cid = self.mk("TG", youtube_handle="@techguru", primary_platform="youtube")
        http = FakeHttp()
        env = {"YOUTUBE_API_KEY": "KEY123"}
        fields = cr.refresh_youtube(self.conn, cid, http=http, env=env)
        self.assertEqual(fields["followers_yt"], 250000)
        self.assertEqual((fields["avg_views"], fields["avg_likes"], fields["avg_comments"]), (15000, 1000, 100))
        c = cr.get(self.conn, cid)
        self.assertEqual((c["tier"], c["engagement_rate"], c["youtube_channel_id"]), ("mid", 7.33, CH_ID))
        self.assertEqual(c["name"], "TG")  # existing name kept
        self.assertIsNotNone(c["stats_updated_at"])
        self.assertEqual(http.calls[0][1].get("forHandle"), "@techguru")
        self.assertEqual(cr.yt_quota(self.conn, env).used(), 3)
        # second refresh goes by channel id
        cr.refresh_youtube(self.conn, cid, http=http, env=env)
        self.assertEqual(http.calls[3][1].get("id"), CH_ID)
        self.assertEqual(cr.yt_quota(self.conn, env).used(), 6)

    def test_youtube_quota_cap_blocks_calls(self):
        cid = self.mk("TG", youtube_channel_id=CH_ID, primary_platform="youtube")
        http = FakeHttp()
        env = {"YOUTUBE_API_KEY": "K", "YOUTUBE_DAILY_UNIT_CAP": "4"}
        cr.refresh_youtube(self.conn, cid, http=http, env=env)  # 3 units
        n = len(http.calls)
        with self.assertRaises(cr.QuotaExceeded):
            cr.refresh_youtube(self.conn, cid, http=http, env=env)  # needs 3 more, only 1 left -> stops mid-way
        self.assertLessEqual(len(http.calls) - n, 1)
        self.assertEqual(cr.yt_quota(self.conn, env).remaining(), 0)
        self.assertEqual(cr.yt_quota(self.conn, {}).cap, 8000)  # default cap
        res = cr.refresh_stats(self.conn, [cid], http=http, env=env)
        self.assertEqual(res["results"][0]["status"], "quota")
        self.assertTrue(res["stopped"])

    def test_refresh_without_keys_is_clear(self):
        cid = self.mk("TG", youtube_handle="@tgchannel")
        r = cr.refresh_stats(self.conn, [cid], http=FakeHttp(), env={})
        self.assertFalse(r["configured"])
        self.assertIn("YOUTUBE_API_KEY", r["message"])
        with self.assertRaises(cr.ApiNotConfigured):
            cr.refresh_youtube(self.conn, cid, http=FakeHttp(), env={})

    def test_youtube_api_error_never_leaks_key(self):
        cid = self.mk("TG", youtube_channel_id=CH_ID)
        with self.assertRaises(cr.QuotaExceeded):
            cr.refresh_youtube(self.conn, cid, http=FakeHttp(yt_status=403), env={"YOUTUBE_API_KEY": "SECRETKEY"})

    def test_instagram_refresh(self):
        cid = self.mk("Glow", instagram_handle="glow")
        http = FakeHttp()
        env = {"IG_USER_ID": "123", "IG_ACCESS_TOKEN": "TOK"}
        cr.refresh_instagram(self.conn, cid, http=http, env=env)
        c = cr.get(self.conn, cid)
        self.assertEqual((c["followers_ig"], c["avg_likes"], c["avg_comments"], c["tier"]), (50000, 1500, 102, "micro"))
        self.assertEqual(c["engagement_rate"], round(100 * (1500 + 102) / 50000, 2))
        self.assertIn("business_discovery.username(glow)", http.calls[0][1]["fields"])
        with self.assertRaises(cr.ApiNotConfigured):
            cr.refresh_instagram(self.conn, cid, http=FakeHttp(ig_status=400), env=env)
        r = cr.refresh_stats(self.conn, [cid], http=FakeHttp(ig_status=400), env=env)
        self.assertEqual(r["results"][0]["status"], "auth")

    def test_search_filters_sort_facets(self):
        self.mk("A", instagram_handle="a", followers_ig=5000, niche="beauty", city="Mumbai", languages="hindi", engagement_rate=6,
                rate_reel=2000, avg_views=4000, status="active")
        self.mk("B", instagram_handle="b", followers_ig=60000, niche="beauty,fashion", city="Delhi", languages="english",
                engagement_rate=2, rate_reel=10000, avg_views=20000)
        self.mk("C", instagram_handle="c", followers_ig=2000000, niche="tech", city="Mumbai", languages="hindi,english",
                engagement_rate=1, rate_reel=500000, avg_views=400000)
        self.mk("D", youtube_handle="@dgame", primary_platform="youtube", followers_yt=120000, niche="gaming", status="blacklisted")
        s = lambda **p: [r["name"] for r in cr.search(self.conn, p)["rows"]]
        self.assertEqual(s(sort="followers"), ["C", "D", "B", "A"])
        self.assertEqual(s(niche="beauty", sort="followers"), ["B", "A"])
        self.assertEqual(s(niche="fashion"), ["B"])
        self.assertEqual(s(tier="nano,micro", sort="name", order="asc"), ["A", "B"])
        self.assertEqual(s(city="mumbai", sort="followers"), ["C", "A"])
        self.assertEqual(s(language="english", sort="followers"), ["C", "B"])
        self.assertEqual(s(platform="youtube"), ["D"])
        self.assertEqual(s(min_followers="50000", max_followers="500000", sort="name", order="asc"), ["B", "D"])
        self.assertEqual(s(min_er="2", sort="name", order="asc"), ["A", "B"])
        self.assertEqual(s(max_rate="10000", sort="name", order="asc"), ["A", "B"])
        self.assertEqual(s(status="blacklisted"), ["D"])
        self.assertEqual(s(q="fashion"), ["B"])
        self.assertEqual(s(sort="er"), ["A", "B", "C", "D"])
        self.assertEqual(s(sort="rate")[:2], ["A", "B"])
        self.assertEqual(s(sort="cpv")[:3], ["B", "A", "C"])  # 0.5, 0.5, 1.25 (ties by id desc)
        res = cr.search(self.conn, {"per_page": "2", "page": "2", "sort": "followers"})
        self.assertEqual((res["total"], res["pages"], [r["name"] for r in res["rows"]]), (4, 2, ["B", "A"]))
        self.assertEqual(res["facets"]["niches"]["beauty"], 2)
        self.assertEqual(res["facets"]["tiers"]["mega"], 1)
        self.assertEqual(cr.search(self.conn, {"q": "50%'; DROP TABLE creators;--"})["total"], 0)  # injection-safe
        self.assertEqual(cr.get(self.conn, 1)["cpv_estimate"], 0.5)


class TestApi(Base):
    def setUp(self):
        super().setUp()
        app = FastAPI()
        app.include_router(creators_api.router, prefix="/api")
        app.include_router(campaigns_api.router, prefix="/api")
        self.c = TestClient(app)

    def test_creator_endpoints(self):
        r = self.c.post("/api/creators", json={"name": "Glow", "instagram_handle": "glow", "followers_ig": 1000})
        self.assertEqual(r.status_code, 200)
        cid = r.json()["id"]
        self.assertEqual(self.c.post("/api/creators", json={"name": "Dup", "instagram_handle": "@glow"}).status_code, 409)
        self.assertEqual(self.c.post("/api/creators", json={"name": "Bad", "instagram_handle": "!!"}).status_code, 400)
        self.assertEqual(self.c.get("/api/creators?q=glow").json()["total"], 1)
        self.assertEqual(self.c.patch(f"/api/creators/{cid}", json={"city": "Pune"}).json()["city"], "Pune")
        self.assertEqual(self.c.get("/api/creators/9999").status_code, 404)
        self.assertIn("YOUTUBE_API_KEY", self.c.post("/api/creators/refresh", json={"ids": [cid]}).json()["message"])
        self.assertEqual(self.c.post("/api/creators/refresh", json={"ids": "x"}).status_code, 400)
        self.assertEqual(self.c.post("/api/creators/bulk", json={"ids": [cid], "status": "active"}).json(), {"updated": 1})
        self.assertIn("text/csv", self.c.get("/api/creators/export.csv").headers["content-type"])
        self.assertEqual(self.c.get("/api/creators/export.csv?status=prospect").text.count("\n"), 1)

    def test_import_upload_hardening(self):
        ok = self.c.post("/api/creators/import", files={"file": ("c.csv", b"name,instagram\nA,aa\nB,bb\n", "text/csv")})
        self.assertEqual(ok.json()["created"], 2)
        self.assertEqual(self.c.post("/api/creators/import", files={"file": ("c.exe", b"name\nx", "text/csv")}).status_code, 400)
        self.assertEqual(self.c.post("/api/creators/import", files={"file": ("c.csv", b"a\x00b", "text/csv")}).status_code, 400)
        big = b"name\n" + b"x" * (cr.MAX_IMPORT_BYTES + 10)
        self.assertEqual(self.c.post("/api/creators/import", files={"file": ("c.csv", big, "text/csv")}).status_code, 413)
        self.assertEqual(self.c.post("/api/creators/import", json={}).status_code, 400)

    def test_campaign_endpoints(self):
        lead, _ = db.upsert_lead(self.conn, "mcaffeine.com", "t", "t", name="mCaffeine")
        self.conn.commit()
        self.assertEqual(self.c.get("/api/campaigns/brands?q=caff").json()["brands"][0]["id"], lead)
        r = self.c.post("/api/campaigns", json={"name": "Summer", "lead_id": lead, "objective": "awareness", "budget": 100000,
                                                "start_date": "2026-05-01", "end_date": "2026-05-30"})
        self.assertEqual(r.status_code, 200, r.text)
        cid = r.json()["id"]
        self.assertEqual(r.json()["brand"]["name"], "mCaffeine")
        self.assertEqual(self.c.post("/api/campaigns", json={"name": "X", "lead_id": 999}).status_code, 400)
        self.assertEqual(self.c.post("/api/campaigns", json={"name": "X", "objective": "zzz"}).status_code, 400)
        self.assertEqual(self.c.post("/api/campaigns", json={"name": "X", "start_date": "05/01"}).status_code, 400)
        k = cr.create(self.conn, {"name": "Glow", "instagram_handle": "glow", "followers_ig": 50000})
        self.assertEqual(self.c.post(f"/api/campaigns/{cid}/creators", json={"ids": [k, k, 777]}).json()["added"], 1)
        p = self.c.patch(f"/api/campaigns/{cid}/creators/{k}", json={"stage": "confirmed", "agreed_fee": 10000})
        self.assertEqual(p.json()["stage"], "confirmed")
        self.assertEqual(self.c.patch(f"/api/campaigns/{cid}/creators/{k}", json={"post_url": "javascript:alert(1)"}).status_code, 400)
        self.assertEqual(self.c.patch(f"/api/campaigns/{cid}/creators/{k}", json={"stage": "nope"}).status_code, 400)
        self.assertEqual(self.c.patch(f"/api/campaigns/{cid}/creators/555", json={"stage": "live"}).status_code, 404)
        self.assertEqual(self.c.get(f"/api/campaigns/{cid}").json()["creators"][0]["creator_name"], "Glow")
        self.assertEqual(self.c.get(f"/api/campaigns/{cid}/report").json()["spend"], 10000)
        self.assertIn("TOTAL", self.c.get(f"/api/campaigns/{cid}/report.csv").text)
        cr.create(self.conn, {"name": "Other", "instagram_handle": "other"})
        s = self.c.post(f"/api/campaigns/{cid}/suggest", json={"ai": True}).json()
        self.assertFalse(s["ai_used"])
        self.assertIn("AI re-rank skipped", s["note"])
        pr = self.c.post(f"/api/campaigns/{cid}/proposal", json={}).json()
        self.assertFalse(pr["ai_used"])
        self.assertIn("Glow", pr["text"])
        self.assertEqual(self.c.post(f"/api/campaigns/{cid}/outreach", json={"creator_id": k}).status_code, 200)
        self.assertEqual(self.c.delete(f"/api/campaigns/{cid}").json(), {"deleted": 1})
        self.assertEqual(self.c.get(f"/api/campaigns/{cid}").status_code, 404)


class FakeAI:
    name = "fake"

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def generate(self, system, prompt, json_mode):
        self.calls.append((system, prompt, json_mode))
        return self.reply


class TestCampaigns(Base):
    def setUp(self):
        super().setUp()
        self.lead, _ = db.upsert_lead(self.conn, "glowco.in", "t", "t", name="GlowCo")
        self.conn.commit()
        self.camp = cp.create_campaign(self.conn, {"name": "Launch", "lead_id": self.lead, "budget": 100000,
                                                   "platforms": "instagram", "target_niches": "beauty,skincare",
                                                   "target_tiers": "micro,mid", "objective": "conversions"})
        self.a = self.mk("A", instagram_handle="a", followers_ig=50000, niche="beauty,skincare", engagement_rate=4,
                         rate_reel=10000, avg_views=30000, email="a@x.com")
        self.b = self.mk("B", instagram_handle="b", followers_ig=2000000, niche="tech", engagement_rate=0.1, rate_reel=900000)
        self.c = self.mk("C", instagram_handle="c", followers_ig=80000, niche="beauty", engagement_rate=3, rate_reel=20000,
                         email="c@x.com")
        self.d = self.mk("D", instagram_handle="d", followers_ig=60000, niche="beauty,skincare", status="blacklisted")

    def test_stage_moves_and_paid_date(self):
        cp.add_creators(self.conn, self.camp, [self.a])
        self.assertEqual(cp.list_campaign_creators(self.conn, self.camp)[0]["stage"], "shortlisted")
        for st in ("contacted", "negotiating", "confirmed"):
            self.assertEqual(cp.move_stage(self.conn, self.camp, self.a, st)["stage"], st)
        r = cp.move_stage(self.conn, self.camp, self.a, "paid")
        self.assertTrue(r["paid_at"])
        with self.assertRaises(cp.CampaignError):
            cp.move_stage(self.conn, self.camp, self.a, "flying")
        self.assertIsNone(cp.move_stage(self.conn, self.camp, self.b, "live"))
        self.assertEqual(cp.get_campaign(self.conn, self.camp)["stage_counts"]["paid"], 1)

    def test_add_remove_unique_blacklist(self):
        r = cp.add_creators(self.conn, self.camp, [self.a, self.a, self.d, 999])
        self.assertEqual((r["added"], r["blacklisted_skipped"], r["not_found"]), (1, 1, 1))
        self.assertEqual(cp.add_creators(self.conn, self.camp, [self.a])["already_in_campaign"], 1)
        self.assertEqual(cp.remove_creators(self.conn, self.camp, [self.a])["removed"], 1)
        with self.assertRaises(cp.CampaignError):
            cp.add_creators(self.conn, 999, [self.a])

    def test_report_math(self):
        cp.add_creators(self.conn, self.camp, [self.a, self.b, self.c], "confirmed")
        cp.update_campaign_creator(self.conn, self.camp, self.a, {"agreed_fee": 10000, "views": 40000, "likes": 1500, "comments": 300,
                                                                  "shares": 100, "saves": 100, "clicks": 800, "conversions": 20,
                                                                  "post_url": "https://instagram.com/p/x"})
        cp.update_campaign_creator(self.conn, self.camp, self.b, {"agreed_fee": 60000, "views": 60000, "likes": 1000, "comments": 0,
                                                                  "conversions": 0})
        cp.update_campaign_creator(self.conn, self.camp, self.c, {"agreed_fee": 20000, "stage": "negotiating"})  # not committed
        r = cp.report(self.conn, self.camp)
        self.assertEqual(r["spend"], 70000)  # a + b only
        self.assertEqual(r["budget_remaining"], 30000)
        self.assertEqual(r["budget_used_pct"], 70.0)
        self.assertEqual(r["totals"]["views"], 100000)
        self.assertEqual(r["totals"]["engagements"], 3000)  # a: 2000 + b: 1000
        self.assertEqual(r["er"], 3.0)           # 3000 / 100000
        self.assertEqual(r["cpv"], 0.7)          # 70000 / 100000
        self.assertEqual(r["cpe"], 23.33)        # 70000 / 3000
        self.assertEqual(r["cost_per_conversion"], 500.0)  # 10000 / 20 (spend of creators that converted)
        self.assertEqual(r["confirmed_creators"], 2)
        per = {x["creator_id"]: x for x in r["creators"]}
        self.assertEqual(per[self.a]["cpv"], 0.25)
        self.assertEqual(per[self.a]["er"], 5.0)
        self.assertEqual(per[self.b]["cpv"], 1.0)
        self.assertIsNone(per[self.c]["cpv"])    # negotiating: no cost counted
        self.assertEqual(r["best"]["lowest_cpv"][0], self.a)
        self.assertEqual(r["best"]["most_views"][0], self.b)
        out = cp.report_csv(self.conn, self.camp)
        self.assertIn("TOTAL", out)
        self.assertIn("A,a,instagram", out)

    def test_report_empty_is_safe(self):
        r = cp.report(self.conn, self.camp)
        self.assertEqual((r["spend"], r["cpv"], r["cpe"], r["er"]), (0, None, None, None))
        self.assertIsNone(cp.report(self.conn, 999))

    def test_formatting(self):
        self.assertEqual(cp.fmt_inr(1250000), "₹12,50,000")
        self.assertEqual(cp.fmt_inr(999), "₹999")
        self.assertEqual(cp.fmt_inr(12345), "₹12,345")
        self.assertEqual(cp.fmt_compact(1234567), "1.2M")
        self.assertEqual(cp.fmt_compact(85400), "85.4K")

    def test_suggest_ranking_without_ai(self):
        out = cp.suggest(self.conn, self.camp, limit=10)
        names = [s["name"] for s in out["suggestions"]]
        self.assertFalse(out["ai_used"])
        self.assertEqual(names[0], "A")                 # niche + tier + ER + budget all fit
        self.assertEqual(names[1], "C")                 # beauty only, still fits
        self.assertEqual(names[-1], "B")                # wrong niche/tier, awful ER, huge fee
        self.assertNotIn("D", names)                    # blacklisted never suggested
        self.assertTrue(out["suggestions"][0]["reasons"])
        cp.add_creators(self.conn, self.camp, [self.a])
        self.assertNotIn("A", [s["name"] for s in cp.suggest(self.conn, self.camp)["suggestions"]])

    def test_suggest_ai_rerank_and_failures(self):
        fake = FakeAI('{"ranked":[{"id": %d, "reason":"audience match"},{"id": 99999, "reason":"ghost"}]}' % self.c)
        out = cp.suggest(self.conn, self.camp, use_ai=True, provider=fake)
        self.assertTrue(out["ai_used"])
        self.assertEqual(out["suggestions"][0]["name"], "C")
        self.assertEqual(out["suggestions"][0]["ai_reason"], "audience match")
        self.assertEqual(len(out["suggestions"]), 3)    # unranked ones appended, ghost ignored
        bad = cp.suggest(self.conn, self.camp, use_ai=True, provider=FakeAI("not json"))
        self.assertFalse(bad["ai_used"])
        self.assertEqual(bad["suggestions"][0]["name"], "A")
        self.assertIn("AI re-rank skipped", bad["note"])

    def test_no_ai_key_is_graceful(self):
        cp.add_creators(self.conn, self.camp, [self.a], "shortlisted")
        p = cp.draft_proposal(self.conn, self.camp)
        self.assertFalse(p["ai_used"])
        self.assertIn("GlowCo", p["text"])
        self.assertIn("50K followers", p["text"])
        self.assertIn("₹1,00,000", p["text"])
        self.assertIn("₹10,000", p["text"])
        self.assertEqual(p["estimated_reach"], 30000)
        self.assertAlmostEqual(p["estimated_cpv"], 0.33, places=2)
        o = cp.draft_outreach(self.conn, self.camp, self.a)
        self.assertFalse(o["ai_used"])
        self.assertIn("beauty", o["text"])
        self.assertIn("GlowCo", o["text"])
        self.assertLessEqual(len(o["text"]), 700)

    def test_ai_text_used_and_outreach_capped(self):
        cp.add_creators(self.conn, self.camp, [self.a])
        fake = FakeAI("Hi A! " + "word " * 400)
        o = cp.draft_outreach(self.conn, self.camp, self.a, provider=fake)
        self.assertTrue(o["ai_used"])
        self.assertLessEqual(len(o["text"]), 700)
        self.assertIn("GlowCo", fake.calls[0][1])
        p = cp.draft_proposal(self.conn, self.camp, provider=FakeAI("Dear GlowCo team, " + "great plan " * 30))
        self.assertTrue(p["ai_used"])

        class Boom:
            name = "fake"

            def generate(self, *a):
                raise cp.ai.QuotaExhausted("daily cap of 450 requests reached")
        o = cp.draft_outreach(self.conn, self.camp, self.a, provider=Boom())
        self.assertFalse(o["ai_used"])
        self.assertIn("daily cap", o["note"])


if __name__ == "__main__":
    unittest.main()
