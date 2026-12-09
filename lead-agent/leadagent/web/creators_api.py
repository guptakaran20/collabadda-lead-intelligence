"""Creators database endpoints (/api/creators). Included by api.py. Stats refresh uses official APIs only."""
import os

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from email.parser import BytesParser
from email.policy import default as _email_policy

from .. import creator_discovery as cd, creators as cr, db

router = APIRouter(prefix="/creators")


def _conn():
    return db.connect(os.environ.get("LEADAGENT_DB") or None)


async def _json(request):
    try:
        v = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Expected a JSON body")
    return v if isinstance(v, dict) else {}


def _ids(body, max_n=2000):
    ids = body.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise HTTPException(400, "ids must be a non-empty list of integers")
    if len(ids) > max_n:
        raise HTTPException(400, f"At most {max_n} ids at once")
    return ids


@router.get("")
def search(request: Request):
    conn = _conn()
    try:
        return cr.search(conn, dict(request.query_params))
    finally:
        conn.close()


@router.post("")
async def create(request: Request):
    body = await _json(request)
    conn = _conn()
    try:
        return cr.get(conn, cr.create(conn, body, source="manual"))
    except cr.Duplicate as e:
        raise HTTPException(409, f"{e} (creator #{e.creator_id})")
    except cr.CreatorError as e:
        raise HTTPException(400, str(e))
    finally:
        conn.close()


@router.get("/status")
def status():
    conn = _conn()
    try:
        cr.ensure_schema(conn)
        return cr.status(conn)
    finally:
        conn.close()


@router.get("/export.csv")
def export_csv(request: Request):
    conn = _conn()
    try:
        p = dict(request.query_params)
        p.update(page="1", per_page="200")
        if any(k in p for k in ("q", "platform", "niche", "tier", "city", "language", "min_followers", "max_followers",
                                "min_er", "max_rate", "status")):
            where, args = cr._where(p)  # same filters as the table
            rows = conn.execute(f"SELECT * FROM creators{where} ORDER BY id", args).fetchall()
            data = cr.export_csv(conn, rows)
        else:
            data = cr.export_csv(conn)
    finally:
        conn.close()
    return Response(data, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="creators.csv"'})


@router.post("/import")
async def import_upload(request: Request):
    ctype = request.headers.get("content-type", "")
    if not ctype.startswith("multipart/form-data"):
        raise HTTPException(400, "Expected multipart/form-data")
    cl = request.headers.get("content-length") or "0"
    if not cl.isdigit():
        raise HTTPException(400, "Bad Content-Length")
    if int(cl) > cr.MAX_IMPORT_BYTES + 4096:
        raise HTTPException(413, "File too large (max 5 MB)")
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > cr.MAX_IMPORT_BYTES + 4096:
            raise HTTPException(413, "File too large (max 5 MB)")
    msg = BytesParser(policy=_email_policy).parsebytes(
        b"Content-Type: " + ctype.encode() + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
    part = next((p for p in msg.iter_parts() if p.get_filename()), None) if msg.is_multipart() else None
    if part is None:
        raise HTTPException(400, "No file in upload")
    name = os.path.basename(part.get_filename().replace("\\", "/")).lower()
    if not name.endswith((".csv", ".txt")):
        raise HTTPException(400, "Only .csv files are allowed")
    try:
        text = cr.check_upload_bytes(part.get_payload(decode=True) or b"")
    except cr.CreatorError as e:
        raise HTTPException(413 if "large" in str(e) else 400, str(e))
    conn = _conn()
    try:
        return cr.import_csv(conn, text)
    except cr.CreatorError as e:
        raise HTTPException(400, str(e))
    finally:
        conn.close()


@router.post("/refresh")
async def refresh(request: Request):
    """Pull followers / recent-post averages from YouTube Data API v3 and Instagram Business Discovery."""
    body = await _json(request)
    ids = _ids(body, 200)

    def run():
        conn = _conn()
        try:
            cr.ensure_schema(conn)
            return cr.refresh_stats(conn, ids)
        finally:
            conn.close()
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(run)


@router.post("/discover/youtube")
async def discover_youtube(request: Request):
    """Find channels by niche query via the official YouTube Data API (100 + 1 units)."""
    body = await _json(request)
    from starlette.concurrency import run_in_threadpool

    def run():
        conn = _conn()
        try:
            return cd.search_youtube(
                conn, body.get("query"), region=body.get("region") or "IN", language=body.get("language") or None,
                max_results=body.get("max_results") or 25, min_subscribers=body.get("min_subscribers") or 0)
        finally:
            conn.close()
    try:
        return await run_in_threadpool(run)
    except cr.ApiNotConfigured as e:
        raise HTTPException(400, str(e))
    except cr.QuotaExceeded as e:
        raise HTTPException(429, str(e))
    except cr.CreatorError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))


@router.post("/discover/add")
async def discover_add(request: Request):
    body = await _json(request)
    niche = body.get("niche")
    conn = _conn()
    try:
        return cd.add_candidates(conn, body.get("candidates"), niche if isinstance(niche, str) and niche.strip() else None)
    except cr.CreatorError as e:
        raise HTTPException(400, str(e))
    finally:
        conn.close()


@router.post("/bulk")
async def bulk(request: Request):
    """Bulk status change / delete: {ids, status?|delete:true}."""
    body = await _json(request)
    ids = _ids(body)
    conn = _conn()
    try:
        cr.ensure_schema(conn)
        if body.get("delete") is True:
            return {"deleted": sum(cr.delete(conn, i) for i in ids)}
        st = body.get("status")
        if st not in cr.STATUSES:
            raise HTTPException(400, "status must be prospect, active or blacklisted")
        n = 0
        for i in ids:
            n += conn.execute("UPDATE creators SET status=? WHERE id=?", (st, i)).rowcount
        conn.commit()
        return {"updated": n}
    finally:
        conn.close()


@router.get("/{creator_id}")
def one(creator_id: int):
    conn = _conn()
    try:
        c = cr.get(conn, creator_id)
        if not c:
            raise HTTPException(404, "Creator not found")
        try:
            c["campaigns"] = [dict(r) for r in conn.execute(
                "SELECT cc.campaign_id, cc.stage, cc.agreed_fee, cc.views, ca.name FROM campaign_creators cc "
                "JOIN campaigns ca ON ca.id=cc.campaign_id WHERE cc.creator_id=? ORDER BY cc.id DESC", (creator_id,))]
        except Exception:  # noqa: BLE001 - campaigns tables not created yet
            c["campaigns"] = []
        return c
    finally:
        conn.close()


@router.patch("/{creator_id}")
async def patch(creator_id: int, request: Request):
    body = await _json(request)
    conn = _conn()
    try:
        c = cr.update(conn, creator_id, body)
        if not c:
            raise HTTPException(404, "Creator not found")
        return c
    except cr.Duplicate as e:
        raise HTTPException(409, str(e))
    except cr.CreatorError as e:
        raise HTTPException(400, str(e))
    finally:
        conn.close()


@router.delete("/{creator_id}")
def remove(creator_id: int):
    conn = _conn()
    try:
        return {"deleted": cr.delete(conn, creator_id)}
    finally:
        conn.close()
