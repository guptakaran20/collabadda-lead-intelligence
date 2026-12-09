"""In-app scheduler: a daemon thread (started with the FastAPI app) wakes every 30 s and launches due schedules
through the same job runner as the Run button. Local time. A single-row DB lock (`scheduler_lock`, heartbeat) makes
sure only one server instance ticks; each due schedule is claimed with a compare-and-set on next_run_at so it can
never fire twice."""
import json
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta

from .. import db, pipeline as pipelinemod
from . import jobs

TICK_SECONDS = 30
LOCK_TTL = 90  # a lock whose heartbeat is older than this is considered dead
FREQS = ("hourly", "daily", "weekly")
OWNER = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
_FMT = "%Y-%m-%dT%H:%M:%S"
_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class ScheduleError(ValueError):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status, self.msg = status, msg


def _conn():
    return db.connect(os.environ.get("LEADAGENT_DB") or None)


def compute_next(frequency, time_of_day, weekday, after):
    """Next local run time strictly after `after` (naive datetime).
    hourly: minute of time_of_day every hour; daily: HH:MM every day; weekly: weekday (0=Monday) at HH:MM."""
    m = _TIME.match(time_of_day or "")
    if not m or frequency not in FREQS:
        raise ScheduleError("bad frequency or time")
    hh, mm = int(m.group(1)), int(m.group(2))
    if frequency == "hourly":
        t = after.replace(minute=mm, second=0, microsecond=0)
        return t if t > after else t + timedelta(hours=1)
    t = after.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if frequency == "daily":
        return t if t > after else t + timedelta(days=1)
    t += timedelta(days=(weekday - t.weekday()) % 7)
    return t if t > after else t + timedelta(days=7)


def _now():
    return datetime.now().replace(microsecond=0)


# ---------- validation / CRUD ----------
def _validate(body, partial=False, current=None):
    if not isinstance(body, dict):
        raise ScheduleError("Expected a JSON object")
    allowed = {"name", "preset", "frequency", "time_of_day", "weekday", "enabled"}
    extra = set(body) - allowed
    if extra:
        raise ScheduleError("Unknown field: " + ", ".join(sorted(map(str, extra))))
    out = {}
    if "name" in body or not partial:
        name = body.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
            raise ScheduleError("name must be 1-60 characters")
        out["name"] = name.strip()
    if "preset" in body or not partial:
        try:
            out["preset"] = pipelinemod.validate(body.get("preset"))
        except pipelinemod.PipelineParamError as e:
            raise ScheduleError(f"preset: {e}")
    if "frequency" in body or not partial:
        if body.get("frequency") not in FREQS:
            raise ScheduleError("frequency must be one of " + ", ".join(FREQS))
        out["frequency"] = body["frequency"]
    if "time_of_day" in body or not partial:
        t = body.get("time_of_day", "02:00")
        if not isinstance(t, str) or not _TIME.match(t):
            raise ScheduleError("time_of_day must be HH:MM (24h)")
        out["time_of_day"] = t
    if "weekday" in body or not partial:
        w = body.get("weekday", 0)
        if isinstance(w, bool) or not isinstance(w, int) or not 0 <= w <= 6:
            raise ScheduleError("weekday must be an integer 0 (Mon) to 6 (Sun)")
        out["weekday"] = w
    if "enabled" in body:
        if not isinstance(body["enabled"], bool):
            raise ScheduleError("enabled must be true or false")
        out["enabled"] = 1 if body["enabled"] else 0
    return out


def row_dict(r, conn=None):
    d = dict(r)
    d["preset"] = json.loads(d.pop("preset_json") or "{}")
    d["enabled"] = bool(d["enabled"])
    d["last_status"] = None
    if d.get("last_job_id") and conn is not None:
        j = conn.execute("SELECT status FROM jobs WHERE id=?", (d["last_job_id"],)).fetchone()
        d["last_status"] = j["status"] if j else None
    return d


def list_schedules():
    conn = _conn()
    try:
        return [row_dict(r, conn) for r in conn.execute("SELECT * FROM schedules ORDER BY id")]
    finally:
        conn.close()


def get(sid, conn):
    r = conn.execute("SELECT * FROM schedules WHERE id=?", (sid,)).fetchone()
    if not r:
        raise ScheduleError("Schedule not found", 404)
    return r


def create(body):
    v = _validate(body)
    nxt = compute_next(v["frequency"], v["time_of_day"], v["weekday"], _now()).strftime(_FMT)
    conn = _conn()
    try:
        cur = conn.execute(
            "INSERT INTO schedules(name,preset_json,frequency,time_of_day,weekday,enabled,next_run_at) VALUES(?,?,?,?,?,?,?)",
            (v["name"], json.dumps(v["preset"]), v["frequency"], v["time_of_day"], v["weekday"],
             v.get("enabled", 1), nxt))
        conn.commit()
        return row_dict(get(cur.lastrowid, conn), conn)
    finally:
        conn.close()


