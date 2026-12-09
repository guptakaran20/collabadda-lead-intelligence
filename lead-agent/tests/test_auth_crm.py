import os
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

from fastapi.testclient import TestClient

from leadagent import auth, crm, db
from leadagent.web.app import app

H = {"X-Requested-With": "leadagent"}
PW = "correct-horse-battery"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "t.db")
        self._env = mock.patch.dict(os.environ, {"LEADAGENT_DB": self.path}, clear=False)
        self._env.start()
        self.conn = db.connect(self.path)
        self.ids = []
        for dom, name, score in [("glow.in", "Glow", 80), ("snack.in", "Snack Co", 40), ("wear.in", "Wear", 60)]:
            lid, _ = db.upsert_lead(self.conn, dom, name=name)
            self.conn.execute("UPDATE leads SET score=? WHERE id=?", (score, lid))
            self.ids.append(lid)
        self.conn.commit()
        self.client = TestClient(app, headers=H)

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        self.tmp.cleanup()

    def setup_admin(self, client=None):
        c = client or self.client
        r = c.post("/api/auth/setup", json={"email": "Boss@Collabadda.in", "name": "Boss", "password": PW})
        self.assertEqual(r.status_code, 200, r.text)
        return r


class Hashing(unittest.TestCase):
    def test_format_and_verify(self):
        h = auth.hash_password("a-long-enough-pass")
        parts = h.split("$")
        self.assertEqual(parts[:4], ["scrypt", str(2 ** 14), "8", "1"])
        self.assertEqual(len(parts), 6)
        self.assertTrue(auth.verify_password("a-long-enough-pass", h))
        self.assertFalse(auth.verify_password("a-long-enough-pasX", h))
        self.assertNotEqual(h, auth.hash_password("a-long-enough-pass"))  # random salt

    def test_garbage_hash_never_verifies(self):
        for bad in ("", "x", "scrypt$1$2", "md5$1$1$1$AA==$AA==", "scrypt$99999999$8$1$AA==$AA=="):
            self.assertFalse(auth.verify_password("whatever", bad))

    def test_min_length(self):
        with self.assertRaises(auth.AuthError):
            auth.check_password_rules("short")


