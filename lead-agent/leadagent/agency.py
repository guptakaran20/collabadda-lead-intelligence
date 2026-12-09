"""Agency operations views: a calendar of everything with a date (content due, campaign start/end, brand follow-ups)
and a creator payouts ledger (invoice details, paid / unpaid). Stores invoice details only; it never computes tax."""
import csv
import io
from datetime import date, timedelta

from . import campaigns as cp, db

PAY_STAGES = ("confirmed", "content_submitted", "approved", "live", "paid")
BEFORE_SUBMIT = ("shortlisted", "contacted", "negotiating", "confirmed")  # content not in yet
INVOICE_COLS = {"invoice_no": "TEXT", "invoice_date": "TEXT", "payment_ref": "TEXT"}
MAX_RANGE_DAYS = 400


class AgencyError(ValueError):
    pass


class NotFound(AgencyError):
    pass


def ensure_schema(conn):
    cp.ensure_schema(conn)
    db._add_cols(conn, "campaign_creators", INVOICE_COLS)
    conn.commit()


def _d(v, label):
    try:
        return date.fromisoformat(str(v)[:10]).isoformat()
    except ValueError:
        raise AgencyError(f"{label} must be YYYY-MM-DD")


# ------------------------------------------------------------------ calendar
def _lead_cols(conn):
    return {r["name"] for r in conn.execute("PRAGMA table_info(leads)")}


def calendar(conn, start=None, end=None, today=None):
    ensure_schema(conn)
    today = today or date.today()
    s = _d(start, "start") if start else today.replace(day=1).isoformat()
    e = _d(end, "end") if end else (date.fromisoformat(s) + timedelta(days=41)).isoformat()
    if e < s:
        raise AgencyError("end is before start")
    if (date.fromisoformat(e) - date.fromisoformat(s)).days > MAX_RANGE_DAYS:
        raise AgencyError(f"Range is limited to {MAX_RANGE_DAYS} days")
    t = today.isoformat()
    events = []

    for r in conn.execute(
            "SELECT cc.campaign_id, cc.creator_id, cc.stage, cc.content_due, c.name AS creator_name, p.name AS campaign_name "
            "FROM campaign_creators cc JOIN creators c ON c.id=cc.creator_id JOIN campaigns p ON p.id=cc.campaign_id "
            "WHERE p.status<>'cancelled' AND cc.stage<>'dropped' AND cc.content_due BETWEEN ? AND ?", (s, e)):
        overdue = r["content_due"] < t and r["stage"] in BEFORE_SUBMIT
        events.append({"date": r["content_due"], "kind": "content_due", "title": f"{r['creator_name']}: content due ({r['campaign_name']})",
                       "campaign_id": r["campaign_id"], "creator_id": r["creator_id"], "lead_id": None,
                       "stage": r["stage"], "href": f"/campaigns/{r['campaign_id']}", "overdue": overdue})

    for r in conn.execute("SELECT id, name, start_date, end_date FROM campaigns WHERE status<>'cancelled' AND "
                          "((start_date BETWEEN ? AND ?) OR (end_date BETWEEN ? AND ?))", (s, e, s, e)):
        for key, kind, label in (("start_date", "campaign_start", "starts"), ("end_date", "campaign_end", "ends")):
            if r[key] and s <= r[key] <= e:
                events.append({"date": r[key], "kind": kind, "title": f"{r['name']} {label}", "campaign_id": r["id"],
                               "creator_id": None, "lead_id": None, "stage": None, "href": f"/campaigns/{r['id']}", "overdue": False})

    cols = _lead_cols(conn)
    if {"next_action_at", "next_action"} <= cols:
        closed = ("won", "lost")
        try:
            from . import crm
            closed = tuple(crm.CLOSED)
        except Exception:  # noqa: BLE001
            pass
        has_stage = "crm_stage" in cols
        for r in conn.execute(f"SELECT id, name, domain, next_action, next_action_at{', crm_stage' if has_stage else ''} FROM leads "
                              "WHERE substr(next_action_at,1,10) BETWEEN ? AND ?", (s, e)):
            if has_stage and r["crm_stage"] in closed:
                continue
            day = r["next_action_at"][:10]
            brand = r["name"] or r["domain"] or f"Lead {r['id']}"
            events.append({"date": day, "kind": "brand_followup", "title": f"{brand}: {r['next_action'] or 'follow up'}",
                           "campaign_id": None, "creator_id": None, "lead_id": r["id"], "stage": None,
                           "href": f"/leads/{r['id']}", "overdue": day < t})

    events.sort(key=lambda x: (x["date"], x["kind"], x["title"]))
    return {"start": s, "end": e, "today": t, "events": events}


