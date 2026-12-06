import os
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from leadagent import db, people as peoplemod, prospect
from leadagent.web import jobs
from leadagent.web.app import app


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "t.db")
        self._env = mock.patch.dict(os.environ, {"LEADAGENT_DB": self.path})
        self._env.start()
        self.conn = db.connect(self.path)
        self.client = TestClient(app, headers={"X-Requested-With": "leadagent"})
        self.a = self.lead("glow.in", "Glow", 90, "Glow makes skincare", "Run an influencer campaign")
        self.b = self.lead("snack.in", "Snack", 70)
        self.c = self.lead("steel.in", "Steel", 20)
        self.p1 = self.person(self.a, "Riya Shah", "https://www.linkedin.com/in/riya-shah/", "riya@glow.in")
        self.p2 = self.person(self.b, "Amit Rao", "https://www.linkedin.com/in/amit-rao/", "amit@snack.in")
        self.p3 = self.person(self.c, "Neha Jain", "https://www.linkedin.com/in/neha-jain/")
        self.p4 = self.person(self.a, "No Linkedin", None)
        db.add_contact(self.conn, self.a, "email", "hello@glow.in", "u")
        db.add_contact(self.conn, self.a, "email", "secret@glow.in", "u")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        try:
            self.tmp.cleanup()
        except OSError:
            pass

    def lead(self, domain, name, score, summary=None, pitch=None):
        cur = self.conn.execute("INSERT INTO leads(domain,name,website,score,status,ai_summary,ai_pitch) "
                                "VALUES(?,?,?,?,'ok',?,?)", (domain, name, "https://" + domain, score, summary, pitch))
        self.conn.commit()
        return cur.lastrowid

    def person(self, lead_id, name, li, email=None):
        cur = self.conn.execute("INSERT INTO people(lead_id,name,title,seniority,department,linkedin_url,email,"
                                "email_status,source) VALUES(?,?,?,?,?,?,?,?,?)",
                                (lead_id, name, "Founder", "founder", "founders", li, email,
                                 "found" if email else "none", "website"))
        self.conn.commit()
        return cur.lastrowid


class Lists(Base):
    def test_crud_items_and_export(self):
        r = self.client.post("/api/lists", json={"name": "Hot", "kind": "people"})
        self.assertEqual(r.status_code, 200)
        lid = r.json()["id"]
        self.assertEqual(self.client.post("/api/lists", json={"name": "hot", "kind": "people"}).status_code, 409)
        self.assertEqual(self.client.post("/api/lists", json={"name": "x", "kind": "bad"}).status_code, 400)
        r = self.client.post(f"/api/lists/{lid}/items", json={"ids": [self.p1, self.p2, self.p1, 9999]})
        self.assertEqual(r.json()["added"], 2)  # duplicate + unknown ignored
        self.assertEqual(self.client.post(f"/api/lists/{lid}/items", json={"ids": "no"}).status_code, 400)
        self.assertEqual(self.client.get("/api/lists").json()["lists"][0]["count"], 2)
        self.assertEqual(self.client.get(f"/api/lists/{lid}").json()["count"], 2)
        csv_text = self.client.get(f"/api/lists/{lid}/export.csv").text
        self.assertIn("Riya Shah", csv_text)
        self.assertEqual(self.client.patch(f"/api/lists/{lid}", json={"name": "Hotter"}).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/lists/{lid}/items/{self.p2}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/lists/{lid}/items/{self.p2}").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/lists/{lid}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/lists/{lid}").status_code, 404)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM list_items").fetchone()[0], 0)

    def test_company_list(self):
        lid = self.client.post("/api/lists", json={"name": "Brands", "kind": "companies"}).json()["id"]
        self.assertEqual(self.client.post(f"/api/lists/{lid}/items", json={"ids": [self.a, self.b]}).json()["added"], 2)
        self.assertIn("glow.in", self.client.get(f"/api/lists/{lid}/export.csv").text)


