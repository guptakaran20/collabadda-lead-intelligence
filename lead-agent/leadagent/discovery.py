"""Phase 2 bulk brand discovery. CLI: python -m leadagent.discovery {commoncrawl|tranco|qualify|recheck|status}
Candidates (domain lists from Common Crawl ranks / Tranco) -> cheap homepage qualification -> dedupe.add_lead()."""
import argparse
import asyncio
import html as htmllib
import re
import time
from collections import Counter
from urllib.parse import urlsplit

import yaml

from . import db, dedupe
from .browser import BrowserFetcher
from .net import Fetcher
from .sources import commoncrawl, tranco

CACHE = db.ROOT / "data" / "cache"
CFG_PATH = db.ROOT / "discovery.yaml"

TABLE = """CREATE TABLE IF NOT EXISTS discovery_candidates (
  domain TEXT PRIMARY KEY, source TEXT, rank INTEGER, checked_at TEXT, qualified INTEGER DEFAULT 0,
  platform TEXT, category TEXT, reason TEXT, lead_id INTEGER);
CREATE INDEX IF NOT EXISTS idx_disc_src ON discovery_candidates(source, checked_at, rank);"""

# ---------------------------------------------------------------- classifier
BAD_SUFFIX = (".gov.in", ".nic.in", ".ac.in", ".edu.in", ".res.in", ".mil.in", ".sch.in")
BAD_DOMAINS = {"amazon", "flipkart", "myntra", "nykaa", "ajio", "meesho", "snapdeal", "tatacliq", "jiomart", "bigbasket",
               "swiggy", "zomato", "paytm", "olx", "quikr", "indiamart", "justdial", "naukri", "shine", "monster",
               "timesjobs", "indeed", "bookmyshow", "makemytrip", "goibibo", "cleartrip", "irctc", "redbus", "sbi",
               "hdfcbank", "icicibank", "axisbank", "kotak", "pnbindia", "bankofbaroda", "ndtv", "indiatimes",
               "timesofindia", "hindustantimes", "thehindu", "indianexpress", "news18", "zeenews", "aajtak",
               "bhaskar", "jagran", "livemint", "moneycontrol", "godaddy", "hostinger", "bigrock", "wikipedia"}
EXCLUDE_WORDS = re.compile(
    r"\b(news|newspaper|breaking news|bank|banking|insurance|loans?|mutual funds?|jobs?|careers|recruitment|"
    r"hosting|web hosting|domain registration|saas|crm|erp|software|web ?development|web ?design|it services|seo|"
    r"digital marketing|agency|casino|betting|slot|slots|gacor|togel|judi|gambling|poker|rummy|adult|escort|porn|"
    r"university|college|institute|school|admission|academy|coaching|classes|courses?|training|tutorials?|"
    r"government|ministry|tender|b2b|manufacturer|manufacturers|exporter|exporters|supplier|suppliers|wholesaler|"
    r"consultancy|consulting|consultants?|real estate|property|properties|astrology|horoscope|matrimony|lottery|"
    r"apk|mod apk|legal|law firm|lawyers?|advocates?|travel agency|tours?|travels|holiday packages|"
    r"massage|spa|salon|hospital|clinic|clinics|doctors?|diagnostics|dental)\b")
