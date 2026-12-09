import os
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from leadagent import agency, campaigns as cp, creators as cr, crm, db
from leadagent.web import agency_api

H = {"X-Requested-With": "leadagent"}


def iso(delta=0):
    return (date.today() + timedelta(days=delta)).isoformat()


class AgencyBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "t.db")
        self._env = mock.patch.dict(os.environ, {"LEADAGENT_DB": self.path}, clear=False)
        self._env.start()
        self.conn = db.connect(self.path)
        cp.ensure_schema(self.conn)
        crm.ensure_schema(self.conn)
        app = FastAPI()
        app.include_router(agency_api.router, prefix="/api")
        self.c = TestClient(app)
        self.camp = cp.create_campaign(self.conn, {"name": "Summer", "start_date": iso(2), "end_date": iso(20)})
        self.a, self.b = self.mk("Aria"), self.mk("Zed")

    def mk(self, name):
        cr.create(self.conn, {"name": name})
        return self.conn.execute("SELECT id FROM creators WHERE name=?", (name,)).fetchone()[0]

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        self.tmp.cleanup()

    def link(self, creator_id, stage, **kw):
        cp.add_creators(self.conn, self.camp, [creator_id])
        cp.update_campaign_creator(self.conn, self.camp, creator_id, {"stage": stage, **kw})


class TestCalendar(AgencyBase):
    def test_content_due_overdue_and_ranges(self):
        self.link(self.a, "confirmed", content_due=iso(-3))      # overdue
        self.link(self.b, "content_submitted", content_due=iso(-3))  # in already: not overdue
        r = self.c.get(f"/api/agency/calendar?start={iso(-10)}&end={iso(30)}").json()
        due = {e["creator_id"]: e for e in r["events"] if e["kind"] == "content_due"}
        self.assertTrue(due[self.a]["overdue"])
        self.assertFalse(due[self.b]["overdue"])
        self.assertEqual(due[self.a]["href"], f"/campaigns/{self.camp}")
        kinds = {e["kind"] for e in r["events"]}
        self.assertTrue({"campaign_start", "campaign_end"} <= kinds)
        # narrow range excludes everything
        r = self.c.get(f"/api/agency/calendar?start={iso(100)}&end={iso(110)}").json()
        self.assertEqual(r["events"], [])
        # range that only has the start date
        r = self.c.get(f"/api/agency/calendar?start={iso(1)}&end={iso(5)}").json()
        self.assertEqual([e["kind"] for e in r["events"]], ["campaign_start"])

    def test_dropped_and_cancelled_excluded(self):
        self.link(self.a, "dropped", content_due=iso(1))
        r = self.c.get(f"/api/agency/calendar?start={iso(0)}&end={iso(5)}").json()
        self.assertFalse([e for e in r["events"] if e["kind"] == "content_due"])
        cp.update_campaign(self.conn, self.camp, {"status": "cancelled"})
        r = self.c.get(f"/api/agency/calendar?start={iso(0)}&end={iso(30)}").json()
        self.assertEqual(r["events"], [])

    def test_brand_followups(self):
        db.upsert_lead(self.conn, "brand.com", name="Brand")
        lid = self.conn.execute("SELECT id FROM leads WHERE domain='brand.com'").fetchone()[0]
        self.conn.execute("UPDATE leads SET next_action='Send deck', next_action_at=? WHERE id=?", (iso(-1), lid))
        self.conn.commit()
        r = self.c.get(f"/api/agency/calendar?start={iso(-5)}&end={iso(5)}").json()
        f = [e for e in r["events"] if e["kind"] == "brand_followup"]
        self.assertEqual(len(f), 1)
        self.assertTrue(f[0]["overdue"])
        self.assertEqual(f[0]["href"], f"/leads/{lid}")
        self.assertIn("Send deck", f[0]["title"])
        self.conn.execute("UPDATE leads SET crm_stage='won' WHERE id=?", (lid,))
        self.conn.commit()
        r = self.c.get(f"/api/agency/calendar?start={iso(-5)}&end={iso(5)}").json()
        self.assertFalse([e for e in r["events"] if e["kind"] == "brand_followup"])

    def test_validation(self):
        self.assertEqual(self.c.get("/api/agency/calendar?start=nope").status_code, 400)
        self.assertEqual(self.c.get("/api/agency/calendar?start=2026-02-30").status_code, 400)
        self.assertEqual(self.c.get("/api/agency/calendar?start=2026-05-10&end=2026-05-01").status_code, 400)
        self.assertEqual(self.c.get("/api/agency/calendar?start=2020-01-01&end=2026-01-01").status_code, 400)
        self.assertEqual(self.c.get("/api/agency/calendar").status_code, 200)


