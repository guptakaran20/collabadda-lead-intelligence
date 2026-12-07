"""Resolve brand NAMES (brand_names table, see sources/brandlists.py) to their official website.
Candidate domains are guessed from the name, fetched politely (net.Fetcher: robots.txt, SSRF, per-host delay) and VERIFIED
(not parked, brand name on the page, India signal, not an excluded type) before a lead is created.
Optional Tavily fallback (one query per unresolved name, own daily counter). CLI: python -m leadagent brands ..."""
import asyncio
import html as htmllib
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlsplit

from rapidfuzz import fuzz

from . import db, dedupe, discovery, people_search
from .net import Fetcher
from .sources import brandlists

MARKETPLACES = {"purplle", "firstcry", "blinkit", "zepto", "zeptonow", "tira", "tirabeauty", "nykaaman", "amazon",
                "flipkart", "ebay", "etsy", "shopclues", "pepperfry", "lenskart", "bigbasket", "jiomart", "dunzo"}
SOCIAL_SKIP = ["instagram.com", "facebook.com", "linkedin.com", "twitter.com", "x.com", "youtube.com", "pinterest.com",
               "wikipedia.org", "quora.com", "reddit.com", "crunchbase.com", "tracxn.com", "zaubacorp.com"]
PARKED = re.compile(r"buy this domain|domain (?:is )?for sale|parked|sedo|dan\.com|hugedomains|afternic|"
                    r"godaddy.*(?:parking|for sale)|this domain may be for sale", re.I | re.S)
GENERIC = {"the", "india", "foods", "food", "store", "stores", "shop", "and", "for", "official", "company", "co", "by"}
MAX_CANDIDATES = 8
DEFAULT_SEARCH_CAP = 10


def _words(name):
    return [w for w in re.split(r"[^a-z0-9]+", brandlists.clean_name(name).lower()) if w]


def candidates(name, hint=None):
    """Candidate registrable domains for a brand name, best guess first (max 8). A website hint replaces guessing."""
    if hint:
        d = dedupe.normalize_domain(hint)
        return [d] if d else []
    words = _words(name)
    joined, hyph = "".join(words), "-".join(words)
    if len(joined) < 3:
        return []
    cands = [f"{joined}.in", f"{joined}.com", f"{joined}.co.in"]
    if len(words) > 1:
        cands += [f"{hyph}.in", f"{hyph}.com"]
    if len(words) >= 3:
        two = "".join(words[:2])
        cands += [f"{two}.com", f"{two}.in"]
    cands += [f"{joined}india.com", f"get{joined}.com", f"try{joined}.com"]
    out = []
    for d in cands:
        label = d.split(".")[0]
        if d in out or label in discovery.BAD_DOMAINS or label in MARKETPLACES:
            continue
        out.append(d)
    return out[:MAX_CANDIDATES]


def _visible_text(html):
    s = re.sub(r"<(script|style|noscript)\b.*?</\1>", " ", html[:400000], flags=re.I | re.S)
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", s))[:100000]


def brand_tokens(name):
    w = _words(name)
    sig = [t for t in w if len(t) >= 3 and t not in GENERIC]
    return sig or [t for t in w if len(t) >= 2]


def verify(domain, html, name, source=None):
    """-> (ok, reason, cls). cls = discovery.classify() output (category/platform/name/description), None when rejected."""
    label = domain.split(".")[0]
    if domain.endswith(discovery.BAD_SUFFIX) or label in discovery.BAD_DOMAINS or label in MARKETPLACES \
            or dedupe.is_non_brand(domain):
        return False, "marketplace/portal domain", None
    if PARKED.search(html[:200000]):
        return False, "parked", None
    title, desc, site, h1 = discovery.page_meta(html)
    hay = f"{title} {site} {h1} {desc}".lower()
    toks = brand_tokens(name)
    joined = "".join(_words(name))
    match = bool(toks) and all(t in hay for t in toks)
    if not match and label == joined and joined:
        match = joined in re.sub(r"\s+", "", _visible_text(html).lower())
    if not match:
        return False, "mismatch", None
    if not (domain.endswith(".in") or discovery.indian_signals(html)):  # every source: Shark Tank names collide with foreign .com sites
        return False, "not-india", None
    bad = discovery.EXCLUDE_WORDS.search(f"{title} {desc}".lower())
    if bad:
        return False, f"excluded '{bad.group(0)}'", None
    return True, "ok", discovery.classify(domain, html)


