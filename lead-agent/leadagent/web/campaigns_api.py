"""Campaign endpoints (/api/campaigns). Included by api.py. AI helpers only draft text; nothing is sent."""
import os

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from .. import ai, campaigns as cp, db

router = APIRouter(prefix="/campaigns")


def _conn():
    conn = db.connect(os.environ.get("LEADAGENT_DB") or None)
    cp.ensure_schema(conn)
    return conn


async def _json(request):
    try:
        v = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Expected a JSON body")
    return v if isinstance(v, dict) else {}


def _ids(body, key="ids"):
    ids = body.get(key)
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise HTTPException(400, f"{key} must be a non-empty list of integers")
    if len(ids) > 2000:
        raise HTTPException(400, "At most 2000 ids at once")
    return ids


def _bad(e):
    return HTTPException(400, str(e))


@router.get("")
def list_all(status: str = "", q: str = ""):
    conn = _conn()
    try:
        return {"campaigns": cp.list_campaigns(conn, status or None, q or None),
                "meta": {"stages": cp.STAGES, "statuses": cp.STATUSES, "objectives": cp.OBJECTIVES}}
    finally:
        conn.close()


@router.post("")
async def create(request: Request):
    body = await _json(request)
    conn = _conn()
    try:
        return cp.get_campaign(conn, cp.create_campaign(conn, body))
    except cp.CampaignError as e:
        raise _bad(e)
    finally:
        conn.close()


@router.get("/brands")
def brands(q: str = ""):
    conn = _conn()
    try:
        return {"brands": cp.search_brands(conn, q)}
    finally:
        conn.close()


@router.get("/ai-status")
def ai_status():
    conn = _conn()
    try:
        return ai.status(conn)
    finally:
        conn.close()


@router.get("/{cid}")
def one(cid: int):
    conn = _conn()
    try:
        c = cp.get_campaign(conn, cid)
        if not c:
            raise HTTPException(404, "Campaign not found")
        c["creators"] = cp.list_campaign_creators(conn, cid)
        c["meta"] = {"stages": cp.STAGES, "statuses": cp.STATUSES, "objectives": cp.OBJECTIVES}
        return c
    finally:
        conn.close()


@router.patch("/{cid}")
async def patch(cid: int, request: Request):
    body = await _json(request)
    conn = _conn()
    try:
        c = cp.update_campaign(conn, cid, body)
        if not c:
            raise HTTPException(404, "Campaign not found")
        return c
    except cp.CampaignError as e:
        raise _bad(e)
    finally:
        conn.close()


@router.delete("/{cid}")
def remove(cid: int):
    conn = _conn()
    try:
        return {"deleted": cp.delete_campaign(conn, cid)}
    finally:
        conn.close()


@router.post("/{cid}/creators")
async def add(cid: int, request: Request):
    body = await _json(request)
    ids = _ids(body)
    conn = _conn()
    try:
        return cp.add_creators(conn, cid, ids, body.get("stage") or "shortlisted")
    except cp.CampaignError as e:
        raise HTTPException(404 if "not found" in str(e) else 400, str(e))
    finally:
        conn.close()


@router.post("/{cid}/creators/remove")
async def remove_many(cid: int, request: Request):
    body = await _json(request)
    ids = _ids(body)
    conn = _conn()
    try:
        return cp.remove_creators(conn, cid, ids)
    finally:
        conn.close()


@router.patch("/{cid}/creators/{creator_id}")
async def update_creator(cid: int, creator_id: int, request: Request):
    """Move stage and/or record agreed fee, content links and post metrics."""
    body = await _json(request)
    conn = _conn()
    try:
        r = cp.update_campaign_creator(conn, cid, creator_id, body)
        if r is None:
            raise HTTPException(404, "Creator is not in this campaign")
        return r
    except cp.CampaignError as e:
        raise _bad(e)
    finally:
        conn.close()


@router.delete("/{cid}/creators/{creator_id}")
def remove_one(cid: int, creator_id: int):
    conn = _conn()
    try:
        return cp.remove_creators(conn, cid, [creator_id])
    finally:
        conn.close()


@router.get("/{cid}/report")
def report(cid: int):
    conn = _conn()
    try:
        r = cp.report(conn, cid)
        if not r:
            raise HTTPException(404, "Campaign not found")
        return r
    finally:
        conn.close()


@router.get("/{cid}/report.csv")
def report_csv(cid: int):
    conn = _conn()
    try:
        data = cp.report_csv(conn, cid)
    finally:
        conn.close()
    if data is None:
        raise HTTPException(404, "Campaign not found")
    return Response(data, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="campaign_{cid}_report.csv"'})


@router.post("/{cid}/suggest")
async def suggest(cid: int, request: Request):
    body = await _json(request)
    limit = body.get("limit", 20)
    if not isinstance(limit, int) or isinstance(limit, bool):
        raise HTTPException(400, "limit must be an integer")

    def run():
        conn = _conn()
        try:
            return cp.suggest(conn, cid, limit, use_ai=body.get("ai") is True)
        finally:
            conn.close()
    r = await run_in_threadpool(run)
    if r is None:
        raise HTTPException(404, "Campaign not found")
    return r


@router.post("/{cid}/proposal")
async def proposal(cid: int, request: Request):
    body = await _json(request)

    def run():
        conn = _conn()
        try:
            return cp.draft_proposal(conn, cid, use_ai=body.get("ai") is not False)
        finally:
            conn.close()
    r = await run_in_threadpool(run)
    if r is None:
        raise HTTPException(404, "Campaign not found")
    return r


@router.post("/{cid}/outreach")
async def outreach(cid: int, request: Request):
    body = await _json(request)
    creator_id = body.get("creator_id")
    if not isinstance(creator_id, int) or isinstance(creator_id, bool):
        raise HTTPException(400, "creator_id must be an integer")

    def run():
        conn = _conn()
        try:
            return cp.draft_outreach(conn, cid, creator_id, use_ai=body.get("ai") is not False)
        finally:
            conn.close()
    r = await run_in_threadpool(run)
    if r is None:
        raise HTTPException(404, "Campaign or creator not found")
    return r
