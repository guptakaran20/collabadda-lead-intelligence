"""Prospecting logic: lists, do-not-contact suppression and the human-assisted LinkedIn queue.
No network and no automation: LinkedIn tasks are only rows a person works through by hand."""
import csv
import io
import re
from datetime import datetime, timedelta, timezone

import yaml

from . import db

KINDS = ("email", "domain", "phone", "person")
STATUSES = ("todo", "sent", "replied", "skipped")
FOLLOW_UP_DAYS = 4
DEFAULT_DAILY_CAP = 20
MAX_NOTE = 299


class ProspectError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status, self.msg = status, msg


# ---------------------------------------------------------------- suppression
def norm_value(kind, value):
    v = str(value or "").strip()
    if kind == "email":
        v = v.lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ProspectError(400, "Not a valid email address")
    elif kind == "domain":
        v = re.sub(r"^https?://", "", v.lower()).split("/")[0]
        v = v[4:] if v.startswith("www.") else v
        if not re.fullmatch(r"[a-z0-9\-]+(\.[a-z0-9\-]+)+", v):
            raise ProspectError(400, "Not a valid domain")
    elif kind == "phone":
        v = re.sub(r"\D", "", v)
        if not 7 <= len(v) <= 15:
            raise ProspectError(400, "Not a valid phone number")
    elif kind == "person":
        if not v.isdigit():
            raise ProspectError(400, "person value must be a person id")
    else:
        raise ProspectError(400, "kind must be one of " + ", ".join(KINDS))
    return v


class Suppressed:
    """In-memory snapshot of the suppression list with cheap lookups."""

    def __init__(self, conn):
        self.s = {k: set() for k in KINDS}
        for r in conn.execute("SELECT kind, value FROM suppression"):
            self.s[r["kind"]].add(r["value"])

    def domain(self, d):
        d = (d or "").lower()
        d = d[4:] if d.startswith("www.") else d
        return bool(d) and (d in self.s["domain"] or any(d.endswith("." + x) for x in self.s["domain"]))

    def email(self, e):
        e = (e or "").strip().lower()
        return bool(e) and (e in self.s["email"] or self.domain(e.rpartition("@")[2]))

    def phone(self, p):
        p = re.sub(r"\D", "", p or "")
        return bool(p) and p in self.s["phone"]

    def person(self, person):
        return str(person["id"]) in self.s["person"] or self.email(person["email"]) or \
            self.domain(person["domain"] if "domain" in person.keys() else "")

    def lead(self, domain):
        return self.domain(domain)


def add_suppression(conn, kind, value, reason=""):
    v = norm_value(kind, value)
    if kind == "person" and not conn.execute("SELECT 1 FROM people WHERE id=?", (int(v),)).fetchone():
        raise ProspectError(404, "Person not found")
    cur = conn.execute("INSERT OR IGNORE INTO suppression(kind,value,reason,added_at) VALUES(?,?,?,?)",
                       (kind, v, (reason or "").strip()[:200], db.now()))
    conn.commit()
    return cur.rowcount == 1


def list_suppression(conn):
    out = []
    for r in conn.execute("SELECT s.*, p.name AS person_name, l.name AS person_company FROM suppression s "
                          "LEFT JOIN people p ON s.kind='person' AND p.id=CAST(s.value AS INTEGER) "
                          "LEFT JOIN leads l ON l.id=p.lead_id ORDER BY s.id DESC"):
        d = dict(r)
        d["label"] = f"{d['person_name']} ({d['person_company']})" if d["kind"] == "person" and d["person_name"] \
            else d["value"]
        out.append(d)
    return out


# ---------------------------------------------------------------- lists
def _list_row(conn, list_id):
    r = conn.execute("SELECT * FROM lists WHERE id=?", (list_id,)).fetchone()
    if not r:
        raise ProspectError(404, "List not found")
    return r


def create_list(conn, name, kind):
    name = (name or "").strip()
    if not name or len(name) > 80:
        raise ProspectError(400, "Name is required (max 80 characters)")
    if kind not in ("people", "companies"):
        raise ProspectError(400, "kind must be 'people' or 'companies'")
    if conn.execute("SELECT 1 FROM lists WHERE kind=? AND name=? COLLATE NOCASE", (kind, name)).fetchone():
        raise ProspectError(409, "A list with that name already exists")
    cur = conn.execute("INSERT INTO lists(name,kind,created_at) VALUES(?,?,?)", (name, kind, db.now()))
    conn.commit()
    return cur.lastrowid


def rename_list(conn, list_id, name):
    row = _list_row(conn, list_id)
    name = (name or "").strip()
    if not name or len(name) > 80:
        raise ProspectError(400, "Name is required (max 80 characters)")
    if conn.execute("SELECT 1 FROM lists WHERE kind=? AND name=? COLLATE NOCASE AND id!=?",
                    (row["kind"], name, list_id)).fetchone():
        raise ProspectError(409, "A list with that name already exists")
    conn.execute("UPDATE lists SET name=? WHERE id=?", (name, list_id))
    conn.commit()


