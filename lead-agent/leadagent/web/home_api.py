"""Agency home ("Today") summary + global search for the command palette. Every block is optional: a module whose
tables do not exist yet simply contributes nothing, so this works on any database version."""
import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter

from .. import db

router = APIRouter()


def _conn():
    return db.connect(os.environ.get("LEADAGENT_DB") or None)


def _has(conn, table, col=None):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return False
    return col is None or any(r["name"] == col for r in conn.execute(f"PRAGMA table_info({table})"))


def _one(conn, sql, args=()):
    try:
        r = conn.execute(sql, args).fetchone()
        return (r[0] if r else 0) or 0
    except Exception:  # noqa: BLE001 - optional block
        return 0


def _rows(conn, sql, args=()):
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    except Exception:  # noqa: BLE001
        return []


@router.get("/home")
def home():
    conn = _conn()
    try:
        now = db.now()
        month = datetime.now(timezone.utc).strftime("%Y-%m-01")
        week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
        out = {"generated_at": now, "leads": {
            "total": _one(conn, "SELECT COUNT(*) FROM leads"),
            "hot": _one(conn, "SELECT COUNT(*) FROM leads WHERE COALESCE(hot_lead,0)=1"),
            "new_7d": _one(conn, "SELECT COUNT(*) FROM leads WHERE COALESCE(first_seen,'')>=?", (week_ago,)),
            "with_email": _one(conn, "SELECT COUNT(DISTINCT lead_id) FROM contacts WHERE type='email'"),
            "people": _one(conn, "SELECT COUNT(*) FROM people") if _has(conn, "people") else 0,
        }}
        out["hot_leads"] = _rows(conn, "SELECT id, name, domain, score, industry FROM leads WHERE COALESCE(hot_lead,0)=1 "
                                       "ORDER BY COALESCE(score,0) DESC LIMIT 6")
        if _has(conn, "leads", "crm_stage"):
            stages = _rows(conn, "SELECT COALESCE(crm_stage,'new') AS stage, COUNT(*) AS n, "
                                 "COALESCE(SUM(deal_value),0) AS value FROM leads GROUP BY 1")
            open_st = [s for s in stages if s["stage"] not in ("won", "lost", "not_interested", "new")]
            out["crm"] = {
                "stages": stages,
                "open_deals": sum(s["n"] for s in open_st),
                "pipeline_value": sum(s["value"] for s in open_st),
                "won_month": _one(conn, "SELECT COUNT(*) FROM leads WHERE crm_stage='won' AND COALESCE(stage_changed_at,'')>=?", (month,)),
                "won_value_month": _one(conn, "SELECT COALESCE(SUM(deal_value),0) FROM leads WHERE crm_stage='won' "
                                              "AND COALESCE(stage_changed_at,'')>=?", (month,)),
                "overdue": _rows(conn, "SELECT id, name, domain, crm_stage, next_action, next_action_at FROM leads "
                                       "WHERE COALESCE(next_action_at,'')!='' AND next_action_at<=? "
                                       "AND COALESCE(crm_stage,'new') NOT IN ('won','lost','not_interested') "
                                       "ORDER BY next_action_at LIMIT 8", (now,)),
            }
        if _has(conn, "creators"):
            out["creators"] = {
                "total": _one(conn, "SELECT COUNT(*) FROM creators"),
                "active": _one(conn, "SELECT COUNT(*) FROM creators WHERE status='active'"),
            }
        if _has(conn, "campaigns"):
            out["campaigns"] = {
                "live": _one(conn, "SELECT COUNT(*) FROM campaigns WHERE status='live'"),
                "active": _one(conn, "SELECT COUNT(*) FROM campaigns WHERE status IN ('planning','outreach','live')"),
                "budget_active": _one(conn, "SELECT COALESCE(SUM(budget),0) FROM campaigns WHERE status IN ('planning','outreach','live')"),
                "list": _rows(conn, "SELECT id, name, status, budget, start_date, end_date FROM campaigns "
                                    "WHERE status IN ('planning','outreach','live') ORDER BY COALESCE(end_date,'9999') LIMIT 6"),
            }
            if _has(conn, "campaign_creators"):
                out["campaigns"]["content_due"] = _rows(
                    conn, "SELECT cc.campaign_id, c.name AS campaign, cr.name AS creator, cc.content_due, cc.stage "
                          "FROM campaign_creators cc JOIN campaigns c ON c.id=cc.campaign_id "
                          "JOIN creators cr ON cr.id=cc.creator_id WHERE COALESCE(cc.content_due,'')!='' "
                          "AND cc.stage IN ('confirmed','content_submitted') ORDER BY cc.content_due LIMIT 6")
        if _has(conn, "messages"):
            out["messaging"] = {
                "drafts": _one(conn, "SELECT COUNT(*) FROM messages WHERE status='draft'"),
                "approved": _one(conn, "SELECT COUNT(*) FROM messages WHERE status='approved'"),
                "unread": _one(conn, "SELECT COALESCE(SUM(unread),0) FROM conversations") if _has(conn, "conversations", "unread") else 0,
                "sent_7d": _one(conn, "SELECT COUNT(*) FROM messages WHERE direction='out' AND COALESCE(sent_at,'')>=?", (week_ago,)),
                "replies_7d": _one(conn, "SELECT COUNT(*) FROM messages WHERE direction='in' AND COALESCE(created_at,'')>=?", (week_ago,)),
            }
        if _has(conn, "outreach_tasks"):
            out["linkedin"] = {
                "todo": _one(conn, "SELECT COUNT(*) FROM outreach_tasks WHERE status='todo'"),
                "follow_ups_due": _one(conn, "SELECT COUNT(*) FROM outreach_tasks WHERE status='sent' AND COALESCE(due_at,'')!='' AND due_at<=?", (now,)),
            }
        return out
    finally:
        conn.close()


