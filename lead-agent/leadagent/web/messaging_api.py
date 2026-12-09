"""Messaging endpoints (/api/messaging): inbox, outbox / approval queue, templates, sequences. Nothing here ever
sends without a human approval step; sending only happens in POST /send-approved (and the scheduler hook), within caps.
Included by api.py (or app.py) with `router.include_router(messaging_router)`."""
import os

from fastapi import APIRouter, HTTPException, Request

from .. import db, messaging
from ..messaging import channels, sequences, store
from ..messaging.store import MessagingError

router = APIRouter(prefix="/messaging")


def _conn():
    conn = db.connect(os.environ.get("LEADAGENT_DB") or None)
    store.ensure_schema(conn)
    return conn


async def _json(request):
    try:
        v = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Expected a JSON body")
    return v if isinstance(v, dict) else {}


def _who(request):
    u = getattr(request.state, "user", None)
    return str(u)[:80] if u else "dashboard"


def _int(v, name):
    if isinstance(v, bool) or not isinstance(v, int):
        raise HTTPException(400, f"{name} must be an integer")
    return v


def _run(fn, *a, **kw):
    """Open a connection, run fn(conn, ...), map MessagingError / ChannelError to HTTP errors."""
    conn = _conn()
    try:
        return fn(conn, *a, **kw)
    except MessagingError as e:
        raise HTTPException(e.status, e.msg)
    except channels.ChannelError as e:
        raise HTTPException(502, e.msg)
    finally:
        conn.close()


def _convo_for(conn, body):
    """Conversation from conversation_id, or from recipient_type + recipient_id + channel."""
    if body.get("conversation_id") is not None:
        return _int(body["conversation_id"], "conversation_id")
    rid = _int(body.get("recipient_id"), "recipient_id")
    return store.get_or_create_conversation(conn, body.get("channel"), body.get("recipient_type"), rid)["id"]


# ---------------------------------------------------------------- status / templates
@router.get("/status")
def get_status():
    return _run(store.status)


@router.get("/templates")
def get_templates():
    return _run(lambda c: {"templates": store.list_templates(c)})


@router.post("/templates/sync")
def post_sync_templates():
    return _run(store.sync_templates)


# ---------------------------------------------------------------- conversations
@router.get("/conversations")
def get_conversations(channel: str = "", needs_reply: bool = False, q: str = "", page: int = 1, per_page: int = 60):
    rows, total = _run(store.list_conversations, channel or None, needs_reply, q.strip() or None, page,
                       max(1, min(per_page, 200)))
    return {"conversations": rows, "total": total}


@router.post("/conversations")
async def post_conversation(request: Request):
    body = await _json(request)

    def go(conn):
        if body.get("address"):
            c = store.get_or_create_conversation(conn, body.get("channel"), body.get("recipient_type"),
                                                 body.get("recipient_id"), address=body["address"], name=body.get("name"))
        else:
            c = store.get_or_create_conversation(conn, body.get("channel"), body.get("recipient_type"),
                                                 _int(body.get("recipient_id"), "recipient_id"))
        return store.get_thread(conn, c["id"])
    return _run(go)


@router.get("/conversations/{conv_id}")
def get_conversation(conv_id: int):
    return _run(store.get_thread, conv_id)


@router.post("/conversations/{conv_id}/read")
def post_read(conv_id: int):
    def go(conn):
        store.get_conversation(conn, conv_id)
        store.mark_read(conn, conv_id)
        return {"ok": True}
    return _run(go)


@router.post("/conversations/{conv_id}/opt-out")
def post_opt_out(conv_id: int):
    def go(conn):
        store.opt_out(conn, conv_id, "marked opted out in the dashboard")
        return store.get_thread(conn, conv_id)
    return _run(go)


# ---------------------------------------------------------------- drafts / outbox
@router.post("/drafts")
async def post_draft(request: Request):
    b = await _json(request)

    def go(conn):
        cid = _convo_for(conn, b)
        return store.create_draft(
            conn, cid, body=b.get("body"), template_name=b.get("template_name") or None, language=b.get("language"),
            params=b.get("params"), subject=b.get("subject"), category=b.get("category"), created_by=_who(request))
    return _run(go)


@router.post("/drafts/ai")
async def post_ai_draft(request: Request):
    b = await _json(request)

    def go(conn):
        return store.ai_draft(conn, _convo_for(conn, b), str(b.get("goal") or ""), created_by=_who(request))
    return _run(go)


