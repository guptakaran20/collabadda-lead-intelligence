import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from leadagent import db, ops
from leadagent.web.app import app


class Ops(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "t.db")
        self.bdir = Path(self.tmp.name) / "backups"
        self._env = mock.patch.dict(os.environ, {"LEADAGENT_DB": self.path, "LEADAGENT_BACKUP_DIR": str(self.bdir)})
        self._env.start()
        self.conn = db.connect(self.path)
        db.upsert_lead(self.conn, "glow.in", name="Glow")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        self.tmp.cleanup()

    def test_backup_is_consistent_copy(self):
        r = ops.backup(self.conn)
        c = sqlite3.connect(r["file"])
        self.assertEqual(c.execute("SELECT name FROM leads").fetchone()[0], "Glow")
        c.close()
        self.assertFalse(ops.backup_due(self.conn, 24))

    def test_prune_keeps_newest(self):
        self.bdir.mkdir(parents=True)
        for i in range(5):
            (self.bdir / f"leads-2026010{i}-000000.db").write_bytes(b"x")
        self.assertEqual(ops.prune(self.bdir, 2), 3)
        self.assertEqual(sorted(p.name for p in self.bdir.iterdir()),
                         ["leads-20260103-000000.db", "leads-20260104-000000.db"])

    def test_health_endpoint(self):
        client = TestClient(app, headers={"X-Requested-With": "leadagent"})
        h = client.get("/api/health").json()
        self.assertEqual(h["checks"]["database"], "ok")
        self.assertEqual(h["checks"]["backup"], "stale")
        self.assertIn("file", client.post("/api/ops/backup").json())
        self.assertEqual(len(client.get("/api/ops/backups").json()["backups"]), 1)


class WebhookGuard(unittest.TestCase):
    def test_webhook_passes_guard_but_needs_signature(self):
        client = TestClient(app, base_url="https://hooks.example.com")
        with mock.patch.dict(os.environ, {"WA_APP_SECRET": "s3cret", "WA_VERIFY_TOKEN": "vt"}):
            r = client.post("/api/webhooks/whatsapp", content=b"{}", headers={"Content-Type": "application/json"})
            self.assertEqual(r.status_code, 403)
            self.assertNotIn("missing or cross-site", r.text)
            r = client.get("/api/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "vt",
                                                             "hub.challenge": "42"})
            self.assertEqual((r.status_code, r.text), (200, "42"))
        self.assertEqual(client.get("/api/health").status_code, 403)  # other routes still refuse a foreign Host


if __name__ == "__main__":
    unittest.main()
