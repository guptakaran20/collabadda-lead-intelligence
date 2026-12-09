import json
import os
import tempfile
import unittest
from datetime import timedelta
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from leadagent import db, messaging
from leadagent.messaging import channels, sequences, store, webhook
from leadagent.messaging.store import MessagingError
from leadagent.web import messaging_api, webhooks_api

PHONE = "+919876543210"
DIGITS = "919876543210"
SECRET = "app-secret-123"
ENV_WA = {"WA_PHONE_NUMBER_ID": "111", "WA_ACCESS_TOKEN": "tok-secret-xyz", "WA_DAILY_CAP": "50"}
ENV_MAIL = {"SMTP_HOST": "smtp.test", "SMTP_PORT": "587", "SMTP_USER": "u", "SMTP_PASSWORD": "pw-secret",
            "SMTP_FROM": "CollabAdda <hello@collabadda.test>"}


class FakeWA:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def _id(self):
        return f"wamid.{len(self.calls)}"

    def send_template(self, to, name, lang, params=None):
        if self.fail:
            raise self.fail
        self.calls.append(("template", to, name, lang, list(params or [])))
        return self._id()

    def send_text(self, to, body):
        if self.fail:
            raise self.fail
        self.calls.append(("text", to, body))
        return self._id()

    def list_templates(self):
        return [{"name": "intro_offer", "language": "en", "status": "APPROVED", "category": "MARKETING",
                 "components": [{"type": "BODY", "text": "Hi {{1}}, we are CollabAdda. Open to a chat about {{2}}?"}]},
                {"name": "draft_tpl", "language": "en", "status": "PENDING", "category": "UTILITY",
                 "components": [{"type": "BODY", "text": "Pending"}]},
                {"name": "media_tpl", "language": "en", "status": "APPROVED", "category": "MARKETING",
                 "components": [{"type": "HEADER", "format": "IMAGE"}, {"type": "BODY", "text": "Hi"}]}]


class FakeSMTP:
    sent = []

    def __init__(self, host, port):
        self.host, self.port, self.tls, self.login_ = host, port, False, None

    def starttls(self):
        self.tls = True

    def login(self, u, p):
        self.login_ = (u, p)

    def send_message(self, msg):
        FakeSMTP.sent.append((self, msg))

    def quit(self):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "t.db")
        patch = {"LEADAGENT_DB": self.path, "WA_APP_SECRET": SECRET, "WA_VERIFY_TOKEN": "verify-me"}
        self._env = mock.patch.dict(os.environ, patch, clear=False)
        self._env.start()
        for k in ("WA_PHONE_NUMBER_ID", "WA_ACCESS_TOKEN", "WA_DAILY_CAP", "EMAIL_DAILY_CAP", "SMTP_HOST", "SMTP_FROM",
                  "WA_OPTOUT_CONFIRMATION", "WA_WABA_ID"):
            os.environ.pop(k, None)
        self.conn = db.connect(self.path)
        store.ensure_schema(self.conn)
        self.lead_id, _ = db.upsert_lead(self.conn, "glow.in", name="Glow")
        db.add_contact(self.conn, self.lead_id, "phone", "+91 98765 43210", None)
        db.add_contact(self.conn, self.lead_id, "email", "partnerships@glow.in", None)
        db.add_person(self.conn, self.lead_id, "Riya Shah", title="Influencer Marketing Manager", seniority="manager",
                      department="influencer")
        self.conn.commit()
        self.person_id = self.conn.execute("SELECT id FROM people").fetchone()["id"]
        FakeSMTP.sent = []

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        self.tmp.cleanup()

    def wa_convo(self, inbound_ago_hours=None):
        c = store.get_or_create_conversation(self.conn, "whatsapp", "person", self.person_id)
        if inbound_ago_hours is not None:
            t = store.iso(store.utcnow() - timedelta(hours=inbound_ago_hours))
            self.conn.execute("UPDATE conversations SET last_inbound_at=? WHERE id=?", (t, c["id"]))
            self.conn.commit()
        return store.get_conversation(self.conn, c["id"])

    def email_convo(self):
        return store.get_or_create_conversation(self.conn, "email", "person", self.person_id)

    def app(self):
        a = FastAPI()
        api = __import__("fastapi").APIRouter(prefix="/api")
        api.include_router(messaging_api.router)
        api.include_router(webhooks_api.router)
        a.include_router(api)
        return TestClient(a)