@router.get("/messages")
def get_messages(status: str = "", channel: str = "", direction: str = "out", page: int = 1, per_page: int = 100):
    rows, total = _run(store.list_messages, status or None, channel or None, "in" if direction == "in" else "out",
                       page, max(1, min(per_page, 300)))
    return {"messages": rows, "total": total}


@router.patch("/messages/{message_id}")
async def patch_message(message_id: int, request: Request):
    b = await _json(request)
    fields = {k: b[k] for k in ("body", "template_name", "language", "params", "subject", "category") if k in b}
    return _run(lambda c: store.update_draft(c, message_id, **fields))


@router.post("/messages/approve")
async def post_bulk_approve(request: Request):
    b = await _json(request)
    ids = b.get("ids")
    if not isinstance(ids, list):
        raise HTTPException(400, "ids must be a list of integers")
    return _run(lambda c: store.approve(c, ids, _who(request)))


@router.post("/messages/{message_id}/approve")
def post_approve(message_id: int, request: Request):
    def go(conn):
        r = store.approve(conn, [message_id], _who(request))
        if r["blocked"]:
            raise MessagingError(409, "Blocked: the contact is opted out or on the do-not-contact list")
        if not r["approved"]:
            raise MessagingError(409, "Only drafts can be approved")
        return store.msg_dict(store._msg(conn, message_id))
    return _run(go)


@router.post("/messages/{message_id}/reject")
def post_reject(message_id: int, request: Request):
    return _run(lambda c: store.reject(c, message_id, _who(request)))


@router.post("/messages/{message_id}/requeue")
def post_requeue(message_id: int):
    return _run(store.requeue, message_id)


@router.post("/send-approved")
async def post_send_approved(request: Request):
    b = await _json(request)
    limit = b.get("limit", 20)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise HTTPException(400, "limit must be an integer from 1 to 100")
    return _run(lambda c: store.send_approved(c, limit, pause=1))


# ---------------------------------------------------------------- sequences
@router.get("/sequences")
def get_sequences():
    return _run(lambda c: {"sequences": sequences.list_sequences(c)})


@router.post("/sequences")
async def post_sequence(request: Request):
    b = await _json(request)
    return _run(lambda c: sequences.create_sequence(
        c, b.get("name"), b.get("channel"), b.get("steps"), bool(b.get("stop_on_reply", True)),
        bool(b.get("auto_approve_followups", False))))


@router.patch("/sequences/{seq_id}")
async def patch_sequence(seq_id: int, request: Request):
    b = await _json(request)
    fields = {k: b[k] for k in ("name", "steps", "stop_on_reply", "auto_approve_followups") if k in b}
    return _run(lambda c: sequences.update_sequence(c, seq_id, **fields))


@router.delete("/sequences/{seq_id}")
def delete_sequence(seq_id: int):
    def go(conn):
        sequences.archive_sequence(conn, seq_id)
        return {"ok": True}
    return _run(go)


@router.post("/sequences/{seq_id}/enroll")
async def post_enroll(seq_id: int, request: Request):
    b = await _json(request)

    def go(conn):
        recips = []
        if b.get("list_id") is not None:
            recips += sequences.recipients_from_list(conn, _int(b["list_id"], "list_id"))
        for r in b.get("recipients") or []:
            if not isinstance(r, dict) or r.get("type") not in ("person", "lead", "creator"):
                raise MessagingError(400, "recipients must be {type: person|lead|creator, id}")
            recips.append((r["type"], _int(r.get("id"), "recipient id")))
        cids = b.get("conversation_ids") or []
        if not isinstance(cids, list) or not all(isinstance(i, int) for i in cids):
            raise MessagingError(400, "conversation_ids must be a list of integers")
        if not recips and not cids:
            raise MessagingError(400, "Nothing to enrol: give list_id, recipients or conversation_ids")
        return sequences.enroll(conn, seq_id, recips, cids)
    return _run(go)


@router.get("/enrollments")
def get_enrollments(sequence_id: int = 0, status: str = "", page: int = 1, per_page: int = 100):
    rows, total = _run(sequences.list_enrollments, sequence_id or None, status or None, page, max(1, min(per_page, 300)))
    return {"enrollments": rows, "total": total}


@router.post("/enrollments/{enrollment_id}/stop")
def post_stop_enrollment(enrollment_id: int):
    def go(conn):
        sequences.stop_enrollment(conn, enrollment_id)
        return {"ok": True}
    return _run(go)


@router.post("/tick")
def post_tick():
    """Create drafts for due sequence steps now (the scheduler does this automatically)."""
    return _run(sequences.tick)