CATEGORIES = [
    ("beauty/skincare", r"skincare|skin care|beauty|cosmetics?|makeup|haircare|hair care|serum|moisturi[sz]er|grooming|fragrance|perfume"),
    ("fashion/apparel", r"fashion|apparel|clothing|clothes|ethnic wear|kurtas?|sarees?|t-?shirts?|dresses|lingerie|activewear|streetwear"),
    ("footwear/accessories", r"footwear|shoes|sneakers|sandals|handbags?|wallets?|sunglasses|watches"),
    ("jewellery", r"jewell?ery|jewels|silver|gold plated|earrings|necklace"),
    ("food/snacks", r"snacks?|food|foods|namkeen|sweets|chocolates?|bakery|spices|millets?|ghee|pickles?|organic|dry fruits|healthy"),
    ("beverages", r"beverages?|coffee|tea|teas|juice|kombucha|drinks|brew"),
    ("wellness/ayurveda", r"wellness|ayurved\w*|herbal|supplements?|nutrition|protein|vitamins?|immunity|essential oils?"),
    ("home/decor", r"home decor|decor|furniture|furnishing|candles?|kitchenware|cookware|bedding|mattress|handicrafts?"),
    ("electronics/audio", r"electronics?|audio|earbuds|headphones?|speakers?|gadgets?|smartwatch|wearables?|chargers?"),
    ("baby/kids", r"baby|babies|infant|toddler|kids|toys"),
    ("pet", r"pets?|dog food|cat food"),
    ("fitness", r"fitness|gym|yoga|workout|sportswear|sports"),
]
_CAT_RE = [(c, re.compile(r"\b(?:" + p + r")\b")) for c, p in CATEGORIES]
PLATFORMS = [
    ("shopify", re.compile(r"cdn\.shopify\.com|shopify\.theme|myshopify\.com|shopify-section|window\.shopify", re.I)),
    ("woocommerce", re.compile(r"woocommerce|wc-ajax|add_to_cart_button", re.I)),
    ("magento", re.compile(r"magento|mage-init|data-mage-init", re.I)),
    ("bigcommerce", re.compile(r"cdn\d*\.bigcommerce\.com|bigcommerce", re.I)),
    ("wix-stores", re.compile(r"wixstores|wix\.com/ecom", re.I)),
]
STRONG = {"shopify", "woocommerce", "magento", "bigcommerce", "wix-stores"}
ECOM_SIGNALS = [
    ("add-to-cart", re.compile(r"add[ _-]?to[ _-]?(cart|bag|basket)", re.I)),
    ("buy-now", re.compile(r"\bbuy now\b|\bshop now\b", re.I)),
    ("rupee-price", re.compile(r"(?:₹|&#8377;|&#x20b9;|\brs\.?|\binr)\s?\d[\d,]*", re.I)),
    ("product-jsonld", re.compile(r'"@type"\s*:\s*"(?:product|offer)"', re.I)),
    ("cart-link", re.compile(r'href="[^"]*/(?:cart|checkout)\b', re.I)),
]
STORE_SIGNALS = {"add-to-cart", "product-jsonld", "rupee-price"}
INDIA_SIGNALS = [
    ("rupee", re.compile(r"₹|&#8377;|&#x20b9;|\binr\s?\d|\brs\.?\s?\d[\d,]*", re.I)),
    ("+91", re.compile(r"(?:\+91|\b91)[\s-]?\(?0?\)?[6-9]\d{4}[\s-]?\d{5}\b")),
    ("pin+state", re.compile(r"\b[1-8]\d{2}\s?\d{3}\b.{0,80}\b(?:india|maharashtra|karnataka|delhi|tamil nadu|gujarat|telangana|"
                             r"kerala|rajasthan|uttar pradesh|west bengal|haryana|punjab|mumbai|bengaluru|bangalore|"
                             r"hyderabad|chennai|pune|kolkata|gurgaon|gurugram|noida|jaipur)\b", re.I | re.S)),
    ("jsonld-india", re.compile(r'"addressCountry"\s*:\s*(?:"(?:IN|India)"|\{[^}]*"India")', re.I)),
    ("india-payments", re.compile(r"razorpay|cashfree|payu(?:money|biz)?\.in|checkout\.payu|shiprocket|gokwik|"
                                  r"phonepe|paytm\.com", re.I)),
]
_MKT_HOSTS = (r"amazon\.in|amzn\.to|amzn\.in|flipkart\.com|fkrt\.it|nykaa\.com|myntra\.com|ajio\.com|meesho\.com|"
              r"firstcry\.com|tatacliq\.com|blinkit\.com|zeptonow\.com|bigbasket\.com|jiomart\.com|purplle\.com|"
              r"swiggy\.com/instamart|instamart\.swiggy\.com")
# outbound link to a product/brand page (a path beyond the bare host) on a marketplace
MARKETPLACE_RE = re.compile(r"""href=["'](?:https?:)?//(?:[\w-]+\.)*(?:""" + _MKT_HOSTS + r""")/[^"'\s]{2,}""", re.I)
_IG_RE = re.compile(r"""href=["'](?:https?:)?//(?:www\.)?instagram\.com/([A-Za-z0-9_.]{2,30})/?(?=["'?#])""", re.I)
_IG_NOT_HANDLE = {"p", "reel", "reels", "explore", "share", "stories", "accounts", "tv", "direct", "about", "developer",
                  "legal", "sharer", "web", "oauth", "privacy", "directory"}
