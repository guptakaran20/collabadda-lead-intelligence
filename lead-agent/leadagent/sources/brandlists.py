"""Brand-NAME lists (high brand density): Shark Tank India (Wikipedia /wiki/ pages), Purplle brand sitemap, or a file.
Names go into the brand_names table; leadagent.brandfinder later resolves each name to its official website.
All fetches go through net.Fetcher (robots.txt, SSRF guard, per-host delay). Wikipedia /w/ and /api/ are disallowed
by its robots.txt, so only normal /wiki/ pages are read."""
import asyncio
import csv
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import db, dedupe, discovery
from ..net import Fetcher

TABLE = """CREATE TABLE IF NOT EXISTS brand_names (
  id INTEGER PRIMARY KEY, name TEXT, norm TEXT, source TEXT, source_url TEXT, description TEXT, city TEXT,
  category TEXT, website_hint TEXT, status TEXT DEFAULT 'new', domain TEXT, reason TEXT, checked_at TEXT,
  lead_id INTEGER, UNIQUE(norm, source));
CREATE INDEX IF NOT EXISTS idx_brandnames_status ON brand_names(status, source);"""

SHARKTANK_URL = "https://en.wikipedia.org/wiki/Shark_Tank_India_season_{n}"
SHARKTANK_SEASONS = range(1, 6)
PURPLLE_SITEMAP = "https://www.purplle.com/sitemap/products/product-brands.xml"
REFETCH_DAYS = 7

CITIES = ["Mumbai", "Delhi", "New Delhi", "Bengaluru", "Bangalore", "Hyderabad", "Chennai", "Pune", "Kolkata",
          "Ahmedabad", "Jaipur", "Surat", "Lucknow", "Kanpur", "Nagpur", "Indore", "Bhopal", "Patna", "Vadodara",
          "Gurgaon", "Gurugram", "Noida", "Ghaziabad", "Faridabad", "Chandigarh", "Coimbatore", "Kochi", "Cochin",
          "Thiruvananthapuram", "Visakhapatnam", "Vijayawada", "Mysuru", "Mysore", "Mangaluru", "Ludhiana",
          "Amritsar", "Jodhpur", "Udaipur", "Rajkot", "Nashik", "Aurangabad", "Thane", "Navi Mumbai", "Dehradun",
          "Ranchi", "Bhubaneswar", "Guwahati", "Raipur", "Goa", "Panaji", "Madurai", "Tiruchirappalli", "Varanasi",
          "Agra", "Meerut", "Jabalpur", "Gandhinagar", "Panipat", "Sonipat", "Haridwar", "Shimla", "Jammu", "Srinagar"]
_CITY = {c.lower(): c for c in CITIES}
NON_D2C = re.compile(r"\b(?:apps?|software|platform|services?|rental|rentals|b2b|saas|edtech|logistics|marketplace|"
                     r"aggregator|solutions?)\b", re.I)
_FOOTNOTE = re.compile(r"\[\s*(?:\d+|[a-z]{1,2}|note \d+|citation needed)\s*\]", re.I)
_CORP = re.compile(r"\b(?:pvt\.?|private|ltd\.?|limited|llp|inc\.?|llc|corp\.?)(?=\W|$)", re.I)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
_DATE = re.compile(rf"\b{_MONTH}[a-z]*\.?\s+\d{{1,2}}\b|\b\d{{1,2}}\s+{_MONTH}", re.I)
_NOT_NAME = re.compile(r"^(?:episode|pitch|total|brand|company|season|n/?a|none|tbd|₹|rs\.?|us\$|\$)", re.I)


def connect():
    conn = db.connect()
    conn.executescript(TABLE)
    return conn


