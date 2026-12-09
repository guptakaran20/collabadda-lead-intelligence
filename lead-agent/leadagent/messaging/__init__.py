"""Phase 5: messaging & follow-ups (WhatsApp Business Platform + the agency's own SMTP mailbox).

Everything outbound is a draft that a human approves before it is dispatched; see store.py for the safety rules.
Scheduler / CLI entry points: `tick(conn)`, `send_approved(conn, limit)` and `scheduler_step(conn)`."""
from . import channels, sequences, store, webhook
from .sequences import enroll, tick
from .store import (MessagingError, approve, create_draft, ensure_schema, normalize_phone, opt_out, send_approved,
                    status, sync_templates)


def scheduler_step(conn, send_limit=10):
    """One cheap pass for the existing scheduler thread: due follow-ups become drafts; already-approved messages are
    dispatched within the daily caps. Nothing is ever approved here except follow-ups of sequences that explicitly
    have auto_approve_followups on."""
    ensure_schema(conn)
    out = {"tick": tick(conn)}
    if conn.execute("SELECT 1 FROM messages WHERE direction='out' AND status='approved' LIMIT 1").fetchone():
        out["send"] = send_approved(conn, send_limit, pause=2)
    return out


def main(argv=None, conn=None):
    """CLI: `python -m leadagent messaging tick|send|status|sync-templates`. Returns an exit code."""
    import argparse
    from .. import db
    ap = argparse.ArgumentParser(prog="leadagent messaging")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tick", help="create drafts for due sequence steps")
    p = sub.add_parser("send", help="send APPROVED messages within today's caps (dry run when not configured)")
    p.add_argument("--limit", type=int, default=20)
    sub.add_parser("status", help="channel setup, caps and queue counts")
    sub.add_parser("sync-templates", help="cache the WhatsApp templates from your WABA")
    a = ap.parse_args(argv)
    conn = conn or db.connect()
    if a.cmd == "tick":
        print("messaging tick:", tick(conn))
    elif a.cmd == "send":
        print("messaging send:", send_approved(conn, a.limit, pause=2))
    elif a.cmd == "sync-templates":
        try:
            print("messaging templates:", sync_templates(conn))
        except channels.ChannelError as e:
            print("messaging templates:", e.msg)
            return 1
    else:
        import json
        print(json.dumps(status(conn), indent=2, default=str))
    return 0
