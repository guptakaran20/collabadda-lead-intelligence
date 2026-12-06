import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from leadagent import db, reacher, smtpverify


class Handler(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Handler.seen.append((self.path, body))
        addr = body["to_email"]
        reach = {"ok@a.com": "safe", "bad@a.com": "invalid", "risk@a.com": "risky"}.get(addr, "unknown")
        data = {"input": addr, "is_reachable": reach, "smtp": {"is_catch_all": addr.endswith("@catch.com")}}
        if addr == "junk@a.com":
            out = b"not json"
        else:
            out = json.dumps(data).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


class MapResult(unittest.TestCase):
    def test_mapping(self):
        m = reacher.map_result
        self.assertEqual(m({"is_reachable": "safe", "smtp": {}})[0], "valid")
        self.assertEqual(m({"is_reachable": "invalid"})[0], "invalid")
        self.assertEqual(m({"is_reachable": "risky", "smtp": {"is_catch_all": True}})[0], "catch_all")
        self.assertEqual(m({"is_reachable": "risky", "smtp": {"is_catch_all": False}})[0], "risky")
        self.assertEqual(m({"is_reachable": "unknown"})[0], "unknown")
        self.assertEqual(m({"is_reachable": "weird"})[0], "unknown")
        self.assertEqual(m("garbage"), ("unknown", None))
        self.assertEqual(m({})[0], "unknown")

    def test_backend_name(self):
        self.assertEqual(reacher.backend_name({}), "builtin")
        self.assertEqual(reacher.backend_name({"email_verify": {"backend": "reacher"}}), "reacher")
        self.assertEqual(reacher.backend_name({"email_verify": {"backend": "evil"}}), "builtin")
        with self.assertRaises(ValueError):
            reacher.reacher_url({"email_verify": {"reacher_url": "file:///etc/passwd"}})


class WithServer(unittest.TestCase):
    def setUp(self):
        Handler.seen.clear()
        self.srv = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        self.tmp = tempfile.mkdtemp()
        self.conn = db.connect(os.path.join(self.tmp, "t.db"))

    def tearDown(self):
        self.srv.shutdown()
        self.conn.close()

    def test_client(self):
        self.assertEqual(reacher.check_email("ok@a.com", self.url), ("valid", 250))
        self.assertEqual(reacher.check_email("bad@a.com", self.url), ("invalid", 550))
        self.assertEqual(reacher.check_email("x@catch.com", self.url)[0], "catch_all")
        self.assertEqual(reacher.check_email("junk@a.com", self.url), ("unknown", None))
        self.assertEqual(Handler.seen[0], ("/v0/check_email", {"to_email": "ok@a.com"}))
        self.assertEqual(reacher.check_email("ok@a.com", "http://127.0.0.1:1", timeout=2), ("unknown", None))
        self.assertTrue(reacher.is_reachable({"email_verify": {"reacher_url": self.url}}))
        self.assertFalse(reacher.is_reachable({"email_verify": {"reacher_url": "http://127.0.0.1:1"}}, timeout=1))

    def test_verify_contacts_stores_columns(self):
        lid, _ = db.upsert_lead(self.conn, "a.com", "t", "r", name="A")
        for e in ("ok@a.com", "bad@a.com"):
            db.add_contact(self.conn, lid, "email", e, "u")
        self.conn.execute("UPDATE contacts SET valid=1, mx_ok=1")
        self.conn.commit()
        cfg = {"smtp_verify": {"daily_cap": 5, "global_interval": 0},
               "email_verify": {"backend": "reacher", "reacher_url": self.url}}
        v = smtpverify.verify_contacts(self.conn, cfg, 10)
        self.assertIsInstance(v, reacher.ReacherVerifier)
        rows = {r["value"]: r for r in self.conn.execute("SELECT * FROM contacts")}
        self.assertEqual(rows["ok@a.com"]["smtp_status"], "valid")
        self.assertEqual(rows["bad@a.com"]["smtp_status"], "invalid")
        self.assertEqual(rows["ok@a.com"]["verify_source"], "reacher")
        self.assertIsNotNone(rows["ok@a.com"]["smtp_checked_at"])
        self.assertEqual(smtpverify.budget_left(self.conn, 5), 3)
        # cached: second run makes no HTTP calls
        n = len(Handler.seen)
        smtpverify.verify_contacts(self.conn, cfg, 10)
        self.assertEqual(len(Handler.seen), n)

    def test_daily_cap(self):
        lid, _ = db.upsert_lead(self.conn, "a.com", "t", "r", name="A")
        for e in ("ok@a.com", "bad@a.com", "risk@a.com"):
            db.add_contact(self.conn, lid, "email", e, "u")
        self.conn.execute("UPDATE contacts SET valid=1, mx_ok=1")
        self.conn.commit()
        cfg = {"smtp_verify": {"daily_cap": 2, "global_interval": 0},
               "email_verify": {"backend": "reacher", "reacher_url": self.url}}
        smtpverify.verify_contacts(self.conn, cfg, 10)
        self.assertEqual(len(Handler.seen), 2)


if __name__ == "__main__":
    unittest.main()