INDIA_SHIP_RE = re.compile(r"pan[- ]india|across india|all over india|cash on delivery|\bcod\b|made in india", re.I)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_META = re.compile(r'<meta[^>]+(?:name|property)=["\'](?:description|og:description|og:title)["\'][^>]*>', re.I)
_CONTENT = re.compile(r'content=["\'](.*?)["\']', re.I | re.S)
_SITE = re.compile(r'<meta[^>]+property=["\']og:site_name["\'][^>]*content=["\'](.*?)["\']', re.I | re.S)
_H1 = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
_NAV = re.compile(r"<(?:nav|header)\b.*?</(?:nav|header)>", re.I | re.S)
_JCAT = re.compile(r'"(?:category|productGroupID|keywords)"\s*:\s*"([^"]{2,120})"', re.I)


def _clean(s):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def _first(rx, s):
    m = rx.search(s)
    return _clean(m.group(1)) if m else ""


def page_meta(html):
    title = _first(_TITLE, html)[:200]
    metas = []
    for m in _META.finditer(html):
        c = _CONTENT.search(m.group(0))
        if c:
            metas.append(_clean(c.group(1)))
    desc = next((x for x in metas if len(x) > 20), "")[:400]
    return title, desc, _first(_SITE, html), _first(_H1, html)[:150]


def indian_signals(html):
    return [n for n, rx in INDIA_SIGNALS if rx.search(html)]


def marketplace_signal(html):
    return bool(MARKETPLACE_RE.search(html))


def instagram_handle(html):
    for m in _IG_RE.finditer(html):
        if m.group(1).lower() not in _IG_NOT_HANDLE:
            return m.group(1)
    return None


def classify(domain, html):
    """-> dict(qualified, platform, category, reason, name, description). Pure function, no I/O.
    Qualified = consumer category keyword AND store signal. Borderline -> qualified False, reason 'needs_ai'.
    Relaxed 'brand (no own store)': category AND (marketplace link OR (instagram profile AND (Indian payment/shipping
    signal OR .in domain))). Non-.in domains additionally need Indian signals on the homepage."""
    d = domain.lower()
    res = {"qualified": False, "platform": None, "category": None, "reason": "", "name": None, "description": None}
    if d.endswith(BAD_SUFFIX):
        res["reason"] = "excluded suffix"
        return res
    if d.split(".")[0] in BAD_DOMAINS:
        res["reason"] = "excluded domain (marketplace/media/bank/portal)"
        return res
    title, desc, site, h1 = page_meta(html)
    res["name"] = site or re.split(r"\s[|\-–—:]\s", title)[0].strip() or None
    res["description"] = desc or None
    nav = " ".join(_clean(m.group(0)) for m in _NAV.finditer(html))[:2000]
    jcat = " ".join(_JCAT.findall(html))[:1000]
    low_meta = f"{title} {desc} {h1}".lower()
    text = f"{low_meta} {nav.lower()} {jcat.lower()}"
    bad = EXCLUDE_WORDS.search(f"{low_meta} {d.split('.')[0]}")
    if bad:
        res["reason"] = f"excluded keyword '{bad.group(0)}'"
        return res
    indian = None
    if not d.endswith(".in"):
        indian = indian_signals(html)
        if not indian:
            res["reason"] = "not indian (no India signals)"
            return res
    platform = next((n for n, rx in PLATFORMS if rx.search(html)), None)
    signals = [n for n, rx in ECOM_SIGNALS if rx.search(html)]
    scores = Counter({c: len(rx.findall(text)) for c, rx in _CAT_RE})
    top = scores.most_common(1)[0]
    cat = top[0] if top[1] else None
    res["platform"], res["category"] = platform, cat
    store = platform in STRONG or bool(set(signals) & STORE_SIGNALS)
    pf = platform or ("custom-ecommerce" if store else None)
    market = marketplace_signal(html)
    insta = instagram_handle(html)
    pay_ship = bool(INDIA_SHIP_RE.search(html) or any(rx.search(html) for n, rx in INDIA_SIGNALS if n == "india-payments"))
    extra = f" [india: {','.join(indian)}]" if indian else ""
    if cat and store:
        res.update(qualified=True, platform=pf, reason=f"{cat} + {platform or ','.join(signals[:3])}{extra}")
    elif cat and (market or (insta and (pay_ship or d.endswith(".in")))):
        res.update(qualified=True, platform="marketplace-only" if market else "brand-site",
                   reason=f"brand (no own store): {cat} + {'marketplace' if market else 'instagram'}{extra}")
    elif store and platform in STRONG:
        res["reason"] = "needs_ai"  # store without consumer keyword
    elif cat and top[1] >= 2:
        res["reason"] = "needs_ai"  # consumer keywords, no store signal
    else:
        res["reason"] = "no store signal or consumer keywords"
    return res


