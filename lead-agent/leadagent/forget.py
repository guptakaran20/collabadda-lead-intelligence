"""Erasure on request (DPDP-style "forget me"): fully delete a person / email / domain and everything hanging off it.

Each call also adds a suppression entry (unless suppress=False) so the data is not re-collected and re-contacted by
a later crawl; the suppression row holds only the identifier itself."""
from . import db, prospect

_LEAD_CHILDREN = ("contacts", "socials", "sources", "instagram_profiles")


def _qs(n):
    return ",".join("?" * n)


def _drop_people(conn, pids):
    """Delete people rows plus tasks / list items / person-suppressions that point at them."""
    if not pids:
        return 0
    q = _qs(len(pids))
    conn.execute(f"DELETE FROM outreach_tasks WHERE person_id IN ({q})", pids)
    conn.execute(f"DELETE FROM list_items WHERE item_id IN ({q}) AND list_id IN (SELECT id FROM lists WHERE kind='people')", pids)
    conn.execute(f"DELETE FROM suppression WHERE kind='person' AND value IN ({q})", [str(i) for i in pids])
    conn.execute(f"DELETE FROM people WHERE id IN ({q})", pids)
    return len(pids)


def forget_person(conn, person_id, suppress=True):
    row = conn.execute("SELECT p.id, p.email, l.domain FROM people p JOIN leads l ON l.id=p.lead_id WHERE p.id=?",
                       (int(person_id),)).fetchone()
    if not row:
        return {"people": 0}
    if row["email"]:
        conn.execute("DELETE FROM contacts WHERE type='email' AND value=?", (row["email"],))
    out = {"people": _drop_people(conn, [row["id"]])}
    if suppress and row["email"]:
        prospect.add_suppression(conn, "email", row["email"], "erasure request")
    conn.commit()
    return out


def forget_email(conn, email, suppress=True):
    e = prospect.norm_value("email", email)
    out = {"contacts": conn.execute("DELETE FROM contacts WHERE type='email' AND lower(value)=?", (e,)).rowcount}
    pids = [r[0] for r in conn.execute("SELECT id FROM people WHERE lower(email)=?", (e,))]
    out["people"] = _drop_people(conn, pids)
    if suppress:
        prospect.add_suppression(conn, "email", e, "erasure request")
    conn.commit()
    return out


def forget_domain(conn, domain, suppress=True):
    d = prospect.norm_value("domain", domain)
    out = {"leads": 0, "people": 0}
    for lead in conn.execute("SELECT id FROM leads WHERE domain=? OR domain=?", (d, "www." + d)).fetchall():
        lid = lead["id"]
        out["people"] += _drop_people(conn, [r[0] for r in conn.execute("SELECT id FROM people WHERE lead_id=?", (lid,))])
        for t in _LEAD_CHILDREN:
            conn.execute(f"DELETE FROM {t} WHERE lead_id=?", (lid,))
        conn.execute("DELETE FROM crawl_log WHERE lead_id=?", (lid,))
        conn.execute("DELETE FROM possible_duplicates WHERE lead_a=? OR lead_b=?", (lid, lid))
        conn.execute("DELETE FROM outreach_tasks WHERE lead_id=?", (lid,))
        conn.execute("DELETE FROM list_items WHERE item_id=? AND list_id IN (SELECT id FROM lists WHERE kind='companies')", (lid,))
        try:
            conn.execute("UPDATE discovery_candidates SET lead_id=NULL, qualified=0, reason='erased' WHERE lead_id=?", (lid,))
        except Exception:  # noqa: BLE001 - table only exists after bulk discovery was used
            pass
        conn.execute("DELETE FROM leads WHERE id=?", (lid,))
        out["leads"] += 1
    conn.execute("DELETE FROM smtp_domains WHERE domain=?", (d,))
    if suppress:
        prospect.add_suppression(conn, "domain", d, "erasure request")
    conn.commit()
    return out
