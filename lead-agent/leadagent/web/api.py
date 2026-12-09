"""JSON API for the Next.js dashboard. Reuses analytics.py; tolerates an empty DB."""
import csv
import io
import json
import os

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from .. import ai as ai_mod
from .. import db, enrich, prospect
from .prospect_api import role_label as _role_label, router as _prospect_router, tech_list as _tech_list
from . import analytics
from .analytics import _one, _pct, classify_email

router = APIRouter(prefix="/api")
API_EMAIL_TYPES = ["partnerships", "marketing", "collab", "hello", "info", "sales", "support", "careers",
                   "grievance", "other"]
SRC = "COALESCE(NULLIF(source_name,''),'unknown')"


def _conn():
    return db.connect(os.environ.get("LEADAGENT_DB") or None)


def _rows(rs):
    return [dict(r) for r in rs]


def _email_type(v):
    local = (v or "").split("@")[0].lower()
    if local.startswith("collab"):
        return "collab"
    if local.startswith("sales") or local in ("sale", "buy", "order", "orders"):
        return "sales"
    return classify_email(v)


def _kv(pairs):
    return [{"name": k, "value": v} for k, v in pairs]


def _coverage_matrix(conn, limit=10):
    out = []
    for k, n in analytics._group(conn, "industry", limit):
        def p(q):
            return _pct(_one(conn, q, (k,)), n)
        out.append({
            "industry": k, "leads": n,
            "email": p("SELECT COUNT(DISTINCT c.lead_id) FROM contacts c JOIN leads l ON l.id=c.lead_id WHERE c.type='email' AND (', '||l.industry||',') LIKE '%, '||?||',%'"),
            "phone": p("SELECT COUNT(DISTINCT c.lead_id) FROM contacts c JOIN leads l ON l.id=c.lead_id WHERE c.type='phone' AND (', '||l.industry||',') LIKE '%, '||?||',%'"),
            "instagram": p("SELECT COUNT(DISTINCT s.lead_id) FROM socials s JOIN leads l ON l.id=s.lead_id WHERE s.platform='instagram' AND (', '||l.industry||',') LIKE '%, '||?||',%'"),
            "linkedin": p("SELECT COUNT(DISTINCT s.lead_id) FROM socials s JOIN leads l ON l.id=s.lead_id WHERE s.platform='linkedin' AND (', '||l.industry||',') LIKE '%, '||?||',%'"),
        })
    return out


def _funnel(conn, total, ok):
    any_contact = _one(conn, "SELECT COUNT(DISTINCT lead_id) FROM contacts")
    has_email = _one(conn, "SELECT COUNT(DISTINCT lead_id) FROM contacts WHERE type='email'")
    s60 = _one(conn, "SELECT COUNT(*) FROM leads WHERE score>=60 AND id IN "
                     "(SELECT lead_id FROM contacts WHERE type='email')")
    return [{"stage": "Discovered", "value": total}, {"stage": "Crawled OK", "value": ok},
            {"stage": "Has any contact", "value": any_contact}, {"stage": "Has email", "value": has_email},
            {"stage": "Email + score 60+", "value": s60}]


def _all_facts(conn):
    """lead_facts() for every lead in three queries (same shape as db.lead_facts)."""
    facts = {}
    for r in conn.execute("SELECT id, hot_lead FROM leads"):
        facts[r[0]] = {"email": False, "phone": False, "socials": {}, "followers": 0, "hot": bool(r[1]),
                       "influencer_contact": False}
    for r in conn.execute("SELECT DISTINCT lead_id FROM contacts WHERE type='email' AND role IN "
                          "('collab','partnerships','marketing') UNION SELECT DISTINCT lead_id FROM people "
                          "WHERE department='influencer'"):
        if r[0] in facts:
            facts[r[0]]["influencer_contact"] = True
    for r in conn.execute("SELECT DISTINCT lead_id, type FROM contacts"):
        if r[0] in facts and r[1] in ("email", "phone"):
            facts[r[0]][r[1]] = True
    for r in conn.execute("SELECT DISTINCT lead_id, platform FROM socials"):
        if r[0] in facts:
            facts[r[0]]["socials"][r[1]] = 1
    for r in conn.execute("SELECT lead_id, MAX(followers) FROM instagram_profiles WHERE status='ok' GROUP BY lead_id"):
        if r[0] in facts:
            facts[r[0]]["followers"] = r[1] or 0
    return facts


