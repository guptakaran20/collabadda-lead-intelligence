"""Brand CRM on top of the leads table: pipeline stage, owner, deal value (INR), next action, notes, activity log.
Columns are added lazily (idempotent ALTER, same pattern as db._add_cols); call ensure_schema(conn) first."""
import json
from datetime import date, datetime, timezone

from . import auth, db

STAGES = ["new", "contacted", "replied", "meeting", "proposal_sent", "negotiation", "won", "lost", "not_interested"]
LABELS = {"new": "New", "contacted": "Contacted", "replied": "Replied", "meeting": "Meeting", "proposal_sent": "Proposal sent",
          "negotiation": "Negotiation", "won": "Won", "lost": "Lost", "not_interested": "Not interested"}
ACTIVE = ["contacted", "replied", "meeting", "proposal_sent", "negotiation"]  # an "open deal"
CLOSED = ["won", "lost", "not_interested"]
MAX_DEAL = 10 ** 12

LEAD_COLS = {"crm_stage": "TEXT DEFAULT 'new'", "owner_id": "INTEGER", "deal_value": "INTEGER", "next_action": "TEXT",
             "next_action_at": "TEXT", "lost_reason": "TEXT", "stage_changed_at": "TEXT"}
SCHEMA = [
    """CREATE TABLE IF NOT EXISTS lead_notes (
      id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER NOT NULL, user_id INTEGER,
      body TEXT NOT NULL, created_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_lead_notes_lead ON lead_notes(lead_id)",
    """CREATE TABLE IF NOT EXISTS lead_activity (
      id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER NOT NULL, user_id INTEGER,
      kind TEXT NOT NULL, detail_json TEXT, created_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_lead_activity_lead ON lead_activity(lead_id, id)",
]


class CrmError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def ensure_schema(conn):
    db._add_cols(conn, "leads", LEAD_COLS)
    for s in SCHEMA:
        conn.execute(s)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_leads_crm_stage ON leads(crm_stage)")
    auth.ensure_schema(conn)
    conn.commit()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _lead(conn, lead_id):
    r = conn.execute("SELECT id FROM leads WHERE id=?", (lead_id,)).fetchone()
    if not r:
        raise CrmError("Lead not found", 404)


def _log(conn, lead_id, user_id, kind, detail):
    conn.execute("INSERT INTO lead_activity(lead_id,user_id,kind,detail_json,created_at) VALUES(?,?,?,?,?)",
                 (lead_id, user_id, kind, json.dumps(detail, ensure_ascii=False), _now()))


def _owner_name(conn, owner_id):
    if owner_id is None:
        return None
    r = conn.execute("SELECT name FROM users WHERE id=?", (owner_id,)).fetchone()
    return r["name"] if r else None


def owners(conn):
    """Active users, for the owner dropdown. Empty in open mode (no users yet)."""
    return [dict(r) for r in conn.execute("SELECT id, name, role FROM users WHERE active=1 ORDER BY name COLLATE NOCASE")]


def _clean_date(v):
    if v in (None, ""):
        return None
    s = str(v).strip()
    try:
        if len(s) == 10:
            return date.fromisoformat(s).isoformat()
        return datetime.fromisoformat(s.replace("Z", "+00:00")).isoformat(timespec="minutes")
    except ValueError:
        raise CrmError("next_action_at must be a date like 2026-12-31", 400)


def _clean_value(v):
    if v in (None, ""):
        return None
    if isinstance(v, bool):
        raise CrmError("deal_value must be a whole number of rupees", 400)
    try:
        n = int(float(str(v).replace(",", "")))
    except ValueError:
        raise CrmError("deal_value must be a whole number of rupees", 400)
    if n < 0 or n > MAX_DEAL:
        raise CrmError("deal_value is out of range", 400)
    return n


def _clean_text(v, limit, field):
    if v is None:
        return None
    s = str(v).strip()
    if len(s) > limit:
        raise CrmError(f"{field} is too long (max {limit})", 400)
    return s or None


def get_lead_crm(conn, lead_id):
    _lead(conn, lead_id)
    r = conn.execute("SELECT id, name, domain, score, hot_lead, crm_stage, owner_id, deal_value, next_action, next_action_at,"
                     " lost_reason, stage_changed_at FROM leads WHERE id=?", (lead_id,)).fetchone()
    d = dict(r)
    d["crm_stage"] = d["crm_stage"] or "new"
    d["owner_name"] = _owner_name(conn, d["owner_id"])
    d["overdue"] = is_overdue(d["next_action_at"], d["crm_stage"])
    return d


def is_overdue(next_action_at, stage):
    if not next_action_at or stage in CLOSED:
        return False
    return next_action_at[:10] < date.today().isoformat()


def update_lead(conn, lead_id, user_id, changes):
    """Apply a partial update. changes keys: crm_stage, owner_id, deal_value, next_action, next_action_at, lost_reason.
    Every stage / owner / value / next-action change writes a lead_activity row."""
    _lead(conn, lead_id)
    cur = conn.execute("SELECT crm_stage, owner_id, deal_value, next_action, next_action_at, lost_reason FROM leads WHERE id=?",
                       (lead_id,)).fetchone()
    old = dict(cur)
    old["crm_stage"] = old["crm_stage"] or "new"
    new, sets = {}, {}
    if "crm_stage" in changes:
        st = changes["crm_stage"]
        if st not in STAGES:
            raise CrmError("Unknown stage", 400)
        new["crm_stage"] = st
    if "owner_id" in changes:
        oid = changes["owner_id"]
        if oid in (None, ""):
            new["owner_id"] = None
        else:
            try:
                oid = int(oid)
            except (TypeError, ValueError):
                raise CrmError("Unknown owner", 400)
            if not conn.execute("SELECT 1 FROM users WHERE id=? AND active=1", (oid,)).fetchone():
                raise CrmError("Unknown or inactive owner", 400)
            new["owner_id"] = oid
    if "deal_value" in changes:
        new["deal_value"] = _clean_value(changes["deal_value"])
    if "next_action" in changes:
        new["next_action"] = _clean_text(changes["next_action"], 300, "next_action")
    if "next_action_at" in changes:
        new["next_action_at"] = _clean_date(changes["next_action_at"])
    if "lost_reason" in changes:
        new["lost_reason"] = _clean_text(changes["lost_reason"], 300, "lost_reason")

    final_stage = new.get("crm_stage", old["crm_stage"])
    if "crm_stage" in new and new["crm_stage"] != old["crm_stage"]:
        sets["crm_stage"] = new["crm_stage"]
        sets["stage_changed_at"] = _now()
        _log(conn, lead_id, user_id, "stage", {"from": old["crm_stage"], "to": new["crm_stage"]})
        if final_stage != "lost" and "lost_reason" not in new:
            new["lost_reason"] = None
    if "owner_id" in new and new["owner_id"] != old["owner_id"]:
        sets["owner_id"] = new["owner_id"]
        _log(conn, lead_id, user_id, "owner", {"from": _owner_name(conn, old["owner_id"]), "to": _owner_name(conn, new["owner_id"]),
                                               "from_id": old["owner_id"], "to_id": new["owner_id"]})
    if "deal_value" in new and new["deal_value"] != old["deal_value"]:
        sets["deal_value"] = new["deal_value"]
        _log(conn, lead_id, user_id, "deal_value", {"from": old["deal_value"], "to": new["deal_value"]})
    if ("next_action" in new and new["next_action"] != old["next_action"]) or (
            "next_action_at" in new and new["next_action_at"] != old["next_action_at"]):
        sets["next_action"] = new.get("next_action", old["next_action"])
        sets["next_action_at"] = new.get("next_action_at", old["next_action_at"])
        _log(conn, lead_id, user_id, "next_action", {"action": sets["next_action"], "at": sets["next_action_at"]})
    if "lost_reason" in new and new["lost_reason"] != old["lost_reason"]:
        sets["lost_reason"] = new["lost_reason"]
        if new["lost_reason"]:
            _log(conn, lead_id, user_id, "lost_reason", {"reason": new["lost_reason"]})
    if sets:
        conn.execute(f"UPDATE leads SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), lead_id))
    conn.commit()
    return get_lead_crm(conn, lead_id)


# ---------------- notes + activity ----------------
def list_notes(conn, lead_id):
    _lead(conn, lead_id)
    return [dict(r) for r in conn.execute(
        "SELECT n.id, n.lead_id, n.user_id, u.name AS user_name, n.body, n.created_at FROM lead_notes n "
        "LEFT JOIN users u ON u.id=n.user_id WHERE n.lead_id=? ORDER BY n.id DESC", (lead_id,))]


def add_note(conn, lead_id, user_id, body):
    _lead(conn, lead_id)
    body = (body or "").strip() if isinstance(body, str) else ""
    if not body:
        raise CrmError("Note is empty", 400)
    if len(body) > 4000:
        raise CrmError("Note is too long (max 4000 characters)", 400)
    cur = conn.execute("INSERT INTO lead_notes(lead_id,user_id,body,created_at) VALUES(?,?,?,?)", (lead_id, user_id, body, _now()))
    _log(conn, lead_id, user_id, "note", {"note_id": cur.lastrowid, "preview": body[:120]})
    conn.commit()
    return next(n for n in list_notes(conn, lead_id) if n["id"] == cur.lastrowid)


def delete_note(conn, note_id, user):
    """Author or admin may delete; in open mode (user None, no accounts) anyone may."""
    n = conn.execute("SELECT * FROM lead_notes WHERE id=?", (note_id,)).fetchone()
    if not n:
        raise CrmError("Note not found", 404)
    if user and user["role"] != "admin" and n["user_id"] != user["id"]:
        raise CrmError("Only the author or an admin can delete a note", 403)
    conn.execute("DELETE FROM lead_notes WHERE id=?", (note_id,))
    _log(conn, n["lead_id"], user["id"] if user else None, "note_deleted", {"note_id": note_id})
    conn.commit()
    return n["lead_id"]


def activity(conn, lead_id, limit=100):
    _lead(conn, lead_id)
    rows = conn.execute(
        "SELECT a.id, a.lead_id, a.user_id, u.name AS user_name, a.kind, a.detail_json, a.created_at FROM lead_activity a "
        "LEFT JOIN users u ON u.id=a.user_id WHERE a.lead_id=? ORDER BY a.id DESC LIMIT ?", (lead_id, max(1, min(int(limit), 500)))).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["detail"] = json.loads(d.pop("detail_json") or "{}")
        except ValueError:
            d["detail"] = {}
        out.append(d)
    return out


# ---------------- board + summary ----------------
def _filters(owner, min_score, q):
    where, args = ["1=1"], []
    if owner == "unassigned":
        where.append("l.owner_id IS NULL")
    elif owner not in (None, "", "all"):
        try:
            where.append("l.owner_id=?"); args.append(int(owner))
        except (TypeError, ValueError):
            raise CrmError("Bad owner filter", 400)
    if min_score not in (None, ""):
        try:
            where.append("COALESCE(l.score,0)>=?"); args.append(int(min_score))
        except (TypeError, ValueError):
            raise CrmError("Bad min_score", 400)
    if q and str(q).strip():
        like = f"%{str(q).strip()[:80]}%"
        where.append("(l.name LIKE ? OR l.domain LIKE ?)"); args += [like, like]
    return " AND ".join(where), args


def board(conn, owner=None, min_score=None, q=None, per_column=25):
    per_column = max(1, min(int(per_column or 25), 200))
    where, args = _filters(owner, min_score, q)
    totals = {r["s"]: (r["n"], r["v"] or 0) for r in conn.execute(
        f"SELECT COALESCE(l.crm_stage,'new') s, COUNT(*) n, SUM(l.deal_value) v FROM leads l WHERE {where} GROUP BY s", args)}
    today = date.today().isoformat()
    cols = []
    for st in STAGES:
        n, v = totals.get(st, (0, 0))
        rows = conn.execute(
            f"SELECT l.id, l.name, l.domain, l.score, l.hot_lead, l.owner_id, u.name AS owner_name, l.deal_value, l.next_action,"
            f" l.next_action_at, l.stage_changed_at FROM leads l LEFT JOIN users u ON u.id=l.owner_id "
            f"WHERE {where} AND COALESCE(l.crm_stage,'new')=? ORDER BY COALESCE(l.hot_lead,0) DESC, COALESCE(l.score,0) DESC, l.id "
            f"LIMIT ?", (*args, st, per_column)).fetchall()
        leads = []
        for r in rows:
            d = dict(r)
            d["hot_lead"] = bool(d["hot_lead"])
            d["overdue"] = bool(d["next_action_at"]) and st not in CLOSED and d["next_action_at"][:10] < today
            leads.append(d)
        cols.append({"stage": st, "label": LABELS[st], "count": n, "deal_value": v, "leads": leads})
    return {"stages": cols, "per_column": per_column}


def summary(conn, owner=None):
    where, args = _filters(owner, None, None)
    today = date.today().isoformat()
    month = _now()[:7]  # stage_changed_at is stored in UTC
    counts = {s: 0 for s in STAGES}
    for r in conn.execute(f"SELECT COALESCE(l.crm_stage,'new') s, COUNT(*) n FROM leads l WHERE {where} GROUP BY s", args):
        counts[r["s"]] = r["n"]
    marks = ",".join("?" * len(ACTIVE))
    pv = conn.execute(f"SELECT COALESCE(SUM(l.deal_value),0) FROM leads l WHERE {where} AND l.crm_stage IN ({marks})",
                      (*args, *ACTIVE)).fetchone()[0]
    won = conn.execute(f"SELECT COUNT(*), COALESCE(SUM(l.deal_value),0) FROM leads l WHERE {where} AND l.crm_stage='won' "
                       f"AND substr(l.stage_changed_at,1,7)=?", (*args, month)).fetchone()
    closed = ",".join("?" * len(CLOSED))
    overdue = conn.execute(f"SELECT COUNT(*) FROM leads l WHERE {where} AND l.next_action_at IS NOT NULL AND l.next_action_at!='' "
                           f"AND substr(l.next_action_at,1,10)<? AND COALESCE(l.crm_stage,'new') NOT IN ({closed})",
                           (*args, today, *CLOSED)).fetchone()[0]
    per_owner = []
    for r in conn.execute(
            f"SELECT l.owner_id, u.name, SUM(CASE WHEN l.crm_stage IN ({marks}) THEN 1 ELSE 0 END) open_deals,"
            f" SUM(CASE WHEN l.crm_stage IN ({marks}) THEN COALESCE(l.deal_value,0) ELSE 0 END) pipeline_value,"
            f" SUM(CASE WHEN l.crm_stage='won' THEN 1 ELSE 0 END) won, COUNT(*) leads FROM leads l "
            f"LEFT JOIN users u ON u.id=l.owner_id WHERE {where} AND l.owner_id IS NOT NULL GROUP BY l.owner_id ORDER BY open_deals DESC",
            (*ACTIVE, *ACTIVE, *args)):
        per_owner.append({"owner_id": r["owner_id"], "name": r["name"] or "Unknown", "open_deals": r["open_deals"] or 0,
                          "pipeline_value": r["pipeline_value"] or 0, "won": r["won"] or 0, "leads": r["leads"]})
    return {"counts": counts, "open_deals": sum(counts[s] for s in ACTIVE), "pipeline_value": pv,
            "won_this_month": {"count": won[0], "value": won[1]}, "overdue_next_actions": overdue, "per_owner": per_owner}


def stages_for(conn, ids):
    ids = [int(i) for i in ids][:500]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {r["id"]: r["s"] for r in conn.execute(
        f"SELECT id, COALESCE(crm_stage,'new') s FROM leads WHERE id IN ({marks})", ids)}