def delete_list(conn, list_id):
    _list_row(conn, list_id)
    conn.execute("DELETE FROM list_items WHERE list_id=?", (list_id,))
    conn.execute("DELETE FROM lists WHERE id=?", (list_id,))
    conn.commit()


def all_lists(conn, kind=None):
    q = ("SELECT l.*, (SELECT COUNT(*) FROM list_items i WHERE i.list_id=l.id) AS count FROM lists l "
         + ("WHERE l.kind=? " if kind else "") + "ORDER BY l.id DESC")
    return [dict(r) for r in conn.execute(q, (kind,) if kind else ())]


def add_items(conn, list_id, ids):
    row = _list_row(conn, list_id)
    if not isinstance(ids, list) or not ids or len(ids) > 5000 or \
            not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise ProspectError(400, "ids must be a non-empty list of integers (max 5000)")
    table = "people" if row["kind"] == "people" else "leads"
    added = 0
    for i in dict.fromkeys(ids):
        if not conn.execute(f"SELECT 1 FROM {table} WHERE id=?", (i,)).fetchone():
            continue
        added += conn.execute("INSERT OR IGNORE INTO list_items(list_id,item_id,added_at) VALUES(?,?,?)",
                              (list_id, i, db.now())).rowcount
    conn.commit()
    return added


def remove_item(conn, list_id, item_id):
    _list_row(conn, list_id)
    cur = conn.execute("DELETE FROM list_items WHERE list_id=? AND item_id=?", (list_id, item_id))
    conn.commit()
    if not cur.rowcount:
        raise ProspectError(404, "Item not in list")


PERSON_SEL = ("SELECT p.id, p.name, p.title, p.seniority, p.department, p.linkedin_url, p.email, p.email_status, "
              "p.email_confidence, p.persona_score, p.lead_id, l.name AS company, l.domain, l.score FROM people p "
              "JOIN leads l ON l.id=p.lead_id")


def list_items(conn, list_id):
    """-> (list row, items with `suppressed` flag, in the order added)."""
    row = _list_row(conn, list_id)
    sup = Suppressed(conn)
    if row["kind"] == "people":
        rows = conn.execute(PERSON_SEL + " JOIN list_items i ON i.item_id=p.id WHERE i.list_id=? ORDER BY i.id",
                            (list_id,)).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["suppressed"] = sup.person(r)
            items.append(d)
    else:
        rows = conn.execute(
            "SELECT l.id, l.name, l.domain, l.website, l.industry, l.city, l.score, "
            "(SELECT group_concat(value,'|') FROM contacts WHERE lead_id=l.id AND type='email') AS emails "
            "FROM leads l JOIN list_items i ON i.item_id=l.id WHERE i.list_id=? ORDER BY i.id", (list_id,)).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["emails"] = [e for e in (d["emails"].split("|") if d["emails"] else []) if not sup.email(e)]
            d["suppressed"] = sup.lead(r["domain"])
            items.append(d)
    return row, items