def payload(text="hello", frm=DIGITS, mid="wamid.IN1", ts=None):
    return {"object": "whatsapp_business_account", "entry": [{"id": "w", "changes": [{"field": "messages", "value": {
        "contacts": [{"wa_id": frm, "profile": {"name": "Riya"}}],
        "messages": [{"from": frm, "id": mid, "timestamp": str(ts or int(store.utcnow().timestamp())),
                      "type": "text", "text": {"body": text}}]}}]}]}


class TestPhone(unittest.TestCase):
    def test_normalisation(self):
        for raw in ("98765 43210", "+91 98765-43210", "09876543210", "0091 9876543210", "(+91) 9876543210"):
            self.assertEqual(store.normalize_phone(raw), PHONE, raw)
        self.assertIsNone(store.normalize_phone("12345"))
        self.assertIsNone(store.normalize_phone(""))
        self.assertEqual(store.phone_digits(PHONE), DIGITS)


class TestWebhook(Base):
    def test_verify_handshake(self):
        c = self.app()
        r = c.get("/api/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me",
                                                     "hub.challenge": "1158201444"})
        self.assertEqual((r.status_code, r.text), (200, "1158201444"))
        for p in ({"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "1"},
                  {"hub.mode": "subscribe", "hub.challenge": "1"}, {"hub.mode": "unsubscribe", "hub.verify_token": "verify-me"}):
            self.assertEqual(c.get("/api/webhooks/whatsapp", params=p).status_code, 403)

    def test_signature(self):
        c = self.app()
        raw = json.dumps(payload("hi there")).encode()
        # no CSRF header, no login: Meta only sends the signature
        self.assertEqual(c.post("/api/webhooks/whatsapp", content=raw).status_code, 403)
        self.assertEqual(c.post("/api/webhooks/whatsapp", content=raw,
                                headers={"X-Hub-Signature-256": "sha256=" + "0" * 64}).status_code, 403)
        self.assertEqual(c.post("/api/webhooks/whatsapp", content=raw,
                                headers={"X-Hub-Signature-256": channels.sign(raw, "other-secret")}).status_code, 403)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 0)
        r = c.post("/api/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": channels.sign(raw, SECRET),
                                                                    "Content-Type": "application/json"})
        self.assertEqual(r.status_code, 200)
        m = self.conn.execute("SELECT * FROM messages WHERE direction='in'").fetchone()
        self.assertEqual(m["body"], "hi there")
        cv = self.conn.execute("SELECT * FROM conversations").fetchone()
        self.assertEqual((cv["address"], cv["unread"], cv["recipient_type"], cv["recipient_id"]),
                         (PHONE, 1, "person", self.person_id))
        self.assertTrue(store.window_info(cv)["open"])

    def test_no_app_secret_rejects_everything(self):
        os.environ["WA_APP_SECRET"] = ""
        raw = b"{}"
        self.assertEqual(self.app().post("/api/webhooks/whatsapp", content=raw,
                                         headers={"X-Hub-Signature-256": channels.sign(raw, "")}).status_code, 403)

    def test_duplicate_delivery_is_ignored(self):
        webhook.handle_payload(self.conn, payload(mid="wamid.X"))
        out = webhook.handle_payload(self.conn, payload(mid="wamid.X"))
        self.assertEqual(out["duplicates"], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 1)

    def test_stop_opts_out_and_suppresses(self):
        for i, text in enumerate(("STOP", "Please unsubscribe me!", "band karo", "bas, band kar do yaar")):
            self.conn.execute("DELETE FROM suppression")
            self.conn.execute("UPDATE conversations SET opted_out=0")
            out = webhook.handle_payload(self.conn, payload(text, mid=f"wamid.S{i}"))
            self.assertEqual(out["opt_outs"], 1, text)
            cv = self.conn.execute("SELECT * FROM conversations").fetchone()
            self.assertEqual(cv["opted_out"], 1)
            self.assertIsNotNone(self.conn.execute("SELECT 1 FROM suppression WHERE kind='phone' AND value=?",
                                                   (DIGITS,)).fetchone())
        self.assertFalse(webhook.is_opt_out("When can we stop by your office to discuss the campaign details in person"))
        self.assertFalse(webhook.is_opt_out("Yes, interested"))

    def test_optout_sends_nothing_unless_configured(self):
        fake = FakeWA()
        webhook.handle_payload(self.conn, payload("STOP", mid="wamid.A"), None, fake)
        self.assertEqual(fake.calls, [])
        self.conn.execute("DELETE FROM suppression")
        self.conn.execute("DELETE FROM messages")
        self.conn.execute("DELETE FROM conversations")
        webhook.handle_payload(self.conn, payload("STOP", mid="wamid.B"), "You are unsubscribed.", fake)
        self.assertEqual(fake.calls, [("text", DIGITS, "You are unsubscribed.")])

    def test_status_updates_and_failure_stops_sequence(self):
        convo = self.wa_convo(1)
        d = store.create_draft(self.conn, convo["id"], body="hello")
        store.approve(self.conn, [d["id"]])
        store.send_approved(self.conn, 5, wa=FakeWA(), env=ENV_WA)
        pid = self.conn.execute("SELECT provider_id FROM messages WHERE id=?", (d["id"],)).fetchone()[0]

        def st(status, **kw):
            return {"entry": [{"changes": [{"field": "messages", "value": {"statuses": [
                {"id": pid, "status": status, "timestamp": "1700000000", **kw}]}}]}]}
        webhook.handle_payload(self.conn, st("read"))
        webhook.handle_payload(self.conn, st("delivered"))  # late: must not move back
        self.assertEqual(self.conn.execute("SELECT status FROM messages WHERE id=?", (d["id"],)).fetchone()[0], "read")
        seq = sequences.create_sequence(self.conn, "s", "whatsapp", [{"template_name": "t"}])
        sequences.enroll(self.conn, seq["id"], [("person", self.person_id)])
        webhook.handle_payload(self.conn, st("failed", errors=[{"code": 131026, "title": "Message undeliverable"}]))
        row = self.conn.execute("SELECT * FROM messages WHERE id=?", (d["id"],)).fetchone()
        self.assertEqual((row["status"], row["error_code"]), ("failed", "131026"))
        self.assertEqual(self.conn.execute("SELECT stop_reason FROM enrollments").fetchone()[0], "bounce")


