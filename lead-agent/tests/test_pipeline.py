import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from unittest import mock

from fastapi.testclient import TestClient

from leadagent import db, pipeline, settings
from leadagent.web import jobs, scheduler
from leadagent.web.app import app


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "t.db")
        self._env = mock.patch.dict(os.environ, {"LEADAGENT_DB": self.path})
        self._env.start()
        self.conn = db.connect(self.path)
        self.client = TestClient(app, headers={"X-Requested-With": "leadagent"})

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        try:
            self.tmp.cleanup()
        except OSError:
            pass


class Orchestrator(unittest.TestCase):
    def test_fixed_order_and_continue_on_error(self):
        calls = []

        def ok(k):
            return lambda c: calls.append(k)

        def boom(c):
            calls.append("crawl")
            raise RuntimeError("kaboom")

        funcs = {k: ok(k) for k in pipeline.ORDER}
        funcs["crawl"] = boom
        funcs["instagram"] = lambda c: (_ for _ in ()).throw(pipeline.Skip("no token"))
        buf = io.StringIO()
        with redirect_stdout(buf):
            res = pipeline.run(None, {}, ["people", "instagram", "crawl", "discover_csv", "ai_score"], funcs=funcs,
                               stats_fn=lambda: {"total leads": 1})
        self.assertEqual(calls, ["discover_csv", "crawl", "people", "ai_score"])  # fixed order, continued after failure
        self.assertEqual({r["key"]: r["status"] for r in res},
                         {"discover_csv": "ok", "crawl": "failed", "people": "ok", "ai_score": "ok", "instagram": "skipped"})
        self.assertEqual([r["key"] for r in res], ["discover_csv", "crawl", "people", "ai_score", "instagram"])
        out = buf.getvalue()
        self.assertIn("=== [2/5] crawl (Read websites) FAILED", out)
        self.assertIn("SKIPPED | no token", out)

    def test_stop_on_error(self):
        funcs = {k: (lambda c: None) for k in pipeline.ORDER}
        funcs["discover_csv"] = lambda c: 1 / 0
        with redirect_stdout(io.StringIO()):
            res = pipeline.run(None, {}, ["discover_csv", "crawl"], stop_on_error=True, funcs=funcs, stats_fn=lambda: {})
        self.assertEqual([r["key"] for r in res], ["discover_csv"])

    def test_delta_and_parse(self):
        seq = iter([{"total leads": 1}, {"total leads": 1}, {"total leads": 4}, {"total leads": 4}])
        buf = io.StringIO()
        with redirect_stdout(buf):
            pipeline.run(None, {}, ["discover_csv"], funcs={k: (lambda c: None) for k in pipeline.ORDER},
                         stats_fn=lambda: next(seq, {"total leads": 4}))
        self.assertIn("+3 leads", buf.getvalue())
        steps = pipeline.parse_steps(buf.getvalue())
        self.assertEqual(steps[0]["key"], "discover_csv")
        self.assertEqual(steps[0]["status"], "ok")
        self.assertIsNotNone(steps[0]["seconds"])

    def test_parse_running(self):
        log = ("=== PIPELINE START steps=discover_csv,crawl,people ===\n"
               "=== [1/3] discover_csv (Brands CSV import) OK 1.2s | +3 leads ===\n"
               "noise\n=== [2/3] crawl (Read websites) START ===")
        st = {s["key"]: s["status"] for s in pipeline.parse_steps(log)}
        self.assertEqual(st, {"discover_csv": "ok", "crawl": "running", "people": "pending"})

    def test_validation_whitelist(self):
        v = pipeline.validate({"steps": ["people", "crawl", "crawl"], "engine": "builtin", "crawl_limit": "5"})
        self.assertEqual(v["steps"], ["crawl", "people"])
        self.assertEqual(v["crawl_limit"], 5)
        self.assertEqual(pipeline.to_argv(v), ["pipeline", "--steps", "crawl,people", "--engine", "builtin",
                                               "--crawl-limit", "5"])
        for bad in ({"steps": []}, {"steps": ["rm -rf"]}, {"steps": "crawl"}, {"steps": ["crawl"], "engine": "x"},
                    {"steps": ["crawl"], "tld": "in;ls"}, {"steps": ["crawl"], "cc_candidates": 0},
                    {"steps": ["crawl"], "ai_limit": True}, {"steps": ["crawl"], "recrawl_days": 99999},
                    {"steps": ["crawl"], "extra": 1}, {"steps": [["crawl"]]}, {"steps": ["crawl"], "guesses": "yes"}):
            with self.assertRaises(pipeline.PipelineParamError, msg=str(bad)):
                pipeline.validate(bad)
        for p in pipeline.PRESETS.values():
            pipeline.validate(p["params"])
        full = pipeline.PRESETS["full"]["params"]["steps"]
        self.assertNotIn("verify_emails", full)
        self.assertNotIn("instagram", full)

    def test_jobs_build_args_pipeline(self):
        argv, clean = jobs.build_args("pipeline", {"steps": ["crawl"], "engine": "scrapy"})
        self.assertEqual(argv[:3], ["pipeline", "--steps", "crawl"])
        with self.assertRaises(jobs.JobError) as cm:
            jobs.build_args("pipeline", {"steps": ["nope"]})
        self.assertEqual(cm.exception.status, 400)


