"""Async website crawler: homepage + up to 7 relevant internal pages per lead. Falls back to headless Chromium
for bot-blocked or JS-rendered sites. Every page also feeds tech-stack + decision-maker extraction."""
import asyncio
import json
import re
from urllib.parse import urlsplit

from . import db, tech
from .dedupe import normalize_domain
from .extract import extract_from_html
from .net import Fetcher
from .people import PEOPLE_PATH, extract_people, link_li_to_people

MAX_PAGES = 7
# (keyword, priority): higher = fetched first
KEYWORDS = [("contact", 10), ("collab", 9), ("partner", 9), ("influencer", 9), ("advertis", 8), ("about", 8),
            ("founder", 8), ("team", 7), ("leader", 7), ("press", 6), ("media", 6), ("who-we", 6), ("career", 5),
            ("jobs", 5), ("brand", 4), ("connect", 4), ("reach", 4), ("people", 4), ("story", 3)]
FALLBACKS = ["/contact", "/contact-us", "/about", "/about-us"]
FALLBACKS_PEOPLE = ["/pages/about-us", "/pages/our-story", "/about-us", "/about", "/our-story", "/team"]
BLOCK_STATUSES = {401, 403, 429, 503}
SKIP_EXT = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".zip", ".mp4", ".webp", ".xml")


def pick_links(links, domain, home_url):
    best = {}
    for href, text in links:
        if not href.startswith("http"):
            continue
        p = urlsplit(href)
        host = normalize_domain(href)
        if host != domain or p.path.lower().endswith(SKIP_EXT) or p.path in ("", "/"):
            continue
        hay = (p.path + " " + text).lower()
        pri = max((w for k, w in KEYWORDS if k in hay), default=0)
        if pri:
            url = f"{p.scheme}://{p.netloc}{p.path}"
            best[url] = max(best.get(url, 0), pri)
    picked = [u for u, _ in sorted(best.items(), key=lambda kv: -kv[1])][: MAX_PAGES]
    if len(picked) < 2:
        base = home_url.rstrip("/")
        for fb in FALLBACKS:
            if len(picked) < 3 and base + fb not in picked:
                picked.append(base + fb)
    return picked


def pick_people_links(links, domain, home_url, cap=4):
    picked = []
    for href, text in links:
        if not href.startswith("http") or normalize_domain(href) != domain:
            continue
        p = urlsplit(href)
        if p.path in ("", "/") or p.path.lower().endswith(SKIP_EXT):
            continue
        if PEOPLE_PATH.search(p.path + " " + text.lower()) and not re.search(r"blog|policy|terms|career", p.path, re.I):
            url = f"{p.scheme}://{p.netloc}{p.path}"
            if url not in picked:
                picked.append(url)
    if len(picked) < 2:
        base = home_url.rstrip("/")
        picked += [base + f for f in FALLBACKS_PEOPLE if base + f not in picked][: 3 - len(picked)]
    return picked[:cap]


def _thin(ex):
    """Homepage that is an empty JS shell: almost no text and almost no links."""
    return len(ex["text"]) < 250 or len(ex["links"]) < 3


def save_signals(conn, lead, collected):
    """collected: [(url, html, headers)] fetched in this crawl -> tech/platform/ecommerce on the lead + people rows."""
    lead_id, domain, brand = lead["id"], lead["domain"], lead["name"]
    techs, people, li_all = set(), [], []
    for url, html, headers in collected:
        techs.update(tech.detect_tech(html, headers))
        try:
            pp, li = extract_people(html, url, brand, domain)
        except Exception:
            pp, li = [], []
        people += pp
        li_all += li
    row = conn.execute("SELECT tech FROM leads WHERE id=?", (lead_id,)).fetchone()
    try:
        old = set(json.loads(row["tech"] or "[]"))
    except ValueError:
        old = set()
    allt = sorted(techs | old)
    blob = collected[0][1] if collected else ""
    db.update_lead(conn, lead_id, tech=json.dumps(allt), platform=tech.platform_of(allt, blob),
                   has_ecommerce=int(tech.has_ecommerce(allt, blob)))
    for p in link_li_to_people(people, li_all):
        db.add_person(conn, lead_id, p["name"], p.get("title"), p.get("seniority"), p.get("department"),
                      p.get("linkedin_url"), p.get("source"), p.get("source_url"))
    return len(people)


def save_extraction(conn, lead_id, ex, page_url, source):
    ld = ex.get("jsonld")
    if ld:  # structured data first so its contacts carry source "jsonld"
        for e in ld["emails"]:
            db.add_contact(conn, lead_id, "email", e, page_url, "jsonld")
        for p in ld["phones"]:
            db.add_contact(conn, lead_id, "phone", p, page_url, "jsonld")
        for plat, handle, url in ld["socials"]:
            db.add_social(conn, lead_id, plat, handle, url, "jsonld", page_url)
    for e in ex["emails"]:
        db.add_contact(conn, lead_id, "email", e, page_url, source)
    for p in ex["phones"]:
        db.add_contact(conn, lead_id, "phone", p, page_url, source)
    for plat, handle, url in ex["socials"]:
        db.add_social(conn, lead_id, plat, handle, url, source, page_url)
        if plat == "linkedin" and "/company/" in url:
            conn.execute("UPDATE leads SET linkedin_company_url=? WHERE id=? AND (linkedin_company_url IS NULL "
                         "OR linkedin_company_url='')", (url, lead_id))


