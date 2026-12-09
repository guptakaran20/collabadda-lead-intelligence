"""WhatsApp Cloud API webhook logic (no FastAPI here, so it is easy to test).

- verify_challenge(): the GET handshake Meta does once when you save the callback URL.
- handle_payload(): inbound messages + delivery statuses. STOP-style messages opt the contact out.
Signature checking itself lives in channels.verify_signature and is enforced by web/webhooks_api.py."""
import hmac
import re
import time
import unicodedata
from datetime import datetime, timezone

from .. import db
from . import channels, store

STATUS_ORDER = {"sent": 1, "delivered": 2, "read": 3}
# 131026 undeliverable / 131030 not in allowed list / 133010 not registered: the number is a dead end for sequences
BOUNCE_CODES = {"131026", "133010"}

OPT_OUT_PHRASES = (
    "stop", "stop all", "stopall", "unsubscribe", "opt out", "optout", "remove me", "do not message", "dont message",
    "do not contact", "dont contact", "band karo", "band kar do", "bandh karo", "mat bhejo", "message mat karo",
    "unsubscribe me", "cancel subscription", "बंद करो", "बंद कर दो", "मत भेजो",
)


def verify_challenge(params, verify_token):
    """-> challenge string when mode=subscribe and the token matches, else None."""
    if not verify_token or params.get("hub.mode") != "subscribe":
        return None
    given = params.get("hub.verify_token") or ""
    if not hmac.compare_digest(given.encode(), verify_token.encode()):
        return None
    return params.get("hub.challenge") or ""


def _norm_text(t):
    t = unicodedata.normalize("NFKC", str(t or "")).lower()
    t = re.sub(r"[^\w\sऀ-ॿ]", " ", t)  # punctuation off, keep Devanagari
    return " ".join(t.split())


def is_opt_out(text):
    """True for 'STOP', 'Unsubscribe', 'please stop messaging me', 'band karo' ... Short messages only (<= 6 words)
    so a long reply that merely contains the word 'stop' is not treated as an opt-out."""
    t = _norm_text(text)
    if not t or len(t.split()) > 6:
        return False
    padded = f" {t} "
    return any(f" {p} " in padded for p in OPT_OUT_PHRASES)


def _text_of(m):
    t = m.get("type")
    if t == "text":
        return (m.get("text") or {}).get("body") or ""
    if t == "button":
        return (m.get("button") or {}).get("text") or ""
    if t == "interactive":
        i = m.get("interactive") or {}
        return ((i.get("button_reply") or i.get("list_reply") or {}).get("title")) or ""
    return f"[{t or 'unknown'} message]"


def _ts(v):
    try:
        return store.iso(datetime.fromtimestamp(int(v), tz=timezone.utc))
    except (TypeError, ValueError, OverflowError, OSError):
        return store.iso(store.utcnow())


def _inbound(conn, m, names, optout_confirmation, client, out):
    mid = m.get("id")
    if mid and conn.execute("SELECT 1 FROM messages WHERE provider_id=? AND direction='in'", (mid,)).fetchone():
        out["duplicates"] += 1  # Meta retries deliveries
        return
    digits = re.sub(r"\D", "", m.get("from") or "")
    address = store.normalize_phone("+" + digits) if digits else None
    if not address:
        out["ignored"] += 1
        return
    rtype, rid, pname, company = store.find_recipient_by_phone(conn, address)
    convo = store.get_or_create_conversation(conn, "whatsapp", rtype, rid, address=address,
                                             name=pname or names.get(digits) or None, company=company)
    text, when = _text_of(m), _ts(m.get("timestamp"))
    conn.execute("INSERT INTO messages(conversation_id,direction,channel,body,status,provider_id,created_by,created_at,"
                 "sent_at) VALUES(?,?,?,?,'received',?,'contact',?,?)",
                 (convo["id"], "in", "whatsapp", text, mid, when, when))
    last = store.parse_ts(convo["last_inbound_at"])
    if last is None or last < store.parse_ts(when):
        conn.execute("UPDATE conversations SET last_inbound_at=? WHERE id=?", (when, convo["id"]))
    conn.execute("UPDATE conversations SET unread=unread+1 WHERE id=?", (convo["id"],))
    out["inbound"] += 1
    if is_opt_out(text):
        store.opt_out(conn, convo["id"], "opted out via WhatsApp: " + text[:40])
        out["opt_outs"] += 1
        _confirm_opt_out(conn, convo["id"], digits, optout_confirmation, client)
        return
    # a real reply: stop sequences that are set to stop on reply
    conn.execute("UPDATE enrollments SET status='stopped', stop_reason='replied', updated_at=? WHERE status='active' "
                 "AND conversation_id=? AND sequence_id IN (SELECT id FROM sequences WHERE stop_on_reply=1)",
                 (db.now(), convo["id"]))
    conn.commit()


