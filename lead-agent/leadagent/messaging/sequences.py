"""Follow-up sequences. `tick()` turns due enrollments into DRAFT messages (a human still approves them unless the
sequence has auto_approve_followups on, which defaults to off) and stops enrollments on reply / opt-out / bounce."""
import json
import re
from datetime import timedelta

from .. import db, prospect
from . import store
from .store import MessagingError

MAX_STEPS = 10
MAX_DELAY_DAYS = 120
MAX_ENROLL = 500


def validate_steps(channel, steps):
    if channel not in store.CHANNELS:
        raise MessagingError(400, "channel must be whatsapp or email")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise MessagingError(400, f"A sequence needs 1-{MAX_STEPS} steps")
    out = []
    for i, s in enumerate(steps, 1):
        if not isinstance(s, dict):
            raise MessagingError(400, f"Step {i} must be an object")
        try:
            delay = float(s.get("delay_days", 0))
        except (TypeError, ValueError):
            raise MessagingError(400, f"Step {i}: delay_days must be a number")
        if not 0 <= delay <= MAX_DELAY_DAYS:
            raise MessagingError(400, f"Step {i}: delay_days must be between 0 and {MAX_DELAY_DAYS}")
        tpl, body = (s.get("template_name") or "").strip(), (s.get("body") or "").strip()
        if not tpl and not body:
            raise MessagingError(400, f"Step {i}: give a template or a message body")
        if channel == "email" and tpl:
            raise MessagingError(400, f"Step {i}: email steps use a body, not a WhatsApp template")
        if channel == "whatsapp" and i == 1 and not tpl:
            raise MessagingError(400, "The first WhatsApp step must be an approved template "
                                      "(free text is only allowed inside the 24-hour window)")
        params = s.get("params") or []
        if not isinstance(params, list) or not all(isinstance(p, (str, int, float)) for p in params):
            raise MessagingError(400, f"Step {i}: params must be a list")
        out.append({"delay_days": delay, "template_name": tpl or None, "language": (s.get("language") or "").strip() or None,
                    "params": [str(p) for p in params], "body": body[:4096] or None,
                    "subject": (s.get("subject") or "").strip()[:200] or None,
                    "category": (s.get("category") or "").strip().lower() or None})
    return out


def create_sequence(conn, name, channel, steps, stop_on_reply=True, auto_approve_followups=False):
    store.ensure_schema(conn)
    name = (name or "").strip()
    if not name or len(name) > 80:
        raise MessagingError(400, "Name is required (max 80 characters)")
    steps = validate_steps(channel, steps)
    cur = conn.execute("INSERT INTO sequences(name,channel,steps_json,stop_on_reply,auto_approve_followups,created_at) "
                       "VALUES(?,?,?,?,?,?)", (name, channel, json.dumps(steps), int(bool(stop_on_reply)),
                                              int(bool(auto_approve_followups)), db.now()))
    conn.commit()
    return get_sequence(conn, cur.lastrowid)


def update_sequence(conn, seq_id, **f):
    s = _row(conn, seq_id)
    name = (f.get("name") if f.get("name") is not None else s["name"]).strip()
    steps = validate_steps(s["channel"], f["steps"]) if "steps" in f else json.loads(s["steps_json"])
    conn.execute("UPDATE sequences SET name=?, steps_json=?, stop_on_reply=?, auto_approve_followups=? WHERE id=?",
                 (name[:80], json.dumps(steps), int(bool(f.get("stop_on_reply", s["stop_on_reply"]))),
                  int(bool(f.get("auto_approve_followups", s["auto_approve_followups"]))), seq_id))
    conn.commit()
    return get_sequence(conn, seq_id)


def _row(conn, seq_id):
    store.ensure_schema(conn)
    r = conn.execute("SELECT * FROM sequences WHERE id=?", (seq_id,)).fetchone()
    if not r:
        raise MessagingError(404, "Sequence not found")
    return r


def _out(conn, r):
    d = dict(r)
    d["steps"] = json.loads(d.pop("steps_json") or "[]")
    d["stop_on_reply"], d["auto_approve_followups"] = bool(d["stop_on_reply"]), bool(d["auto_approve_followups"])
    d["enrollments"] = {x["status"]: x["n"] for x in conn.execute(
        "SELECT status, COUNT(*) n FROM enrollments WHERE sequence_id=? GROUP BY status", (r["id"],))}
    return d


