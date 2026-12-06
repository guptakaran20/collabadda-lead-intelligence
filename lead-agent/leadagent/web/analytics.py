"""Aggregation queries for the dashboard. Every function tolerates an empty DB."""
import re

EMAIL_TYPES = ["partnerships", "marketing", "hello", "info", "support", "careers", "grievance", "other"]
# (label, exact-match words, prefix words)
_EMAIL_RULES = [
    ("partnerships", {"pr", "bd", "business"}, ("partner", "collab", "brand", "sponsor", "influencer")),
    ("marketing", {"ads"}, ("market", "growth", "advert", "media", "promo", "social")),
    ("careers", {"hr", "jobs"}, ("career", "recruit", "talent", "hiring")),
    ("grievance", {"dpo"}, ("grievance", "complaint", "legal", "compliance", "privacy")),
    ("support", {"help"}, ("support", "care", "service", "customer", "feedback")),
    ("hello", {"hi", "hey"}, ("hello", "contact", "team", "namaste")),
    ("info", {"office", "admin", "mail"}, ("info", "enquir", "inquir", "general")),
]


def classify_email(value):
    local = re.sub(r"[^a-z]", "", (value or "").split("@")[0].lower())
    for label, exact, prefixes in _EMAIL_RULES:
        if local in exact or local.startswith(prefixes):
            return label
    return "other"


def _one(conn, q, a=()):
    r = conn.execute(q, a).fetchone()
    return (r[0] or 0) if r else 0


def _pct(n, total):
    return round(100.0 * n / total, 1) if total else 0.0


def _group(conn, col, limit=10):
    if col == "industry":  # leads can carry several industries ("retail, e-commerce") -> count each one
        counts = {}
        for (v,) in conn.execute("SELECT industry FROM leads WHERE industry IS NOT NULL AND industry!=''"):
            for part in {p.strip() for p in v.split(",") if p.strip()}:
                counts[part] = counts.get(part, 0) + 1
        return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:int(limit)]
    rows = conn.execute(
        f"SELECT {col} AS k, COUNT(*) AS n FROM leads WHERE {col} IS NOT NULL AND {col}!='' "
        f"GROUP BY {col} ORDER BY n DESC, k LIMIT {int(limit)}").fetchall()
    return [(r["k"], r["n"]) for r in rows]