class AuthFlow(Base):
    def test_open_mode_until_first_user(self):
        me = self.client.get("/api/auth/me").json()
        self.assertEqual((me["auth_enabled"], me["setup_needed"]), (False, True))
        self.assertEqual(self.client.get("/api/crm/board").status_code, 200)  # no login needed
        self.assertEqual(self.client.get("/api/leads").status_code, 200)

    def test_setup_once_and_validation(self):
        r = self.client.post("/api/auth/setup", json={"email": "a@b.in", "name": "A", "password": "short"})
        self.assertEqual(r.status_code, 400)
        r = self.setup_admin()
        self.assertIn("la_session", r.cookies)
        self.assertIn("httponly", r.headers["set-cookie"].lower())
        self.assertIn("samesite=lax", r.headers["set-cookie"].lower())
        self.assertNotIn("secure", r.headers["set-cookie"].lower())
        other = TestClient(app, headers=H)
        r2 = other.post("/api/auth/setup", json={"email": "x@y.in", "name": "X", "password": PW})
        self.assertEqual(r2.status_code, 409)
        me = self.client.get("/api/auth/me").json()
        self.assertTrue(me["auth_enabled"])
        self.assertEqual(me["user"]["email"], "boss@collabadda.in")
        self.assertEqual(me["user"]["role"], "admin")
        self.assertNotIn("password_hash", me["user"])

    def test_secure_cookie_on_https(self):
        r = self.client.post("/api/auth/setup", json={"email": "a@b.in", "name": "A", "password": PW},
                             headers={"X-Forwarded-Proto": "https"})
        self.assertIn("secure", r.headers["set-cookie"].lower())

    def test_only_token_hash_stored(self):
        r = self.setup_admin()
        token = r.cookies["la_session"]
        rows = self.conn.execute("SELECT token_hash FROM sessions").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertNotEqual(rows[0][0], token)
        self.assertEqual(rows[0][0], auth.hash_token(token))

    def test_401_when_users_exist(self):
        self.setup_admin()
        anon = TestClient(app, headers=H)
        self.assertEqual(anon.get("/api/leads").status_code, 401)
        self.assertEqual(anon.get("/api/crm/board").status_code, 401)
        self.assertEqual(anon.get("/leads").status_code, 401)  # legacy HTML pages too
        self.assertEqual(anon.get("/api/auth/me").status_code, 200)
        self.assertEqual(anon.get("/api/health").status_code, 200)
        self.assertNotEqual(anon.post("/api/webhooks/anything", json={}).status_code, 401)
        self.assertEqual(self.client.get("/api/leads").status_code, 200)

    def test_login_logout(self):
        self.setup_admin()
        c = TestClient(app, headers=H)
        self.assertEqual(c.post("/api/auth/login", json={"email": "boss@collabadda.in", "password": "nope-nope-nope"}).status_code, 401)
        r = c.post("/api/auth/login", json={"email": "BOSS@collabadda.in", "password": PW})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(c.get("/api/leads").status_code, 200)
        self.assertEqual(c.post("/api/auth/logout").status_code, 200)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sessions WHERE user_id=1").fetchone()[0], 1)  # only setup session left
        c.cookies.set("la_session", r.cookies["la_session"])  # replaying the logged-out token must fail
        self.assertEqual(c.get("/api/leads").status_code, 401)

    def test_csrf_guard_still_applies(self):
        self.setup_admin()
        bare = TestClient(app)
        self.assertEqual(bare.post("/api/auth/login", json={"email": "a", "password": "b"}).status_code, 403)

    def test_throttle(self):
        self.setup_admin()
        c = TestClient(app, headers=H)
        for _ in range(5):
            self.assertEqual(c.post("/api/auth/login", json={"email": "boss@collabadda.in", "password": "wrong-wrong-1"}).status_code, 401)
        r = c.post("/api/auth/login", json={"email": "boss@collabadda.in", "password": PW})
        self.assertEqual(r.status_code, 429)  # even the right password is refused while throttled
        self.conn.execute("UPDATE login_attempts SET at=at-1000")
        self.conn.commit()
        self.assertEqual(c.post("/api/auth/login", json={"email": "boss@collabadda.in", "password": PW}).status_code, 200)

    def test_user_management_and_roles(self):
        self.setup_admin()
        r = self.client.post("/api/auth/users", json={"email": "m@collabadda.in", "name": "Mira", "password": "temp-pass-12345", "role": "member"})
        self.assertEqual(r.status_code, 200, r.text)
        uid = r.json()["user"]["id"]
        self.assertEqual(self.client.post("/api/auth/users", json={"email": "m@collabadda.in", "name": "Dup", "password": "temp-pass-12345"}).status_code, 409)
        member = TestClient(app, headers=H)
        self.assertEqual(member.post("/api/auth/login", json={"email": "m@collabadda.in", "password": "temp-pass-12345"}).status_code, 200)
        self.assertEqual(member.get("/api/auth/users").status_code, 403)
        self.assertEqual(member.post("/api/auth/users", json={"email": "z@z.in", "name": "Z", "password": PW}).status_code, 403)
        # member changes own password
        self.assertEqual(member.post("/api/auth/password", json={"current_password": "bad", "new_password": "new-pass-123456"}).status_code, 400)
        self.assertEqual(member.post("/api/auth/password", json={"current_password": "temp-pass-12345", "new_password": "new-pass-123456"}).status_code, 200)
        self.assertEqual(member.get("/api/leads").status_code, 200)  # own session kept
        # admin resets, deactivates
        self.assertEqual(self.client.patch(f"/api/auth/users/{uid}", json={"password": "reset-pass-12345", "role": "admin"}).status_code, 200)
        self.assertEqual(member.get("/api/leads").status_code, 401)  # reset signs the user out
        self.assertEqual(self.client.delete(f"/api/auth/users/{uid}").status_code, 200)
        self.assertEqual(TestClient(app, headers=H).post("/api/auth/login", json={"email": "m@collabadda.in", "password": "reset-pass-12345"}).status_code, 401)
        # cannot lock yourself out
        self.assertEqual(self.client.delete("/api/auth/users/1").status_code, 409)
        self.assertEqual(self.client.patch("/api/auth/users/1", json={"role": "member"}).status_code, 409)


