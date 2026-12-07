"""Rule-based score (always) + optional AI classification via the pluggable provider in ai.py."""
import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone

from . import ai as ai_mod
from . import db, dedupe, emailcheck

CONSUMER = ("beauty", "cosmetic", "skincare", "personal care", "fashion", "apparel", "cloth", "footwear", "food",
            "beverage", "consumer", "retail", "e-commerce", "ecommerce", "fmcg", "electronics", "fintech", "financial",
            "lifestyle", "jewel", "wellness", "health", "d2c", "grocery", "restaurant", "travel", "gaming")

AI_COLS = {"ai_is_consumer": "INTEGER", "ai_influencer": "INTEGER", "ai_fit": "INTEGER", "ai_pitch": "TEXT",
           "ai_provider": "TEXT", "ai_scored_at": "TEXT"}
RESCORE_DAYS = 30


def rule_breakdown(lead, facts):
    """The free rule-based scoring rules, one row each: {rule, points (earned), max, met}.
    Single source of truth for rule_score() and the dashboard API."""
    soc = facts["socials"]
    hay = f"{lead['industry'] or ''} {lead['description'] or ''}".lower()
    f = facts["followers"] or 0
    rows = [
        ("Has an email address", 25, bool(facts["email"])),
        ("Has a phone number", 15, bool(facts["phone"])),
        ("Has Instagram", 15, "instagram" in soc),
        ("Has LinkedIn", 8, "linkedin" in soc),
        ("Has Facebook / YouTube / X", 4, any(p in soc for p in ("facebook", "youtube", "x"))),
        ("Consumer-facing industry", 20, any(k in hay for k in CONSUMER)),
        ("Has a description", 5, bool(lead["description"])),
        ("Hot lead: already does influencer marketing", 15, bool(facts.get("hot"))),
        ("Has collab / partnerships / marketing email or influencer-team person", 10,
         bool(facts.get("influencer_contact"))),
    ]
    out = [{"rule": r, "points": p if m else 0, "max": p, "met": m} for r, p, m in rows]
    out.append({"rule": "Instagram followers 10k+ (8) / 1k+ (4)", "max": 8,
                "points": 8 if f >= 10_000 else (4 if f >= 1_000 else 0), "met": f >= 1_000})
    return out


def rule_score(lead, facts):
    return min(sum(r["points"] for r in rule_breakdown(lead, facts)), 100)


def ensure_ai_columns(conn):
    have = {r["name"] for r in conn.execute("PRAGMA table_info(leads)")}
    for c, t in AI_COLS.items():
        if c not in have:
            try:
                conn.execute(f"ALTER TABLE leads ADD COLUMN {c} {t}")
            except sqlite3.OperationalError:  # added concurrently by another process
                pass
    conn.commit()


def final_score(rule, ai_fit):
    """50/50 blend of rule score and AI fit when AI is present, else the rule score."""
    return rule if ai_fit is None else round(0.5 * rule + 0.5 * ai_fit)


def save_ai(conn, lead_id, r, provider):
    conn.execute("UPDATE leads SET ai_summary=?, ai_category=?, ai_reason=?, ai_is_consumer=?, ai_influencer=?, "
                 "ai_fit=?, ai_pitch=?, ai_provider=?, ai_scored_at=? WHERE id=?",
                 (r["one_line_summary"], r["category"], r["reason"], int(r["is_consumer_brand"]),
                  int(r["fits_influencer_marketing"]), r["fit_score"], r["suggested_pitch"], provider, db.now(), lead_id))
    conn.commit()


def _stale(lead):
    t = lead["ai_scored_at"]
    if not t:
        return True
    try:
        return datetime.fromisoformat(t) < datetime.now(timezone.utc) - timedelta(days=RESCORE_DAYS)
    except ValueError:
        return True


def _run_ai(conn, provider, todo, budget, errors):
    """Classify leads one by one, committing each result. Returns (ok, stop_reason)."""
    ok = 0
    for lead in todo:
        if budget is not None and ok >= budget:
            break
        try:
            r = provider.classify(ai_mod.compact(lead))
        except ai_mod.QuotaExhausted as e:
            return ok, f"daily cap reached ({e})"
        except ai_mod.AuthError as e:
            return ok, f"auth error ({e})"
        except ai_mod.AIError as e:
            errors.append(f"{lead['domain']}: {ai_mod.mask(e)[:120]}")
            print(f"  AI error for {lead['domain']}: {ai_mod.mask(e)[:120]}", flush=True)
            continue
        save_ai(conn, lead["id"], r, provider.name)
        ok += 1
    return ok, None


