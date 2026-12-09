"""Messaging core: schema, phone normalisation, conversations, the draft -> approve -> send workflow, daily caps,
suppression checks and AI drafting.

Safety rules (do not loosen):
- Every outbound message starts as a DRAFT and is only dispatched after a human APPROVES it.
- Suppression (phone / email / domain / person) and opted_out are checked when drafting AND again when sending.
- Hard daily caps per channel (WA_DAILY_CAP default 50, EMAIL_DAILY_CAP default 100). Ramp up slowly: a new
  WhatsApp number / mailbox should start at ~10-20 a day for the first week and only then grow.
- WhatsApp free-form text is only allowed inside the 24-hour customer-service window; business-initiated
  contact must use an approved template.
- Meta prices per delivered message by category (marketing / utility / service). We store the category of every send
  and show counts only; no prices are hardcoded."""
import json
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import phonenumbers

from .. import db, prospect
from . import channels
from .channels import ChannelError

CHANNELS = ("whatsapp", "email")
RTYPES = ("person", "lead", "creator", "unknown")
WINDOW_HOURS = 24
MAX_BULK_APPROVE = 50
DEFAULT_CAPS = {"whatsapp": 50, "email": 100}
CAP_ENV = {"whatsapp": "WA_DAILY_CAP", "email": "EMAIL_DAILY_CAP"}
RAMP_NOTE = ("Ramp up slowly: start a new WhatsApp number or mailbox at 10-20 messages a day for the first week, "
             "then grow; bulk cold messaging gets numbers blocked and domains blacklisted.")

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  channel TEXT NOT NULL, recipient_type TEXT NOT NULL DEFAULT 'unknown', recipient_id INTEGER,
  address TEXT NOT NULL, name TEXT, company TEXT,
  opted_out INTEGER NOT NULL DEFAULT 0, opted_out_at TEXT,
  last_inbound_at TEXT, last_outbound_at TEXT, unread INTEGER NOT NULL DEFAULT 0, created_at TEXT,
  UNIQUE(channel, address)
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id INTEGER NOT NULL REFERENCES conversations(id),
  direction TEXT NOT NULL CHECK(direction IN ('in','out')), channel TEXT NOT NULL,
  template_name TEXT, template_lang TEXT, params_json TEXT, subject TEXT, category TEXT, body TEXT,
  status TEXT NOT NULL, provider_id TEXT, error TEXT, error_code TEXT,
  created_by TEXT, approved_by TEXT, ai INTEGER NOT NULL DEFAULT 0, enrollment_id INTEGER,
  created_at TEXT, approved_at TEXT, sent_at TEXT, delivered_at TEXT, read_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_msg_conv ON messages(conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_msg_status ON messages(status);
CREATE INDEX IF NOT EXISTS idx_msg_provider ON messages(provider_id);
CREATE TABLE IF NOT EXISTS sequences (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL, channel TEXT NOT NULL, steps_json TEXT NOT NULL,
  stop_on_reply INTEGER NOT NULL DEFAULT 1, auto_approve_followups INTEGER NOT NULL DEFAULT 0,
  archived INTEGER NOT NULL DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS enrollments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sequence_id INTEGER NOT NULL REFERENCES sequences(id), conversation_id INTEGER NOT NULL REFERENCES conversations(id),
  step INTEGER NOT NULL DEFAULT 0, next_run_at TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','stopped','completed')),
  stop_reason TEXT, started_at TEXT, updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_enroll_due ON enrollments(status, next_run_at);
CREATE TABLE IF NOT EXISTS wa_templates (
  name TEXT NOT NULL, language TEXT NOT NULL, status TEXT, category TEXT, body_text TEXT,
  params_needed INTEGER NOT NULL DEFAULT 0, sendable INTEGER NOT NULL DEFAULT 1, components_json TEXT, synced_at TEXT,
  PRIMARY KEY(name, language)
);
"""
_READY = set()


class MessagingError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status, self.msg = status, msg


def ensure_schema(conn):
    try:
        key = conn.execute("PRAGMA database_list").fetchone()["file"] or id(conn)
    except Exception:  # noqa: BLE001
        key = id(conn)
    if key in _READY and os.path.exists(str(key)):
        return
    conn.executescript(SCHEMA)
    _READY.add(key)


# ---------------------------------------------------------------- time / env
def utcnow():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_ts(s):
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _env_int(key, default, lo=0, hi=100000, env=None):
    try:
        return max(lo, min(hi, int((env if env is not None else os.environ).get(key, ""))))
    except ValueError:
        return default


# ---------------------------------------------------------------- phone / address
def normalize_phone(raw, region="IN"):
    """-> E.164 like '+919812345678', or None when it is not a valid number. Bare 10-digit numbers are Indian."""
    s = str(raw or "").strip()
    if not s:
        return None
    if s.startswith("00"):
        s = "+" + s[2:]
    try:
        n = phonenumbers.parse(s, None if s.startswith("+") else region)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(n):
        return None
    return phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.E164)


def phone_digits(e164):
    return re.sub(r"\D", "", e164 or "")


def normalize_address(channel, raw):
    if channel == "whatsapp":
        return normalize_phone(raw)
    e = str(raw or "").strip().lower()
    return e if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e) else None


# ---------------------------------------------------------------- caps
def _day(now=None):
    return (now or utcnow()).strftime("%Y-%m-%d")


def daily_cap(channel, env=None):
    return _env_int(CAP_ENV[channel], DEFAULT_CAPS[channel], 0, 100000, env)


def sent_today(conn, channel, now=None):
    r = db.get_setting(conn, f"msg_sent:{channel}:{_day(now)}", "0")
    try:
        return int(r)
    except ValueError:
        return 0


def _bump_sent(conn, channel, now=None):
    conn.execute("INSERT INTO settings(key,value) VALUES(?,'1') ON CONFLICT(key) DO UPDATE SET "
                 "value=CAST(value AS INTEGER)+1", (f"msg_sent:{channel}:{_day(now)}",))


# ---------------------------------------------------------------- suppression
def suppression_reason(conn, convo, sup=None):
    """Why we must not message this conversation, or None. Checks opted_out + the do-not-contact table."""
    sup = sup or prospect.Suppressed(conn)
    if convo["opted_out"]:
        return "contact has opted out"
    addr = convo["address"]
    if convo["channel"] == "whatsapp" and sup.phone(addr):
        return "phone is on the do-not-contact list"
    if convo["channel"] == "email" and sup.email(addr):
        return "email or its domain is on the do-not-contact list"
    rt, rid = convo["recipient_type"], convo["recipient_id"]
    if rt == "person" and rid:
        p = conn.execute("SELECT p.id, p.email, l.domain FROM people p LEFT JOIN leads l ON l.id=p.lead_id WHERE p.id=?",
                         (rid,)).fetchone()
        if p and sup.person(p):
            return "person or their company is on the do-not-contact list"
    if rt == "lead" and rid:
        l = conn.execute("SELECT domain FROM leads WHERE id=?", (rid,)).fetchone()
        if l and sup.lead(l["domain"]):
            return "company domain is on the do-not-contact list"
    return None


def _suppress(conn, kind, value, reason):
    conn.execute("INSERT OR IGNORE INTO suppression(kind,value,reason,added_at) VALUES(?,?,?,?)",
                 (kind, value, reason[:200], db.now()))


# ---------------------------------------------------------------- recipients
def _first_phone(conn, lead_id, person_id=None):
    cands = []
    if person_id:
        try:
            cands += [r[0] for r in conn.execute("SELECT phone FROM linkedin_profiles WHERE person_id=? AND "
                                                 "phone IS NOT NULL AND phone!=''", (person_id,))]
        except sqlite3.OperationalError:
            pass
    if lead_id:
        cands += [r[0] for r in conn.execute("SELECT value FROM contacts WHERE lead_id=? AND type='phone' ORDER BY id",
                                             (lead_id,))]
    for c in cands:
        n = normalize_phone(c)
        if n:
            return n
    return None


def _table_cols(conn, table):
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def resolve_recipient(conn, rtype, rid, channel):
    """-> {name, company, address, lead_id}. Raises MessagingError(422) when there is no usable address."""
    if channel not in CHANNELS:
        raise MessagingError(400, "channel must be whatsapp or email")
    if rtype not in ("person", "lead", "creator"):
        raise MessagingError(400, "recipient_type must be person, lead or creator")
    name = company = None
    lead_id = None
    addr = None
    if rtype == "person":
        p = conn.execute("SELECT p.*, l.name AS company FROM people p LEFT JOIN leads l ON l.id=p.lead_id "
                         "WHERE p.id=?", (rid,)).fetchone()
        if not p:
            raise MessagingError(404, "Person not found")
        name, company, lead_id = p["name"], p["company"], p["lead_id"]
        if channel == "whatsapp":
            addr = _first_phone(conn, lead_id, rid)
        else:
            addr = normalize_address("email", p["email"])
            if not addr and lead_id:
                bc = db.best_contacts(conn, lead_id, 1)
                addr = normalize_address("email", bc[0]["value"]) if bc else None
    elif rtype == "lead":
        l = conn.execute("SELECT * FROM leads WHERE id=?", (rid,)).fetchone()
        if not l:
            raise MessagingError(404, "Lead not found")
        name = company = l["name"] or l["domain"]
        lead_id = l["id"]
        if channel == "whatsapp":
            addr = _first_phone(conn, lead_id)
        else:
            bc = db.best_contacts(conn, lead_id, 1)
            addr = normalize_address("email", bc[0]["value"]) if bc else None
    else:  # creator: the table is owned by another module, so read it defensively
        cols = _table_cols(conn, "creators")
        if not cols:
            raise MessagingError(404, "Creators are not set up yet")
        row = conn.execute("SELECT * FROM creators WHERE id=?", (rid,)).fetchone()
        if not row:
            raise MessagingError(404, "Creator not found")
        pick = lambda names: next((row[c] for c in names if c in cols and row[c]), None)
        name = pick(("name", "full_name", "display_name", "handle", "username"))
        if channel == "whatsapp":
            addr = normalize_phone(pick(("whatsapp", "whatsapp_number", "phone", "mobile", "contact_number")))
        else:
            addr = normalize_address("email", pick(("email", "contact_email", "business_email")))
    if not addr:
        raise MessagingError(422, f"No {'phone number' if channel == 'whatsapp' else 'email address'} on file for "
                                  f"{name or 'this recipient'}")
    return {"name": name, "company": company, "address": addr, "lead_id": lead_id}


def find_recipient_by_phone(conn, e164):
    """Link an unknown inbound number to a known person / lead (match on the last 10 digits)."""
    last10 = phone_digits(e164)[-10:]
    if len(last10) < 10:
        return None, None, None, None
    norm = "REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(value,' ',''),'-',''),'+',''),'(',''),')','')"
    r = conn.execute(f"SELECT lead_id FROM contacts WHERE type='phone' AND {norm} LIKE ? LIMIT 1",
                     (f"%{last10}",)).fetchone()
    if not r:
        return None, None, None, None
    lead = conn.execute("SELECT name FROM leads WHERE id=?", (r["lead_id"],)).fetchone()
    cname = lead["name"] if lead else None
    p = conn.execute("SELECT id, name FROM people WHERE lead_id=? ORDER BY COALESCE(persona_score,0) DESC LIMIT 1",
                     (r["lead_id"],)).fetchone()
    if p:
        return "person", p["id"], p["name"], cname
    return "lead", r["lead_id"], cname, cname


def get_or_create_conversation(conn, channel, rtype=None, rid=None, address=None, name=None, company=None):
    ensure_schema(conn)
    if address is None:
        info = resolve_recipient(conn, rtype, rid, channel)
        address, name, company = info["address"], name or info["name"], company or info["company"]
    else:
        address = normalize_address(channel, address)
        if not address:
            raise MessagingError(422, "Not a valid " + ("phone number" if channel == "whatsapp" else "email address"))
        rtype = rtype if rtype in RTYPES else "unknown"
    row = conn.execute("SELECT * FROM conversations WHERE channel=? AND address=?", (channel, address)).fetchone()
    if row:
        if row["recipient_type"] == "unknown" and rtype in ("person", "lead", "creator") and rid:
            conn.execute("UPDATE conversations SET recipient_type=?, recipient_id=?, name=COALESCE(?,name), "
                         "company=COALESCE(?,company) WHERE id=?", (rtype, rid, name, company, row["id"]))
            conn.commit()
            row = conn.execute("SELECT * FROM conversations WHERE id=?", (row["id"],)).fetchone()
        return row
    cur = conn.execute("INSERT INTO conversations(channel,recipient_type,recipient_id,address,name,company,created_at) "
                       "VALUES(?,?,?,?,?,?,?)", (channel, rtype or "unknown", rid, address, name, company, db.now()))
    conn.commit()
    return conn.execute("SELECT * FROM conversations WHERE id=?", (cur.lastrowid,)).fetchone()


def get_conversation(conn, conv_id):
    ensure_schema(conn)
    r = conn.execute("SELECT * FROM conversations WHERE id=?", (conv_id,)).fetchone()
    if not r:
        raise MessagingError(404, "Conversation not found")
    return r


def window_info(convo, now=None):
    """WhatsApp 24h customer-service window: {open, expires_at, hours_left}. Email has no window (always open)."""
    if convo["channel"] != "whatsapp":
        return {"open": True, "expires_at": None, "hours_left": None}
    li = parse_ts(convo["last_inbound_at"])
    if not li:
        return {"open": False, "expires_at": None, "hours_left": 0}
    exp = li + timedelta(hours=WINDOW_HOURS)
    left = (exp - (now or utcnow())).total_seconds() / 3600
    return {"open": left > 0, "expires_at": iso(exp), "hours_left": round(max(0, left), 1)}


# ---------------------------------------------------------------- templates
_PH = re.compile(r"\{\{\s*(\d+)\s*\}\}")


def render_template(body_text, params):
    ps = list(params or [])
    return _PH.sub(lambda m: str(ps[int(m.group(1)) - 1]) if 0 < int(m.group(1)) <= len(ps) else m.group(0),
                   body_text or "")


def sync_templates(conn, client=None, env=None):
    """Pull the WABA's template list (GET message_templates) into the wa_templates cache."""
    ensure_schema(conn)
    client = client or channels.WhatsAppClient(channels.wa_config(env))
    items = client.list_templates()
    rows = []
    for t in items:
        comps = t.get("components") or []
        body = next((c.get("text") for c in comps if c.get("type") == "BODY"), "") or ""
        hdr = next((c for c in comps if c.get("type") == "HEADER"), None)
        sendable = 1  # media headers / headers with variables need header parameters we do not send
        if hdr and (str(hdr.get("format", "TEXT")).upper() != "TEXT" or _PH.search(hdr.get("text") or "")):
            sendable = 0
        rows.append((t.get("name"), t.get("language") or "en", str(t.get("status") or "").upper(),
                     str(t.get("category") or "").lower(), body, len(set(_PH.findall(body))), sendable,
                     json.dumps(comps), db.now()))
    conn.execute("DELETE FROM wa_templates")
    conn.executemany("INSERT OR REPLACE INTO wa_templates(name,language,status,category,body_text,params_needed,"
                     "sendable,components_json,synced_at) VALUES(?,?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    return {"synced": len(rows), "approved": sum(1 for r in rows if r[2] == "APPROVED")}


def list_templates(conn):
    ensure_schema(conn)
    return [dict(r) for r in conn.execute(
        "SELECT name,language,status,category,body_text,params_needed,sendable,synced_at FROM wa_templates "
        "ORDER BY (status='APPROVED') DESC, name, language")]


def get_template(conn, name, language=None):
    if language:
        return conn.execute("SELECT * FROM wa_templates WHERE name=? AND language=?", (name, language)).fetchone()
    return conn.execute("SELECT * FROM wa_templates WHERE name=? ORDER BY (status='APPROVED') DESC, "
                        "(language LIKE 'en%') DESC LIMIT 1", (name,)).fetchone()


# ---------------------------------------------------------------- drafts / approval
def _msg(conn, mid):
    r = conn.execute("SELECT * FROM messages WHERE id=?", (mid,)).fetchone()
    if not r:
        raise MessagingError(404, "Message not found")
    return r


def msg_dict(r):
    d = dict(r)
    try:
        d["params"] = json.loads(d.pop("params_json") or "[]")
    except ValueError:
        d["params"] = []
    return d


def _clean_params(params):
    if params is None:
        return []
    if not isinstance(params, list) or len(params) > 20 or not all(isinstance(p, (str, int, float)) for p in params):
        raise MessagingError(400, "params must be a list of up to 20 strings")
    return [str(p).strip() for p in params]


def _prepare(conn, convo, body, template_name, language, params, subject, category, now=None):
    """Validate content for the channel; -> dict of message columns."""
    if convo["channel"] == "whatsapp":
        if template_name:
            tpl = get_template(conn, template_name, language)
            known = conn.execute("SELECT 1 FROM wa_templates LIMIT 1").fetchone()
            ps = _clean_params(params)
            if tpl is None and known:
                raise MessagingError(422, f"Template '{template_name}' is not in the synced list. Sync templates first.")
            if tpl is not None:
                if tpl["status"] != "APPROVED":
                    raise MessagingError(422, f"Template '{template_name}' is {tpl['status'] or 'not approved'}")
                if not tpl["sendable"]:
                    raise MessagingError(422, "Templates with media or variable headers are not supported yet")
                if len(ps) < tpl["params_needed"]:
                    raise MessagingError(422, f"Template needs {tpl['params_needed']} parameter(s), got {len(ps)}")
                return {"template_name": template_name, "template_lang": tpl["language"], "params": ps,
                        "body": render_template(tpl["body_text"], ps), "category": category or (tpl["category"] or "marketing")}
            return {"template_name": template_name, "template_lang": language or "en", "params": ps,
                    "body": body or f"[template {template_name}] " + " | ".join(ps), "category": category or "marketing"}
        body = (body or "").strip()
        if not body:
            raise MessagingError(400, "Write a message or pick a template")
        if len(body) > 4096:
            raise MessagingError(400, "WhatsApp text is limited to 4096 characters")
        if not window_info(convo, now)["open"]:
            raise MessagingError(409, "Outside the 24-hour window: WhatsApp only allows an approved template here. "
                                      "Pick a template instead of free text.")
        return {"template_name": None, "template_lang": None, "params": [], "body": body, "category": "service"}
    body = (body or "").strip()
    if not body:
        raise MessagingError(400, "Write the email body")
    if len(body) > 20000:
        raise MessagingError(400, "Email body is limited to 20000 characters")
    return {"template_name": None, "template_lang": None, "params": [], "body": body,
            "subject": (subject or "").strip()[:200] or "A quick note from CollabAdda",
            "category": category or "marketing"}


def create_draft(conn, conversation_id, *, body=None, template_name=None, language=None, params=None, subject=None,
                 category=None, created_by="dashboard", ai=False, enrollment_id=None, now=None):
    """Create a DRAFT. Never sends. Blocked (409) when the contact is suppressed / opted out."""
    convo = get_conversation(conn, conversation_id)
    why = suppression_reason(conn, convo)
    if why:
        raise MessagingError(409, f"Not drafting: {why}")
    c = _prepare(conn, convo, body, template_name, language, params, subject, category, now)
    cur = conn.execute(
        "INSERT INTO messages(conversation_id,direction,channel,template_name,template_lang,params_json,subject,category,"
        "body,status,created_by,ai,enrollment_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,'draft',?,?,?,?)",
        (conversation_id, "out", convo["channel"], c["template_name"], c["template_lang"], json.dumps(c["params"]),
         c.get("subject"), c["category"], c["body"], created_by, int(bool(ai)), enrollment_id, db.now()))
    conn.commit()
    return msg_dict(_msg(conn, cur.lastrowid))


def update_draft(conn, message_id, **f):
    """Edit an unsent message. Editing always sends it back to 'draft' so it has to be approved again."""
    m = _msg(conn, message_id)
    if m["direction"] != "out" or m["status"] not in ("draft", "approved", "not_configured"):
        raise MessagingError(409, "Only unsent drafts can be edited")
    convo = get_conversation(conn, m["conversation_id"])
    tname = f["template_name"] if "template_name" in f else m["template_name"]
    c = _prepare(conn, convo,
                 f.get("body") if f.get("body") is not None else (None if tname else m["body"]),
                 tname, f.get("language") or m["template_lang"],
                 f["params"] if "params" in f else json.loads(m["params_json"] or "[]"),
                 f.get("subject") if f.get("subject") is not None else m["subject"],
                 f.get("category") or m["category"])
    conn.execute("UPDATE messages SET template_name=?,template_lang=?,params_json=?,subject=?,category=?,body=?,"
                 "status='draft',approved_by=NULL,approved_at=NULL,error=NULL WHERE id=?",
                 (c["template_name"], c["template_lang"], json.dumps(c["params"]), c.get("subject") or m["subject"],
                  c["category"], c["body"], message_id))
    conn.commit()
    return msg_dict(_msg(conn, message_id))


def approve(conn, message_ids, approver="dashboard"):
    """Human approval. Bulk is capped at MAX_BULK_APPROVE. Suppressed / opted-out contacts are blocked, not approved."""
    ensure_schema(conn)
    ids = list(dict.fromkeys(message_ids or []))
    if not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise MessagingError(400, "ids must be a non-empty list of integers")
    if len(ids) > MAX_BULK_APPROVE:
        raise MessagingError(400, f"Approve at most {MAX_BULK_APPROVE} messages at once")
    sup = prospect.Suppressed(conn)
    out = {"approved": 0, "blocked": 0, "skipped": 0}
    for i in ids:
        m = conn.execute("SELECT * FROM messages WHERE id=?", (i,)).fetchone()
        if not m or m["direction"] != "out" or m["status"] != "draft":
            out["skipped"] += 1
            continue
        why = suppression_reason(conn, get_conversation(conn, m["conversation_id"]), sup)
        if why:
            conn.execute("UPDATE messages SET status='blocked', error=? WHERE id=?", (why, i))
            out["blocked"] += 1
            continue
        conn.execute("UPDATE messages SET status='approved', approved_by=?, approved_at=?, error=NULL WHERE id=?",
                     (approver, db.now(), i))
        out["approved"] += 1
    conn.commit()
    return out


def reject(conn, message_id, by="dashboard"):
    m = _msg(conn, message_id)
    if m["status"] not in ("draft", "approved", "not_configured", "failed"):
        raise MessagingError(409, f"A {m['status']} message cannot be rejected")
    conn.execute("UPDATE messages SET status='rejected', error=? WHERE id=?", (f"rejected by {by}", message_id))
    conn.commit()
    return msg_dict(_msg(conn, message_id))


def requeue(conn, message_id):
    """not_configured / failed -> back to the approval queue (a human must approve it again)."""
    m = _msg(conn, message_id)
    if m["status"] not in ("not_configured", "failed"):
        raise MessagingError(409, "Only not_configured or failed messages can be re-queued")
    conn.execute("UPDATE messages SET status='draft', approved_by=NULL, approved_at=NULL, error=NULL WHERE id=?",
                 (message_id,))
    conn.commit()
    return msg_dict(_msg(conn, message_id))


# ---------------------------------------------------------------- opt-out / bounce / enrollments
def stop_enrollments(conn, conversation_id, reason):
    cur = conn.execute("UPDATE enrollments SET status='stopped', stop_reason=?, updated_at=? "
                       "WHERE conversation_id=? AND status='active'", (reason, db.now(), conversation_id))
    return cur.rowcount


def opt_out(conn, conversation_id, reason="opted out"):
    """Mark the contact opted out, add the address to the suppression table, stop sequences, cancel unsent drafts."""
    convo = get_conversation(conn, conversation_id)
    if convo["channel"] == "whatsapp":
        _suppress(conn, "phone", phone_digits(convo["address"]), reason)
    else:
        _suppress(conn, "email", convo["address"].lower(), reason)
    conn.execute("UPDATE conversations SET opted_out=1, opted_out_at=COALESCE(opted_out_at,?) WHERE id=?",
                 (db.now(), conversation_id))
    stop_enrollments(conn, conversation_id, "opted_out")
    conn.execute("UPDATE messages SET status='blocked', error='contact opted out' WHERE conversation_id=? AND "
                 "direction='out' AND status IN ('draft','approved','not_configured')", (conversation_id,))
    conn.commit()


def mark_bounced(conn, message_id, reason="bounced"):
    m = _msg(conn, message_id)
    convo = get_conversation(conn, m["conversation_id"])
    stop_enrollments(conn, convo["id"], "bounce")
    if convo["channel"] == "email":
        _suppress(conn, "email", convo["address"].lower(), reason)
    conn.commit()


def mark_read(conn, conversation_id):
    conn.execute("UPDATE conversations SET unread=0 WHERE id=?", (conversation_id,))
    conn.commit()


# ---------------------------------------------------------------- dispatcher
def send_approved(conn, limit=20, *, wa=None, smtp_factory=None, env=None, pause=0, sleeper=time.sleep, now=None):
    """Send APPROVED messages within today's caps. Re-checks suppression, opt-out and the 24h window at send time.
    Missing credentials -> the message is marked 'not_configured' (dry run), never an error."""
    ensure_schema(conn)
    wcfg, scfg = channels.wa_config(env), channels.smtp_config(env)
    mail_ok = not channels.smtp_missing(scfg)
    if wa is None and not channels.wa_missing(wcfg):
        wa = channels.WhatsAppClient(wcfg)
    sup = prospect.Suppressed(conn)
    res = {"sent": 0, "failed": 0, "blocked": 0, "not_configured": 0, "deferred_cap": 0}
    ids = [r["id"] for r in conn.execute("SELECT id FROM messages WHERE direction='out' AND status='approved' "
                                         "ORDER BY id LIMIT 1000")]
    attempts = 0
    for mid in ids:
        if attempts >= limit:
            break
        m = conn.execute("SELECT * FROM messages WHERE id=?", (mid,)).fetchone()
        ch = m["channel"]
        convo = get_conversation(conn, m["conversation_id"])
        why = suppression_reason(conn, convo, sup)
        if why:
            conn.execute("UPDATE messages SET status='blocked', error=? WHERE id=?", (why, mid))
            conn.commit()
            res["blocked"] += 1
            continue
        if not ((wa is not None) if ch == "whatsapp" else mail_ok):
            need = ("WA_PHONE_NUMBER_ID, WA_ACCESS_TOKEN" if ch == "whatsapp" else
                    ", ".join(channels.smtp_missing(scfg)))
            conn.execute("UPDATE messages SET status='not_configured', error=? WHERE id=?", (f"dry run: set {need}", mid))
            conn.commit()
            res["not_configured"] += 1
            continue
        if sent_today(conn, ch, now) >= daily_cap(ch, env):
            res["deferred_cap"] += 1
            continue
        if ch == "whatsapp" and not m["template_name"] and not window_info(convo, now)["open"]:
            conn.execute("UPDATE messages SET status='blocked', error=? WHERE id=?",
                         ("outside the 24-hour window: use an approved template", mid))
            conn.commit()
            res["blocked"] += 1
            continue
        claimed = conn.execute("UPDATE messages SET status='sending' WHERE id=? AND status='approved'", (mid,)).rowcount
        conn.commit()
        if not claimed:
            continue
        attempts += 1
        try:
            if ch == "whatsapp":
                digits = phone_digits(convo["address"])
                if m["template_name"]:
                    pid = wa.send_template(digits, m["template_name"], m["template_lang"] or "en",
                                           json.loads(m["params_json"] or "[]"))
                else:
                    pid = wa.send_text(digits, m["body"])
            else:
                msg = channels.build_email(scfg, convo["address"], m["subject"], m["body"], convo["name"])
                pid = channels.send_email(scfg, msg, smtp_factory)
        except ChannelError as e:
            conn.execute("UPDATE messages SET status='failed', error=?, error_code=? WHERE id=?",
                         (e.msg[:300], str(e.code) if e.code else None, mid))
            conn.commit()
            res["failed"] += 1
            if e.bounce:
                mark_bounced(conn, mid, f"bounced: {e.msg[:80]}")
        else:
            t = iso(now or utcnow())
            conn.execute("UPDATE messages SET status='sent', provider_id=?, sent_at=?, error=NULL WHERE id=?",
                         (pid, t, mid))
            conn.execute("UPDATE conversations SET last_outbound_at=? WHERE id=?", (t, convo["id"]))
            _bump_sent(conn, ch, now)
            conn.commit()
            res["sent"] += 1
        if pause:
            sleeper(pause)
    return res


# ---------------------------------------------------------------- reads
def _convo_out(r, now=None):
    d = dict(r)
    d["window"] = window_info(r, now)
    d["opted_out"] = bool(r["opted_out"])
    return d


def list_conversations(conn, channel=None, needs_reply=False, q=None, page=1, per_page=50):
    ensure_schema(conn)
    w, a = ["1=1"], []
    if channel in CHANNELS:
        w.append("c.channel=?")
        a.append(channel)
    if needs_reply:  # last real message is inbound and the contact is still contactable
        w.append("c.opted_out=0 AND (SELECT direction FROM messages m WHERE m.conversation_id=c.id AND "
                 "m.status NOT IN ('draft','rejected') ORDER BY m.id DESC LIMIT 1)='in'")
    if q:
        w.append("(c.name LIKE ? OR c.company LIKE ? OR c.address LIKE ?)")
        a += [f"%{q}%"] * 3
    where = " AND ".join(w)
    total = conn.execute(f"SELECT COUNT(*) FROM conversations c WHERE {where}", a).fetchone()[0]
    rows = conn.execute(
        "SELECT c.*, (SELECT body FROM messages m WHERE m.conversation_id=c.id AND m.status NOT IN ('rejected','draft') "
        "ORDER BY m.id DESC LIMIT 1) AS preview, (SELECT direction FROM messages m WHERE m.conversation_id=c.id AND "
        "m.status NOT IN ('rejected','draft') ORDER BY m.id DESC LIMIT 1) AS last_direction, "
        "(SELECT COUNT(*) FROM messages m WHERE m.conversation_id=c.id AND m.status='draft') AS drafts "
        f"FROM conversations c WHERE {where} ORDER BY c.unread DESC, "
        "COALESCE(c.last_inbound_at, c.last_outbound_at, c.created_at) DESC, c.id DESC LIMIT ? OFFSET ?",
        (*a, per_page, (max(page, 1) - 1) * per_page)).fetchall()
    return [_convo_out(r) for r in rows], total


def get_thread(conn, conv_id):
    convo = get_conversation(conn, conv_id)
    msgs = [msg_dict(r) for r in conn.execute(
        "SELECT * FROM messages WHERE conversation_id=? AND status!='rejected' ORDER BY id", (conv_id,))]
    return {"conversation": _convo_out(convo), "messages": msgs, "suppressed": suppression_reason(conn, convo)}


def list_messages(conn, status=None, channel=None, direction="out", page=1, per_page=100):
    ensure_schema(conn)
    w, a = ["m.direction=?"], [direction]
    if status:
        sts = [s for s in status.split(",") if s]
        w.append("m.status IN (%s)" % ",".join("?" * len(sts)))
        a += sts
    if channel in CHANNELS:
        w.append("m.channel=?")
        a.append(channel)
    where = " AND ".join(w)
    total = conn.execute(f"SELECT COUNT(*) FROM messages m WHERE {where}", a).fetchone()[0]
    rows = conn.execute(
        "SELECT m.*, c.name AS recipient_name, c.company, c.address, c.recipient_type, c.recipient_id, c.opted_out "
        f"FROM messages m JOIN conversations c ON c.id=m.conversation_id WHERE {where} ORDER BY m.id DESC "
        "LIMIT ? OFFSET ?", (*a, per_page, (max(page, 1) - 1) * per_page)).fetchall()
    return [msg_dict(r) for r in rows], total


def status(conn, env=None):
    """Safe-to-expose summary: which channels are configured, caps and today's counters. Never any secret."""
    ensure_schema(conn)
    wcfg, scfg = channels.wa_config(env), channels.smtp_config(env)
    wa_names = {"phone_number_id": "WA_PHONE_NUMBER_ID", "token": "WA_ACCESS_TOKEN"}
    wa_miss = [wa_names[k] for k in channels.wa_missing(wcfg)]
    mail_miss = channels.smtp_missing(scfg)
    counts = {r["status"]: r["n"] for r in conn.execute(
        "SELECT status, COUNT(*) n FROM messages WHERE direction='out' GROUP BY status")}
    since, today = iso(utcnow() - timedelta(days=30)), _day()
    cat = {}
    for r in conn.execute("SELECT category, substr(sent_at,1,10) d, COUNT(*) n FROM messages WHERE direction='out' AND "
                          "channel='whatsapp' AND status IN ('sent','delivered','read') AND sent_at>=? "
                          "GROUP BY category, d", (since,)):
        c = cat.setdefault(r["category"] or "unknown", {"today": 0, "last_30_days": 0})
        c["last_30_days"] += r["n"]
        if r["d"] == today:
            c["today"] += r["n"]
    tpl = conn.execute("SELECT COUNT(*) n, MAX(synced_at) s, SUM(status='APPROVED') a FROM wa_templates").fetchone()

    def chan(ch, missing):
        cap, used = daily_cap(ch, env), sent_today(conn, ch)
        return {"configured": not missing, "missing": missing, "cap": cap, "sent_today": used,
                "remaining": max(0, cap - used)}

    from .. import ai
    return {
        "whatsapp": {**chan("whatsapp", wa_miss), "graph_version": wcfg["version"],
                     "webhook_ready": bool(wcfg["app_secret"] and wcfg["verify_token"]),
                     "webhook_missing": [n for k, n in (("app_secret", "WA_APP_SECRET"),
                                                        ("verify_token", "WA_VERIFY_TOKEN")) if not wcfg[k]],
                     "can_sync_templates": bool(wcfg["waba_id"] and wcfg["token"]),
                     "templates": tpl["n"] or 0, "templates_approved": int(tpl["a"] or 0),
                     "templates_synced_at": tpl["s"], "webhook_path": "/api/webhooks/whatsapp"},
        "email": {**chan("email", mail_miss), "from": scfg["from"] or None},
        "queue": {"draft": counts.get("draft", 0), "approved": counts.get("approved", 0),
                  "not_configured": counts.get("not_configured", 0), "failed": counts.get("failed", 0)},
        "whatsapp_by_category": cat,
        "pricing_note": "Meta bills WhatsApp per delivered message by category; check Meta's current rate card. "
                        "The counts above estimate billable sends, they are not prices.",
        "ramp_note": RAMP_NOTE,
        "ai": ai.status(conn),
        "unread": conn.execute("SELECT COALESCE(SUM(unread),0) FROM conversations").fetchone()[0],
    }


# ---------------------------------------------------------------- AI drafting
AI_SYSTEM = ("You write short first-contact or reply messages for CollabAdda, an Indian influencer-marketing and "
             "creative-production agency (clients include JBL, Mastercard, Snitch, mCaffeine). Write like a friendly, "
             "specific human, not a mass mailer. Rules: no made-up facts or numbers, no links, no emoji spam, no "
             "pressure, mention one concrete reason you are writing, end with an easy yes/no question. WhatsApp: at "
             "most 60 words. Email: at most 110 words plus a subject of at most 8 words. Reply with JSON only: "
             '{"subject": "...", "body": "..."} (subject empty for WhatsApp).')


def _generate(provider, system, prompt):
    """One free-text completion through whichever provider ai.get_provider() chose (reuses its daily limiter)."""
    from .. import ai
    if hasattr(provider, "generate"):
        return provider.generate(system, prompt)
    name = getattr(provider, "name", "")
    if name == "gemini":
        provider.limiter.acquire()
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.7}}
        r = provider._post(provider.models[provider.mi], body)
        if r.status_code != 200:
            raise ai.AIError(ai.mask(f"Gemini HTTP {r.status_code}: {r.text[:120]}"))
        try:
            return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
        except (ValueError, KeyError, IndexError, TypeError):
            raise ai.AIError("unexpected Gemini response")
    if name == "anthropic":
        if provider.limiter:
            provider.limiter.acquire()
        msg = provider.client.messages.create(model=ai.ANTHROPIC_MODEL, max_tokens=600, system=system,
                                              messages=[{"role": "user", "content": prompt}])
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    if name == "ollama":
        r = provider.client.post(provider.url + "/api/chat", json={
            "model": provider.model, "stream": False, "format": "json", "options": {"temperature": 0.7},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]})
        r.raise_for_status()
        return r.json()["message"]["content"]
    raise ai.AIError("unsupported AI provider")