# ---------------------------------------------------------------- storage / pipeline
def cfg():
    return yaml.safe_load(CFG_PATH.read_text(encoding="utf-8")) if CFG_PATH.exists() else {}


def connect():
    conn = db.connect()
    conn.executescript(TABLE)
    return conn


def save_candidates(conn, rows, source):
    new = 0
    for i in range(0, len(rows), 5000):
        batch = [(dedupe.normalize_domain(d), source, r) for d, r in rows[i:i + 5000]]
        cur = conn.executemany("INSERT OR IGNORE INTO discovery_candidates(domain,source,rank) VALUES(?,?,?)",
                               [b for b in batch if b[0] and not b[0].endswith(BAD_SUFFIX)
                                and b[0].split(".")[0] not in BAD_DOMAINS])
        new += cur.rowcount
        conn.commit()
    return new


def needs_browser(err):
    """Worth one browser retry: http 403/429/503, timeouts, ConnectError. Never dns or robots."""
    e = err or ""
    if "robots" in e or "dns" in e or "getaddrinfo" in e or e.startswith("blocked"):
        return False
    return e.startswith(("http 403", "http 429", "http 503", "ConnectError")) or "Timeout" in e


async def _check(fetcher, domain, sem, browser=None):
    async with sem:
        r = None
        for host in (domain, "www." + domain):
            r = await fetcher.fetch(f"https://{host}/")
            if r.text:
                return r
            if r.error and ("robots" in r.error or "http 4" in r.error):
                break
        if browser is not None and r is not None and needs_browser(r.error):
            br = await browser.fetch(f"https://{domain}/")
            if br.text:
                return br
        return r


async def _qualify(conn, rows, c, source, use_browser=False, dry_run=False, collect=None):
    """Fetch + classify rows. dry_run: write nothing. collect: list that receives (domain, result|None, error)."""
    q = c.get("qualify", {})
    f = Fetcher(min_delay=q.get("min_delay_seconds", 1.0), timeout=q.get("timeout_seconds", 12),
                max_bytes=q.get("max_bytes", 600000))
    bf = None
    if use_browser:
        bf = BrowserFetcher(f, concurrency=q.get("browser_concurrency", 3))
        if not await bf.start():
            bf = None
    sem = asyncio.Semaphore(q.get("concurrency", 20))
    stats = Counter()
    t0 = time.time()

    async def one(row):
        dom = row["domain"]
        r = await _check(f, dom, sem, bf)
        if not r.text:
            return dom, None, r.error or "empty"
        final = dedupe.normalize_domain(urlsplit(r.url).hostname or "")
        if final and final != dom:
            return dom, None, f"redirects to other domain {final}"
        return dom, classify(dom, r.text), None

    tasks = [asyncio.create_task(one(r)) for r in rows]
    done = 0
    try:
        for fut in asyncio.as_completed(tasks):
            dom, res, err = await fut
            if collect is not None:
                collect.append((dom, res, err))
            lead_id = None
            if res is None:
                if not dry_run:
                    conn.execute("UPDATE discovery_candidates SET checked_at=?,qualified=0,reason=? WHERE domain=?",
                                 (db.now(), f"fetch failed: {err}"[:200], dom))
                stats["fetch_failed"] += 1
            else:
                if res["reason"] == "needs_ai":
                    stats["needs_ai"] += 1
                if res["qualified"]:
                    if not dry_run:
                        lead_id, created = dedupe.add_lead(
                            conn, dom, source, "discovery", name=res["name"], country="India",
                            industry=res["category"], description=res["description"])
                        stats["added" if created else "already_lead"] += 1
                    stats["qualified"] += 1
                if not dry_run:
                    conn.execute("UPDATE discovery_candidates SET checked_at=?,qualified=?,platform=?,category=?,reason=?,"
                                 "lead_id=? WHERE domain=?", (db.now(), int(res["qualified"]), res["platform"],
                                                              res["category"], res["reason"], lead_id, dom))
            if not dry_run:
                conn.commit()
            stats["checked"] += 1
            done += 1
            if done % 50 == 0:
                print(f"  {done}/{len(rows)} checked, {stats['qualified']} qualified, "
                      f"{done / (time.time() - t0) * 60:.0f} domains/min", flush=True)
    finally:
        if bf:
            await bf.close()
        await f.close()
    stats["seconds"] = round(time.time() - t0, 1)
    return stats