class Suppression(Base):
    def test_export_excludes_suppressed(self):
        lid = self.client.post("/api/lists", json={"name": "L", "kind": "people"}).json()["id"]
        self.client.post(f"/api/lists/{lid}/items", json={"ids": [self.p1, self.p2]})
        clid = self.client.post("/api/lists", json={"name": "C", "kind": "companies"}).json()["id"]
        self.client.post(f"/api/lists/{clid}/items", json={"ids": [self.a, self.b]})
        self.assertIn("snack.in", self.client.get("/api/export.csv").text)
        # person, email, domain suppression
        self.assertEqual(self.client.post("/api/suppression", json={"kind": "person", "value": str(self.p1)}).json()["added"], 1)
        self.assertEqual(self.client.post("/api/suppression", json={"kind": "email", "value": "Secret@Glow.in"}).json()["added"], 1)
        self.assertEqual(self.client.post("/api/suppression", json={"kind": "email", "value": "secret@glow.in"}).json()["added"], 0)
        self.assertEqual(self.client.post("/api/suppression", json={"kind": "domain", "value": "https://www.snack.in/x"}).json()["added"], 1)
        self.assertEqual(self.client.post("/api/suppression", json={"kind": "email", "value": "nope"}).status_code, 400)
        self.assertEqual(self.client.post("/api/suppression", json={"kind": "person", "value": "9999"}).status_code, 404)
        leads_csv = self.client.get("/api/export.csv").text
        self.assertNotIn("snack.in", leads_csv)
        self.assertIn("hello@glow.in", leads_csv)
        self.assertNotIn("secret@glow.in", leads_csv)
        people_csv = self.client.get(f"/api/lists/{lid}/export.csv").text
        self.assertNotIn("Riya", people_csv)
        self.assertNotIn("Amit", people_csv)  # whole domain suppressed
        self.assertNotIn("snack.in", self.client.get(f"/api/lists/{clid}/export.csv").text)
        # flags
        rows = {r["domain"]: r for r in self.client.get("/api/leads").json()["rows"]}
        self.assertTrue(rows["snack.in"]["suppressed"])
        self.assertFalse(rows["glow.in"]["suppressed"])
        d = self.client.get(f"/api/leads/{self.a}").json()
        self.assertTrue(next(p for p in d["people"] if p["id"] == self.p1)["suppressed"])
        self.assertTrue(next(c for c in d["contacts"] if c["value"] == "secret@glow.in")["suppressed"])
        self.assertTrue(next(c for c in d["best_contacts"] if c["value"] == "secret@glow.in")["suppressed"])
        self.assertIn("firmographics", d)
        pe = {p["id"]: p for p in self.client.get("/api/people").json()["rows"]}
        self.assertTrue(pe[self.p1]["suppressed"] and pe[self.p2]["suppressed"] and not pe[self.p3]["suppressed"])
        # removal
        sid = self.client.get("/api/suppression").json()["items"][0]["id"]
        self.assertEqual(self.client.delete(f"/api/suppression/{sid}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/suppression/{sid}").status_code, 404)


class Outreach(Base):
    def test_build_skips_suppressed_and_duplicates(self):
        prospect.add_suppression(self.conn, "person", str(self.p2))
        r = self.client.post("/api/outreach/linkedin/build", json={"limit": 10, "min_score": 0}).json()
        self.assertEqual(r["created"], 2)  # p1, p3 (p4 has no LinkedIn URL, p2 suppressed)
        self.assertEqual(r["skipped_suppressed"], 1)
        again = self.client.post("/api/outreach/linkedin/build", json={"limit": 10, "min_score": 0}).json()
        self.assertEqual(again["created"], 0)
        self.assertEqual(again["skipped_queued"], 2)
        tasks = self.client.get("/api/outreach").json()["tasks"]
        self.assertEqual({t["person_name"] for t in tasks}, {"Riya Shah", "Neha Jain"})
        self.assertTrue(all(len(t["message"]) < 300 and t["message"].startswith("Hi ") for t in tasks))
        self.assertEqual(tasks[0]["company"], "Glow")  # top score first
        self.assertEqual(self.client.post("/api/outreach/linkedin/build", json={"limit": 0}).status_code, 400)

    def test_min_score_and_late_suppression_hides_task(self):
        r = self.client.post("/api/outreach/linkedin/build", json={"limit": 10, "min_score": 60}).json()
        self.assertEqual(r["created"], 2)
        prospect.add_suppression(self.conn, "domain", "glow.in")
        names = {t["person_name"] for t in self.client.get("/api/outreach").json()["tasks"]}
        self.assertEqual(names, {"Amit Rao"})

    def test_queue_selected_people(self):
        prospect.add_suppression(self.conn, "email", "amit@snack.in")
        r = self.client.post("/api/outreach/linkedin/queue", json={"ids": [self.p1, self.p2, self.p4]}).json()
        self.assertEqual((r["created"], r["skipped_suppressed"], r["skipped_no_linkedin"]), (1, 1, 1))

    def test_sent_sets_follow_up_and_cap(self):
        self.client.post("/api/outreach/linkedin/build", json={"limit": 10})
        tid = self.client.get("/api/outreach").json()["tasks"][0]["id"]
        r = self.client.patch(f"/api/outreach/{tid}", json={"status": "sent", "notes": "hi"}).json()
        self.assertEqual(r["status"], "sent")
        self.assertTrue(r["sent_at"] and r["due_at"] and r["due_at"] > r["sent_at"])
        self.assertEqual(r["daily"]["sent_today"], 1)
        self.assertFalse(r["cap_exceeded"])
        with mock.patch.object(prospect, "daily_cap", return_value=1):
            tid2 = self.client.get("/api/outreach?status=todo").json()["tasks"][0]["id"]
            r2 = self.client.patch(f"/api/outreach/{tid2}", json={"status": "sent"}).json()
            self.assertTrue(r2["cap_exceeded"])
        self.assertEqual(self.client.patch(f"/api/outreach/{tid}", json={"status": "bogus"}).status_code, 400)
        self.assertEqual(self.client.patch("/api/outreach/9999", json={}).status_code, 404)

    def test_message_under_limit(self):
        m = prospect.compose_message("Riya", "A" * 60, "x " * 200, "y " * 200)
        self.assertLess(len(m), 300)


