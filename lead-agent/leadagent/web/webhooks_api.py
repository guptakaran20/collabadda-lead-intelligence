"""Public webhook endpoints (/api/webhooks/*). They are called by Meta, not by the dashboard, so they cannot carry the
dashboard's login or the X-Requested-With CSRF header. Authenticity comes from the X-Hub-Signature-256 HMAC (app
secret), checked on the raw body before anything is parsed. See messaging/webhook.py for the logic."""
import json
import os

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, PlainTextResponse

from .. import db
from ..messaging import channels, store, webhook

router = APIRouter(prefix="/webhooks")
MAX_BODY = 2_000_000


@router.get("/whatsapp")
def verify(request: Request):
    """Meta's one-time handshake: echo hub.challenge when hub.verify_token matches WA_VERIFY_TOKEN."""
    challenge = webhook.verify_challenge(dict(request.query_params), channels.wa_config()["verify_token"])
    if challenge is None:
        return PlainTextResponse("Forbidden", status_code=403)
    return PlainTextResponse(challenge)


def _process(payload):
    conn = db.connect(os.environ.get("LEADAGENT_DB") or None)
    try:
        store.ensure_schema(conn)
        cfg = channels.wa_config()
        text = (os.environ.get("WA_OPTOUT_CONFIRMATION") or "").strip()[:300] or None
        client = channels.WhatsAppClient(cfg) if text and not channels.wa_missing(cfg) else None
        return webhook.handle_payload(conn, payload, text, client)
    finally:
        conn.close()


@router.post("/whatsapp")
async def receive(request: Request):
    cfg = channels.wa_config()
    raw = await request.body()
    if len(raw) > MAX_BODY or not channels.verify_signature(raw, request.headers.get("x-hub-signature-256"),
                                                            cfg["app_secret"]):
        return JSONResponse({"detail": "invalid signature"}, status_code=403)
    try:
        payload = json.loads(raw)
    except ValueError:
        return JSONResponse({"detail": "invalid JSON"}, status_code=400)
    await run_in_threadpool(_process, payload)  # a database error -> 500, so Meta retries (inbound is de-duplicated)
    return {"ok": True}