def qualify(conn, source, n, shuffle=False, tlds=None, domains=None, use_browser=False):
    where, params = "source=? AND checked_at IS NULL", [source]
    if tlds:
        where += " AND (" + " OR ".join("domain LIKE ?" for _ in tlds) + ")"
        params += [f"%.{t}" for t in tlds]
    if domains:
        where += " AND domain IN (" + ",".join("?" for _ in domains) + ")"
        params += list(domains)
    rows = conn.execute(f"SELECT domain FROM discovery_candidates WHERE {where} "
                        f"ORDER BY {'RANDOM()' if shuffle else 'rank'} LIMIT ?", (*params, n)).fetchall()
    known = {r[0] for r in conn.execute("SELECT domain FROM leads")}
    todo = []
    for r in rows:
        if r["domain"] in known:
            conn.execute("UPDATE discovery_candidates SET checked_at=?,reason='already a lead' WHERE domain=?",
                         (db.now(), r["domain"]))
        else:
            todo.append(r)
    conn.commit()
    if not todo:
        print("nothing to qualify")
        return Counter()
    st = asyncio.run(_qualify(conn, todo, cfg(), source, use_browser=use_browser))
    rate = st["checked"] / max(st["seconds"], 1) * 60
    pct = 100 * st["qualified"] / max(st["checked"], 1)
    print(f"{source}: checked {st['checked']} in {st['seconds']}s ({rate:.0f}/min); fetch_failed {st['fetch_failed']}; "
          f"qualified {st['qualified']} ({pct:.1f}% of checked); new leads {st['added']}; already leads {st['already_lead']}; "
          f"needs_ai {st['needs_ai']}")
    return st


# reject-reason buckets (SQL over discovery_candidates.reason); dns/robots failures are never "blocked"
_NOT_DEAD = "reason NOT LIKE '%dns%' AND reason NOT LIKE '%getaddrinfo%' AND reason NOT LIKE '%robots%'"
RECHECK_SQL = {
    "blocked": "((reason LIKE 'fetch failed: http 4%' OR reason LIKE 'fetch failed: http 503%' "
               "OR reason LIKE 'fetch failed: %Timeout%' OR reason LIKE 'fetch failed: ConnectError%') AND " + _NOT_DEAD + ")",
    "nostore": "reason = 'no store signal or consumer keywords'",
    "notindian": "reason LIKE 'not indian%'",
}
RECHECK_SQL["all"] = "(" + " OR ".join(RECHECK_SQL[k] for k in ("blocked", "nostore", "notindian")) + ")"


def recheck_rows(conn, reason="all", n=200, source="commoncrawl", shuffle=False):
    rows = conn.execute("SELECT domain FROM discovery_candidates WHERE source=? AND checked_at IS NOT NULL AND qualified=0 "
                        f"AND {RECHECK_SQL[reason]} ORDER BY {'RANDOM()' if shuffle else 'rank'} LIMIT ?",
                        (source, n)).fetchall()
    known = {r[0] for r in conn.execute("SELECT domain FROM leads")}
    return [r for r in rows if r["domain"] not in known]