class CrmBase(Base):
    def conn2(self):
        c = db.connect(self.path)
        crm.ensure_schema(c)
        return c


class CrmTests(CrmBase):
    def test_columns_idempotent_and_default_stage(self):
        c = self.conn2()
        crm.ensure_schema(c)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(leads)")}
        self.assertTrue({"crm_stage", "owner_id", "deal_value", "next_action", "next_action_at", "lost_reason", "stage_changed_at"} <= cols)
        self.assertEqual(c.execute("SELECT crm_stage FROM leads WHERE id=?", (self.ids[0],)).fetchone()[0], "new")
        c.close()

    def test_stage_change_writes_activity(self):
        lid = self.ids[0]
        r = self.client.patch(f"/api/crm/leads/{lid}", json={"crm_stage": "meeting", "deal_value": "12,50,000"})
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual((d["crm_stage"], d["deal_value"]), ("meeting", 1250000))
        self.assertTrue(d["stage_changed_at"])
        acts = self.client.get(f"/api/crm/leads/{lid}/activity").json()["activity"]
        kinds = {a["kind"]: a["detail"] for a in acts}
        self.assertEqual(kinds["stage"], {"from": "new", "to": "meeting"})
        self.assertEqual(kinds["deal_value"], {"from": None, "to": 1250000})
        n = len(acts)
        self.client.patch(f"/api/crm/leads/{lid}", json={"crm_stage": "meeting"})  # no change -> no new rows
        self.assertEqual(len(self.client.get(f"/api/crm/leads/{lid}/activity").json()["activity"]), n)

    def test_validation(self):
        lid = self.ids[0]
        for body in ({"crm_stage": "bogus"}, {"deal_value": "abc"}, {"deal_value": -5}, {"next_action_at": "tomorrow"},
                     {"owner_id": 999}):
            self.assertEqual(self.client.patch(f"/api/crm/leads/{lid}", json=body).status_code, 400, body)
        self.assertEqual(self.client.patch("/api/crm/leads/99999", json={"crm_stage": "won"}).status_code, 404)

    def test_lost_reason_cleared_when_leaving_lost(self):
        lid = self.ids[0]
        self.client.patch(f"/api/crm/leads/{lid}", json={"crm_stage": "lost", "lost_reason": "Budget"})
        self.assertEqual(self.client.get(f"/api/crm/leads/{lid}").json()["lost_reason"], "Budget")
        self.client.patch(f"/api/crm/leads/{lid}", json={"crm_stage": "contacted"})
        self.assertIsNone(self.client.get(f"/api/crm/leads/{lid}").json()["lost_reason"])

    def test_board_grouping_filters_and_totals(self):
        a, b, c = self.ids
        self.client.patch(f"/api/crm/leads/{a}", json={"crm_stage": "negotiation", "deal_value": 500000})
        self.client.patch(f"/api/crm/leads/{b}", json={"crm_stage": "negotiation", "deal_value": 250000})
        bd = self.client.get("/api/crm/board").json()
        cols = {s["stage"]: s for s in bd["stages"]}
        self.assertEqual(list(cols)[:3], ["new", "contacted", "replied"])
        self.assertEqual(cols["new"]["count"], 1)
        self.assertEqual(cols["negotiation"]["count"], 2)
        self.assertEqual(cols["negotiation"]["deal_value"], 750000)
        self.assertEqual([x["id"] for x in cols["negotiation"]["leads"]], [a, b])  # score desc
        # filters
        self.assertEqual({s["stage"]: s["count"] for s in self.client.get("/api/crm/board?min_score=70").json()["stages"]}["negotiation"], 1)
        self.assertEqual({s["stage"]: s["count"] for s in self.client.get("/api/crm/board?q=snack").json()["stages"]}["negotiation"], 1)
        # per-column cap keeps the true total
        capped = {s["stage"]: s for s in self.client.get("/api/crm/board?per_column=1").json()["stages"]}["negotiation"]
        self.assertEqual((len(capped["leads"]), capped["count"]), (1, 2))

    def test_summary(self):
        a, b, c = self.ids
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        self.client.patch(f"/api/crm/leads/{a}", json={"crm_stage": "proposal_sent", "deal_value": 300000, "next_action": "Call", "next_action_at": yesterday})
        self.client.patch(f"/api/crm/leads/{b}", json={"crm_stage": "won", "deal_value": 100000, "next_action_at": yesterday})
        s = self.client.get("/api/crm/summary").json()
        self.assertEqual(s["counts"]["proposal_sent"], 1)
        self.assertEqual(s["open_deals"], 1)
        self.assertEqual(s["pipeline_value"], 300000)
        self.assertEqual(s["won_this_month"], {"count": 1, "value": 100000})
        self.assertEqual(s["overdue_next_actions"], 1)  # won deal's old follow-up does not count
        card = [x for x in self.client.get("/api/crm/board").json()["stages"] if x["stage"] == "proposal_sent"][0]["leads"][0]
        self.assertTrue(card["overdue"])

    def test_notes(self):
        lid = self.ids[0]
        self.assertEqual(self.client.post(f"/api/crm/leads/{lid}/notes", json={"body": "  "}).status_code, 400)
        n = self.client.post(f"/api/crm/leads/{lid}/notes", json={"body": "Spoke to founder"}).json()["note"]
        self.assertEqual(n["body"], "Spoke to founder")
        self.assertEqual(len(self.client.get(f"/api/crm/leads/{lid}/notes").json()["notes"]), 1)
        self.assertIn("note", [a["kind"] for a in self.client.get(f"/api/crm/leads/{lid}/activity").json()["activity"]])
        self.assertEqual(self.client.delete(f"/api/crm/notes/{n['id']}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/crm/leads/{lid}/notes").json()["notes"], [])
        self.assertEqual(self.client.delete(f"/api/crm/notes/{n['id']}").status_code, 404)

    def test_stages_lookup(self):
        r = self.client.get(f"/api/crm/stages?ids={self.ids[0]},{self.ids[1]}").json()["stages"]
        self.assertEqual(r[str(self.ids[0])], "new")