def _err_kind(err):
    e = err or ""
    if "dns" in e or "getaddrinfo" in e:
        return "dns"
    if "robots" in e:
        return "robots"
    if e.startswith("http"):
        return "http"
    return "fetch"


async def _try_domain(fetcher, cand, name, source):
    """-> (verified dict | None, failure kind). Tries https://cand then https://www.cand."""
    r = None
    for host in (cand, "www." + cand):
        r = await fetcher.fetch(f"https://{host}/")
        if r.text:
            break
        if r.error and ("robots" in r.error or "http 4" in r.error or "dns" in r.error):
            break
    if r is None or not r.text:
        return None, _err_kind(r.error if r else "")
    final = dedupe.normalize_domain(urlsplit(r.url).hostname or "") or cand
    ok, why, cls = verify(final, r.text, name, source)  # a redirect target must itself verify
    if not ok:
        return None, why.split(" ")[0]
    title, desc, _site, _h1 = discovery.page_meta(r.text)
    return {"domain": final, "url": r.url, "cls": cls, "desc": desc}, ""


async def resolve_name(fetcher, name, source, hint=None):
    """Sequential candidate checks for one brand -> (verified dict | None, reason)."""
    fails = Counter()
    for cand in candidates(name, hint):
        res, kind = await _try_domain(fetcher, cand, name, source)
        if res:
            return res, ""
        fails[kind] += 1
    if not fails:
        return None, "no candidate domains"
    return None, "no candidate verified: " + ", ".join(f"{n} {k}" for k, n in fails.most_common())


# ---------------------------------------------------------------- Tavily fallback
def search_cap(env=None):
    env = os.environ if env is None else env
    try:
        v = int(env.get("BRAND_SEARCH_DAILY_CAP", ""))
        if v > 0:
            return v
    except ValueError:
        pass
    return DEFAULT_SEARCH_CAP


def _key():
    return f"brand_search_used:{datetime.now(timezone.utc).strftime('%Y-%m-%d')}"


def search_used_today(conn):
    return int(db.get_setting(conn, _key(), 0) or 0)


def search_hits(name, creds, http=None):
    """One Tavily query -> list of candidate registrable domains that look like the brand's own site."""
    q = f'"{name}" official website India'
    hits = people_search.search("tavily", creds, q, http, include=[],
                                exclude=[m + ".com" for m in sorted(MARKETPLACES)] + SOCIAL_SKIP)
    joined = "".join(_words(name))
    out = []
    for title, _snippet, url in hits:
        d = dedupe.normalize_domain(url or "")
        label = (d or "").split(".")[0]
        if not d or dedupe.is_non_brand(d) or label in discovery.BAD_DOMAINS or label in MARKETPLACES or d in out:
            continue
        if fuzz.ratio(label, joined) >= 80 or (name.lower() in (title or "").lower()):
            out.append(d)
    return out[:3]


# ---------------------------------------------------------------- orchestration
def _fetcher(c):
    q = c.get("qualify", {})
    return Fetcher(min_delay=q.get("min_delay_seconds", 1.0), timeout=q.get("timeout_seconds", 12),
                   max_bytes=q.get("max_bytes", 600000))


def _pending(conn, limit):
    rows = conn.execute("SELECT * FROM brand_names WHERE status='new' ORDER BY (category IS NULL), id LIMIT ?",
                        (limit,)).fetchall()
    known = brandlists.known_norms(conn)
    todo = []
    for r in rows:
        if r["norm"] in known:
            conn.execute("UPDATE brand_names SET status='skipped', reason='already a lead', checked_at=? WHERE id=?",
                         (db.now(), r["id"]))
        else:
            todo.append(r)
    conn.commit()
    return todo


