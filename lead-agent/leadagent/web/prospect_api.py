"""Prospecting endpoints: people search, lists, do-not-contact, LinkedIn queue (human-assisted; nothing here talks to
LinkedIn). Included into the main /api router by api.py."""
import json
import os
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from .. import db, prospect

router = APIRouter()
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")

ROLE_LABELS = {"partnerships": "Partnerships", "collab": "Collabs", "marketing": "Marketing", "hello": "Hello",
               "info": "Info", "contact": "Contact", "care": "Customer care", "support": "Support",
               "careers": "Careers", "grievance": "Grievance", "privacy": "Privacy", "personal": "Personal",
               "sales": "Sales", "legal": "Legal", "agency": "Agency / PR firm", "other": "Other"}


def role_label(role):
    return ROLE_LABELS.get(role or "", (role or "Other").replace("_", " ").title())


def tech_list(v):
    try:
        t = json.loads(v) if v else []
    except ValueError:
        return []
    return [str(x) for x in t] if isinstance(t, list) else []


def _conn():
    return db.connect(os.environ.get("LEADAGENT_DB") or None)


def _kv(pairs):
    return [{"name": k, "value": v} for k, v in pairs]


def _perr(e):
    return HTTPException(e.status, e.msg)


async def _json(request):
    try:
        v = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Expected a JSON body")
    return v if isinstance(v, dict) else {}


def _csvq(q, key):
    return [x.strip() for x in q.get(key, "").split(",") if x.strip()]


STATUS_GROUPS = {"found": ("found",), "verified": ("verified",), "guess": ("pattern_guess", "catch_all_guess"),
                 "none": ("none", "")}
PEOPLE_SORTS = {
    "persona": "COALESCE(p.persona_score,0)", "score": "COALESCE(p.persona_score,0)", "name": "p.name COLLATE NOCASE", "title": "p.title COLLATE NOCASE",
    "company": "l.name COLLATE NOCASE", "department": "p.department", "confidence": "p.email_confidence",
    "seniority": "CASE p.seniority WHEN 'founder' THEN 0 WHEN 'c_level' THEN 1 WHEN 'vp' THEN 2 WHEN 'head' THEN 3 "
                 "WHEN 'manager' THEN 4 ELSE 5 END",
}


def _people_where(q):
    w, a = ["1=1"], []
    truthy = lambda k: q.get(k, "").lower() in ("1", "true", "yes", "on")
    if q.get("q", "").strip():
        w.append("(p.name LIKE ? OR p.title LIKE ? OR l.name LIKE ? OR l.domain LIKE ?)")
        a += [f"%{q['q'].strip()}%"] * 4
    for key, col in (("seniority", "p.seniority"), ("department", "p.department"), ("platform", "l.platform")):
        vals = _csvq(q, key)
        if vals:
            w.append(f"{col} IN ({','.join('?' * len(vals))})")
            a += vals
    st = [s for v in _csvq(q, "email_status") for s in STATUS_GROUPS.get(v, (v,))]
    if st:
        w.append(f"COALESCE(p.email_status,'none') IN ({','.join('?' * len(st))})")
        a += st
    if q.get("industry"):
        w.append("(', '||l.industry||',') LIKE '%, '||?||',%'")
        a.append(q["industry"])
    if q.get("city"):
        w.append("(l.city=? OR l.hq_city=?)")
        a += [q["city"]] * 2
    if truthy("has_email"):
        w.append("COALESCE(p.email,'')!=''")
    if truthy("has_linkedin"):
        w.append("COALESCE(p.linkedin_url,'')!=''")
    if q.get("min_confidence", "").isdigit():
        w.append("COALESCE(p.email_confidence,0)>=?")
        a.append(int(q["min_confidence"]))
    if q.get("tech", "").strip():
        w.append("l.tech LIKE ?")
        a.append(f"%{q['tech'].strip()}%")
    return "FROM people p JOIN leads l ON l.id=p.lead_id WHERE " + " AND ".join(w), a


def _count_map(rows):
    return sorted(({"name": k, "value": v} for k, v in rows.items()), key=lambda x: -x["value"])