def get_sequence(conn, seq_id):
    return _out(conn, _row(conn, seq_id))


def list_sequences(conn):
    store.ensure_schema(conn)
    return [_out(conn, r) for r in conn.execute("SELECT * FROM sequences WHERE archived=0 ORDER BY id DESC")]


def archive_sequence(conn, seq_id):
    _row(conn, seq_id)
    conn.execute("UPDATE enrollments SET status='stopped', stop_reason='sequence_archived', updated_at=? "
                 "WHERE sequence_id=? AND status='active'", (db.now(), seq_id))
    conn.execute("UPDATE sequences SET archived=1 WHERE id=?", (seq_id,))
    conn.commit()


# ---------------------------------------------------------------- enrolling
def recipients_from_list(conn, list_id):
    row = conn.execute("SELECT * FROM lists WHERE id=?", (list_id,)).fetchone()
    if not row:
        raise MessagingError(404, "List not found")
    rtype = "person" if row["kind"] == "people" else "lead"
    return [(rtype, r["item_id"]) for r in conn.execute("SELECT item_id FROM list_items WHERE list_id=? ORDER BY id",
                                                        (list_id,))]


def enroll(conn, seq_id, recipients=None, conversation_ids=None, now=None):
    """Enrol (recipient_type, id) pairs and / or existing conversation ids. Suppressed, opted-out, address-less and
    already-enrolled contacts are skipped and counted. -> summary dict."""
    seq = _row(conn, seq_id)
    steps = json.loads(seq["steps_json"])
    now = now or store.utcnow()
    todo = [("r", t, i) for t, i in (recipients or [])] + [("c", None, i) for i in (conversation_ids or [])]
    if len(todo) > MAX_ENROLL:
        raise MessagingError(400, f"Enrol at most {MAX_ENROLL} contacts at once")
    sup = prospect.Suppressed(conn)
    res = {"enrolled": 0, "suppressed": 0, "no_address": 0, "already_enrolled": 0, "errors": 0}
    for kind, rtype, rid in todo:
        try:
            if kind == "r":
                convo = store.get_or_create_conversation(conn, seq["channel"], rtype, rid)
            else:
                convo = store.get_conversation(conn, rid)
                if convo["channel"] != seq["channel"]:
                    res["errors"] += 1
                    continue
        except MessagingError as e:
            res["no_address" if e.status == 422 else "errors"] += 1
            continue
        if store.suppression_reason(conn, convo, sup):
            res["suppressed"] += 1
            continue
        if conn.execute("SELECT 1 FROM enrollments WHERE sequence_id=? AND conversation_id=? AND status='active'",
                        (seq_id, convo["id"])).fetchone():
            res["already_enrolled"] += 1
            continue
        due = now + timedelta(days=float(steps[0].get("delay_days") or 0))
        conn.execute("INSERT INTO enrollments(sequence_id,conversation_id,step,next_run_at,status,started_at,updated_at) "
                     "VALUES(?,?,0,?,'active',?,?)", (seq_id, convo["id"], store.iso(due), store.iso(now), store.iso(now)))
        res["enrolled"] += 1
    conn.commit()
    return res


def stop_enrollment(conn, enrollment_id, reason="stopped manually"):
    store.ensure_schema(conn)
    r = conn.execute("SELECT status FROM enrollments WHERE id=?", (enrollment_id,)).fetchone()
    if not r:
        raise MessagingError(404, "Enrollment not found")
    conn.execute("UPDATE enrollments SET status='stopped', stop_reason=?, updated_at=? WHERE id=? AND status='active'",
                 (reason, db.now(), enrollment_id))
    conn.commit()