def resolve(conn, limit=200, search_budget=0, dry_run=False, fetcher=None, http=None, env=None, cfg_=None, log=print):
    """Resolve up to `limit` 'new' brand names to websites and add leads. -> Counter of outcomes."""
    conn.executescript(brandlists.TABLE)
    rows = _pending(conn, limit)
    stats = Counter()
    if not rows:
        log("brands resolve: nothing to resolve (run `brands fetch` first)")
        return stats
    c = cfg_ if cfg_ is not None else discovery.cfg()
    own = fetcher is None
    f = fetcher or _fetcher(c)
    sem = asyncio.Semaphore(c.get("qualify", {}).get("concurrency", 20))
    creds, cap = None, 0
    if search_budget:
        if env is None:
            people_search._load_env()
        picked = people_search.pick_provider("tavily", env)
        if picked:
            creds, cap = picked[1], search_cap(env)
        else:
            log("brands resolve: --search needs TAVILY_API_KEY in .env; search fallback skipped")

    async def one(row):
        async with sem:
            return row, *await resolve_name(f, row["name"], row["source"], row["website_hint"])

    def record(row, res, reason, via=""):
        if res is None:
            stats["not_found"] += 1
            if not dry_run:
                conn.execute("UPDATE brand_names SET status='not_found', reason=?, checked_at=? WHERE id=?",
                             (reason[:200], db.now(), row["id"]))
                conn.commit()
            log(f"  - {row['name']}: not found ({reason})")
            return
        cls = res["cls"] or {}
        industry = row["category"] or cls.get("category")
        desc = row["description"] or cls.get("description") or res["desc"] or None
        stats["found"] += 1
        if dry_run:
            log(f"  + {row['name']} -> {res['domain']}{via} [{industry or '-'}] (dry run)")
            return
        lead_id, created = dedupe.add_lead(conn, res["domain"], row["source"], row["source_url"], name=row["name"],
                                           country="India", city=row["city"], industry=industry, description=desc)
        stats["added" if created else "already_lead"] += 1
        conn.execute("UPDATE brand_names SET status='found', domain=?, lead_id=?, reason=?, checked_at=? WHERE id=?",
                     (res["domain"], lead_id, via.strip() or None, db.now(), row["id"]))
        conn.commit()
        log(f"  + {row['name']} -> {res['domain']}{via} [{industry or '-'}]")

    async def go():
        t0 = time.time()
        misses = []
        try:
            tasks = [asyncio.create_task(one(r)) for r in rows]
            for fut in asyncio.as_completed(tasks):
                row, res, reason = await fut
                if res is None and creds:
                    misses.append((row, reason))
                else:
                    record(row, res, reason)
            used, stop = 0, False
            for row, reason in misses:  # Tavily fallback: one query per brand, own daily counter
                if stop or used >= search_budget or search_used_today(conn) >= cap:
                    record(row, None, reason)
                    continue
                try:
                    doms = search_hits(row["name"], creds, http)
                except people_search.RateLimited:
                    log("brands resolve: search API rate limit / credit limit reached, stopping searches")
                    stop = True
                    record(row, None, reason)
                    continue
                except Exception as e:  # noqa: BLE001
                    log(f"  search failed for {row['name']}: {type(e).__name__}")
                    record(row, None, reason)
                    continue
                used += 1
                stats["searched"] += 1
                db.set_setting(conn, _key(), search_used_today(conn) + 1)
                found = None
                for d in doms:
                    found, _k = await _try_domain(f, d, row["name"], row["source"])
                    if found:
                        break
                if found:
                    stats["via_search"] += 1
                    record(row, found, "", " (via search)")
                else:
                    record(row, None, reason + f"; search: {len(doms)} candidate(s), none verified")
        finally:
            if own:
                await f.close()
        stats["seconds"] = round(time.time() - t0, 1)

    asyncio.run(go())
    log(f"brands resolve{' (dry-run, nothing written)' if dry_run else ''}: {len(rows)} names, found {stats['found']} "
        f"(new leads {stats['added']}, already leads {stats['already_lead']}), not found {stats['not_found']}, "
        f"searches {stats['searched']}, {stats['seconds']}s")
    return stats


def status(conn, log=print):
    conn.executescript(brandlists.TABLE)
    rows = conn.execute("SELECT source, status, COUNT(*) n FROM brand_names GROUP BY source, status").fetchall()
    if not rows:
        log("no brand names yet: run `python -m leadagent brands fetch all`")
        return
    table = {}
    for r in rows:
        table.setdefault(r["source"], Counter())[r["status"]] += r["n"]
    cols = ("new", "found", "not_found", "skipped")
    log("source       " + " ".join(f"{c:>10}" for c in cols) + "   total  found rate")
    for src, cnt in sorted(table.items()):
        done = cnt["found"] + cnt["not_found"]
        rate = f"{100 * cnt['found'] / done:.0f}%" if done else "-"
        log(f"{src:<12} " + " ".join(f"{cnt[c]:>10}" for c in cols) + f"   {sum(cnt.values()):>5}  {rate:>6}")
    kinds = Counter()
    for (reason,) in conn.execute("SELECT reason FROM brand_names WHERE status='not_found'"):
        for n, k in re.findall(r"(\d+) ([a-z-]+)", reason or ""):
            kinds[k] += int(n)
    log("top not_found reasons (candidate checks):", ", ".join(f"{k}={n}" for k, n in kinds.most_common(6)) or "-")