@router.get("/people")
def people(request: Request):
    q = request.query_params
    page = max(int(q["page"]), 1) if q.get("page", "").isdigit() else 1
    size = min(max(int(q["page_size"]), 1), 200) if q.get("page_size", "").isdigit() else 25
    conn = _conn()
    base, a = _people_where(q)
    sort = PEOPLE_SORTS.get(q.get("sort", "persona"), PEOPLE_SORTS["persona"])
    direction = "ASC" if q.get("dir", "desc").lower() == "asc" else "DESC"
    row = conn.execute(
        "SELECT COUNT(*), SUM(COALESCE(p.email,'')!=''), SUM(p.email_status='verified'), "
        f"SUM(COALESCE(p.linkedin_url,'')!='') {base}", a).fetchone()
    summary = {"total": row[0] or 0, "with_email": row[1] or 0, "verified": row[2] or 0, "with_linkedin": row[3] or 0}
    by_dept = _kv((r[0] or "other", r[1]) for r in conn.execute(
        f"SELECT p.department, COUNT(*) {base} GROUP BY 1 ORDER BY 2 DESC", a))
    by_sen = _kv((r[0] or "other", r[1]) for r in conn.execute(
        f"SELECT p.seniority, COUNT(*) {base} GROUP BY 1 ORDER BY 2 DESC", a))
    rows = conn.execute(
        "SELECT p.id, p.name, p.title, p.seniority, p.department, p.linkedin_url, p.email, p.email_status, "
        "p.email_confidence, p.source, p.persona_score, p.lead_id, l.name AS company, l.domain, l.score, l.platform, l.city "
        f"{base} ORDER BY {sort} {direction}, l.score {direction}, p.id LIMIT {size} OFFSET {(page - 1) * size}", a).fetchall()
    sup = prospect.Suppressed(conn)
    out_rows = []
    for r in rows:
        d = dict(r)
        d["suppressed"] = sup.person(r)
        d["status_group"] = next((g for g, v in STATUS_GROUPS.items() if (d["email_status"] or "none") in v), "none")
        if not d["email"]:
            d["status_group"] = "none"
        out_rows.append(d)
    # facets over the whole people table (not the filtered set) so filter options never disappear
    fac = {"seniority": {}, "department": {}, "platform": {}, "industry": {}, "city": {}, "tech": {}}
    for r in conn.execute("SELECT p.seniority, p.department, l.platform, l.industry, l.city, l.hq_city, l.tech "
                          "FROM people p JOIN leads l ON l.id=p.lead_id"):
        for k in ("seniority", "department", "platform"):
            if r[k]:
                fac[k][r[k]] = fac[k].get(r[k], 0) + 1
        for ind in {x.strip() for x in (r["industry"] or "").split(",") if x.strip()}:
            fac["industry"][ind] = fac["industry"].get(ind, 0) + 1
        for c in {x for x in (r["city"], r["hq_city"]) if x}:
            fac["city"][c] = fac["city"].get(c, 0) + 1
        for t in tech_list(r["tech"]):
            fac["tech"][t] = fac["tech"].get(t, 0) + 1
    facets = {k: _count_map(v)[:60] for k, v in fac.items()}
    facets["email_status"] = [
        {"name": g, "value": conn.execute(
            "SELECT COUNT(*) FROM people WHERE COALESCE(email,'')!='' AND COALESCE(email_status,'none') IN "
            f"({','.join('?' * len(v))})", v).fetchone()[0]} for g, v in STATUS_GROUPS.items() if g != "none"]
    conn.close()
    return {"rows": out_rows, "total": summary["total"], "page": page, "page_size": size,
            "pages": max(1, -(-summary["total"] // size)), "summary": summary,
            "by_department": by_dept, "by_seniority": by_sen, "facets": facets}


# ---------- lists ----------
@router.get("/lists")
def get_lists(kind: str = ""):
    conn = _conn()
    out = prospect.all_lists(conn, kind if kind in ("people", "companies") else None)
    conn.close()
    return {"lists": out}


@router.post("/lists")
async def post_list(request: Request):
    body = await _json(request)
    conn = _conn()
    try:
        lid = prospect.create_list(conn, body.get("name"), body.get("kind"))
        return [x for x in prospect.all_lists(conn) if x["id"] == lid][0]
    except prospect.ProspectError as e:
        raise _perr(e)
    finally:
        conn.close()


@router.patch("/lists/{list_id}")
async def patch_list(list_id: int, request: Request):
    body = await _json(request)
    conn = _conn()
    try:
        prospect.rename_list(conn, list_id, body.get("name"))
    except prospect.ProspectError as e:
        raise _perr(e)
    finally:
        conn.close()
    return {"ok": True}


@router.delete("/lists/{list_id}")
def del_list(list_id: int):
    conn = _conn()
    try:
        prospect.delete_list(conn, list_id)
    except prospect.ProspectError as e:
        raise _perr(e)
    finally:
        conn.close()
    return {"ok": True}


@router.get("/lists/{list_id}")
def get_list(list_id: int):
    conn = _conn()
    try:
        row, items = prospect.list_items(conn, list_id)
    except prospect.ProspectError as e:
        raise _perr(e)
    finally:
        conn.close()
    return {"list": dict(row), "items": items, "count": len(items)}


@router.get("/lists/{list_id}/export.csv")
def export_list(list_id: int):
    conn = _conn()
    try:
        row = prospect._list_row(conn, list_id)
        text = prospect.export_list_csv(conn, list_id)
    except prospect.ProspectError as e:
        raise _perr(e)
    finally:
        conn.close()
    fname = _SAFE_NAME.sub("_", row["name"]).strip("._") or "list"
    return Response(text, media_type="text/csv", headers={"Content-Disposition": f"attachment; filename={fname}.csv"})


@router.post("/lists/{list_id}/items")
async def post_list_items(list_id: int, request: Request):
    body = await _json(request)
    conn = _conn()
    try:
        return {"added": prospect.add_items(conn, list_id, body.get("ids"))}
    except prospect.ProspectError as e:
        raise _perr(e)
    finally:
        conn.close()


@router.delete("/lists/{list_id}/items/{item_id}")
def del_list_item(list_id: int, item_id: int):
    conn = _conn()
    try:
        prospect.remove_item(conn, list_id, item_id)
    except prospect.ProspectError as e:
        raise _perr(e)
    finally:
        conn.close()
    return {"ok": True}


# ---------- do-not-contact ----------
@router.get("/suppression")
def get_suppression():
    conn = _conn()
    out = prospect.list_suppression(conn)
    conn.close()
    return {"items": out, "total": len(out)}


@router.post("/suppression")
async def post_suppression(request: Request):
    body = await _json(request)
    vals = body.get("values") if isinstance(body.get("values"), list) else [body.get("value")]
    if not vals or len(vals) > 5000:
        raise HTTPException(400, "value is required")
    conn = _conn()
    added = 0
    try:
        for v in vals:
            added += prospect.add_suppression(conn, body.get("kind"), v, body.get("reason") or "")
    except prospect.ProspectError as e:
        raise _perr(e)
    finally:
        conn.close()
    return {"added": added}


@router.delete("/suppression/{sid}")
def del_suppression(sid: int):
    conn = _conn()
    cur = conn.execute("DELETE FROM suppression WHERE id=?", (sid,))
    conn.commit()
    conn.close()
    if not cur.rowcount:
        raise HTTPException(404, "Not found")
    return {"ok": True}


# ---------- LinkedIn queue ----------
@router.post("/outreach/linkedin/build")
async def build_outreach(request: Request):
    body = await _json(request)
    conn = _conn()
    try:
        return prospect.build_linkedin_queue(conn, body.get("limit", 20), body.get("min_score", 0))
    except prospect.ProspectError as e:
        raise _perr(e)
    finally:
        conn.close()


@router.post("/outreach/linkedin/queue")
async def queue_people(request: Request):
    """Queue specific people (from the People table); skips suppressed, no-URL and already queued."""
    body = await _json(request)
    conn = _conn()
    try:
        return prospect.queue_people(conn, body.get("ids"))
    except prospect.ProspectError as e:
        raise _perr(e)
    finally:
        conn.close()


@router.get("/outreach")
def get_outreach(status: str = "", assigned_to: str = "*", assignee: str = ""):
    """assigned_to filters the task list ('*' = everyone); assignee picks whose daily LinkedIn count/cap to report."""
    conn = _conn()
    who = None if assigned_to == "*" else assigned_to
    try:
        tasks = prospect.list_tasks(conn, status or None, who)
        daily = prospect.daily_summary(conn, assignee)
        counts = {s: conn.execute("SELECT COUNT(*) FROM outreach_tasks WHERE status=?", (s,)).fetchone()[0]
                  for s in prospect.STATUSES}
    except prospect.ProspectError as e:
        raise _perr(e)
    finally:
        conn.close()
    return {"tasks": tasks, "daily": daily, "counts": counts, "follow_up_days": prospect.FOLLOW_UP_DAYS}


@router.patch("/outreach/{task_id}")
async def patch_outreach(task_id: int, request: Request):
    body = await _json(request)
    conn = _conn()
    try:
        return prospect.update_task(conn, task_id, body)
    except prospect.ProspectError as e:
        raise _perr(e)
    finally:
        conn.close()