def ai_draft(conn, conversation_id, goal="", *, provider=None, created_by="dashboard"):
    """Draft (never send) a message with the configured AI provider. WhatsApp free text needs an open 24h window."""
    from .. import ai
    convo = get_conversation(conn, conversation_id)
    why = suppression_reason(conn, convo)
    if why:
        raise MessagingError(409, f"Not drafting: {why}")
    if not window_info(convo)["open"]:
        raise MessagingError(409, "Outside the 24-hour window: WhatsApp needs an approved template, so an AI free-text "
                                  "draft would not be sendable. Use a template.")
    if provider is None:
        provider, note = ai.get_provider(conn)
        if provider is None:
            raise MessagingError(503, note)
    ctx = [f"Channel: {convo['channel']}", f"Recipient: {convo['name'] or 'unknown'}"]
    if convo["company"]:
        ctx.append(f"Company: {convo['company']}")
    if convo["recipient_type"] == "person" and convo["recipient_id"]:
        p = conn.execute("SELECT p.title, l.ai_summary, l.ai_pitch, l.industry FROM people p LEFT JOIN leads l ON "
                         "l.id=p.lead_id WHERE p.id=?", (convo["recipient_id"],)).fetchone()
        if p:
            ctx += [f"Their title: {p['title'] or ''}", f"About the company: {p['ai_summary'] or p['industry'] or ''}",
                    f"Suggested pitch: {p['ai_pitch'] or ''}"]
    elif convo["recipient_type"] == "lead" and convo["recipient_id"]:
        l = conn.execute("SELECT ai_summary, ai_pitch, industry FROM leads WHERE id=?", (convo["recipient_id"],)).fetchone()
        if l:
            ctx += [f"About the company: {l['ai_summary'] or l['industry'] or ''}", f"Suggested pitch: {l['ai_pitch'] or ''}"]
    hist = conn.execute("SELECT direction, body FROM messages WHERE conversation_id=? AND status IN "
                        "('sent','delivered','read','received') ORDER BY id DESC LIMIT 6", (conversation_id,)).fetchall()
    if hist:
        ctx.append("Recent thread (oldest first):\n" + "\n".join(
            f"{'Us' if h['direction'] == 'out' else 'Them'}: {(h['body'] or '')[:300]}" for h in reversed(hist)))
    ctx.append(f"Goal: {goal.strip()[:300] or 'introduce CollabAdda and ask if they are open to a short call'}")
    try:
        raw = _generate(provider, AI_SYSTEM, "\n".join(ctx))
    except ai.QuotaExhausted as e:
        raise MessagingError(429, str(e))
    except ai.AIError as e:
        raise MessagingError(502, ai.mask(str(e)))
    try:
        data = ai.parse_json_text(raw)
        body, subject = str(data.get("body") or "").strip(), str(data.get("subject") or "").strip()
    except (ai.AIError, AttributeError):
        body, subject = (raw or "").strip(), ""
    if not body:
        raise MessagingError(502, "The AI returned an empty draft")
    return create_draft(conn, conversation_id, body=body, subject=subject, created_by=created_by, ai=True)