class SettingsGate(Base):
    def test_defaults_from_config_then_db(self):
        cfg = {"smtp_verify": {"enabled": False}, "email_verify": {"backend": "builtin"}}
        self.assertEqual(settings.get_all(self.conn, cfg), {"email_verify_enabled": False, "email_verify_backend": "builtin"})
        settings.update(self.conn, {"email_verify_enabled": True, "email_verify_backend": "reacher"})
        self.assertEqual(settings.get_all(self.conn, cfg), {"email_verify_enabled": True, "email_verify_backend": "reacher"})
        self.assertTrue(settings.effective_cfg(self.conn, cfg)["smtp_verify"]["enabled"])

    def test_verify_refused_when_off_allowed_when_db_on(self):
        with mock.patch.object(jobs, "_load_cfg", return_value={"smtp_verify": {"enabled": False}}):
            with self.assertRaises(jobs.JobError) as cm:
                jobs.start("verify_emails", {"limit": 5})
            self.assertEqual(cm.exception.status, 409)
            with self.assertRaises(jobs.JobError):  # a pipeline that includes verify_emails is refused too
                jobs.start("pipeline", {"steps": ["verify_emails"]})
            self.assertEqual(self.client.put("/api/settings", json={"email_verify_enabled": True}).status_code, 200)
            self.assertTrue(jobs.smtp_enabled())
            with mock.patch.object(jobs.threading, "Thread"):  # do not actually spawn the subprocess
                self.assertIsInstance(jobs.start("verify_emails", {"limit": 5}), int)
            self.client.put("/api/settings", json={"email_verify_enabled": False})
            self.assertFalse(jobs.smtp_enabled())

    def test_pipeline_step_skips_when_off(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            res = pipeline.run(self.conn, {"smtp_verify": {"enabled": False}}, ["verify_emails"])
        self.assertEqual(res[0]["status"], "skipped")

    def test_api_validation(self):
        self.assertEqual(self.client.get("/api/settings").status_code, 200)
        for bad in ({"email_verify_enabled": "yes"}, {"email_verify_backend": "x"}, {"other": 1}, {}, []):
            self.assertEqual(self.client.put("/api/settings", json=bad).status_code, 400, str(bad))
        self.assertEqual(self.client.put("/api/settings", json={"email_verify_backend": "builtin"}).status_code, 200)
        self.assertEqual(self.client.put("/api/settings", json={"email_verify_backend": "builtin"},
                                         headers={"X-Requested-With": ""}).status_code, 403)

    def test_one_pipeline_at_a_time(self):
        with mock.patch.object(jobs.threading, "Thread"):
            jobs.start("pipeline", {"steps": ["discover_csv"]})
            try:
                with self.assertRaises(jobs.JobError) as cm:
                    jobs.start("pipeline", {"steps": ["discover_csv"]})
                self.assertEqual(cm.exception.status, 409)
            finally:
                jobs._running.clear()


class Scheduling(Base):
    def test_compute_next(self):
        n = scheduler.compute_next
        t = datetime(2026, 12, 6, 10, 20, 30)  # a Sunday
        self.assertEqual(n("hourly", "00:15", 0, t), datetime(2026, 12, 6, 11, 15))
        self.assertEqual(n("hourly", "00:45", 0, t), datetime(2026, 12, 6, 10, 45))
        self.assertEqual(n("daily", "10:20", 0, t), datetime(2026, 12, 7, 10, 20))
        self.assertEqual(n("daily", "23:00", 0, t), datetime(2026, 12, 6, 23, 0))
        self.assertEqual(n("weekly", "09:00", 0, t), datetime(2026, 12, 7, 9, 0))   # next Monday
        self.assertEqual(n("weekly", "09:00", 6, t), datetime(2026, 12, 13, 9, 0))  # Sunday already past 09:00
        self.assertEqual(n("weekly", "11:00", 6, t), datetime(2026, 12, 6, 11, 0))
        self.assertEqual(n("hourly", "00:15", 0, datetime(2026, 12, 31, 23, 20)), datetime(2027, 1, 1, 0, 15))
        with self.assertRaises(scheduler.ScheduleError):
            n("monthly", "10:00", 0, t)

    def body(self, **kw):
        return {"name": "Nightly", "preset": {"steps": ["company"], "crawl_limit": 2}, "frequency": "daily",
                "time_of_day": "03:30", "weekday": 0, **kw}

    def test_api_crud_and_validation(self):
        r = self.client.post("/api/schedules", json=self.body())
        self.assertEqual(r.status_code, 200, r.text)
        sid = r.json()["id"]
        self.assertTrue(r.json()["next_run_at"])
        for bad in (self.body(name=""), self.body(frequency="monthly"), self.body(time_of_day="25:00"),
                    self.body(weekday=7), self.body(preset={"steps": ["evil"]}), self.body(preset={}), self.body(x=1)):
            self.assertEqual(self.client.post("/api/schedules", json=bad).status_code, 400, str(bad))
        r = self.client.patch(f"/api/schedules/{sid}", json={"enabled": False, "frequency": "weekly", "weekday": 2})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["enabled"])
        self.assertEqual(self.client.patch(f"/api/schedules/{sid}", json={"enabled": "no"}).status_code, 400)
        self.assertEqual(self.client.patch("/api/schedules/999", json={"enabled": True}).status_code, 404)
        self.assertEqual(len(self.client.get("/api/schedules").json()["schedules"]), 1)
        self.assertEqual(self.client.delete(f"/api/schedules/{sid}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/schedules/{sid}").status_code, 404)

    def test_tick_fires_once_and_skips_when_running(self):
        sid = self.client.post("/api/schedules", json=self.body()).json()["id"]
        self.conn.execute("UPDATE schedules SET next_run_at='2000-01-01T00:00:00' WHERE id=?", (sid,))
        self.conn.commit()
        with mock.patch.object(jobs.threading, "Thread"):
            first = scheduler.tick(self.conn)
            second = scheduler.tick(self.conn)  # next_run_at advanced: must not fire again
            self.assertEqual(len(first), 1)
            self.assertIsNotNone(first[0][1])
            self.assertEqual(second, [])
            row = self.conn.execute("SELECT * FROM schedules WHERE id=?", (sid,)).fetchone()
            self.assertEqual(row["last_job_id"], first[0][1])
            self.assertGreater(row["next_run_at"], "2026")
            # pipeline still "running" (Thread mocked) -> next due run is skipped and recorded
            self.conn.execute("UPDATE schedules SET next_run_at='2000-01-01T00:00:00' WHERE id=?", (sid,))
            self.conn.commit()
            res = scheduler.tick(self.conn)
            self.assertEqual(res[0][1], None)
            note = self.conn.execute("SELECT last_note FROM schedules WHERE id=?", (sid,)).fetchone()[0]
            self.assertIn("skipped", note)
            jobs._running.clear()

    def test_claim_is_compare_and_set(self):
        sid = self.client.post("/api/schedules", json=self.body()).json()["id"]
        self.conn.execute("UPDATE schedules SET next_run_at='2000-01-01T00:00:00' WHERE id=?", (sid,))
        self.conn.commit()
        c2 = db.connect(self.path)
        launched = []
        # first ticker claims, a second ticker running on the same stale snapshot claims nothing
        scheduler.tick(self.conn, launch=lambda s, p: launched.append(s) or 1)
        scheduler.tick(c2, launch=lambda s, p: launched.append(s) or 2)
        c2.close()
        self.assertEqual(launched, [sid])

    def test_lock_double_run_guard(self):
        t0 = 1000.0
        self.assertTrue(scheduler.acquire_lock(self.conn, "A", now=t0))
        self.assertTrue(scheduler.acquire_lock(self.conn, "A", now=t0 + 30))   # heartbeat refresh
        self.assertFalse(scheduler.acquire_lock(self.conn, "B", now=t0 + 40))  # held by A
        self.assertTrue(scheduler.acquire_lock(self.conn, "B", now=t0 + 30 + scheduler.LOCK_TTL + 1))  # A died
        self.assertFalse(scheduler.acquire_lock(self.conn, "A", now=t0 + 140))
        scheduler.release_lock(self.conn, "B")
        self.assertTrue(scheduler.acquire_lock(self.conn, "A", now=t0 + 141))

    def test_run_now(self):
        sid = self.client.post("/api/schedules", json=self.body()).json()["id"]
        with mock.patch.object(jobs.threading, "Thread"):
            r = self.client.post(f"/api/schedules/{sid}/run-now")
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(self.client.post(f"/api/schedules/{sid}/run-now").status_code, 409)
            jobs._running.clear()
        self.assertEqual(self.client.post("/api/schedules/999/run-now").status_code, 404)


if __name__ == "__main__":
    unittest.main()