def _confirm_opt_out(conn, conv_id, digits, text, client):
    """Optional one-line confirmation, sent inside the 24h window we just opened. Off unless WA_OPTOUT_CONFIRMATION set."""
    conn.commit()
    if not text or client is None:
        return
    try:
        pid = client.send_text(digits, text)
    except channels.ChannelError:
        return
    now = db.now()
    conn.execute("INSERT INTO messages(conversation_id,direction,channel,category,body,status,provider_id,created_by,"
                 "approved_by,created_at,sent_at) VALUES(?,?,?,?,?,'sent',?,'system:opt-out','system:opt-out',?,?)",
                 (conv_id, "out", "whatsapp", "service", text, pid, now, now))
    conn.execute("UPDATE conversations SET last_outbound_at=? WHERE id=?", (now, conv_id))
    conn.commit()


def _status(conn, s, out):
    pid, st = s.get("id"), str(s.get("status") or "").lower()
    row = conn.execute("SELECT * FROM messages WHERE provider_id=? AND direction='out'", (pid,)).fetchone() if pid else None
    if not row or st not in ("sent", "delivered", "read", "failed"):
        out["ignored"] += 1
        return
    when = _ts(s.get("timestamp"))
    pricing = s.get("pricing") or {}
    if pricing.get("category"):  # Meta tells us the billing category of the delivered message
        conn.execute("UPDATE messages SET category=? WHERE id=?", (str(pricing["category"]).lower(), row["id"]))
    if st == "failed":
        errs = s.get("errors") or [{}]
        e = errs[0] if isinstance(errs[0], dict) else {}
        code = str(e.get("code") or "")
        msg = f"{code}: {e.get('title') or e.get('message') or 'delivery failed'}"[:300]
        conn.execute("UPDATE messages SET status='failed', error=?, error_code=? WHERE id=?", (msg, code or None, row["id"]))
        if code in BOUNCE_CODES:
            store.stop_enrollments(conn, row["conversation_id"], "bounce")
        else:
            store.stop_enrollments(conn, row["conversation_id"], "delivery_failed")
    elif STATUS_ORDER.get(st, 0) > STATUS_ORDER.get(row["status"], 0):  # never move backwards (events can arrive late)
        col = {"sent": "sent_at", "delivered": "delivered_at", "read": "read_at"}[st]
        conn.execute(f"UPDATE messages SET status=?, {col}=COALESCE({col},?) WHERE id=?", (st, when, row["id"]))
    out["statuses"] += 1
    conn.commit()


def handle_payload(conn, payload, optout_confirmation=None, client=None):
    """Process one verified webhook body. -> counters. Never raises on odd shapes, only on database errors."""
    store.ensure_schema(conn)
    out = {"inbound": 0, "statuses": 0, "opt_outs": 0, "duplicates": 0, "ignored": 0}
    if not isinstance(payload, dict):
        return out
    for entry in payload.get("entry") or []:
        for ch in (entry.get("changes") or []) if isinstance(entry, dict) else []:
            if not isinstance(ch, dict) or ch.get("field") not in (None, "messages"):
                continue
            v = ch.get("value") or {}
            names = {re.sub(r"\D", "", c.get("wa_id") or ""): (c.get("profile") or {}).get("name")
                     for c in v.get("contacts") or [] if isinstance(c, dict)}
            for m in v.get("messages") or []:
                if isinstance(m, dict):
                    _inbound(conn, m, names, optout_confirmation, client, out)
            for s in v.get("statuses") or []:
                if isinstance(s, dict):
                    _status(conn, s, out)
    conn.commit()
    return out