def clean_name(name):
    """'Vaadi Herbals Pvt. Ltd. (Delhi)' -> 'Vaadi Herbals'; strips '... by X', footnotes, trailing 'India'."""
    s = _FOOTNOTE.sub("", name or "")
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.split(r"\s+by\s+", s, maxsplit=1, flags=re.I)[0]
    s = _CORP.sub(" ", s)
    s = re.sub(r"[^\w&' -]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" -&'")
    words = s.split()
    if len(words) > 1 and words[-1].lower() == "india":
        words = words[:-1]
    return " ".join(words)


def norm_name(name):
    return re.sub(r"[^a-z0-9]", "", clean_name(name).lower())


def _txt(s):
    return re.sub(r"\s+", " ", _FOOTNOTE.sub("", s or "")).strip()


# ---------------------------------------------------------------- parsers
def parse_sharktank(html):
    """Wikipedia season page -> [{name, description, city}] from every wikitable row."""
    out, seen = [], set()
    for table in HTMLParser(html).css("table.wikitable"):
        for tr in table.css("tr"):
            cells = tr.css("td,th")
            if len(cells) < 2 or not tr.css("td"):  # header rows (all th) and colspan banner rows (one cell)
                continue
            texts = []
            for c in cells:
                for sup in c.css("sup"):
                    sup.decompose()
                texts.append(_txt(c.text(separator=" ", strip=True)))
            idx = next((i for i, t in enumerate(texts) if t and not re.fullmatch(r"[\d.,\s]+", t)), None)
            if idx is None:
                continue
            name = texts[idx]
            if (len(name) < 2 or len(name) > 70 or _NOT_NAME.match(name) or _DATE.search(name)
                    or re.search(r"\d\s*(?:lakh|crore|cr|%)", name, re.I)):
                continue
            desc = texts[idx + 1] if idx + 1 < len(texts) else ""
            city = next((_CITY[t.lower()] for t in texts[idx + 2:] if t.lower() in _CITY), "")
            if not city and desc.lower() in _CITY:  # the description cell is really a city
                city, desc = _CITY[desc.lower()], ""
            key = norm_name(name)
            if key and key not in seen:
                seen.add(key)
                out.append({"name": name, "description": desc, "city": city})
    return out


def purplle_slug_to_name(slug):
    return " ".join(w.capitalize() for w in re.split(r"[-_]+", slug.strip("/")) if w)


def parse_purplle_sitemap(xml):
    """-> [{name, source_url}] (unique brand pages; names title-cased from the slug)."""
    out, seen = [], set()
    for m in re.finditer(r"<loc>\s*(https://www\.purplle\.com/brand/([^<\s?#]+?))/?\s*</loc>", xml or ""):
        url, slug = m.group(1), m.group(2).strip("/")
        if slug and slug not in seen:
            seen.add(slug)
            out.append({"name": purplle_slug_to_name(slug), "source_url": url})
    return out


def load_file(path):
    """.txt (one name per line) or .csv (name column; optional website, category, city, description)."""
    p = Path(path)
    if p.suffix.lower() == ".csv":
        with open(p, encoding="utf-8-sig", newline="") as fh:
            rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(fh)]
        return [{"name": r["name"], "website": r.get("website", ""), "category": r.get("category", ""),
                 "city": r.get("city", ""), "description": r.get("description", "")} for r in rows if r.get("name")]
    lines = p.read_text(encoding="utf-8-sig").splitlines()
    return [{"name": ln.strip()} for ln in lines if ln.strip() and not ln.strip().startswith("#")]


# ---------------------------------------------------------------- categorise / store
def category_for(text):
    n, c = max((len(rx.findall((text or "").lower())), c) for c, rx in discovery._CAT_RE)
    return c if n else None


def sharktank_status(description):
    """-> (category, status, reason). Non-D2C pitches are 'skipped' so no requests are wasted on them."""
    cat = category_for(description)
    if cat:
        return cat, "new", None
    m = discovery.EXCLUDE_WORDS.search((description or "").lower()) or NON_D2C.search(description or "")
    if m:
        return None, "skipped", f"not D2C ('{m.group(0).lower()}')"
    return None, "new", None


def known_norms(conn):
    known = set()
    for r in conn.execute("SELECT name, domain FROM leads"):
        known.add(norm_name(r["name"]))
        known.add(re.sub(r"[^a-z0-9]", "", (r["domain"] or "").split(".")[0].lower()))
    known.discard("")
    return known