def _cand_text(row, cols):
    """Compact dict for a discovery candidate: stored title/meta columns if present, else safe homepage fetch."""
    stored = " ".join(str(row[k]) for k in ("title", "meta", "description") if k in cols and row[k])
    if stored:
        return {"name": row["title"] if "title" in cols else None, "domain": row["domain"],
                "industry": row["category"], "description": stored, "page_text": ""}
    from . import discovery, net

    async def get():
        f = net.Fetcher(min_delay=0.5)
        try:
            return await f.fetch(f"https://{row['domain']}/")
        finally:
            await f.close()
    res = asyncio.run(get())
    if res.error or not res.text:
        return None
    title, desc, site, h1 = discovery.page_meta(res.text)
    return {"name": site or title.split("|")[0].strip() or None, "domain": row["domain"], "industry": row["category"],
            "description": desc or h1, "page_text": title}


def run_discovery(conn, provider, budget=None):
    """AI pass over discovery_candidates(reason='needs_ai'); consumer brands become leads (commoncrawl-ai)."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_candidates'").fetchone():
        print("enrich --discovery: no discovery_candidates table (run discovery first)")
        return 0, 0
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(discovery_candidates)")}
    rows = conn.execute("SELECT * FROM discovery_candidates WHERE reason='needs_ai' AND lead_id IS NULL "
                        "ORDER BY rank").fetchall()
    done = added = 0
    for row in rows:
        if budget is not None and done >= budget:
            break
        text = _cand_text(row, cols)
        if text is None:
            conn.execute("UPDATE discovery_candidates SET checked_at=?, qualified=0, reason='ai: fetch failed' "
                         "WHERE domain=?", (db.now(), row["domain"]))
            conn.commit()
            continue
        try:
            r = provider.classify(text)
        except ai_mod.QuotaExhausted as e:
            print(f"  discovery AI stopped: daily cap reached ({e})")
            break
        except ai_mod.AIError as e:
            print(f"  discovery AI error for {row['domain']}: {ai_mod.mask(e)[:120]}", flush=True)
            if isinstance(e, ai_mod.AuthError):
                break
            continue
        done += 1
        lead_id = None
        if r["is_consumer_brand"]:
            lead_id, created = dedupe.add_lead(conn, row["domain"], "commoncrawl-ai", "discovery", name=text["name"],
                                               country="India", industry=r["category"], description=text["description"])
            if lead_id:
                save_ai(conn, lead_id, r, provider.name)
                added += 1 if created else 0
        conn.execute("UPDATE discovery_candidates SET checked_at=?, qualified=?, category=?, reason=?, lead_id=? "
                     "WHERE domain=?", (db.now(), int(bool(lead_id)), r["category"],
                                        "ai: consumer brand" if lead_id else "ai: not a consumer brand", lead_id,
                                        row["domain"]))
        conn.commit()
    print(f"enrich --discovery: {done} candidates classified, {added} new leads (source commoncrawl-ai)")
    return done, added


def run(conn, limit=None, use_ai=True, min_rule_score=30, ai_limit=None, discovery=False):
    emailcheck.run(conn)
    ensure_ai_columns(conn)
    budget = ai_limit or limit
    provider = None
    if use_ai:
        provider, note = ai_mod.get_provider(conn)
        if provider is None:
            print(f"enrich: {note} - rule-based scores only (AI step skipped)")
        else:
            print(f"enrich: AI provider = {provider.name}")
    leads = db.leads_for_enrich(conn)
    base = {l["id"]: rule_score(l, db.lead_facts(conn, l["id"])) for l in leads}
    ok, stop, errors, quota = 0, None, [], None
    if provider:  # only leads that pass the free rule filter and have no fresh AI score
        todo = [l for l in leads if l["status"] in ("crawled", "enriched") and base[l["id"]] >= min_rule_score
                and _stale(l)]
        todo.sort(key=lambda l: -base[l["id"]])
        print(f"enrich: {len(todo)} leads eligible for AI" + (f", processing up to {budget}" if budget else ""),
              flush=True)
        ok, stop = _run_ai(conn, provider, todo, budget, errors)
        if discovery and not stop:
            left = None if not budget else max(0, budget - ok)
            if left != 0:
                run_discovery(conn, provider, left)
        elif discovery:
            print("enrich --discovery skipped (AI stopped early)")
        lim = getattr(provider, "limiter", None)
        if lim:
            quota = (ai_mod.used_today(conn, provider.name), lim.per_day)
    for lead in db.leads_for_enrich(conn):  # re-read: AI columns / new discovery leads included
        rs = base[lead["id"]] if lead["id"] in base else rule_score(lead, db.lead_facts(conn, lead["id"]))
        upd = {"status": "enriched"} if lead["status"] == "crawled" else {}
        db.update_lead(conn, lead["id"], score=final_score(rs, lead["ai_fit"] if lead["ai_scored_at"] else None), **upd)
    conn.commit()
    dups = dedupe.flag_possible_duplicates(conn)
    print(f"enrich: scored {len(leads)} leads, AI-classified {ok}, {len(errors)} AI errors, "
          f"{dups} possible duplicates flagged")
    if quota:
        print(f"enrich: AI requests today {quota[0]}/{quota[1]} (remaining {max(0, quota[1] - quota[0])})")
    if stop:
        print(f"enrich: AI stopped early: {stop}")
