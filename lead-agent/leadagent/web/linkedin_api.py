"""LinkedIn data endpoints: connect one account (password used once, never stored), queue profile URLs, list results.
Reading profiles runs as the `linkedin_profiles` agent (jobs.py) so it shows up in the Agents log. Included by api.py."""
import csv
import io
import json
import os
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from .. import db, linkedin_profiles as lp
from . import jobs

router = APIRouter(prefix="/linkedin-data")
_URL_SPLIT = re.compile(r"[\s,;]+")


def _conn():
    return db.connect(os.environ.get("LEADAGENT_DB") or None)


async def _json(request):
    try:
        v = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Expected a JSON body")
    return v if isinstance(v, dict) else {}


def _not_running():
    if "linkedin_profiles" in jobs.running_agents():
        raise HTTPException(409, "A LinkedIn profile run is in progress. Wait for it or cancel it on the Agents page.")


@router.get("/status")
def status():
    conn = _conn()
    try:
        st = lp.status(conn)
    finally:
        conn.close()
    st["running"] = "linkedin_profiles" in jobs.running_agents()
    return st


@router.post("/connect")
def connect(body: dict):
    """Sync on purpose: FastAPI runs it in a worker thread, where Playwright can start its own event loop."""
    _not_running()
    email, password, li_at = (body.get("email") or ""), (body.get("password") or ""), (body.get("li_at") or "")
    if not all(isinstance(x, str) for x in (email, password, li_at)):
        raise HTTPException(400, "email, password and li_at must be strings")
    label = body.get("label") if isinstance(body.get("label"), str) else None
    conn = _conn()
    try:
        return lp.connect(conn, email=email, password=password, li_at=li_at, account_label=label)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    finally:
        password = None  # noqa: F841
        body.clear()
        conn.close()


@router.post("/disconnect")
def disconnect():
    _not_running()
    conn = _conn()
    try:
        lp.disconnect(conn)
        return lp.status(conn)
    finally:
        conn.close()


@router.post("/urls")
async def add_urls(request: Request):
    body = await _json(request)
    raw = body.get("urls")
    if isinstance(raw, str):
        raw = _URL_SPLIT.split(raw)
    if not isinstance(raw, list):
        raise HTTPException(400, "urls must be a list or text")
    if len(raw) > 5000:
        raise HTTPException(400, "At most 5000 URLs at once")
    conn = _conn()
    try:
        return lp.add_urls(conn, [u for u in raw if isinstance(u, str) and u.strip()])
    finally:
        conn.close()


@router.post("/from-people")
async def from_people(request: Request):
    body = await _json(request)
    ids = body.get("ids")
    if ids is not None and (not isinstance(ids, list) or not all(isinstance(i, int) for i in ids)):
        raise HTTPException(400, "ids must be a list of integers")
    limit = body.get("limit", 50)
    if not isinstance(limit, int) or isinstance(limit, bool):
        raise HTTPException(400, "limit must be an integer")
    conn = _conn()
    try:
        return lp.queue_from_people(conn, limit, ids)
    finally:
        conn.close()


@router.post("/retry-failed")
def retry_failed():
    conn = _conn()
    try:
        return lp.retry_failed(conn)
    finally:
        conn.close()


@router.delete("/profiles/{profile_id}")
def delete_profile(profile_id: int):
    conn = _conn()
    try:
        return lp.remove(conn, profile_id)
    finally:
        conn.close()


@router.get("/profiles")
def profiles(status: str = "", page: int = 1, per_page: int = 50):
    conn = _conn()
    try:
        return lp.list_profiles(conn, status or None, page, per_page)
    finally:
        conn.close()


@router.get("/export.csv")
def export_csv():
    conn = _conn()
    try:
        lp.ensure_schema(conn)
        rows = conn.execute("SELECT * FROM linkedin_profiles WHERE status='done' ORDER BY id").fetchall()
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["linkedin_url", "name", "title", "company", "location", "email", "phone", "website",
                    "work_email_guess", "experience", "education", "about", "scraped_at"])
        for r in rows:
            exps = json.loads(r["experiences_json"] or "[]")
            edus = json.loads(r["educations_json"] or "[]")
            guess = None
            if r["person_id"]:
                p = conn.execute("SELECT email FROM people WHERE id=?", (r["person_id"],)).fetchone()
                guess = p["email"] if p else None
            exp_txt = " | ".join(f"{e.get('position_title') or ''} @ {e.get('institution_name') or ''} "
                                 f"({e.get('from_date') or ''} - {e.get('to_date') or ''})" for e in exps)
            edu_txt = " | ".join(f"{e.get('degree') or ''} @ {e.get('institution_name') or ''}" for e in edus)
            w.writerow([db.csv_cell(x) for x in (r["linkedin_url"], r["name"], r["title"], r["company"], r["location"],
                                           r["email"], r["phone"], r["website"], guess, exp_txt, edu_txt,
                                           r["about"], r["scraped_at"])])
    finally:
        conn.close()
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="linkedin_profiles.csv"'})