class TestWorkflow(Base):
    def test_24h_window_enforced(self):
        closed = self.wa_convo()  # never wrote to us
        with self.assertRaises(MessagingError) as cx:
            store.create_draft(self.conn, closed["id"], body="hi")
        self.assertEqual(cx.exception.status, 409)
        # a template is fine (business-initiated)
        d = store.create_draft(self.conn, closed["id"], template_name="intro_offer", params=["Riya", "Glow"])
        self.assertEqual(d["category"], "marketing")
        # open window -> free text allowed, category service
        self.conn.execute("UPDATE conversations SET last_inbound_at=? WHERE id=?",
                          (store.iso(store.utcnow() - timedelta(hours=2)), closed["id"]))
        d2 = store.create_draft(self.conn, closed["id"], body="Thanks for replying")
        self.assertEqual(d2["category"], "service")
        # window closes before send -> blocked at send time
        store.approve(self.conn, [d2["id"]])
        self.conn.execute("UPDATE conversations SET last_inbound_at=? WHERE id=?",
                          (store.iso(store.utcnow() - timedelta(hours=30)), closed["id"]))
        fake = FakeWA()
        r = store.send_approved(self.conn, 5, wa=fake, env=ENV_WA)
        self.assertEqual((r["blocked"], r["sent"]), (1, 0))
        self.assertEqual(fake.calls, [])

    def test_approval_required_before_send(self):
        c = self.wa_convo(1)
        d = store.create_draft(self.conn, c["id"], body="hello")
        self.assertEqual(d["status"], "draft")
        fake = FakeWA()
        self.assertEqual(store.send_approved(self.conn, 5, wa=fake, env=ENV_WA)["sent"], 0)
        self.assertEqual(fake.calls, [])
        store.approve(self.conn, [d["id"]], "karan")
        r = store.send_approved(self.conn, 5, wa=fake, env=ENV_WA)
        self.assertEqual(r["sent"], 1)
        row = self.conn.execute("SELECT * FROM messages WHERE id=?", (d["id"],)).fetchone()
        self.assertEqual((row["status"], row["approved_by"]), ("sent", "karan"))
        self.assertEqual(fake.calls, [("text", DIGITS, "hello")])
        self.assertEqual(store.sent_today(self.conn, "whatsapp"), 1)
        # editing an approved message puts it back to draft
        d2 = store.create_draft(self.conn, c["id"], body="x")
        store.approve(self.conn, [d2["id"]])
        self.assertEqual(store.update_draft(self.conn, d2["id"], body="y")["status"], "draft")

    def test_bulk_approve_cap(self):
        c = self.wa_convo(1)
        ids = [store.create_draft(self.conn, c["id"], body=f"m{i}")["id"] for i in range(3)]
        with mock.patch.object(store, "MAX_BULK_APPROVE", 2):
            with self.assertRaises(MessagingError):
                store.approve(self.conn, ids)
        self.assertEqual(store.approve(self.conn, ids)["approved"], 3)

    def test_daily_cap(self):
        c = self.wa_convo(1)
        ids = [store.create_draft(self.conn, c["id"], body=f"m{i}")["id"] for i in range(3)]
        store.approve(self.conn, ids)
        env = {**ENV_WA, "WA_DAILY_CAP": "2"}
        fake = FakeWA()
        r = store.send_approved(self.conn, 10, wa=fake, env=env)
        self.assertEqual((r["sent"], r["deferred_cap"]), (2, 1))
        self.assertEqual(self.conn.execute("SELECT status FROM messages WHERE id=?", (ids[2],)).fetchone()[0], "approved")
        self.assertEqual(store.send_approved(self.conn, 10, wa=fake, env=env)["sent"], 0)  # still capped today
        self.assertEqual(store.daily_cap("whatsapp", {}), 50)
        self.assertEqual(store.daily_cap("email", {}), 100)

    def test_suppression_blocks_draft_and_send(self):
        c = self.wa_convo(1)
        d = store.create_draft(self.conn, c["id"], body="before")
        store.approve(self.conn, [d["id"]])
        self.conn.execute("INSERT INTO suppression(kind,value,reason,added_at) VALUES('phone',?,?,?)", (DIGITS, "x", db.now()))
        with self.assertRaises(MessagingError) as cx:
            store.create_draft(self.conn, c["id"], body="after")
        self.assertEqual(cx.exception.status, 409)
        fake = FakeWA()
        r = store.send_approved(self.conn, 5, wa=fake, env=ENV_WA)
        self.assertEqual((r["blocked"], r["sent"]), (1, 0))
        self.assertEqual(fake.calls, [])

    def test_suppression_by_person_and_domain(self):
        e = self.email_convo()
        self.conn.execute("INSERT INTO suppression(kind,value,reason,added_at) VALUES('domain','glow.in','x',?)", (db.now(),))
        with self.assertRaises(MessagingError):
            store.create_draft(self.conn, e["id"], body="hi", subject="s")
        with self.assertRaises(MessagingError):  # same company, other channel: still blocked via the person
            store.create_draft(self.conn, self.wa_convo(1)["id"], body="hi")

    def test_opted_out_never_messaged(self):
        c = self.wa_convo(1)
        d = store.create_draft(self.conn, c["id"], body="hi")
        store.opt_out(self.conn, c["id"])
        self.assertEqual(self.conn.execute("SELECT status FROM messages WHERE id=?", (d["id"],)).fetchone()[0], "blocked")
        with self.assertRaises(MessagingError):
            store.create_draft(self.conn, c["id"], body="again")

    def test_not_configured_is_a_dry_run(self):
        c = self.wa_convo(1)
        d = store.create_draft(self.conn, c["id"], body="hi")
        store.approve(self.conn, [d["id"]])
        r = store.send_approved(self.conn, 5, env={})
        self.assertEqual((r["not_configured"], r["sent"]), (1, 0))
        row = self.conn.execute("SELECT * FROM messages WHERE id=?", (d["id"],)).fetchone()
        self.assertEqual(row["status"], "not_configured")
        self.assertIn("WA_ACCESS_TOKEN", row["error"])
        self.assertEqual(store.sent_today(self.conn, "whatsapp"), 0)
        self.assertEqual(store.requeue(self.conn, d["id"])["status"], "draft")

    def test_send_failure_is_recorded_without_token(self):
        c = self.wa_convo(1)
        d = store.create_draft(self.conn, c["id"], body="hi")
        store.approve(self.conn, [d["id"]])
        store.send_approved(self.conn, 5, wa=FakeWA(fail=channels.ChannelError("190: bad token", code=190)), env=ENV_WA)
        row = self.conn.execute("SELECT * FROM messages WHERE id=?", (d["id"],)).fetchone()
        self.assertEqual((row["status"], row["error_code"]), ("failed", "190"))

    def test_templates_sync_and_validation(self):
        out = store.sync_templates(self.conn, FakeWA())
        self.assertEqual(out, {"synced": 3, "approved": 2})
        c = self.wa_convo()
        d = store.create_draft(self.conn, c["id"], template_name="intro_offer", params=["Riya", "skincare"])
        self.assertEqual(d["body"], "Hi Riya, we are CollabAdda. Open to a chat about skincare?")
        for kw in ({"template_name": "draft_tpl"}, {"template_name": "media_tpl"}, {"template_name": "missing"},
                   {"template_name": "intro_offer", "params": ["only one"]}):
            with self.assertRaises(MessagingError, msg=str(kw)):
                store.create_draft(self.conn, c["id"], **kw)
        fake = FakeWA()
        store.approve(self.conn, [d["id"]])
        store.send_approved(self.conn, 5, wa=fake, env=ENV_WA)
        self.assertEqual(fake.calls, [("template", DIGITS, "intro_offer", "en", ["Riya", "skincare"])])

    def test_status_has_no_secrets(self):
        env = {**ENV_WA, **ENV_MAIL, "WA_APP_SECRET": SECRET}
        s = json.dumps(store.status(self.conn, env), default=str)
        for secret in ("tok-secret-xyz", "pw-secret", SECRET):
            self.assertNotIn(secret, s)
        st = store.status(self.conn, env)
        self.assertTrue(st["whatsapp"]["configured"] and st["email"]["configured"])
        self.assertFalse(store.status(self.conn, {})["whatsapp"]["configured"])

    def test_ai_draft(self):
        class Fake:
            def generate(self, system, prompt):
                self.prompt = prompt
                return '{"subject": "Collab idea", "body": "Hi Riya, loved Glow. Open to a quick call?"}'
        f = Fake()
        e = self.email_convo()
        d = store.ai_draft(self.conn, e["id"], "pitch UGC", provider=f)
        self.assertEqual((d["status"], d["ai"], d["subject"]), ("draft", 1, "Collab idea"))
        self.assertIn("pitch UGC", f.prompt)
        with self.assertRaises(MessagingError):  # whatsapp outside the window: refuse before spending quota
            store.ai_draft(self.conn, self.wa_convo()["id"], provider=f)

    def test_creator_recipient_resolution(self):
        self.conn.execute("CREATE TABLE creators (id INTEGER PRIMARY KEY, name TEXT, phone TEXT, email TEXT)")
        self.conn.execute("INSERT INTO creators(id,name,phone,email) VALUES(1,'Asha','98111 22233','asha@x.in')")
        self.conn.commit()
        self.assertEqual(store.resolve_recipient(self.conn, "creator", 1, "email")["address"], "asha@x.in")
        self.assertEqual(store.resolve_recipient(self.conn, "creator", 1, "whatsapp")["address"], "+919811122233")