def recheck(conn, reason="all", n=200, source="commoncrawl", shuffle=False, dry_run=False, use_browser=True):
    rows = recheck_rows(conn, reason, n, source, shuffle)
    if not rows:
        print("nothing to recheck")
        return Counter()
    out = []
    st = asyncio.run(_qualify(conn, rows, cfg(), source, use_browser=use_browser, dry_run=dry_run, collect=out))
    new_by, rejected = Counter(), Counter()
    for dom, res, err in out:
        if res and res["qualified"]:
            new_by["brand (no own store)" if res["reason"].startswith("brand (no own store)") else "own store"] += 1
        else:
            rejected[f"fetch failed: {(err or '').split(':')[0][:40]}" if res is None else res["reason"]] += 1
    print(f"recheck{' (dry-run, nothing written)' if dry_run else ''} [{reason}, browser={'on' if use_browser else 'off'}]: "
          f"checked {st['checked']}, newly qualified {st['qualified']} "
          f"({100 * st['qualified'] / max(st['checked'], 1):.1f}%)")
    print("  newly qualified by type:", ", ".join(f"{k}={v}" for k, v in new_by.most_common()) or "-")
    print("  still rejected:")
    for k, v in rejected.most_common():
        print(f"    {v:>5}  {k}")
    return st


def reject_bucket(reason):
    r = reason or ""
    if r.startswith("fetch failed"):
        if "dns" in r or "getaddrinfo" in r:
            return "dns dead"
        if "robots" in r:
            return "robots"
        if r.startswith(("fetch failed: http 4", "fetch failed: http 503")) or "Timeout" in r or "ConnectError" in r:
            return "blocked"
        return "other"
    if r.startswith("no store signal"):
        return "no store"
    if r.startswith("not indian"):
        return "not indian"
    if r.startswith("excluded keyword"):
        return "excluded keyword"
    if r == "needs_ai":
        return "needs_ai"
    return "other"


def cmd_commoncrawl(args):
    c = cfg().get("commoncrawl", {})
    conn = connect()
    CACHE.mkdir(parents=True, exist_ok=True)
    dest = CACHE / "cc_candidates.tsv"
    tlds = tuple(t.strip() for t in args.tld.split(",")) if args.tld else tuple(c.get("tlds", ["in"]))
    counts = [conn.execute(
        "SELECT COUNT(*) FROM discovery_candidates WHERE source='commoncrawl' AND domain LIKE ?",
        (f"%.{t}",)).fetchone()[0] for t in dict.fromkeys(tlds)]
    have = sum(counts)
    if have < args.top or not all(counts) or args.refresh:
        rows, st = commoncrawl.stream_top(args.release or c.get("release"), tlds, args.top,
                                          c.get("max_download_mb", 1500), log=lambda s: print(s, flush=True))
        dest.write_text("\n".join(f"{r}\t{d}" for d, r in rows), encoding="utf-8")
        new = save_candidates(conn, rows, "commoncrawl")
        print(f"downloaded {st['bytes']/1e6:.0f} MB in {st['seconds']}s, scanned {st['rows_scanned']:,} rows, "
              f"{len(rows):,} candidates ({new:,} new) saved to {dest}")
    else:
        print(f"{have:,} commoncrawl candidates already stored; use --refresh to re-download")
    if args.qualify:
        qualify(conn, "commoncrawl", args.qualify, args.random, tlds, use_browser=getattr(args, "browser", False))


def cmd_tranco(args):
    c = cfg().get("tranco", {})
    conn = connect()
    CACHE.mkdir(parents=True, exist_ok=True)
    zp = CACHE / "tranco-top-1m.zip"
    if not zp.exists() or args.refresh:
        t0 = time.time()
        size = tranco.download(c.get("url", "https://tranco-list.eu/top-1m.csv.zip"), zp)
        print(f"downloaded tranco {size/1e6:.1f} MB in {time.time()-t0:.0f}s")
    tlds = tuple(t.strip() for t in args.tld.split(","))
    rows = tranco.read_top(zp, tlds, args.top)
    print(f"{len(rows):,} {','.join(tlds)} domains in tranco; {save_candidates(conn, rows, 'tranco'):,} new candidates")
    if args.qualify:
        qualify(conn, "tranco", args.qualify, args.random, tlds)


def cmd_qualify(args):
    qualify(connect(), args.source, args.n, args.random, tuple(args.tld.split(",")) if args.tld else None,
            use_browser=args.browser)


