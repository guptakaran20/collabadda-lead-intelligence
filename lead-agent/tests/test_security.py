import os
import tempfile
import unittest

from leadagent import db, forget, prospect


class CsvCell(unittest.TestCase):
    def test_formula_prefix(self):
        for v in ("=1+1", "@SUM(A1)", "-2+3", "+cmd|x"):
            self.assertEqual(db.csv_cell(v), "'" + v)
        self.assertEqual(db.csv_cell("+91 98765 43210"), "+91 98765 43210")
        self.assertEqual(db.csv_cell("hello"), "hello")
        self.assertEqual(db.csv_cell(5), 5)


class Forget(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.conn = db.connect(os.path.join(self.tmp, "t.db"))

    def tearDown(self):
        self.conn.close()

    def _lead(self):
        lid, _ = db.upsert_lead(self.conn, "acme.in", "test", "r", name="Acme")
        db.add_contact(self.conn, lid, "email", "hi@acme.in", "https://acme.in/c")
        self.conn.execute("INSERT INTO people(lead_id,name,email) VALUES(?,?,?)", (lid, "Jo Doe", "jo@acme.in"))
        self.conn.commit()
        return lid

    def test_forget_domain(self):
        lid = self._lead()
        out = forget.forget_domain(self.conn, "https://www.acme.in/x")
        self.assertEqual(out["leads"], 1)
        for t in ("leads", "contacts", "people", "sources"):
            self.assertEqual(self.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0], 0)
        self.assertTrue(prospect.Suppressed(self.conn).domain("acme.in"))

    def test_forget_email(self):
        self._lead()
        forget.forget_email(self.conn, "JO@acme.in")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM people").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