class TestPayouts(AgencyBase):
    def setUp(self):
        super().setUp()
        self.link(self.a, "live", agreed_fee=10000, post_url="https://x.com/p", content_due=iso(-5))
        self.link(self.b, "confirmed", agreed_fee=5000)
        self.c3 = self.mk("Cy")
        self.link(self.c3, "negotiating", agreed_fee=999)  # not a payout yet

    def test_filters_and_totals(self):
        r = self.c.get("/api/agency/payouts").json()
        self.assertEqual(len(r["rows"]), 2)
        self.assertEqual(r["totals"]["due_amount"], 15000)
        self.assertEqual(r["totals"]["paid_all_time"], 0)
        live = [x for x in r["rows"] if x["creator_id"] == self.a][0]
        self.assertEqual(live["days_since_live"], 5)
        self.assertEqual(live["brand"], None)
        self.assertEqual(len(self.c.get("/api/agency/payouts?status=paid").json()["rows"]), 0)
        self.assertEqual(self.c.get("/api/agency/payouts?status=bogus").status_code, 400)

    def test_mark_paid_unpaid_and_invoice(self):
        url = f"/api/agency/payouts/{self.camp}/{self.a}"
        r = self.c.post(url, json={"invoice_no": "INV-1", "invoice_date": iso(-1), "payment_ref": "UTR9", "paid": True}, headers=H)
        self.assertEqual(r.status_code, 200)
        row = r.json()
        self.assertEqual((row["stage"], row["paid_at"], row["invoice_no"], row["payment_ref"]), ("paid", iso(), "INV-1", "UTR9"))
        t = self.c.get("/api/agency/payouts").json()["totals"]
        self.assertEqual((t["due_amount"], t["paid_this_month"], t["paid_all_time"], t["paid_count"]), (5000, 10000, 10000, 1))
        self.assertEqual([x["creator_id"] for x in self.c.get("/api/agency/payouts?status=paid").json()["rows"]], [self.a])
        self.assertEqual([x["creator_id"] for x in self.c.get("/api/agency/payouts?status=due").json()["rows"]], [self.b])
        # undo
        row = self.c.post(url, json={"paid": False}, headers=H).json()
        self.assertEqual((row["stage"], row["paid_at"], row["invoice_no"]), ("live", None, "INV-1"))
        # undo when not paid is rejected
        self.assertEqual(self.c.post(url, json={"paid": False}, headers=H).status_code, 400)
        # edit invoice only, then clear a field
        row = self.c.post(url, json={"invoice_no": ""}, headers=H).json()
        self.assertIsNone(row["invoice_no"])

    def test_validation_and_unknown(self):
        url = f"/api/agency/payouts/{self.camp}/{self.a}"
        self.assertEqual(self.c.post(url, json={"invoice_date": "31/12/2026"}, headers=H).status_code, 400)
        self.assertEqual(self.c.post(url, json={"paid": "yes"}, headers=H).status_code, 400)
        self.assertEqual(self.c.post(f"/api/agency/payouts/999/{self.a}", json={}, headers=H).status_code, 404)
        self.assertEqual(self.c.post(f"/api/agency/payouts/{self.camp}/999", json={}, headers=H).status_code, 404)
        # negotiating creator has no payout
        self.assertEqual(self.c.post(f"/api/agency/payouts/{self.camp}/{self.c3}", json={"paid": True}, headers=H).status_code, 400)
        # a bad date must not half-apply other fields
        self.c.post(url, json={"invoice_no": "X", "invoice_date": "bad"}, headers=H)
        row = [x for x in self.c.get("/api/agency/payouts").json()["rows"] if x["creator_id"] == self.a][0]
        self.assertIsNone(row["invoice_no"])

    def test_csv(self):
        self.c.post(f"/api/agency/payouts/{self.camp}/{self.b}", json={"invoice_no": "=SUM(A1)", "paid": True}, headers=H)
        r = self.c.get("/api/agency/payouts.csv?status=paid")
        self.assertIn("text/csv", r.headers["content-type"])
        lines = r.text.strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("creator,handle,campaign"))
        self.assertNotIn(",=SUM", r.text)  # formula injection neutralised by db.csv_cell
        self.assertEqual(self.c.get("/api/agency/payouts.csv?status=zzz").status_code, 400)

    def test_ensure_schema_idempotent(self):
        agency.ensure_schema(self.conn)
        agency.ensure_schema(self.conn)
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(campaign_creators)")}
        self.assertTrue({"invoice_no", "invoice_date", "payment_ref"} <= cols)


if __name__ == "__main__":
    unittest.main()
