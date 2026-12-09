"""Channel adapters: WhatsApp Business Platform (Cloud API) and the agency's own SMTP mailbox.

No database access here. All network I/O goes through injectable clients so tests never touch the network.
Secrets are only ever sent as headers / SMTP login and are masked out of every error string."""
import hmac
import hashlib
import os
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr
from html import escape

import httpx

DEFAULT_GRAPH_VERSION = "v23.0"
GRAPH_HOST = "https://graph.facebook.com"


class ChannelError(Exception):
    """A send / sync failed. `code` is the provider's error code when there is one; `bounce` means the address is
    permanently undeliverable."""

    def __init__(self, msg, code=None, bounce=False):
        super().__init__(msg)
        self.msg, self.code, self.bounce = msg, code, bounce


def _env(env):
    return os.environ if env is None else env


def mask(text, secrets):
    s = str(text)
    for v in secrets:
        if v and len(v) >= 6:
            s = s.replace(v, "***")
    return s


# ---------------------------------------------------------------- WhatsApp
def wa_config(env=None):
    e = _env(env)
    g = lambda k: (e.get(k) or "").strip()
    return {"version": g("WA_GRAPH_VERSION") or DEFAULT_GRAPH_VERSION, "phone_number_id": g("WA_PHONE_NUMBER_ID"),
            "token": g("WA_ACCESS_TOKEN"), "app_secret": g("WA_APP_SECRET"), "verify_token": g("WA_VERIFY_TOKEN"),
            "waba_id": g("WA_WABA_ID")}


def wa_missing(cfg):
    """Names of the env vars still needed to SEND (phone number id + token)."""
    return [k for k, name in (("phone_number_id", "WA_PHONE_NUMBER_ID"), ("token", "WA_ACCESS_TOKEN")) if not cfg[k]]


def verify_signature(raw_body, header, app_secret):
    """X-Hub-Signature-256 = 'sha256=' + HMAC-SHA256(app secret, raw body). Missing secret / header / mismatch -> False."""
    if not app_secret or not header or not isinstance(raw_body, (bytes, bytearray)):
        return False
    h = header.strip()
    if not h.lower().startswith("sha256="):
        return False
    want = hmac.new(app_secret.encode(), bytes(raw_body), hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, h[7:].strip().lower())


def sign(raw_body, app_secret):
    """Header value Meta would send (used by tests and by anyone replaying a payload locally)."""
    return "sha256=" + hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()


class WhatsAppClient:
    def __init__(self, cfg=None, client=None):
        self.cfg = cfg or wa_config()
        self.http = client or httpx.Client(timeout=30)

    @property
    def base(self):
        return f"{GRAPH_HOST}/{self.cfg['version']}"

    def _headers(self):
        return {"Authorization": f"Bearer {self.cfg['token']}"}

    def _check(self, r):
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400 or (isinstance(data, dict) and data.get("error")):
            err = (data.get("error") if isinstance(data, dict) else None) or {}
            code = err.get("code")
            detail = err.get("error_data", {}).get("details") if isinstance(err.get("error_data"), dict) else None
            msg = err.get("message") or f"HTTP {r.status_code}"
            if detail:
                msg += f" ({detail})"
            if code in (190, 102):
                msg = "access token rejected or expired. " + msg
            # 131026 = message undeliverable, 131021 = recipient is the sender, 1013/133010 = number not on WhatsApp
            raise ChannelError(mask(f"{code}: {msg}" if code else msg, [self.cfg["token"]]), code=code,
                               bounce=code in (131026, 131030, 133010))
        return data

    def _post_message(self, payload):
        if wa_missing(self.cfg):
            raise ChannelError("WhatsApp is not configured")
        try:
            r = self.http.post(f"{self.base}/{self.cfg['phone_number_id']}/messages", json=payload,
                               headers=self._headers())
        except httpx.HTTPError as e:
            raise ChannelError(mask(f"network error: {type(e).__name__}: {e}", [self.cfg["token"]]))
        data = self._check(r)
        try:
            return data["messages"][0]["id"]
        except (KeyError, IndexError, TypeError):
            raise ChannelError("unexpected WhatsApp response (no message id)")

    def send_template(self, to_digits, name, language, params=None):
        tpl = {"name": name, "language": {"code": language or "en"}}
        if params:
            tpl["components"] = [{"type": "body", "parameters": [{"type": "text", "text": str(p)} for p in params]}]
        return self._post_message({"messaging_product": "whatsapp", "recipient_type": "individual", "to": to_digits,
                                   "type": "template", "template": tpl})

    def send_text(self, to_digits, body):
        return self._post_message({"messaging_product": "whatsapp", "recipient_type": "individual", "to": to_digits,
                                   "type": "text", "text": {"preview_url": False, "body": body}})

    def list_templates(self, max_pages=10):
        if not self.cfg["waba_id"] or not self.cfg["token"]:
            raise ChannelError("WA_WABA_ID and WA_ACCESS_TOKEN are needed to sync templates")
        url = f"{self.base}/{self.cfg['waba_id']}/message_templates"
        params = {"limit": 100, "fields": "name,language,status,category,components"}
        out = []
        for _ in range(max_pages):
            try:
                r = self.http.get(url, params=params, headers=self._headers())
            except httpx.HTTPError as e:
                raise ChannelError(mask(f"network error: {type(e).__name__}: {e}", [self.cfg["token"]]))
            data = self._check(r)
            out += data.get("data") or []
            nxt = (data.get("paging") or {}).get("next")
            if not nxt or not str(nxt).startswith(GRAPH_HOST + "/"):  # only ever follow Graph API links
                break
            url, params = nxt, None
        return out