# ------------------------------------------------------------------ payouts
def _payout_row(r, today):
    live = r["stage"] in ("live", "paid") and r["post_url"] and r["content_due"]
    days = None
    if live:
        try:
            days = max(0, (today - date.fromisoformat(r["content_due"])).days)
        except ValueError:
            days = None
    return {"campaign_id": r["campaign_id"], "creator_id": r["creator_id"], "creator_name": r["creator_name"],
            "handle": r["instagram_handle"] or r["youtube_handle"], "campaign_name": r["campaign_name"],
            "brand": r["brand_name"], "agreed_fee": r["agreed_fee"], "stage": r["stage"], "paid": r["stage"] == "paid",
            "invoice_no": r["invoice_no"], "invoice_date": r["invoice_date"], "payment_ref": r["payment_ref"],
            "paid_at": r["paid_at"], "post_url": r["post_url"], "content_due": r["content_due"],
            "days_since_live": days}  # approximation: days since content_due, for creators whose post is live


def _all_payouts(conn, today):
    q = ",".join("?" * len(PAY_STAGES))
    rows = conn.execute(
        "SELECT cc.*, c.name AS creator_name, c.instagram_handle, c.youtube_handle, p.name AS campaign_name, l.name AS brand_name "
        "FROM campaign_creators cc JOIN creators c ON c.id=cc.creator_id JOIN campaigns p ON p.id=cc.campaign_id "
        f"LEFT JOIN leads l ON l.id=p.lead_id WHERE cc.agreed_fee IS NOT NULL AND cc.stage IN ({q}) "
        "ORDER BY (cc.stage='paid'), COALESCE(cc.content_due,'9999'), cc.id", PAY_STAGES).fetchall()
    return [_payout_row(r, today) for r in rows]


def payouts(conn, status="all", today=None):
    ensure_schema(conn)
    today = today or date.today()
    if status not in ("due", "paid", "all"):
        raise AgencyError("status must be due, paid or all")
    allrows = _all_payouts(conn, today)
    month = today.isoformat()[:7]
    totals = {"due_amount": sum(r["agreed_fee"] for r in allrows if not r["paid"]),
              "due_count": sum(1 for r in allrows if not r["paid"]),
              "paid_this_month": sum(r["agreed_fee"] for r in allrows if r["paid"] and (r["paid_at"] or "").startswith(month)),
              "paid_all_time": sum(r["agreed_fee"] for r in allrows if r["paid"]),
              "paid_count": sum(1 for r in allrows if r["paid"]), "count": len(allrows)}
    rows = [r for r in allrows if status == "all" or (status == "paid") == r["paid"]]
    return {"status": status, "rows": rows, "totals": totals}


def update_payout(conn, campaign_id, creator_id, raw, today=None):
    ensure_schema(conn)
    row = conn.execute("SELECT stage, agreed_fee FROM campaign_creators WHERE campaign_id=? AND creator_id=?",
                       (campaign_id, creator_id)).fetchone()
    if not row:
        raise NotFound("Creator is not in this campaign")
    if row["agreed_fee"] is None or row["stage"] not in PAY_STAGES:
        raise AgencyError("Only creators with an agreed fee at confirmed stage or later have a payout")
    upd = {}
    if "invoice_no" in raw:
        upd["invoice_no"] = (str(raw["invoice_no"] or "").strip()[:60]) or None
    if "payment_ref" in raw:
        upd["payment_ref"] = (str(raw["payment_ref"] or "").strip()[:120]) or None
    if "invoice_date" in raw:
        upd["invoice_date"] = _d(raw["invoice_date"], "invoice_date") if raw["invoice_date"] not in (None, "") else None
    paid = raw.get("paid")
    if paid is not None and not isinstance(paid, bool):
        raise AgencyError("paid must be true or false")
    if paid is False and row["stage"] != "paid":
        raise AgencyError("Payout is not marked paid")
    if upd:
        conn.execute(f"UPDATE campaign_creators SET {','.join(f'{k}=?' for k in upd)} WHERE campaign_id=? AND creator_id=?",
                     [*upd.values(), campaign_id, creator_id])
        conn.commit()
    if paid is True and row["stage"] != "paid":
        cp.update_campaign_creator(conn, campaign_id, creator_id,
                                   {"stage": "paid", "paid_at": (today or date.today()).isoformat()})
    elif paid is False:
        cp.update_campaign_creator(conn, campaign_id, creator_id, {"stage": "live", "paid_at": None})
    for r in _all_payouts(conn, today or date.today()):
        if r["campaign_id"] == campaign_id and r["creator_id"] == creator_id:
            return r


def payouts_csv(conn, status="all"):
    data = payouts(conn, status)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["creator", "handle", "campaign", "brand", "agreed_fee_inr", "stage", "invoice_no", "invoice_date",
                "payment_ref", "paid_at", "post_url"])
    for r in data["rows"]:
        w.writerow([db.csv_cell(v) for v in (r["creator_name"], r["handle"], r["campaign_name"], r["brand"], r["agreed_fee"],
                                             r["stage"], r["invoice_no"], r["invoice_date"], r["payment_ref"], r["paid_at"],
                                             r["post_url"])])
    return buf.getvalue()
