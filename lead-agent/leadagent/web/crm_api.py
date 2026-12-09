"""Brand CRM endpoints (/api/crm). Included by web/app.py. Works in open mode (no users) and with logins."""
import os

from fastapi import APIRouter, HTTPException, Request

from .. import auth, crm, db

router = APIRouter(prefix="/api/crm")


def _conn():
    conn = db.connect(os.environ.get("LEADAGENT_DB") or None)
    crm.ensure_schema(conn)
    return conn


async def _json(request):
    try:
        v = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Expected a JSON body")
    return v if isinstance(v, dict) else {}


def _uid(request):
    u = auth.current_user(request)
    return u["id"] if u else None


def _owner_param(request, owner):
    if owner == "me":
        u = auth.current_user(request)
        if not u:
            raise HTTPException(400, "owner=me needs a logged-in user")
        return str(u["id"])
    return owner


def _run(fn):
    conn = _conn()
    try:
        return fn(conn)
    except crm.CrmError as e:
        raise HTTPException(e.status, str(e))
    finally:
        conn.close()


@router.get("/meta")
def meta(request: Request):
    me = auth.current_user(request)
    return _run(lambda c: {"stages": [{"key": s, "label": crm.LABELS[s]} for s in crm.STAGES], "active": crm.ACTIVE,
                           "closed": crm.CLOSED, "owners": crm.owners(c), "auth_enabled": auth.users_exist(c), "me": me})


@router.get("/board")
def board(request: Request, owner: str = "", min_score: str = "", q: str = "", per_column: int = 25):
    return _run(lambda c: crm.board(c, _owner_param(request, owner), min_score, q, per_column))


@router.get("/summary")
def summary(request: Request, owner: str = ""):
    return _run(lambda c: crm.summary(c, _owner_param(request, owner)))


@router.get("/stages")
def stages(ids: str = ""):
    try:
        nums = [int(x) for x in ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(400, "ids must be comma-separated numbers")
    return _run(lambda c: {"stages": {str(k): v for k, v in crm.stages_for(c, nums).items()}})


@router.get("/leads/{lead_id}")
def get_lead(lead_id: int):
    return _run(lambda c: crm.get_lead_crm(c, lead_id))


@router.patch("/leads/{lead_id}")
async def patch_lead(request: Request, lead_id: int):
    body = await _json(request)
    allowed = {k: body[k] for k in ("crm_stage", "owner_id", "deal_value", "next_action", "next_action_at", "lost_reason") if k in body}
    uid = _uid(request)
    return _run(lambda c: crm.update_lead(c, lead_id, uid, allowed))


@router.get("/leads/{lead_id}/notes")
def notes(lead_id: int):
    return _run(lambda c: {"notes": crm.list_notes(c, lead_id)})


@router.post("/leads/{lead_id}/notes")
async def add_note(request: Request, lead_id: int):
    body = await _json(request)
    uid = _uid(request)
    return _run(lambda c: {"note": crm.add_note(c, lead_id, uid, body.get("body"))})


@router.delete("/notes/{note_id}")
def delete_note(request: Request, note_id: int):
    user = auth.current_user(request)
    return _run(lambda c: {"ok": True, "lead_id": crm.delete_note(c, note_id, user)})


@router.get("/leads/{lead_id}/activity")
def activity(lead_id: int, limit: int = 100):
    return _run(lambda c: {"activity": crm.activity(c, lead_id, limit)})