class Agents(unittest.TestCase):
    def test_verify_emails_refused_when_disabled(self):
        with mock.patch.object(jobs, "smtp_enabled", return_value=False):
            with self.assertRaises(jobs.JobError) as cm:
                jobs.start("verify_emails", {"limit": 5})
            self.assertEqual(cm.exception.status, 409)
            self.assertEqual(jobs.readiness("verify_emails")[0], "off")
            self.assertIn("Off", jobs.readiness("verify_emails")[1])

    def test_new_agent_args(self):
        self.assertEqual(jobs.build_args("company", {"limit": 5})[0], ["enrich-company", "--limit", "5"])
        self.assertEqual(jobs.build_args("people", {})[0], ["people"])
        self.assertEqual(jobs.build_args("recrawl", {"older_than_days": 10, "limit": 3})[0],
                         ["recrawl", "--limit", "3", "--older-than-days", "10"])
        self.assertEqual(jobs.build_args("retry_failed", {"limit": 2})[0], ["crawl", "--limit", "2", "--retry-failed"])
        self.assertEqual(jobs.build_args("ai_discovery", {})[0], ["enrich", "--discovery"])
        self.assertEqual(jobs.build_args("discovery_cc", {"n": 50, "tld": "in"})[0],
                         ["qualify", "commoncrawl", "50", "--random", "--tld", "in"])
        self.assertEqual(jobs.build_args("verify_emails", {"limit": 7})[0],
                         ["verify-emails", "--limit", "7", "--guesses", "--yes"])
        for agent, bad in (("company", {"limit": "x"}), ("company", {"limit": 0}), ("recrawl", {"older_than_days": 99999}),
                           ("discovery_cc", {"n": 5, "tld": "in;rm"}), ("discovery_cc", {"n": True})):
            with self.assertRaises(jobs.JobError, msg=str((agent, bad))):
                jobs.build_args(agent, bad)

    def test_all_new_agents_registered(self):
        for a in ("company", "people", "recrawl", "retry_failed", "discovery_cc", "ai_discovery", "verify_emails"):
            self.assertIn(a, jobs.AGENTS)


class Prune(Base):
    def test_prune(self):
        self.person(self.a, "Sunvest Capital", None)
        self.person(self.a, "Wall Street Forex", None)
        self.conn.execute("UPDATE people SET title='Founder of Uber Medspa' WHERE id=?",
                          (self.person(self.b, "Kiran Mehta", None),))
        self.conn.execute("UPDATE leads SET page_text=? WHERE id=?",
                          ("Customer reviews: \"Loved it\" Sonal Verma, verified buyer", self.c))
        pid = self.person(self.c, "Sonal Verma", None)
        self.conn.commit()
        removed = peoplemod.prune(self.conn)
        self.assertEqual(len(removed), 4)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM people WHERE id=?", (pid,)).fetchone())
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM people WHERE id=?", (self.p1,)).fetchone())
        self.assertTrue(peoplemod.other_brand_title("Founder of Zomato", "Nykaa", "nykaa.com"))
        self.assertFalse(peoplemod.other_brand_title("Founder, Nykaa", "Nykaa", "nykaa.com"))
        self.assertIsNone(peoplemod.valid_person_name("Rahul Technologies", "x", "x.in"))


class PeopleApi(Base):
    def test_filters(self):
        j = self.client.get("/api/people?has_email=1&min_confidence=0").json()
        self.assertEqual(j["total"], 2)
        self.assertEqual(self.client.get("/api/people?q=Glow").json()["total"], 2)
        self.assertEqual(self.client.get("/api/people?has_linkedin=1&seniority=founder").json()["total"], 3)
        self.assertEqual(self.client.get("/api/people?email_status=found").json()["total"], 2)
        self.assertEqual(self.client.get("/api/people?sort=name&dir=asc&page_size=1").json()["rows"][0]["name"], "Amit Rao")
        self.assertIn("facets", j)
        self.assertEqual(self.client.get("/api/overview").json()["decision_makers"]["people"], 4)


if __name__ == "__main__":
    unittest.main()