def store(conn, source, items):
    """items: dicts (name, source_url, description, city, category, website, status, reason). Inserts only new names,
    skipping any whose norm matches an existing lead's name / domain label. -> (inserted, skipped_known)."""
    conn.executescript(TABLE)
    known, ins, skip = known_norms(conn), 0, 0
    for it in items:
        name, nm = clean_name(it["name"]), norm_name(it["name"])
        if len(nm) < 2:
            continue
        if nm in known:
            skip += 1
            continue
        hint = dedupe.normalize_domain(it["website"]) if it.get("website") else None
        cur = conn.execute(
            "INSERT OR IGNORE INTO brand_names(name,norm,source,source_url,description,city,category,website_hint,"
            "status,reason) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (name, nm, source, it.get("source_url"), it.get("description") or None, it.get("city") or None,
             it.get("category") or None, hint, it.get("status") or "new", it.get("reason")))
        ins += cur.rowcount
    conn.commit()
    return ins, skip


# ---------------------------------------------------------------- fetching
def _fetcher():
    q = discovery.cfg().get("qualify", {})
    return Fetcher(min_delay=max(q.get("min_delay_seconds", 1.0), 1.0), timeout=q.get("timeout_seconds", 12),
                   max_bytes=5_000_000)


def fetch_lists(conn, which="all", file=None, fetcher=None, log=print):
    """Fetch name lists into brand_names. which: sharktank | purplle | all; `file` imports a .txt/.csv instead.
    -> {source: (found, inserted)}"""
    conn.executescript(TABLE)
    out = {}
    if file:
        items = load_file(file)
        for it in items:
            it["source_url"] = str(file)
        out["brandfile"] = (len(items), store(conn, "brandfile", items)[0])
        log(f"brandfile: {out['brandfile'][0]} names read, {out['brandfile'][1]} new")
        return out
    own = fetcher is None
    f = fetcher or _fetcher()

    async def go():
        res = {}
        try:
            if which in ("sharktank", "all"):
                pages = []
                for n in SHARKTANK_SEASONS:
                    url = SHARKTANK_URL.format(n=n)
                    r = await f.fetch(url)
                    pages.append((url, r.text, r.error))
                res["sharktank"] = pages
            if which in ("purplle", "all"):
                r = await f.fetch(PURPLLE_SITEMAP)
                res["purplle"] = (r.text, r.error)
        finally:
            if own:
                await f.close()
        return res

    got = asyncio.run(go())
    if "sharktank" in got:
        items = []
        for url, text, err in got["sharktank"]:
            if not text:
                log(f"sharktank: {url} failed ({err})")
                continue
            for p in parse_sharktank(text):
                cat, status, reason = sharktank_status(p["description"])
                items.append({**p, "source_url": url, "category": cat, "status": status, "reason": reason})
        ins = store(conn, "sharktank", items)[0]
        out["sharktank"] = (len(items), ins)
        log(f"sharktank: {len(items)} pitches parsed, {ins} new")
    if "purplle" in got:
        text, err = got["purplle"]
        if not text:
            log(f"purplle: sitemap failed ({err})")
        else:
            items = [{**p, "category": "beauty/skincare"} for p in parse_purplle_sitemap(text)]
            ins = store(conn, "purplle", items)[0]
            out["purplle"] = (len(items), ins)
            log(f"purplle: {len(items)} brands in sitemap, {ins} new")
    return out


def fetch_due(conn, fetcher=None):
    """Pipeline helper: fetch Shark Tank + Purplle unless done within the last REFETCH_DAYS days."""
    last = db.get_setting(conn, "brandlists_fetched_at")
    if last:
        try:
            if datetime.now(timezone.utc) - datetime.fromisoformat(last) < timedelta(days=REFETCH_DAYS):
                print(f"brand lists fetched {last}, within {REFETCH_DAYS} days: not re-fetching")
                return None
        except ValueError:
            pass
    res = fetch_lists(conn, "all", fetcher=fetcher)
    if res:
        db.set_setting(conn, "brandlists_fetched_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return res