def update(sid, body):
    v = _validate(body, partial=True)
    conn = _conn()
    try:
        cur = dict(get(sid, conn))
        cols, vals = [], []
        for k, val in v.items():
            if k == "preset":
                cols.append("preset_json=?"); vals.append(json.dumps(val))
            else:
                cols.append(f"{k}=?"); vals.append(val)
        merged = {**cur, **{k: val for k, val in v.items() if k not in ("preset",)}}
        if any(k in v for k in ("frequency", "time_of_day", "weekday", "enabled")):
            cols.append("next_run_at=?")
            vals.append(compute_next(merged["frequency"], merged["time_of_day"], merged["weekday"], _now()).strftime(_FMT))
        if cols:
            conn.execute(f"UPDATE schedules SET {', '.join(cols)} WHERE id=?", (*vals, sid))
            conn.commit()
        return row_dict(get(sid, conn), conn)
    finally:
        conn.close()


def delete(sid):
    conn = _conn()
    try:
        get(sid, conn)
        conn.execute("DELETE FROM schedules WHERE id=?", (sid,))
        conn.commit()
    finally:
        conn.close()


# ---------- launching ----------
def _launch(conn, sid, preset, note_prefix=""):
    """Start the pipeline job for a schedule and record the outcome. Returns (job_id|None, note)."""
    try:
        job_id = jobs.start("pipeline", preset)
        note = note_prefix + "started"
        conn.execute("UPDATE schedules SET last_run_at=?, last_job_id=?, last_note=? WHERE id=?",
                     (_now().strftime(_FMT), job_id, note, sid))
    except jobs.JobError as e:
        job_id, note = None, f"skipped: {e.msg}"
        conn.execute("UPDATE schedules SET last_note=? WHERE id=?", (note, sid))
    conn.commit()
    return job_id, note


def run_now(sid):
    conn = _conn()
    try:
        r = get(sid, conn)
        job_id, note = _launch(conn, sid, json.loads(r["preset_json"]), "manual: ")
        if job_id is None:
            raise ScheduleError(note.replace("skipped: ", ""), 409)
        return {"job_id": job_id}
    finally:
        conn.close()


def tick(conn=None, now=None, launch=None):
    """Launch every enabled schedule whose next_run_at has passed. Returns the list of (schedule_id, job_id|None).
    Claiming is a compare-and-set on next_run_at, so concurrent tickers cannot both fire the same schedule."""
    own = conn is None
    conn = conn or _conn()
    now = now or _now()
    fired = []
    try:
        for r in conn.execute("SELECT * FROM schedules WHERE enabled=1 AND next_run_at IS NOT NULL AND next_run_at<=?",
                              (now.strftime(_FMT),)).fetchall():
            nxt = compute_next(r["frequency"], r["time_of_day"], r["weekday"], now).strftime(_FMT)
            cur = conn.execute("UPDATE schedules SET next_run_at=? WHERE id=? AND next_run_at=?",
                               (nxt, r["id"], r["next_run_at"]))
            conn.commit()
            if cur.rowcount != 1:
                continue  # someone else claimed it
            if launch:
                job_id = launch(r["id"], json.loads(r["preset_json"]))
            else:
                job_id, _ = _launch(conn, r["id"], json.loads(r["preset_json"]))
            fired.append((r["id"], job_id))
        return fired
    finally:
        if own:
            conn.close()


# ---------- single-instance lock ----------
def acquire_lock(conn, owner=OWNER, now=None, ttl=LOCK_TTL):
    """True if `owner` holds (or just took) the scheduler lock. Stale locks (heartbeat older than ttl) are stolen."""
    now = time.time() if now is None else now
    conn.execute("INSERT OR IGNORE INTO scheduler_lock(id,owner,heartbeat) VALUES(1,NULL,0)")
    cur = conn.execute("UPDATE scheduler_lock SET owner=?, heartbeat=? WHERE id=1 AND (owner=? OR owner IS NULL OR heartbeat<?)",
                       (owner, now, owner, now - ttl))
    conn.commit()
    return cur.rowcount == 1


def release_lock(conn, owner=OWNER):
    conn.execute("UPDATE scheduler_lock SET owner=NULL, heartbeat=0 WHERE id=1 AND owner=?", (owner,))
    conn.commit()


_last_msg = 0.0


def housekeeping(conn):
    """Background chores on the lock-holding instance: messaging follow-ups + approved sends (once a minute) and a
    daily DB backup (LEADAGENT_AUTO_BACKUP=0 turns it off)."""
    global _last_msg
    from .. import ops
    if time.time() - _last_msg >= 60:
        _last_msg = time.time()
        try:
            from .. import messaging
            messaging.scheduler_step(conn)
        except Exception:  # noqa: BLE001 - never kill the scheduler thread
            pass
    if os.environ.get("LEADAGENT_AUTO_BACKUP", "1") != "0" and ops.backup_due(conn, 24):
        try:
            ops.backup(conn)
        except Exception:  # noqa: BLE001 - retried next tick window
            pass


_stop = threading.Event()
_thread = None


def _loop():
    while not _stop.is_set():
        try:
            conn = _conn()
            try:
                if acquire_lock(conn):
                    tick(conn)
                    housekeeping(conn)
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 - never let the scheduler thread die
            pass
        _stop.wait(TICK_SECONDS)
    try:
        conn = _conn()
        release_lock(conn)
        conn.close()
    except Exception:  # noqa: BLE001
        pass


def start():
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="scheduler", daemon=True)
    _thread.start()


def stop():
    _stop.set()