def export_list_csv(conn, list_id):
    """CSV text of a list; suppressed items (and suppressed emails) are never exported."""
    row, items = list_items(conn, list_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    if row["kind"] == "people":
        sup = Suppressed(conn)
        w.writerow(["name", "title", "seniority", "department", "company", "domain", "email", "email_status",
                    "email_confidence", "linkedin_url", "score"])
        for d in items:
            if d["suppressed"]:
                continue
            w.writerow([db.csv_cell(x) for x in (
                d["name"], d["title"] or "", d["seniority"] or "", d["department"] or "", d["company"],
                d["domain"], d["email"] or "", d["email_status"] or "", d["email_confidence"] or 0,
                d["linkedin_url"] or "", d["score"])])
    else:
        w.writerow(["name", "domain", "website", "industry", "city", "emails", "score"])
        for d in items:
            if d["suppressed"]:
                continue
            w.writerow([db.csv_cell(x) for x in (
                d["name"] or "", d["domain"], d["website"] or "", d["industry"] or "", d["city"] or "",
                "; ".join(d["emails"]), d["score"])])
    return buf.getvalue()


# ---------------------------------------------------------------- LinkedIn outreach (human-assisted)
def daily_cap():
    try:
        with open(db.ROOT / "config.yaml", encoding="utf-8") as fh:
            v = int(((yaml.safe_load(fh) or {}).get("outreach") or {}).get("linkedin_daily_cap", DEFAULT_DAILY_CAP))
        return v if v > 0 else DEFAULT_DAILY_CAP
    except (OSError, ValueError, TypeError):
        return DEFAULT_DAILY_CAP


def _today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def sent_today(conn, assignee=None):
    q, a = "SELECT COUNT(*) FROM outreach_tasks WHERE channel='linkedin' AND sent_at LIKE ?", [_today() + "%"]
    if assignee is not None:
        q += " AND COALESCE(assigned_to,'')=?"
        a.append(assignee)
    return conn.execute(q, a).fetchone()[0]


def daily_summary(conn, assignee=""):
    cap, n = daily_cap(), sent_today(conn, assignee)
    return {"assignee": assignee, "sent_today": n, "cap": cap, "remaining": max(0, cap - n), "exceeded": n > cap,
            "at_cap": n >= cap, "date": _today()}


def _first_name(name):
    return (name or "").strip().split(" ")[0] or "there"


def _brand(lead_name, domain):
    return (lead_name or "").strip() or (domain or "").split(".")[0].title()


def _trim(s, n):
    s = re.sub(r"\s+", " ", (s or "").strip()).rstrip(".")
    if len(s) <= n:
        return s
    return s[:n].rsplit(" ", 1)[0].rstrip(",;: ")


_SERVICES = (("ugc", "UGC content"), ("influencer", "influencer campaigns"), ("launch", "launch campaigns"),
             ("creative", "creative production"))


_DANGLING = {"in", "and", "of", "for", "the", "to", "with", "a", "an", "on", "at", "by", "that", "is", "as"}


def _service(pitch):
    p = (pitch or "").lower()
    return next((label for key, label in _SERVICES if key in p), "influencer campaigns")


def compose_message(first, brand, summary=None, pitch=None):
    """Short connection note (< 300 chars) from the lead's AI summary/pitch. Template only, deterministic.
    The summary is quoted only when it is one complete sentence, so the note never ends mid-thought."""
    first, brand = _trim(first, 30), _trim(brand, 40)
    head = f"Hi {first}, I'm with CollabAdda, an influencer marketing and creative studio (JBL, Mastercard, Snitch)."
    sent = re.sub(r"\s+", " ", (summary or "").strip())
    complete = bool(sent) and sent[-1] in ".!" and len(sent) <= 110 and sent.count(". ") == 0         and sent.rstrip(".!").split(" ")[-1].lower() not in _DANGLING
    mid = f" {sent}" if complete else f" Been following {brand}."
    tail = f" We could help {brand} with {_service(pitch)}. Would love to connect."
    for parts in ((head, mid, tail), (head, f" Been following {brand}.", tail),
                  (head, "", " Would love to connect.")):
        msg = "".join(parts)
        if len(msg) <= MAX_NOTE:
            return msg
    return msg[:MAX_NOTE]


def build_linkedin_queue(conn, limit=20, min_score=0, compose=compose_message):
    """Create todo tasks for people with a LinkedIn URL at top-scoring leads. Skips suppressed people and anyone
    already queued (any status). -> {created, skipped_suppressed, skipped_queued}."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 500:
        raise ProspectError(400, "limit must be an integer between 1 and 500")
    if not isinstance(min_score, int) or isinstance(min_score, bool) or not 0 <= min_score <= 100:
        raise ProspectError(400, "min_score must be an integer between 0 and 100")
    sup = Suppressed(conn)
    rows = conn.execute(
        "SELECT p.id, p.name, p.email, p.lead_id, l.name AS company, l.domain, l.score, l.ai_summary, l.ai_pitch, "
        "EXISTS(SELECT 1 FROM outreach_tasks t WHERE t.person_id=p.id AND t.channel='linkedin') AS queued "
        "FROM people p JOIN leads l ON l.id=p.lead_id WHERE COALESCE(p.linkedin_url,'')!='' AND l.score>=? "
        "ORDER BY COALESCE(p.persona_score,0) DESC, l.score DESC, "
        "CASE p.seniority WHEN 'founder' THEN 0 WHEN 'c_level' THEN 1 ELSE 2 END, p.id",
        (min_score,)).fetchall()
    out = {"created": 0, "skipped_suppressed": 0, "skipped_queued": 0}
    for r in rows:
        if out["created"] >= limit:
            break
        if sup.person(r) or sup.lead(r["domain"]):
            out["skipped_suppressed"] += 1
        elif r["queued"]:
            out["skipped_queued"] += 1
        else:
            msg = compose(_first_name(r["name"]), _brand(r["company"], r["domain"]), r["ai_summary"], r["ai_pitch"])
            conn.execute("INSERT OR IGNORE INTO outreach_tasks(person_id,lead_id,channel,status,message,created_at) "
                         "VALUES(?,?,'linkedin','todo',?,?)", (r["id"], r["lead_id"], msg, db.now()))
            out["created"] += 1
    conn.commit()
    return out


def queue_people(conn, ids, compose=compose_message):
    """Queue chosen people for LinkedIn. Skips suppressed, no-LinkedIn-URL and already-queued people."""
    if not isinstance(ids, list) or not ids or len(ids) > 500 or \
            not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise ProspectError(400, "ids must be a non-empty list of integers (max 500)")
    sup = Suppressed(conn)
    out = {"created": 0, "skipped_suppressed": 0, "skipped_queued": 0, "skipped_no_linkedin": 0}
    for pid in dict.fromkeys(ids):
        r = conn.execute("SELECT p.id, p.name, p.email, p.linkedin_url, p.lead_id, l.name AS company, l.domain, "
                         "l.ai_summary, l.ai_pitch FROM people p JOIN leads l ON l.id=p.lead_id WHERE p.id=?",
                         (pid,)).fetchone()
        if not r:
            continue
        if not r["linkedin_url"]:
            out["skipped_no_linkedin"] += 1
        elif sup.person(r):
            out["skipped_suppressed"] += 1
        elif conn.execute("SELECT 1 FROM outreach_tasks WHERE person_id=? AND channel='linkedin'", (pid,)).fetchone():
            out["skipped_queued"] += 1
        else:
            msg = compose(_first_name(r["name"]), _brand(r["company"], r["domain"]), r["ai_summary"], r["ai_pitch"])
            conn.execute("INSERT OR IGNORE INTO outreach_tasks(person_id,lead_id,channel,status,message,created_at) "
                         "VALUES(?,?,'linkedin','todo',?,?)", (pid, r["lead_id"], msg, db.now()))
            out["created"] += 1
    conn.commit()
    return out


def list_tasks(conn, status=None, assignee=None, include_suppressed=False):
    w, a = ["t.channel='linkedin'"], []
    if status:
        if status not in STATUSES:
            raise ProspectError(400, "status must be one of " + ", ".join(STATUSES))
        w.append("t.status=?")
        a.append(status)
    if assignee is not None:
        w.append("COALESCE(t.assigned_to,'')=?")
        a.append(assignee)
    sup = Suppressed(conn)
    now = db.now()
    out = []
    for r in conn.execute(
            "SELECT t.*, p.name AS person_name, p.title AS person_title, p.linkedin_url, p.email, l.name AS company, "
            "l.domain, l.score FROM outreach_tasks t JOIN people p ON p.id=t.person_id "
            "LEFT JOIN leads l ON l.id=t.lead_id WHERE " + " AND ".join(w) +
            " ORDER BY CASE t.status WHEN 'todo' THEN 0 WHEN 'sent' THEN 1 ELSE 2 END, COALESCE(t.due_at,'9'), "
            "l.score DESC, t.id", a):
        d = dict(r)
        d["suppressed"] = sup.person({"id": r["person_id"], "email": r["email"], "domain": r["domain"]})
        if d["suppressed"] and not include_suppressed:
            continue
        d["follow_up_due"] = d["status"] == "sent" and bool(d["due_at"]) and d["due_at"] <= now
        out.append(d)
    return out


def update_task(conn, task_id, patch):
    t = conn.execute("SELECT * FROM outreach_tasks WHERE id=?", (task_id,)).fetchone()
    if not t:
        raise ProspectError(404, "Task not found")
    if not isinstance(patch, dict):
        raise ProspectError(400, "Expected a JSON object")
    upd = {}
    if "status" in patch:
        if patch["status"] not in STATUSES:
            raise ProspectError(400, "status must be one of " + ", ".join(STATUSES))
        upd["status"] = patch["status"]
        if patch["status"] == "sent" and t["status"] != "sent":
            now = datetime.now(timezone.utc)
            upd["sent_at"] = now.isoformat(timespec="seconds")
            upd["due_at"] = (now + timedelta(days=FOLLOW_UP_DAYS)).isoformat(timespec="seconds")
        elif patch["status"] in ("replied", "skipped"):
            upd["due_at"] = None
        elif patch["status"] == "todo":
            upd["due_at"] = None
            upd["sent_at"] = None
    for key, lim in (("notes", 1000), ("message", 1000), ("assigned_to", 60)):
        if key in patch:
            v = patch[key]
            if not isinstance(v, str) or len(v) > lim:
                raise ProspectError(400, f"{key} must be a string up to {lim} characters")
            upd[key] = v.strip()
    if upd:
        conn.execute(f"UPDATE outreach_tasks SET {', '.join(k + '=?' for k in upd)} WHERE id=?", (*upd.values(), task_id))
        conn.commit()
    row = dict(conn.execute("SELECT * FROM outreach_tasks WHERE id=?", (task_id,)).fetchone())
    row["daily"] = daily_summary(conn, row["assigned_to"] or "")
    row["cap_exceeded"] = row["daily"]["exceeded"]
    return row