def _scoring(conn):
    st = ai_mod.status(conn)
    ai_enabled = st["enabled"]
    scores = sorted((r[0] or 0) for r in conn.execute("SELECT score FROM leads"))
    n = len(scores)
    median = 0 if not n else (scores[n // 2] if n % 2 else round((scores[n // 2 - 1] + scores[n // 2]) / 2, 1))
    buckets = [{"name": "0-29", "value": 0}, {"name": "30-59", "value": 0}, {"name": "60+", "value": 0}]
    for s in scores:
        buckets[0 if s < 30 else 1 if s < 60 else 2]["value"] += 1
    facts = _all_facts(conn)
    counts = {}
    for l in conn.execute("SELECT id, industry, description FROM leads"):
        for r in enrich.rule_breakdown(l, facts[l["id"]]):
            c = counts.setdefault(r["rule"], {"rule": r["rule"], "max": r["max"], "count": 0})
            c["count"] += 1 if r["met"] else 0
    ai_scored = _one(conn, "SELECT COUNT(*) FROM leads WHERE ai_summary IS NOT NULL AND ai_summary<>''")
    return {"mode": "ai" if ai_enabled else "rule-based", "ai_enabled": ai_enabled, "ai_scored": ai_scored,
            "provider": st["provider"], "provider_label": st["label"], "ai_used_today": st["used_today"],
            "ai_daily_cap": st["daily_cap"], "ai_remaining_today": st["remaining_today"], "ai_status": st["text"],
            "total": n, "avg": round(sum(scores) / n, 1) if n else 0, "median": median, "buckets": buckets,
            "top_rules_met": [dict(c, pct=_pct(c["count"], n)) for c in counts.values()]}


def _decision_makers(conn, total_leads):
    n = lambda q: conn.execute(q).fetchone()[0]
    people = n("SELECT COUNT(*) FROM people")
    with_p = n("SELECT COUNT(DISTINCT lead_id) FROM people")
    return {"people": people, "companies_with_people": with_p, "companies_pct": _pct(with_p, total_leads),
            "emails_found": n("SELECT COUNT(*) FROM people WHERE email_status='found'"),
            "emails_guessed": n("SELECT COUNT(*) FROM people WHERE email_status IN ('pattern_guess','catch_all_guess')"),
            "emails_verified": n("SELECT COUNT(*) FROM people WHERE email_status='verified'"),
            "with_linkedin": n("SELECT COUNT(*) FROM people WHERE COALESCE(linkedin_url,'')!=''"),
            "by_seniority": _kv((r[0] or "other", r[1]) for r in conn.execute(
                "SELECT seniority, COUNT(*) FROM people GROUP BY 1 ORDER BY 2 DESC"))}


@router.get("/overview")
def overview():
    conn = _conn()
    d = analytics.overview(conn)
    total = d["total"]
    cnt = lambda q: _one(conn, q)
    c = {
        "email": cnt("SELECT COUNT(DISTINCT lead_id) FROM contacts WHERE type='email'"),
        "phone": cnt("SELECT COUNT(DISTINCT lead_id) FROM contacts WHERE type='phone'"),
        "instagram": cnt("SELECT COUNT(DISTINCT lead_id) FROM socials WHERE platform='instagram'"),
        "linkedin": cnt("SELECT COUNT(DISTINCT lead_id) FROM socials WHERE platform='linkedin'"),
    }
    crawl = dict(d["crawl"])
    crawled = crawl["ok"] + crawl["failed"]
    kpis = {
        "total": total,
        "with_email": {"count": c["email"], "pct": _pct(c["email"], total)},
        "with_phone": {"count": c["phone"], "pct": _pct(c["phone"], total)},
        "with_instagram": {"count": c["instagram"], "pct": _pct(c["instagram"], total)},
        "with_linkedin": {"count": c["linkedin"], "pct": _pct(c["linkedin"], total)},
        "valid_emails": cnt("SELECT COUNT(*) FROM contacts WHERE type='email' AND valid=1 AND mx_ok=1"),
        "avg_score": round(cnt("SELECT AVG(score) FROM leads"), 1),
        "crawl_ok": crawl["ok"], "crawl_failed": crawl["failed"], "crawled": crawled,
        "crawl_success_pct": _pct(crawl["ok"], crawled),
        "ig_checked": cnt("SELECT COUNT(*) FROM instagram_profiles WHERE status IN ('ok','not_business')"),
    }
    hist = [0] * 10
    for r in conn.execute("SELECT score FROM leads"):
        hist[min(max(r[0] or 0, 0) // 10, 9)] += 1
    et = {k: 0 for k in API_EMAIL_TYPES}
    for r in conn.execute("SELECT value FROM contacts WHERE type='email'"):
        et[_email_type(r[0])] += 1
    out = {
        "kpis": kpis, "funnel": _funnel(conn, total, crawl["ok"]),
        "coverage": _kv(d["coverage"]),
        "by_industry": _kv(d["industry"]), "by_city": _kv(d["city"]), "by_country": _kv(d["country"]),
        "by_source": _kv(d["sources"]),
        "score_hist": [{"bucket": f"{i * 10}-{i * 10 + 10}", "value": v} for i, v in enumerate(hist)],
        "per_day": [{"date": k, "value": v} for k, v in d["over_time"]],
        "email_types": _kv(et.items()),
        "industry_coverage": _coverage_matrix(conn),
        "top_leads": _rows(d["top"]),
        "crawl": _kv(d["crawl"]),
        "scoring": _scoring(conn),
        "decision_makers": _decision_makers(conn, total),
    }
    conn.close()
    return out


_SORTS = {"score": "l.score", "name": "l.name COLLATE NOCASE", "first_seen": "l.first_seen", "status": "l.status",
          "followers": "COALESCE(p.followers,-1)", "industry": "l.industry COLLATE NOCASE",
          "city": "l.city COLLATE NOCASE", "country": "l.country COLLATE NOCASE", "domain": "l.domain COLLATE NOCASE",
          "hot": "COALESCE(l.hot_lead,0)"}


def _build(request):
    q = request.query_params
    w, a = ["1=1"], []
    if q.get("q", "").strip():
        w.append("(l.name LIKE ? OR l.domain LIKE ? OR l.description LIKE ? OR p.biography LIKE ?)")
        a += [f"%{q['q'].strip()}%"] * 4
    for col in ("country", "industry", "status"):
        if q.get(col):
            w.append(f"l.{col}=?")
            a.append(q[col])
    truthy = lambda k: q.get(k, "").lower() in ("1", "true", "yes", "on")
    for key, typ in (("has_email", "email"), ("has_phone", "phone")):
        if truthy(key):
            w.append("EXISTS(SELECT 1 FROM contacts c WHERE c.lead_id=l.id AND c.type=?)")
            a.append(typ)
    if truthy("has_instagram"):
        w.append("EXISTS(SELECT 1 FROM socials s WHERE s.lead_id=l.id AND s.platform='instagram')")
    if truthy("hot"):
        w.append("l.hot_lead=1")
    if q.get("min_score", "").isdigit():
        w.append("l.score>=?")
        a.append(int(q["min_score"]))
    if q.get("min_followers", "").isdigit():
        w.append("COALESCE(p.followers,0)>=?")
        a.append(int(q["min_followers"]))
    if q.get("source"):
        w.append(f"EXISTS(SELECT 1 FROM sources so WHERE so.lead_id=l.id AND {SRC.replace('source_name', 'so.source_name')}=?)")
        a.append(q["source"])
    base = ("FROM leads l LEFT JOIN instagram_profiles p ON p.id=(SELECT MIN(id) FROM instagram_profiles WHERE lead_id=l.id) "
            "WHERE " + " AND ".join(w))
    sort = _SORTS.get(q.get("sort", "score"), _SORTS["score"])
    direction = "ASC" if q.get("dir", "desc").lower() == "asc" else "DESC"
    return base, a, f"ORDER BY {sort} {direction}, l.id"


_SEL = ("SELECT l.id, l.name, l.domain, l.website, l.country, l.city, l.industry, l.score, l.status, l.first_seen, "
        "l.hot_lead, l.influencer_signals, p.followers AS followers, p.biography AS ig_bio, "
        "(SELECT group_concat(value, '|') FROM contacts WHERE lead_id=l.id AND type='email') AS emails, "
        "(SELECT group_concat(value, '|') FROM contacts WHERE lead_id=l.id AND type='phone') AS phones, "
        "(SELECT group_concat(platform || ':' || handle, '|') FROM socials WHERE lead_id=l.id) AS socials ")


def _signals(v):
    try:
        out = json.loads(v) if v else []
    except (ValueError, TypeError):
        return []
    return [str(x) for x in out] if isinstance(out, list) else []


def _lead_row(r):
    d = dict(r)
    d["hot_lead"] = bool(d.get("hot_lead"))
    d["influencer_signals"] = _signals(d.get("influencer_signals"))
    d["emails"] = d["emails"].split("|") if d["emails"] else []
    d["phones"] = d["phones"].split("|") if d["phones"] else []
    soc = {}
    for s in (d["socials"].split("|") if d["socials"] else []):
        pl, _, h = s.partition(":")
        soc.setdefault(pl, h)
    d["socials"] = soc
    return d


@router.get("/leads")
def leads(request: Request):
    q = request.query_params
    page = max(int(q["page"]), 1) if q.get("page", "").isdigit() else 1
    size = min(max(int(q["page_size"]), 1), 200) if q.get("page_size", "").isdigit() else 25
    conn = _conn()
    base, a, order = _build(request)
    total = conn.execute(f"SELECT COUNT(*) {base}", a).fetchone()[0]
    rows = conn.execute(f"{_SEL} {base} {order} LIMIT {size} OFFSET {(page - 1) * size}", a).fetchall()
    sup = prospect.Suppressed(conn)
    lrows = [_lead_row(r) for r in rows]
    for d in lrows:
        d["suppressed"] = sup.lead(d["domain"])
        d["suppressed_emails"] = [e for e in d["emails"] if sup.email(e)]
    out = {
        "rows": lrows, "total": total, "page": page, "page_size": size,
        "pages": max(1, -(-total // size)),
        "facets": {
            "countries": db.distinct_values(conn, "country"),
            "industries": db.distinct_values(conn, "industry"),
            "statuses": db.distinct_values(conn, "status"),
            "sources": [r[0] for r in conn.execute(f"SELECT DISTINCT {SRC} FROM sources ORDER BY 1")],
        },
    }
    conn.close()
    return out


@router.get("/leads/{lead_id}")
def lead(lead_id: int):
    conn = _conn()
    d = db.lead_detail(conn, lead_id)
    rule_rows = enrich.rule_breakdown(d["lead"], db.lead_facts(conn, lead_id)) if d else []
    ai_on = ai_mod.status(conn)["enabled"]
    if not d:
        conn.close()
        raise HTTPException(404, "Lead not found")
    sup = prospect.Suppressed(conn)
    people = []
    for r in db.people_for_lead(conn, lead_id):
        p = dict(r)
        p["suppressed"] = sup.person({**p, "domain": d["lead"]["domain"]})
        people.append(p)
    best = []
    for c in db.best_contacts(conn, lead_id):
        c["role_label"] = _role_label(c["role"])
        c["suppressed"] = sup.email(c["value"])
        best.append(c)
    conn.close()
    contacts = []
    for c in _rows(d["contacts"]):
        c["suppressed"] = sup.email(c["value"]) if c["type"] == "email" else (
            sup.phone(c["value"]) if c["type"] == "phone" else False)
        c["badges"] = []
        if c["type"] == "email":
            c["badges"].append("unchecked" if c["valid"] is None else ("valid" if c["valid"] else "invalid"))
            if c["mx_ok"] is not None:
                c["badges"].append("mx_ok" if c["mx_ok"] else "no_mx")
            c["email_type"] = _email_type(c["value"])
        contacts.append(c)
    lead_row = dict(d["lead"])
    lead_row["suppressed"] = sup.lead(lead_row["domain"])
    lead_row["hot_lead"] = bool(lead_row.get("hot_lead"))
    lead_row["influencer_signals"] = _signals(lead_row.get("influencer_signals"))
    return {
        "lead": lead_row, "people": people, "best_contacts": best,
        "firmographics": {
            "founded_year": lead_row.get("founded_year"), "employees": lead_row.get("employees"),
            "hq_city": lead_row.get("hq_city"), "linkedin_company_url": lead_row.get("linkedin_company_url"),
            "platform": lead_row.get("platform"), "tech": _tech_list(lead_row.get("tech")),
            "has_ecommerce": None if lead_row.get("has_ecommerce") is None else bool(lead_row["has_ecommerce"]),
        },
        "contacts": contacts, "socials": _rows(d["socials"]),
        "instagram": _rows(d["ig"]), "sources": _rows(d["sources"]), "crawl_log": _rows(d["crawl_log"]),
        "ai": {k: lead_row.get(k) for k in ("ai_summary", "ai_category", "ai_reason", "ai_is_consumer", "ai_influencer",
                                            "ai_fit", "ai_pitch", "ai_provider", "ai_scored_at")},
        "score_breakdown": rule_rows + ([{"rule": "AI fit", "points": lead_row["ai_fit"], "max": 100, "met": lead_row["ai_fit"] >= 50}]
                                        if lead_row.get("ai_fit") is not None and lead_row.get("ai_scored_at") else []),
        "rule_score": min(sum(r["points"] for r in rule_rows), 100),
        "ai_enabled": ai_on,
    }


@router.get("/instagram")
def instagram():
    conn = _conn()
    d = analytics.instagram(conn)
    rows = _rows(d["rows"])
    hints = ("@", "mail", "contact", "dm ", "whatsapp", "+91", "collab")
    with_bio_contact = sum(1 for r in rows if r.get("biography") and any(h in r["biography"].lower() for h in hints))
    pending = len(db.instagram_handles_pending(conn))
    handles = _one(conn, "SELECT COUNT(DISTINCT handle) FROM socials WHERE platform='instagram'")
    conn.close()
    return {"total": d["total"], "business": d["business"], "not_business": d["not_business"], "other": d["other"],
            "hist": [{"bucket": k, "value": v} for k, v in d["hist"]], "profiles": rows[:100],
            "with_bio_contact": with_bio_contact, "pending": pending, "known_handles": handles}


@router.get("/socials")
def socials():
    conn = _conn()
    total = _one(conn, "SELECT COUNT(*) FROM leads")
    plats = [("Instagram", "instagram"), ("LinkedIn", "linkedin"), ("Facebook", "facebook"),
             ("YouTube", "youtube"), ("X", "x"), ("WhatsApp", "whatsapp")]
    coverage = []
    for label, p in plats:
        n = _one(conn, "SELECT COUNT(DISTINCT lead_id) FROM socials WHERE platform=?", (p,))
        coverage.append({"name": label, "count": n, "value": _pct(n, total)})
    has = lambda p: f"EXISTS(SELECT 1 FROM socials s WHERE s.lead_id=l.id AND s.platform='{p}')"
    em = "EXISTS(SELECT 1 FROM contacts c WHERE c.lead_id=l.id AND c.type='email')"
    combos = [("Instagram + LinkedIn", [has("instagram"), has("linkedin")]),
              ("Instagram + email", [has("instagram"), em]),
              ("LinkedIn + email", [has("linkedin"), em]),
              ("Instagram + LinkedIn + email", [has("instagram"), has("linkedin"), em]),
              ("Instagram + LinkedIn + Facebook + YouTube + X", [has(p) for p in ("instagram", "linkedin", "facebook", "youtube", "x")]),
              ("No social at all", [f"NOT EXISTS(SELECT 1 FROM socials s WHERE s.lead_id=l.id)"])]
    co = []
    for label, conds in combos:
        n = _one(conn, "SELECT COUNT(*) FROM leads l WHERE " + " AND ".join(conds))
        co.append({"name": label, "value": n, "pct": _pct(n, total)})
    missing = _rows(conn.execute(
        "SELECT l.id, l.name, l.domain, l.industry, l.city, l.score, "
        "(SELECT group_concat(DISTINCT platform) FROM socials WHERE lead_id=l.id) AS platforms, "
        "(SELECT COUNT(DISTINCT platform) FROM socials WHERE lead_id=l.id) AS n_platforms "
        "FROM leads l WHERE NOT EXISTS(SELECT 1 FROM socials s WHERE s.lead_id=l.id AND s.platform IN ('instagram','linkedin')) "
        "ORDER BY l.score DESC, l.id LIMIT 100"))
    n_missing = _one(conn, "SELECT COUNT(*) FROM leads l WHERE NOT EXISTS(SELECT 1 FROM socials s WHERE s.lead_id=l.id AND s.platform IN ('instagram','linkedin'))")
    avg_platforms = _one(conn, "SELECT AVG(n) FROM (SELECT (SELECT COUNT(DISTINCT platform) FROM socials WHERE lead_id=l.id) AS n FROM leads l)")
    conn.close()
    return {"total": total, "coverage": coverage, "cooccurrence": co, "missing": missing,
            "missing_count": n_missing, "avg_platforms": round(avg_platforms, 1)}


@router.get("/geography")
def geography():
    conn = _conn()
    out = {
        "industries": _kv(analytics._group(conn, "industry", 30)),
        "cities": _kv(analytics._group(conn, "city", 15)),
        "countries": _kv(analytics._group(conn, "country", 15)),
        "matrix": _coverage_matrix(conn, 12),
    }
    conn.close()
    return out


@router.get("/quality")
def quality():
    conn = _conn()
    d = analytics.quality(conn)
    stale = _rows(conn.execute(
        "SELECT id, name, domain, last_crawled_at FROM leads WHERE last_crawled_at IS NOT NULL "
        "AND last_crawled_at < strftime('%Y-%m-%dT%H:%M:%S','now','-30 days') ORDER BY last_crawled_at LIMIT 200"))
    total = d["total"]
    no_ig = _one(conn, "SELECT COUNT(*) FROM leads l WHERE NOT EXISTS(SELECT 1 FROM socials s WHERE s.lead_id=l.id AND s.platform='instagram')")
    no_li = _one(conn, "SELECT COUNT(*) FROM leads l WHERE NOT EXISTS(SELECT 1 FROM socials s WHERE s.lead_id=l.id AND s.platform='linkedin')")
    no_ind = _one(conn, "SELECT COUNT(*) FROM leads WHERE industry IS NULL OR industry=''")
    no_city = _one(conn, "SELECT COUNT(*) FROM leads WHERE city IS NULL OR city=''")
    conn.close()
    missing = [("No email", d["no_email"]), ("No phone", d["no_phone"]), ("No Instagram", no_ig),
               ("No LinkedIn", no_li), ("No industry", no_ind), ("No city", no_city)]
    return {
        "total": total,
        "missing": [{"name": k, "value": v, "pct": _pct(v, total)} for k, v in missing],
        "invalid_emails": _rows(d["invalid"]), "unchecked_emails": d["unchecked"],
        "failed_crawls": _rows(d["failed"]), "never_crawled": _rows(d["never"]), "stale": stale,
    }


@router.get("/sources")
def sources():
    conn = _conn()
    total = _one(conn, "SELECT COUNT(*) FROM leads")
    out = []
    for r in conn.execute(f"SELECT {SRC} AS s, COUNT(DISTINCT lead_id) AS n FROM sources GROUP BY 1 ORDER BY n DESC").fetchall():
        s, n = r["s"], r["n"]
        ids = f"SELECT lead_id FROM sources WHERE {SRC}=?"
        with_contact = _one(conn, f"SELECT COUNT(DISTINCT lead_id) FROM contacts WHERE lead_id IN ({ids})", (s,))
        with_email = _one(conn, f"SELECT COUNT(DISTINCT lead_id) FROM contacts WHERE type='email' AND lead_id IN ({ids})", (s,))
        failed = _one(conn, f"SELECT COUNT(*) FROM leads WHERE status='failed' AND id IN ({ids})", (s,))
        avg = _one(conn, f"SELECT AVG(score) FROM leads WHERE id IN ({ids})", (s,))
        out.append({"source": s, "leads": n, "with_contact": with_contact,
                    "contact_yield_pct": _pct(with_contact, n), "with_email": with_email,
                    "email_yield_pct": _pct(with_email, n), "failed": failed, "crawl_ok": n - failed,
                    "avg_score": round(avg, 1)})
    crawl = dict(analytics.overview(conn)["crawl"])
    funnel = _funnel(conn, total, crawl["ok"])
    conn.close()
    return {"total": total, "sources": out, "crawl": _kv(crawl.items()), "funnel": funnel}


@router.get("/duplicates")
def duplicates():
    conn = _conn()
    rows = _rows(db.list_possible_duplicates(conn))
    conn.close()
    return {"total": len(rows), "rows": rows}


@router.get("/export.csv")
def export_csv(request: Request):
    conn = _conn()
    base, a, order = _build(request)
    rows = conn.execute(f"{_SEL} {base} {order}", a).fetchall()
    sup = prospect.Suppressed(conn)
    conn.close()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["name", "domain", "website", "emails", "phones", "instagram", "linkedin", "followers", "industry",
                "city", "country", "score", "status"])
    for r in rows:
        d = _lead_row(r)
        if sup.lead(d["domain"]):
            continue  # do-not-contact
        d["emails"] = [e for e in d["emails"] if not sup.email(e)]
        d["phones"] = [x for x in d["phones"] if not sup.phone(x)]
        w.writerow([db.csv_cell(x) for x in (
            d["name"], d["domain"], d["website"], "; ".join(d["emails"]), "; ".join(d["phones"]),
            d["socials"].get("instagram", ""), d["socials"].get("linkedin", ""), d["followers"] or "",
            d["industry"] or "", d["city"] or "", d["country"] or "", d["score"], d["status"])])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=leads.csv"})


# ---------- agents control center ----------
import re  # noqa: E402
from email.parser import BytesParser  # noqa: E402
from email.policy import default as _email_policy  # noqa: E402

from . import jobs  # noqa: E402

MAX_UPLOAD = 5 * 1024 * 1024
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def _last_job(conn, agent):
    r = conn.execute("SELECT * FROM jobs WHERE agent=? ORDER BY id DESC LIMIT 1", (agent,)).fetchone()
    return jobs.job_dict(r) if r else None


@router.get("/agents")
def agents():
    conn = _conn()
    busy = jobs.running_agents()
    out = []
    for name, spec in jobs.AGENTS.items():
        ready, note = jobs.readiness(name)
        out.append({"name": name, "title": spec["title"], "description": spec["description"],
                    "params": spec["params"], "status": "running" if name in busy else "idle",
                    "readiness": ready, "readiness_note": note, "last_job": _last_job(conn, name)})
    conn.close()
    return {"agents": out}


@router.post("/agents/{name}/run")
async def run_agent(name: str, request: Request):
    try:
        params = await request.json()
    except Exception:  # noqa: BLE001
        params = {}
    try:
        job_id = jobs.start(name, params)
    except jobs.JobError as e:
        raise HTTPException(e.status, e.msg)
    conn = _conn()
    r = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    conn.close()
    return jobs.job_dict(r)


@router.get("/jobs")
def list_jobs(limit: int = 30):
    conn = _conn()
    rows = conn.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (max(1, min(limit, 200)),)).fetchall()
    conn.close()
    return {"jobs": [jobs.job_dict(r) for r in rows]}


@router.get("/jobs/{job_id}")
def get_job(job_id: int):
    conn = _conn()
    r = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    conn.close()
    if not r:
        raise HTTPException(404, "Job not found")
    return jobs.job_dict(r, with_log=True)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: int):
    if not jobs.cancel(job_id):
        raise HTTPException(409, "Job is not running")
    return {"ok": True}


@router.get("/seeds")
def seeds():
    return {"files": jobs.list_seeds()}


@router.post("/seeds/upload")
async def upload_seed(request: Request):
    ctype = request.headers.get("content-type", "")
    if not ctype.startswith("multipart/form-data"):
        raise HTTPException(400, "Expected multipart/form-data")
    cl = request.headers.get("content-length") or "0"
    if not cl.isdigit():
        raise HTTPException(400, "Bad Content-Length")
    if int(cl) > MAX_UPLOAD + 4096:
        raise HTTPException(413, "File too large (max 5 MB)")
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_UPLOAD + 4096:
            raise HTTPException(413, "File too large (max 5 MB)")
    msg = BytesParser(policy=_email_policy).parsebytes(
        b"Content-Type: " + ctype.encode() + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
    part = next((p for p in msg.iter_parts() if p.get_filename()), None) if msg.is_multipart() else None
    if part is None:
        raise HTTPException(400, "No file in upload")
    raw = part.get_payload(decode=True) or b""
    name = _SAFE_NAME.sub("_", os.path.basename(part.get_filename().replace("\\", "/"))).strip("._")
    ext = os.path.splitext(name)[1].lower()
    if ext not in (".csv", ".txt") or len(name) <= len(ext) or len(name) > 100:
        raise HTTPException(400, "Only .csv or .txt files are allowed")
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "File too large (max 5 MB)")
    if b"\x00" in raw:
        raise HTTPException(400, "File must be plain text")
    try:
        raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "File must be UTF-8 text")
    jobs.SEEDS.mkdir(parents=True, exist_ok=True)
    (jobs.SEEDS / name).write_bytes(raw)
    return {"saved": name, "bytes": len(raw), "files": jobs.list_seeds()}


# ---------- pipeline meta, settings, schedules ----------
from .. import pipeline as _pipeline, reacher as _reacher, settings as _settings  # noqa: E402
from . import scheduler as _scheduler  # noqa: E402


@router.get("/pipeline/meta")
def pipeline_meta():
    conn = _conn()
    try:
        ai = ai_mod.status(conn)["enabled"]
    finally:
        conn.close()
    return {"steps": _pipeline.STEPS, "presets": _pipeline.PRESETS, "tlds": list(_pipeline.CC_TLDS),
            "engines": list(_pipeline.ENGINES), "ig_available": _pipeline.ig_token_present(), "ai_enabled": ai,
            "int_limits": {k: list(v) for k, v in _pipeline.INT_OPTS.items()}}


def _settings_payload(conn):
    cfg = jobs._load_cfg()
    s = _settings.get_all(conn, cfg)
    eff = _settings.effective_cfg(conn, cfg)
    reachable = None
    if s["email_verify_backend"] == "reacher":
        try:
            reachable = _reacher.is_reachable(eff)
        except Exception:  # noqa: BLE001
            reachable = False
    cap = (cfg.get("smtp_verify") or {}).get("daily_cap", 500)
    return {**s, "reacher_reachable": reachable, "daily_cap": cap}


@router.get("/settings")
def get_settings():
    conn = _conn()
    try:
        return _settings_payload(conn)
    finally:
        conn.close()


@router.put("/settings")
async def put_settings(request: Request):
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = None
    conn = _conn()
    try:
        try:
            _settings.update(conn, body)
        except _settings.SettingError as e:
            raise HTTPException(400, str(e))
        return _settings_payload(conn)
    finally:
        conn.close()


async def _json_body(request):
    try:
        return await request.json()
    except Exception:  # noqa: BLE001
        return None


def _sched(fn, *a):
    try:
        return fn(*a)
    except _scheduler.ScheduleError as e:
        raise HTTPException(e.status, e.msg)


@router.get("/schedules")
def get_schedules():
    return {"schedules": _scheduler.list_schedules()}


@router.post("/schedules")
async def post_schedule(request: Request):
    return _sched(_scheduler.create, await _json_body(request))


@router.patch("/schedules/{sid}")
async def patch_schedule(sid: int, request: Request):
    return _sched(_scheduler.update, sid, await _json_body(request))


@router.delete("/schedules/{sid}")
def delete_schedule(sid: int):
    _sched(_scheduler.delete, sid)
    return {"ok": True}


@router.post("/schedules/{sid}/run-now")
def run_schedule_now(sid: int):
    return _sched(_scheduler.run_now, sid)


router.include_router(_prospect_router)
from .linkedin_api import router as _linkedin_router  # noqa: E402

router.include_router(_linkedin_router)

from .. import ops as _ops  # noqa: E402


@router.get("/health")
def health():
    conn = _conn()
    try:
        return _ops.health(conn)
    finally:
        conn.close()


@router.get("/ops/backups")
def backups():
    conn = _conn()
    try:
        return {"backups": _ops.list_backups(), "last_backup_at": db.get_setting(conn, "last_backup_at", "") or None}
    finally:
        conn.close()


@router.post("/ops/backup")
def backup_now():
    conn = _conn()
    try:
        return _ops.backup(conn)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Backup failed: {e}")
    finally:
        conn.close()

from .home_api import router as _home_router  # noqa: E402

router.include_router(_home_router)

from .messaging_api import router as _messaging_router  # noqa: E402
from .webhooks_api import router as _webhooks_router  # noqa: E402

router.include_router(_messaging_router)
router.include_router(_webhooks_router)

from .creators_api import router as _creators_router  # noqa: E402
from .campaigns_api import router as _campaigns_router  # noqa: E402

router.include_router(_creators_router)
router.include_router(_campaigns_router)

from .agency_api import router as _agency_router  # noqa: E402

router.include_router(_agency_router)
