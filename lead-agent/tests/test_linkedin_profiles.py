import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from leadagent import db, linkedin_profiles as lp
from leadagent.web import jobs
from leadagent.web.app import app

PROFILE = {
    "name": "Riya Shah", "location": "Mumbai", "about": "Brand person",
    "experiences": [{"position_title": "Influencer Marketing Manager", "institution_name": "Glow",
                     "from_date": "Jan 2023", "to_date": "Present"},
                    {"position_title": "Brand Executive", "institution_name": "Snack Co"}],
    "educations": [{"institution_name": "NMIMS", "degree": "MBA"}],
    "contacts": [{"type": "email", "value": "riya@glow.in"}, {"type": "phone", "value": "+91 98000 00000"}],
}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "t.db")
        self._env = mock.patch.dict(os.environ, {"LEADAGENT_DB": self.path}, clear=False)
        self._env.start()
        os.environ.pop("LINKEDIN_DAILY_CAP", None)
        self._sess = mock.patch.object(lp, "SESSION_FILE", Path(self.tmp.name) / "li_session.json")
        self._sess.start()
        self.conn = db.connect(self.path)
        self.client = TestClient(app, headers={"X-Requested-With": "leadagent"})
        self.lead_id, _ = db.upsert_lead(self.conn, "glow.in", name="Glow")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self._sess.stop()
        self._env.stop()
        self.tmp.cleanup()


class Queue(Base):
    def test_add_urls_normalises_and_dedupes(self):
        r = lp.add_urls(self.conn, ["linkedin.com/in/riya-shah?trk=x", "https://in.linkedin.com/in/riya-shah/",
                                    "https://www.linkedin.com/company/glow/", "nope"])
        # in.linkedin.com host is not normalised by normalize_li -> counted invalid; company URL invalid
        self.assertEqual(r["added"] + r["already_queued"] + r["invalid"], 4)
        self.assertGreaterEqual(r["invalid"], 2)
        r2 = lp.add_urls(self.conn, ["https://www.linkedin.com/in/riya-shah/"])
        self.assertEqual(r2["added"], 0)

    def test_queue_from_people(self):
        db.add_person(self.conn, self.lead_id, "Amit Rao", "Founder", "founder", None,
                      "https://www.linkedin.com/in/amit-rao/", "t", "u")
        self.conn.commit()
        self.assertEqual(lp.queue_from_people(self.conn, 10)["added"], 1)
        self.assertEqual(lp.queue_from_people(self.conn, 10)["added"], 0)


class Save(Base):
    def test_save_creates_person_and_uses_visible_email(self):
        lp.add_urls(self.conn, ["https://www.linkedin.com/in/riya-shah/"])
        row = self.conn.execute("SELECT * FROM linkedin_profiles").fetchone()
        lead = lp.save_profile(self.conn, row["id"], row["linkedin_url"], PROFILE)
        self.assertEqual(lead, self.lead_id)
        p = self.conn.execute("SELECT * FROM people WHERE name='Riya Shah'").fetchone()
        self.assertEqual((p["email"], p["email_status"]), ("riya@glow.in", "found"))
        r = self.conn.execute("SELECT * FROM linkedin_profiles").fetchone()
        self.assertEqual((r["status"], r["title"], r["company"], r["phone"]),
                         ("done", "Influencer Marketing Manager", "Glow", "+91 98000 00000"))

    def test_unknown_company_kept_without_person(self):
        lp.add_urls(self.conn, ["https://www.linkedin.com/in/x-y/"])
        row = self.conn.execute("SELECT * FROM linkedin_profiles").fetchone()
        data = {**PROFILE, "experiences": [{"position_title": "CEO", "institution_name": "Totally Different Ltd"}]}
        self.assertIsNone(lp.save_profile(self.conn, row["id"], row["linkedin_url"], data))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM people").fetchone()[0], 0)


class Run(Base):
    def _quiet(self, fn, *a, **k):
        with contextlib.redirect_stdout(io.StringIO()):
            return fn(*a, **k)

    def test_not_connected(self):
        lp.add_urls(self.conn, ["https://www.linkedin.com/in/riya-shah/"])
        self.assertEqual(self._quiet(lp.run, self.conn)["stopped"], "not connected")

    def test_blocked_and_cap_gate(self):
        lp.SESSION_FILE.write_text("{}")
        lp.add_urls(self.conn, ["https://www.linkedin.com/in/riya-shah/"])
        db.set_setting(self.conn, "linkedin_blocked", "checkpoint")
        self.assertEqual(self._quiet(lp.run, self.conn)["stopped"], "blocked")
        db.set_setting(self.conn, "linkedin_blocked", "")
        db.set_setting(self.conn, f"linkedin_profiles_used:{lp._today()}", 50)
        self.assertIn("daily cap", self._quiet(lp.run, self.conn)["stopped"])

    def test_cap_env(self):
        self.assertEqual(lp.daily_cap({}), 50)
        self.assertEqual(lp.daily_cap({"LINKEDIN_DAILY_CAP": "999"}), lp.MAX_CAP)
        self.assertEqual(lp.daily_cap({"LINKEDIN_DAILY_CAP": "x"}), 50)

    def test_run_limits_rows_to_remaining_cap(self):
        lp.SESSION_FILE.write_text("{}")
        lp.add_urls(self.conn, [f"https://www.linkedin.com/in/person-{i}/" for i in range(5)])
        db.set_setting(self.conn, f"linkedin_profiles_used:{lp._today()}", 48)
        seen = {}

        async def fake(conn, rows, cap, delay, sleep):
            seen["n"], seen["cap"] = len(rows), cap
            return {"scraped": 0, "failed": 0, "stopped": None, "lead_ids": set()}

        with mock.patch.object(lp, "_scrape_all", fake):
            self._quiet(lp.run, self.conn)
        self.assertEqual(seen, {"n": 2, "cap": 50})


class Api(Base):
    def test_status_and_urls(self):
        r = self.client.get("/api/linkedin-data/status").json()
        self.assertFalse(r["connected"])
        self.assertEqual(r["cap"], 50)
        r = self.client.post("/api/linkedin-data/urls",
                             json={"urls": "https://www.linkedin.com/in/riya-shah/\nhttps://www.linkedin.com/in/amit-rao/"}).json()
        self.assertEqual(r["added"], 2)
        r = self.client.get("/api/linkedin-data/profiles?status=pending").json()
        self.assertEqual(r["total"], 2)

    def test_connect_requires_credentials_and_never_stores_password(self):
        self.assertEqual(self.client.post("/api/linkedin-data/connect", json={}).status_code, 400)

        async def ok(**k):
            lp.SESSION_FILE.write_text("{}")

        with mock.patch.object(lp, "_login_async", ok):
            r = self.client.post("/api/linkedin-data/connect",
                                 json={"email": "me@x.com", "password": "hunter2-secret", "label": "Karan"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["connected"])
        dump = "\n".join(self.conn.iterdump())
        self.assertNotIn("hunter2-secret", dump)
        self.assertEqual(self.client.post("/api/linkedin-data/disconnect").json()["connected"], False)

    def test_agent_argv(self):
        argv, clean = jobs.build_args("linkedin_profiles", {"limit": 10})
        self.assertEqual(argv, ["linkedin-profiles", "run", "--limit", "10"])


if __name__ == "__main__":
    unittest.main()