def overview(conn):
    total = _one(conn, "SELECT COUNT(*) FROM leads")
    cov_q = {
        "Email": "SELECT COUNT(DISTINCT lead_id) FROM contacts WHERE type='email'",
        "Phone": "SELECT COUNT(DISTINCT lead_id) FROM contacts WHERE type='phone'",
        "Instagram": "SELECT COUNT(DISTINCT lead_id) FROM socials WHERE platform='instagram'",
        "LinkedIn": "SELECT COUNT(DISTINCT lead_id) FROM socials WHERE platform='linkedin'",
        "Facebook": "SELECT COUNT(DISTINCT lead_id) FROM socials WHERE platform='facebook'",
        "YouTube": "SELECT COUNT(DISTINCT lead_id) FROM socials WHERE platform='youtube'",
    }
    cov = {k: _one(conn, q) for k, q in cov_q.items()}
    coverage = [(k, _pct(v, total)) for k, v in cov.items()]
    emails_ok = _one(conn, "SELECT COUNT(*) FROM contacts WHERE type='email' AND valid=1 AND mx_ok=1")
    crawled = _one(conn, "SELECT COUNT(*) FROM leads WHERE last_crawled_at IS NOT NULL")
    failed = _one(conn, "SELECT COUNT(*) FROM leads WHERE status='failed'")
    ok = max(crawled - failed, 0)
    never = _one(conn, "SELECT COUNT(*) FROM leads WHERE last_crawled_at IS NULL AND status!='failed'")
    ig_checked = _one(conn, "SELECT COUNT(*) FROM instagram_profiles WHERE status IN ('ok','not_business')")
    avg = _one(conn, "SELECT AVG(score) FROM leads")
    kpis = [
        ("Total leads", f"{total:,}", ""),
        ("With email", f"{cov['Email']:,}", f"{_pct(cov['Email'], total)}%"),
        ("With phone", f"{cov['Phone']:,}", f"{_pct(cov['Phone'], total)}%"),
        ("With Instagram", f"{cov['Instagram']:,}", f"{_pct(cov['Instagram'], total)}%"),
        ("With LinkedIn", f"{cov['LinkedIn']:,}", f"{_pct(cov['LinkedIn'], total)}%"),
        ("Valid emails (MX ok)", f"{emails_ok:,}", "deliverable addresses"),
        ("Average score", f"{avg:.1f}", "out of 100"),
        ("IG profiles checked", f"{ig_checked:,}", ""),
        ("Crawl success rate", f"{_pct(ok, crawled)}%", f"{ok:,} of {crawled:,} crawled"),
    ]
    buckets = [0] * 5
    for r in conn.execute("SELECT score FROM leads"):
        s = r[0] or 0
        buckets[min(max(s, 0) // 20, 4)] += 1
    score_hist = list(zip(["0-20", "20-40", "40-60", "60-80", "80-100"], buckets))
    time_rows = conn.execute(
        "SELECT substr(first_seen,1,10) AS d, COUNT(*) AS n FROM leads WHERE first_seen IS NOT NULL "
        "GROUP BY d ORDER BY d").fetchall()
    et = {k: 0 for k in EMAIL_TYPES}
    for r in conn.execute("SELECT value FROM contacts WHERE type='email'"):
        et[classify_email(r[0])] += 1
    top = conn.execute(
        "SELECT l.id, l.name, l.domain, l.score, l.city, l.country, "
        "(SELECT value FROM contacts WHERE lead_id=l.id AND type='email' LIMIT 1) AS email, "
        "(SELECT value FROM contacts WHERE lead_id=l.id AND type='phone' LIMIT 1) AS phone, "
        "(SELECT handle FROM socials WHERE lead_id=l.id AND platform='instagram' LIMIT 1) AS instagram, "
        "(SELECT url FROM socials WHERE lead_id=l.id AND platform='linkedin' LIMIT 1) AS linkedin "
        "FROM leads l ORDER BY l.score DESC, l.id LIMIT 10").fetchall()
    return {
        "total": total, "kpis": kpis, "coverage": coverage,
        "industry": _group(conn, "industry"), "city": _group(conn, "city"), "country": _group(conn, "country"),
        "score_hist": score_hist,
        "sources": [(r[0], r[1]) for r in conn.execute(
            "SELECT COALESCE(NULLIF(source_name,''),'unknown'), COUNT(DISTINCT lead_id) AS n FROM sources "
            "GROUP BY 1 ORDER BY n DESC")],
        "crawl": [("ok", ok), ("failed", failed), ("never crawled", never)],
        "over_time": [(r["d"], r["n"]) for r in time_rows],
        "email_types": list(et.items()),
        "top": top,
    }


def instagram(conn):
    ok_biz = _one(conn, "SELECT COUNT(*) FROM instagram_profiles WHERE status='ok'")
    not_biz = _one(conn, "SELECT COUNT(*) FROM instagram_profiles WHERE status='not_business'")
    other = _one(conn, "SELECT COUNT(*) FROM instagram_profiles WHERE status IS NULL OR status NOT IN ('ok','not_business')")
    edges = [(0, 1_000, "<1k"), (1_000, 10_000, "1k-10k"), (10_000, 100_000, "10k-100k"),
             (100_000, 1_000_000, "100k-1M"), (1_000_000, None, "1M+")]
    hist = []
    for lo, hi, label in edges:
        q = "SELECT COUNT(*) FROM instagram_profiles WHERE followers IS NOT NULL AND followers>=?"
        a = [lo]
        if hi:
            q += " AND followers<?"
            a.append(hi)
        hist.append((label, _one(conn, q, a)))
    rows = conn.execute(
        "SELECT p.*, l.name AS lead_name, l.domain FROM instagram_profiles p LEFT JOIN leads l ON l.id=p.lead_id "
        "ORDER BY COALESCE(p.followers,-1) DESC, p.id").fetchall()
    return {"total": ok_biz + not_biz + other, "business": ok_biz, "not_business": not_biz, "other": other,
            "hist": hist, "rows": rows}


def quality(conn):
    total = _one(conn, "SELECT COUNT(*) FROM leads")
    no_email = _one(conn, "SELECT COUNT(*) FROM leads l WHERE NOT EXISTS(SELECT 1 FROM contacts c WHERE c.lead_id=l.id AND c.type='email')")
    no_phone = _one(conn, "SELECT COUNT(*) FROM leads l WHERE NOT EXISTS(SELECT 1 FROM contacts c WHERE c.lead_id=l.id AND c.type='phone')")
    invalid = conn.execute(
        "SELECT c.value, c.valid, c.mx_ok, c.lead_id, l.name, l.domain FROM contacts c JOIN leads l ON l.id=c.lead_id "
        "WHERE c.type='email' AND (c.valid=0 OR c.mx_ok=0) ORDER BY c.lead_id").fetchall()
    unchecked = _one(conn, "SELECT COUNT(*) FROM contacts WHERE type='email' AND (valid IS NULL OR mx_ok IS NULL)")
    failed = conn.execute(
        "SELECT l.id, l.name, l.domain, l.website, l.last_crawled_at, "
        "(SELECT error FROM crawl_log WHERE lead_id=l.id AND error IS NOT NULL ORDER BY id DESC LIMIT 1) AS error, "
        "(SELECT status_code FROM crawl_log WHERE lead_id=l.id ORDER BY id DESC LIMIT 1) AS status_code "
        "FROM leads l WHERE l.status='failed' ORDER BY l.id").fetchall()
    never = conn.execute(
        "SELECT id, name, domain, website FROM leads WHERE last_crawled_at IS NULL AND status!='failed' ORDER BY id").fetchall()
    return {"total": total, "no_email": no_email, "no_phone": no_phone,
            "no_email_pct": _pct(no_email, total), "no_phone_pct": _pct(no_phone, total),
            "invalid": invalid, "unchecked": unchecked, "failed": failed, "never": never}