class TestEmail(Base):
    def test_builder_has_unsubscribe(self):
        cfg = channels.smtp_config(ENV_MAIL)
        msg = channels.build_email(cfg, "riya@glow.in", "Hello\nBcc: evil@x.com", "Line one\n\nLine two", "Riya")
        self.assertIn("mailto:hello@collabadda.test", msg["List-Unsubscribe"])
        self.assertNotIn("\n", msg["Subject"])
        self.assertNotIn("Bcc", msg.keys())
        text = msg.get_body(("plain",)).get_content()
        html = msg.get_body(("html",)).get_content()
        self.assertIn("reply STOP", text)
        self.assertIn("reply STOP", html)
        cfg2 = channels.smtp_config({**ENV_MAIL, "SMTP_UNSUBSCRIBE_MAILTO": "stop@collabadda.test"})
        self.assertIn("stop@collabadda.test", channels.build_email(cfg2, "a@b.in", "s", "b")["List-Unsubscribe"])

    def test_email_send_through_workflow(self):
        e = self.email_convo()
        d = store.create_draft(self.conn, e["id"], body="Hi Riya", subject="Idea")
        env = {**ENV_MAIL, "EMAIL_DAILY_CAP": "1"}
        self.assertEqual(store.send_approved(self.conn, 5, smtp_factory=FakeSMTP, env=env)["sent"], 0)
        store.approve(self.conn, [d["id"]])
        r = store.send_approved(self.conn, 5, smtp_factory=FakeSMTP, env=env)
        self.assertEqual(r["sent"], 1)
        smtp, msg = FakeSMTP.sent[0]
        self.assertTrue(smtp.tls)
        self.assertEqual(smtp.login_, ("u", "pw-secret"))
        self.assertIn("List-Unsubscribe", msg)
        self.assertEqual(self.conn.execute("SELECT status, provider_id FROM messages").fetchone()["status"], "sent")

    def test_email_suppression_checked(self):
        e = self.email_convo()
        d = store.create_draft(self.conn, e["id"], body="Hi", subject="s")
        store.approve(self.conn, [d["id"]])
        self.conn.execute("INSERT INTO suppression(kind,value,reason,added_at) VALUES('email','riya@glow.in','x',?)", (db.now(),))
        self.conn.execute("UPDATE people SET email='riya@glow.in'")
        r = store.send_approved(self.conn, 5, smtp_factory=FakeSMTP, env=ENV_MAIL)
        self.assertEqual(FakeSMTP.sent, [])
        self.assertEqual(r["sent"], 0)