def cmd_recheck(args):
    recheck(connect(), args.reason, args.n, args.source, args.random, args.dry_run, not args.no_browser)


def cmd_status(args):
    conn = connect()
    print("source        candidates  checked  qualified")
    for r in conn.execute("SELECT source, COUNT(*) n, COUNT(checked_at) c, SUM(qualified) q "
                          "FROM discovery_candidates GROUP BY source"):
        print(f"{r['source']:<13} {r['n']:>10} {r['c']:>8} {r['q'] or 0:>10}")
    added = conn.execute("SELECT COUNT(*) FROM discovery_candidates dc JOIN sources s ON s.lead_id=dc.lead_id "
                         "AND s.source_name=dc.source AND s.source_ref='discovery' WHERE dc.qualified=1").fetchone()[0]
    print(f"leads from discovery (added or merged): {added}")
    for col in ("platform", "category"):
        rows = conn.execute(f"SELECT {col}, COUNT(*) FROM discovery_candidates WHERE qualified=1 "
                            f"GROUP BY {col} ORDER BY 2 DESC").fetchall()
        print(f"by {col}:", ", ".join(f"{r[0]}={r[1]}" for r in rows) or "-")
    buckets = Counter()
    for reason, k in conn.execute("SELECT reason, COUNT(*) FROM discovery_candidates WHERE checked_at IS NOT NULL "
                                  "AND qualified=0 GROUP BY reason"):
        buckets[reject_bucket(reason)] += k
    order = ("dns dead", "blocked", "robots", "no store", "not indian", "excluded keyword", "needs_ai", "other")
    print("reject buckets:", ", ".join(f"{b}={buckets[b]}" for b in order))
    print("unchecked remaining:", conn.execute("SELECT COUNT(*) FROM discovery_candidates WHERE checked_at IS NULL").fetchone()[0])
    rows = conn.execute("SELECT reason, COUNT(*) FROM discovery_candidates WHERE checked_at IS NOT NULL AND qualified=0 "
                        "GROUP BY reason ORDER BY 2 DESC LIMIT 6").fetchall()
    print("top reject reasons:", ", ".join(f"{(r[0] or '')[:40]}={r[1]}" for r in rows) or "-")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m leadagent.discovery")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("commoncrawl")
    p.add_argument("--top", type=int, default=50000)
    p.add_argument("--qualify", type=int, default=0)
    p.add_argument("--release")
    p.add_argument("--tld", help="comma list, e.g. in,com (non-.in domains need Indian signals); default from discovery.yaml")
    p.add_argument("--random", action="store_true")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--browser", action="store_true", help="retry blocked (403/429/503/timeout) homepages in headless Chromium")
    p.set_defaults(fn=cmd_commoncrawl)
    p = sub.add_parser("tranco")
    p.add_argument("--top", type=int, default=100000)
    p.add_argument("--tld", default="in", help="comma list, e.g. in,com")
    p.add_argument("--random", action="store_true")
    p.add_argument("--qualify", type=int, default=0)
    p.add_argument("--refresh", action="store_true")
    p.set_defaults(fn=cmd_tranco)
    p = sub.add_parser("qualify")
    p.add_argument("source", choices=["commoncrawl", "tranco"])
    p.add_argument("n", type=int)
    p.add_argument("--random", action="store_true", help="sample unchecked candidates randomly instead of by rank")
    p.add_argument("--tld", help="only candidates with these TLDs, e.g. in,com")
    p.add_argument("--browser", action="store_true", help="retry blocked (403/429/503/timeout) homepages in headless Chromium")
    p.set_defaults(fn=cmd_qualify)
    p = sub.add_parser("recheck", help="refetch + reclassify previously rejected candidates with the current rules")
    p.add_argument("--reason", choices=["blocked", "nostore", "notindian", "all"], default="all")
    p.add_argument("--n", type=int, default=200)
    p.add_argument("--source", default="commoncrawl")
    p.add_argument("--dry-run", action="store_true", help="measure only: write no candidates or leads")
    p.add_argument("--random", action="store_true")
    p.add_argument("--no-browser", action="store_true", help="browser fallback is on by default for recheck")
    p.set_defaults(fn=cmd_recheck)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
