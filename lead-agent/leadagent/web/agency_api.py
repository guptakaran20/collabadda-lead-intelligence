"""Agency operations endpoints (/api/agency): calendar and creator payouts. Mounted by api.py."""
import os

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from .. import agency, db

router = APIRouter(prefix="/agency")


def _conn():
    conn = db.connect(os.environ.get("LEADAGENT_DB") or None)
    agency.ensure_schema(conn)
    return conn


async def _json(request):
    try:
        v = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Expected a JSON body")
    return v if isinstance(v, dict) else {}


def _err(e):
    return HTTPException(404 if isinstance(e, agency.NotFound) else 400, str(e))


@router.get("/calendar")
def calendar(start: str = "", end: str = ""):
    conn = _conn()
    try:
        return agency.calendar(conn, start or None, end or None)
    except agency.AgencyError as e:
        raise _err(e)
    finally:
        conn.close()


@router.get("/payouts.csv")
def payouts_csv(status: str = "all"):
    conn = _conn()
    try:
        data = agency.payouts_csv(conn, status)
    except agency.AgencyError as e:
        raise _err(e)
    finally:
        conn.close()
    return Response(data, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="payouts.csv"'})


@router.get("/payouts")
def payouts(status: str = "all"):
    conn = _conn()
    try:
        return agency.payouts(conn, status)
    except agency.AgencyError as e:
        raise _err(e)
    finally:
        conn.close()


@router.post("/payouts/{campaign_id}/{creator_id}")
async def update_payout(campaign_id: int, creator_id: int, request: Request):
    body = await _json(request)
    conn = _conn()
    try:
        return agency.update_payout(conn, campaign_id, creator_id, body)
    except agency.AgencyError as e:
        raise _err(e)
    finally:
        conn.close()