class TestSequences(Base):
    STEPS = [{"delay_days": 0, "template_name": "intro_offer", "params": ["{first_name}", "{company}"]},
             {"delay_days": 3, "body": "Hi {first_name}, just checking in.", "category": "service"}]

    def test_tick_creates_drafts_and_completes(self):
        store.sync_templates(self.conn, FakeWA())
        seq = sequences.create_sequence(self.conn, "Intro", "whatsapp", self.STEPS)
        self.assertFalse(seq["auto_approve_followups"])
        res = sequences.enroll(self.conn, seq["id"], [("person", self.person_id)])
        self.assertEqual(res["enrolled"], 1)
        self.assertEqual(sequences.enroll(self.conn, seq["id"], [("person", self.person_id)])["already_enrolled"], 1)
        now = store.utcnow()
        t1 = sequences.tick(self.conn, now=now + timedelta(minutes=1))
        self.assertEqual(t1["drafted"], 1)
        d = self.conn.execute("SELECT * FROM messages").fetchone()
        self.assertEqual((d["status"], d["template_name"]), ("draft", "intro_offer"))
        self.assertEqual(json.loads(d["params_json"]), ["Riya", "Glow"])
        self.assertEqual(sequences.tick(self.conn, now=now + timedelta(days=1))["drafted"], 0)  # step 2 not due yet
        # reply opens the window and stops nothing yet?  step 2 is free text, so open the window ourselves
        self.conn.execute("UPDATE conversations SET last_inbound_at=NULL")
        t2 = sequences.tick(self.conn, now=now + timedelta(days=4))
        # free text outside the 24h window is refused: the enrollment stops with a clear reason
        self.assertEqual((t2["drafted"], t2["stopped"]), (0, 1))
        self.assertIn("blocked", self.conn.execute("SELECT stop_reason FROM enrollments").fetchone()[0])

    def test_followup_for_email_not_auto_approved_by_default(self):
        seq = sequences.create_sequence(self.conn, "E", "email", [{"body": "Hi {first_name}", "subject": "Hello"},
                                                                    {"delay_days": 2, "body": "Following up"}])
        sequences.enroll(self.conn, seq["id"], [("person", self.person_id)])
        now = store.utcnow()
        sequences.tick(self.conn, now=now + timedelta(minutes=1))
        sequences.tick(self.conn, now=now + timedelta(days=3))
        rows = self.conn.execute("SELECT status, body FROM messages ORDER BY id").fetchall()
        self.assertEqual([r["status"] for r in rows], ["draft", "draft"])
        self.assertEqual(rows[0]["body"], "Hi Riya")
        self.assertEqual(self.conn.execute("SELECT status FROM enrollments").fetchone()[0], "completed")

    def test_auto_approve_followups_only_from_step_two(self):
        seq = sequences.create_sequence(self.conn, "E", "email", [{"body": "one"}, {"delay_days": 1, "body": "two"}],
                                        auto_approve_followups=True)
        sequences.enroll(self.conn, seq["id"], [("person", self.person_id)])
        now = store.utcnow()
        sequences.tick(self.conn, now=now + timedelta(minutes=1))
        sequences.tick(self.conn, now=now + timedelta(days=2))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT status FROM messages ORDER BY id")], ["draft", "approved"])

    def test_stops_on_reply_via_webhook_and_at_tick(self):
        seq = sequences.create_sequence(self.conn, "E", "whatsapp", [{"template_name": "t"}, {"delay_days": 2, "template_name": "t"}])
        sequences.enroll(self.conn, seq["id"], [("person", self.person_id)])
        webhook.handle_payload(self.conn, payload("Yes interested, call me"))
        e = self.conn.execute("SELECT * FROM enrollments").fetchone()
        self.assertEqual((e["status"], e["stop_reason"]), ("stopped", "replied"))
        # tick-level safety net: reply recorded without going through the webhook
        seq2 = sequences.create_sequence(self.conn, "E2", "whatsapp", [{"template_name": "t"}])
        self.conn.execute("DELETE FROM enrollments")
        sequences.enroll(self.conn, seq2["id"], [("person", self.person_id)])
        self.conn.execute("UPDATE conversations SET last_inbound_at=?", (store.iso(store.utcnow() + timedelta(seconds=30)),))
        self.assertEqual(sequences.tick(self.conn, now=store.utcnow() + timedelta(minutes=2))["stopped"], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM messages WHERE direction='out'").fetchone()[0], 0)

    def test_stops_on_optout_and_skips_suppressed_enrolment(self):
        seq = sequences.create_sequence(self.conn, "E", "email", [{"body": "a"}, {"delay_days": 1, "body": "b"}])
        sequences.enroll(self.conn, seq["id"], [("person", self.person_id)])
        store.opt_out(self.conn, self.email_convo()["id"])
        self.assertEqual(self.conn.execute("SELECT stop_reason FROM enrollments").fetchone()[0], "opted_out")
        self.assertEqual(sequences.enroll(self.conn, seq["id"], [("person", self.person_id)])["suppressed"], 1)

    def test_validation_and_list_enroll(self):
        with self.assertRaises(MessagingError):
            sequences.create_sequence(self.conn, "x", "whatsapp", [{"body": "free text first"}])
        with self.assertRaises(MessagingError):
            sequences.create_sequence(self.conn, "x", "email", [])
        with self.assertRaises(MessagingError):
            sequences.create_sequence(self.conn, "x", "email", [{"body": "a", "delay_days": -1}])
        seq = sequences.create_sequence(self.conn, "E", "email", [{"body": "a"}])
        self.conn.execute("INSERT INTO lists(name,kind,created_at) VALUES('L','people',?)", (db.now(),))
        lid = self.conn.execute("SELECT id FROM lists").fetchone()[0]
        self.conn.execute("INSERT INTO list_items(list_id,item_id,added_at) VALUES(?,?,?)", (lid, self.person_id, db.now()))
        self.conn.commit()
        res = sequences.enroll(self.conn, seq["id"], sequences.recipients_from_list(self.conn, lid))
        self.assertEqual(res["enrolled"], 1)

    def test_scheduler_step_and_cli(self):
        seq = sequences.create_sequence(self.conn, "E", "email", [{"body": "a"}])
        sequences.enroll(self.conn, seq["id"], [("person", self.person_id)])
        with mock.patch.dict(os.environ, {"SMTP_HOST": "", "SMTP_FROM": ""}):
            out = messaging.scheduler_step(self.conn)
        self.assertEqual(out["tick"]["drafted"], 1)
        self.assertNotIn("send", out)  # nothing approved -> nothing dispatched


class TestApi(Base):
    def test_end_to_end_via_api(self):
        c = self.app()
        r = c.post("/api/messaging/conversations", json={"channel": "email", "recipient_type": "person",
                                                         "recipient_id": self.person_id})
        self.assertEqual(r.status_code, 200)
        cid = r.json()["conversation"]["id"]
        d = c.post("/api/messaging/drafts", json={"conversation_id": cid, "body": "Hello", "subject": "Hi"}).json()
        self.assertEqual(d["status"], "draft")
        self.assertEqual(c.post("/api/messaging/send-approved", json={"limit": 5}).json()["sent"], 0)
        self.assertEqual(c.post(f"/api/messaging/messages/{d['id']}/approve").json()["status"], "approved")
        r = c.post("/api/messaging/send-approved", json={"limit": 5}).json()
        self.assertEqual(r["not_configured"], 1)  # no SMTP in the test env: dry run, no error
        st = c.get("/api/messaging/status").json()
        self.assertFalse(st["email"]["configured"])
        self.assertEqual(c.get("/api/messaging/messages?status=not_configured").json()["total"], 1)
        self.assertEqual(c.get("/api/messaging/conversations/999").status_code, 404)
        self.assertEqual(c.post("/api/messaging/messages/approve", json={"ids": list(range(1, 80))}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