SEARCH_SOURCES = [
    ("lead", "leads", "SELECT id, name AS title, domain AS sub FROM leads WHERE name LIKE ? OR domain LIKE ? "
                      "ORDER BY COALESCE(score,0) DESC LIMIT ?", 2, "/leads/{id}"),
    ("person", "people", "SELECT p.id, p.name AS title, COALESCE(p.title,'')||' · '||COALESCE(l.name,'') AS sub, "
                         "p.lead_id FROM people p JOIN leads l ON l.id=p.lead_id WHERE p.name LIKE ? OR p.email LIKE ? "
                         "ORDER BY COALESCE(p.persona_score,0) DESC LIMIT ?", 2, "/leads/{lead_id}"),
    ("creator", "creators", "SELECT id, name AS title, COALESCE('@'||instagram_handle, youtube_handle, '') AS sub FROM creators "
                            "WHERE name LIKE ? OR instagram_handle LIKE ? OR youtube_handle LIKE ? LIMIT ?", 3,
     "/creators?id={id}"),
    ("campaign", "campaigns", "SELECT id, name AS title, status AS sub FROM campaigns WHERE name LIKE ? LIMIT ?", 1,
     "/campaigns/{id}"),
]


@router.get("/search")
def search(q: str = "", limit: int = 6):
    q = q.strip()[:80]
    if len(q) < 2:
        return {"results": []}
    limit = max(1, min(limit, 20))
    like = f"%{q}%"
    conn = _conn()
    try:
        results = []
        for kind, table, sql, n_like, href in SEARCH_SOURCES:
            if not _has(conn, table):
                continue
            for r in _rows(conn, sql, (*([like] * n_like), limit)):
                results.append({"kind": kind, "id": r["id"], "title": r["title"], "sub": r.get("sub") or "",
                                "href": href.format(**r)})
        return {"results": results}
    finally:
        conn.close()