def home_updates(ex, lead, domain):
    """Lead columns to fill from the homepage extraction (full mode)."""
    upd = {"page_text": ex["text"][:4000]}
    if ex["description"] and not lead["description"]:
        upd["description"] = ex["description"][:600]
    if not lead["name"]:
        upd["name"] = (ex["org_name"] or ex["title"].split("|")[0].split(" - ")[0]).strip()[:120] or domain
    if ex["address"] and not lead["address"]:
        upd["address"] = ex["address"][:300]
    return upd


def finalize_lead(conn, lead, mode, collected, upd):
    """Persist tech/people signals and mark the lead crawled. Shared by the builtin and scrapy engines."""
    save_signals(conn, {"id": lead["id"], "domain": lead["domain"], "name": upd.get("name") or lead["name"]}, collected)
    if mode == "full":
        db.update_lead(conn, lead["id"], status="crawled", last_crawled_at=db.now(), **upd)
    elif lead["status"] == "failed":
        db.update_lead(conn, lead["id"], status="crawled", last_crawled_at=db.now())
    conn.commit()


async def crawl_lead(conn, fetcher, lead, region, browser=None, force_browser=False, mode="full"):
    """mode: 'full' (homepage + contact/about/... pages), 'people' (homepage + team/about pages), 'company'
    (homepage only). Falls back to headless Chromium when the plain fetch is blocked (401/403/429/503) or the
    homepage is a near-empty JS shell."""
    lead_id, domain = lead["id"], lead["domain"]
    home = lead["website"]
    use_br, res = False, None
    if force_browser and browser:
        res = await browser.fetch(home)
        use_br = bool(res.text and not res.error)
        db.log_crawl(conn, lead_id, res.url + " [browser]", res.status, res.error)
        if not use_br:
            conn.commit()
            res = None  # fall through to the plain path (http/https variants)
    if res is None:
        res = await fetcher.fetch(home)
        if res.error and res.status is None and not res.error.startswith(("robots", "blocked")):
            alt = home.replace("https://", "http://") if home.startswith("https://") else home.replace("http://", "https://")
            db.log_crawl(conn, lead_id, home, res.status, res.error)
            conn.commit()
            res = await fetcher.fetch(alt)
        db.log_crawl(conn, lead_id, res.url, res.status, res.error)
    ex = None
    if browser and not use_br:
        if res.text and not res.error:
            ex = extract_from_html(res.text, res.url, region)
        if res.status in BLOCK_STATUSES or (ex is not None and _thin(ex)):
            conn.commit()
            br = await browser.fetch(home)
            db.log_crawl(conn, lead_id, br.url + " [browser]", br.status, br.error)
            if br.text and not br.error:
                res, use_br, ex = br, True, None
    if res.error or not res.text:
        if mode == "full":
            db.update_lead(conn, lead_id, status="failed", last_crawled_at=db.now())
        conn.commit()
        return False
    if ex is None:
        ex = extract_from_html(res.text, res.url, region)
    save_extraction(conn, lead_id, ex, res.url, "website")
    collected = [(res.url, res.text, res.headers)]
    upd = {}
    if mode == "full":
        upd = home_updates(ex, lead, domain)
        urls = pick_links(ex["links"], domain, res.url)
    elif mode == "people":
        urls = pick_people_links(ex["links"], domain, res.url)
    else:
        urls = []
    for url in urls:
        # Another process may be saving discovery results while this request runs.
        conn.commit()
        r = await (browser.fetch(url) if use_br else fetcher.fetch(url))
        db.log_crawl(conn, lead_id, r.url + (" [browser]" if use_br else ""), r.status, r.error)
        if r.text and not r.error:
            save_extraction(conn, lead_id, extract_from_html(r.text, r.url, region), r.url, "website")
            collected.append((r.url, r.text, r.headers))
    finalize_lead(conn, lead, mode, collected, upd)
    return True


async def crawl_all(conn, leads, region, concurrency=10, min_delay=1.0, use_browser=True, force_browser=False,
                    mode="full", browser_concurrency=2):
    from .browser import BrowserFetcher
    fetcher = Fetcher(min_delay=min_delay)
    browser = BrowserFetcher(fetcher, browser_concurrency) if use_browser else None
    sem = asyncio.Semaphore(concurrency)
    ok = failed = 0

    async def one(lead):
        nonlocal ok, failed
        async with sem:
            try:
                good = await asyncio.wait_for(
                    crawl_lead(conn, fetcher, lead, region, browser, force_browser, mode), timeout=240)
            except Exception as e:
                db.log_crawl(conn, lead["id"], lead["website"], None, f"crawl error: {type(e).__name__}")
                if mode == "full":
                    db.update_lead(conn, lead["id"], status="failed", last_crawled_at=db.now())
                conn.commit()
                good = False
            ok += good
            failed += not good
            print(f"  [{ok + failed}/{len(leads)}] {lead['domain']}: {'ok' if good else 'failed'}")

    try:
        await asyncio.gather(*(one(l) for l in leads))
    finally:
        if browser:
            await browser.close()
        await fetcher.close()
    return ok, failed