# ---------------------------------------------------------------- email
def smtp_config(env=None):
    e = _env(env)
    g = lambda k: (e.get(k) or "").strip()
    try:
        port = int(g("SMTP_PORT") or 587)
    except ValueError:
        port = 587
    return {"host": g("SMTP_HOST"), "port": port, "user": g("SMTP_USER"), "password": e.get("SMTP_PASSWORD") or "",
            "from": g("SMTP_FROM") or g("SMTP_USER"),
            "starttls": g("SMTP_STARTTLS").lower() not in ("0", "false", "no", "off"),
            "unsubscribe": g("SMTP_UNSUBSCRIBE_MAILTO")}


def smtp_missing(cfg):
    return [name for k, name in (("host", "SMTP_HOST"), ("from", "SMTP_FROM")) if not cfg[k]]


def _clean(v):
    return " ".join(str(v or "").split())  # no CR/LF in headers


def build_email(cfg, to_addr, subject, body, to_name=None):
    """Plain text + simple HTML, with a List-Unsubscribe (mailto) header and a visible unsubscribe line."""
    from_addr = parseaddr(cfg["from"])[1] or cfg["from"]
    unsub = cfg.get("unsubscribe") or from_addr
    unsub_line = f"If you would rather not hear from us, reply STOP or email {unsub} and we will not contact you again."
    msg = EmailMessage()
    msg["From"] = cfg["from"]
    msg["To"] = formataddr((_clean(to_name), to_addr)) if to_name else to_addr
    msg["Subject"] = _clean(subject) or "(no subject)"
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=(from_addr.rpartition("@")[2] or "localhost"))
    msg["List-Unsubscribe"] = f"<mailto:{unsub}?subject=unsubscribe>"
    msg.set_content(f"{body}\n\n--\n{unsub_line}\n")
    paras = "".join(f"<p>{escape(p).replace(chr(10), '<br>')}</p>" for p in str(body).split("\n\n") if p.strip())
    msg.add_alternative(
        f"<html><body style=\"font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5\">{paras}"
        f"<p style=\"color:#777;font-size:12px\">{escape(unsub_line)}</p></body></html>", subtype="html")
    return msg


def send_email(cfg, msg, smtp_factory=None):
    """Send one message through the mailbox. `smtp_factory(host, port)` is injectable. -> Message-ID."""
    if smtp_missing(cfg):
        raise ChannelError("Email is not configured")
    factory = smtp_factory or (smtplib.SMTP_SSL if cfg["port"] == 465 else smtplib.SMTP)
    secrets = [cfg["password"]]
    try:
        s = factory(cfg["host"], cfg["port"], timeout=30) if smtp_factory is None else factory(cfg["host"], cfg["port"])
        try:
            if cfg["port"] != 465 and cfg["starttls"]:
                s.starttls()
            if cfg["user"]:
                s.login(cfg["user"], cfg["password"])
            s.send_message(msg)
        finally:
            try:
                s.quit()
            except Exception:  # noqa: BLE001
                pass
    except smtplib.SMTPRecipientsRefused as e:
        raise ChannelError(mask(f"recipient refused: {e}", secrets), code="refused", bounce=True)
    except smtplib.SMTPAuthenticationError:
        raise ChannelError("SMTP login rejected (check SMTP_USER / SMTP_PASSWORD)", code="auth")
    except (smtplib.SMTPException, OSError) as e:
        raise ChannelError(mask(f"SMTP error: {type(e).__name__}: {e}", secrets))
    return msg["Message-ID"]
