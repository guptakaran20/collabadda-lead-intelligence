"""End-to-end agency flow through the HTTP API: brand -> CRM stage -> creator -> campaign -> proposal draft queued
for approval -> approve -> dispatch (dry run, nothing configured) -> Today summary + global search reflect it."""
import os
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from leadagent import ai, db
from leadagent.web.app import app

ENV_CLEAR = {k: "" for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM", "WA_PHONE_NUMBER_ID",
                             "WA_ACCESS_TOKEN", "GEMINI_API_KEY", "ANTHROPIC_API_KEY")}


class AgencyFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "t.db")
        self._env = mock.patch.dict(os.environ, {"LEADAGENT_DB": self.path, **ENV_CLEAR})
        self._env.start()
        self._ai = mock.patch.object(ai, "get_provider", return_value=None)
        self._ai.start()
        conn = db.connect(self.path)
        self.lead, _ = db.upsert_lead(conn, "glow.in", name="Glow Skincare", industry="beauty")
        db.add_contact(conn, self.lead, "email", "collab@glow.in", "https://glow.in/contact")
        conn.commit()
        conn.close()
        self.c = TestClient(app, headers={"X-Requested-With": "leadagent"})

    def tearDown(self):
        self._ai.stop()
        self._env.stop()
        self.tmp.cleanup()

    def ok(self, r):
        self.assertLess(r.status_code, 300, r.text)
        return r.json()

    def test_full_flow(self):
        c = self.c
        self.ok(c.patch(f"/api/crm/leads/{self.lead}", json={"crm_stage": "proposal_sent", "deal_value": 250000}))
        creator = self.ok(c.post("/api/creators", json={"name": "Riya Beauty", "instagram_handle": "riyabeauty",
                                                        "followers_ig": 85000, "engagement_rate": 4.2,
                                                        "niche": "beauty", "rate_reel": 15000, "status": "active"}))
        camp = self.ok(c.post("/api/campaigns", json={"name": "Glow winter launch", "lead_id": self.lead,
                                                      "budget": 200000, "status": "outreach", "target_niches": "beauty"}))
        self.ok(c.post(f"/api/campaigns/{camp['id']}/creators", json={"ids": [creator["id"]]}))
        prop = self.ok(c.post(f"/api/campaigns/{camp['id']}/proposal", json={"ai": False}))
        self.assertIn("Riya", prop["text"])

        draft = self.ok(c.post("/api/messaging/drafts", json={"recipient_type": "lead", "recipient_id": self.lead,
                                                              "channel": "email", "body": prop["text"],
                                                              "subject": "Influencer campaign proposal"}))
        mid = draft["id"] if "id" in draft else draft["message"]["id"]
        home = self.ok(c.get("/api/home"))
        self.assertEqual(home["messaging"]["drafts"], 1)
        self.assertEqual(home["crm"]["pipeline_value"], 250000)
        self.assertEqual(home["campaigns"]["active"], 1)
        self.assertEqual(home["creators"]["active"], 1)

        self.ok(c.post(f"/api/messaging/messages/{mid}/approve"))
        self.ok(c.post("/api/messaging/send-approved", json={"limit": 5}))
        msgs = self.ok(c.get("/api/messaging/messages?status=not_configured"))
        rows = msgs.get("messages", msgs.get("items", []))
        self.assertEqual(len(rows), 1)  # nothing configured -> dry run, never sent

        kinds = {r["kind"] for r in self.ok(c.get("/api/search?q=glow"))["results"]}
        self.assertTrue({"lead", "campaign"} <= kinds)
        self.assertIn("creator", {r["kind"] for r in self.ok(c.get("/api/search?q=riya"))["results"]})


if __name__ == "__main__":
    unittest.main()