class CrmWithUsers(CrmBase):
    def test_owner_notes_permissions_and_me_filter(self):
        self.setup_admin()
        self.client.post("/api/auth/users", json={"email": "m@collabadda.in", "name": "Mira", "password": "temp-pass-12345"})
        mira = TestClient(app, headers=H)
        mira.post("/api/auth/login", json={"email": "m@collabadda.in", "password": "temp-pass-12345"})
        meta = mira.get("/api/crm/meta").json()
        self.assertEqual({o["name"] for o in meta["owners"]}, {"Boss", "Mira"})
        mira_id = meta["me"]["id"]
        lid = self.ids[0]
        self.assertEqual(mira.patch(f"/api/crm/leads/{lid}", json={"owner_id": mira_id, "crm_stage": "contacted"}).status_code, 200)
        acts = self.client.get(f"/api/crm/leads/{lid}/activity").json()["activity"]
        self.assertTrue(all(a["user_name"] == "Mira" for a in acts))
        owner_act = [a for a in acts if a["kind"] == "owner"][0]
        self.assertEqual(owner_act["detail"]["to"], "Mira")
        cols = {s["stage"]: s for s in mira.get("/api/crm/board?owner=me").json()["stages"]}
        self.assertEqual(cols["contacted"]["count"], 1)
        self.assertEqual(cols["new"]["count"], 0)
        self.assertEqual(cols["contacted"]["leads"][0]["owner_name"], "Mira")
        self.assertEqual({s["stage"]: s["count"] for s in self.client.get("/api/crm/board?owner=unassigned").json()["stages"]}["new"], 2)
        summ = mira.get("/api/crm/summary").json()
        self.assertEqual(summ["per_owner"][0]["name"], "Mira")
        # note authorship
        n = mira.post(f"/api/crm/leads/{lid}/notes", json={"body": "hi"}).json()["note"]
        self.assertEqual(n["user_name"], "Mira")
        other = self.client.post(f"/api/crm/leads/{lid}/notes", json={"body": "boss note"}).json()["note"]
        self.assertEqual(mira.delete(f"/api/crm/notes/{other['id']}").status_code, 403)
        self.assertEqual(self.client.delete(f"/api/crm/notes/{n['id']}").status_code, 200)  # admin may delete


if __name__ == "__main__":
    unittest.main()