def list_enrollments(conn, sequence_id=None, status=None, page=1, per_page=100):
    store.ensure_schema(conn)
    w, a = ["1=1"], []
    if sequence_id:
        w.append("e.sequence_id=?")
        a.append(sequence_id)
    if status in ("active", "stopped", "completed"):
        w.append("e.status=?")
        a.append(status)
    where = " AND ".join(w)
    total = conn.execute(f"SELECT COUNT(*) FROM enrollments e WHERE {where}", a).fetchone()[0]
    rows = conn.execute(
        "SELECT e.*, s.name AS sequence_name, s.channel, json_array_length(s.steps_json) AS steps_total, "
        "c.name AS recipient_name, c.company, c.address, c.opted_out FROM enrollments e "
        "JOIN sequences s ON s.id=e.sequence_id JOIN conversations c ON c.id=e.conversation_id "
        f"WHERE {where} ORDER BY e.id DESC LIMIT ? OFFSET ?", (*a, per_page, (max(page, 1) - 1) * per_page)).fetchall()
    return [dict(r) for r in rows], total


# ---------------------------------------------------------------- tick
def _fill(text, convo):
    """{name} {first_name} {company} placeholders; unknown ones are left untouched."""
    name = (convo["name"] or "").strip()
    vals = {"name": name or "there", "first_name": (name.split() or ["there"])[0],
            "company": (convo["company"] or "").strip() or "your brand"}
    return re.sub(r"\{(name|first_name|company)\}", lambda m: vals[m.group(1)], text or "")


def tick(conn, now=None, limit=200):
    """Create drafts for every enrollment whose next step is due. Safe to call often (every scheduler cycle)."""
    store.ensure_schema(conn)
    now = now or store.utcnow()
    res = {"drafted": 0, "auto_approved": 0, "stopped": 0, "completed": 0, "errors": 0}
    due = conn.execute("SELECT e.*, s.steps_json, s.stop_on_reply, s.auto_approve_followups FROM enrollments e "
                       "JOIN sequences s ON s.id=e.sequence_id WHERE e.status='active' AND s.archived=0 AND "
                       "e.next_run_at<=? ORDER BY e.next_run_at LIMIT ?", (store.iso(now), limit)).fetchall()
    sup = prospect.Suppressed(conn)
    for e in due:
        convo = store.get_conversation(conn, e["conversation_id"])
        steps = json.loads(e["steps_json"])

        def stop(reason):
            conn.execute("UPDATE enrollments SET status='stopped', stop_reason=?, updated_at=? WHERE id=?",
                         (reason, store.iso(now), e["id"]))
            res["stopped"] += 1

        if convo["opted_out"] or store.suppression_reason(conn, convo, sup):
            stop("opted_out")
            continue
        if e["stop_on_reply"]:
            li = store.parse_ts(convo["last_inbound_at"])
            if li and li >= store.parse_ts(e["started_at"]):
                stop("replied")
                continue
        i = e["step"]
        if i >= len(steps):
            conn.execute("UPDATE enrollments SET status='completed', updated_at=? WHERE id=?", (store.iso(now), e["id"]))
            res["completed"] += 1
            continue
        s = steps[i]
        try:
            draft = store.create_draft(
                conn, convo["id"], body=_fill(s.get("body"), convo) or None, template_name=s.get("template_name"),
                language=s.get("language"), params=[_fill(p, convo) for p in s.get("params") or []],
                subject=_fill(s.get("subject"), convo) or None, category=s.get("category"),
                created_by=f"sequence:{e['sequence_id']}", enrollment_id=e["id"], now=now)
        except MessagingError as err:
            # e.g. a free-text WhatsApp step outside the 24h window: stop instead of retrying forever
            stop(f"step {i + 1} blocked: {err.msg}"[:200])
            res["errors"] += 1
            continue
        res["drafted"] += 1
        if e["auto_approve_followups"] and i > 0:
            store.approve(conn, [draft["id"]], approver=f"auto:sequence:{e['sequence_id']}")
            res["auto_approved"] += 1
        nxt = i + 1
        if nxt >= len(steps):
            conn.execute("UPDATE enrollments SET step=?, status='completed', updated_at=? WHERE id=?",
                         (nxt, store.iso(now), e["id"]))
            res["completed"] += 1
        else:
            conn.execute("UPDATE enrollments SET step=?, next_run_at=?, updated_at=? WHERE id=?",
                         (nxt, store.iso(now + timedelta(days=float(steps[nxt].get("delay_days") or 0))),
                          store.iso(now), e["id"]))
        conn.commit()
    conn.commit()
    return res
