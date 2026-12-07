"""Opt-in people lookup through OFFICIAL search APIs only (Tavily, Brave Search or Google Programmable Search).
We never fetch linkedin.com: only the search API's JSON (title / snippet / url) is read, and the /in/ URL is stored as
the person's source link. One query per lead, best leads first, with a daily cap."""
import os
import re
from datetime import datetime, timedelta, timezone

from rapidfuzz import fuzz

from . import db
from .people import classify_title, normalize_li, other_brand_title, valid_person_name

GOOGLE_URL = "https://www.googleapis.com/customsearch/v1"
BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
TAVILY_URL = "https://api.tavily.com/search"
DEFAULT_CAP = {"google": 90, "brave": 30, "tavily": 30}  # Brave $5/month and Tavily 1000 credits/month free
RESEARCH_DAYS = 90
HOW_TO = ("people-search is off: no search API key is set. Add ONE of these to lead-agent/.env (free tiers):\n"
          "  TAVILY_API_KEY                  Tavily, 1000 free credits/month, no card (https://app.tavily.com)\n"
          "  GOOGLE_CSE_KEY + GOOGLE_CSE_CX  Google Programmable Search, 100 free queries/day "
          "(https://programmablesearchengine.google.com , enable 'search the entire web')\n"
          "  BRAVE_SEARCH_KEY                Brave Search API, $5 free credit/month (~1000 queries) (https://brave.com/search/api/)\n"
          "Optional: PEOPLE_SEARCH_DAILY_CAP (default 30 Tavily / 30 Brave / 90 Google).")


class RateLimited(Exception):
    pass


def _load_env():
    try:
        from dotenv import load_dotenv
        load_dotenv(db.ROOT / ".env", override=False)
    except ImportError:
        pass


def pick_provider(provider=None, env=None):
    """-> (name, credentials dict) or None when no usable key is configured."""
    env = os.environ if env is None else env
    g = {"key": env.get("GOOGLE_CSE_KEY", "").strip(), "cx": env.get("GOOGLE_CSE_CX", "").strip()}
    b = {"key": env.get("BRAVE_SEARCH_KEY", "").strip()}
    t = {"key": env.get("TAVILY_API_KEY", "").strip()}
    options = {"google": g if g["key"] and g["cx"] else None, "brave": b if b["key"] else None,
               "tavily": t if t["key"] else None}
    for name in ([provider] if provider else ["tavily", "brave", "google"]):
        if options.get(name):
            return name, options[name]
    return None


def daily_cap(provider, env=None):
    env = os.environ if env is None else env
    try:
        v = int(env.get("PEOPLE_SEARCH_DAILY_CAP", ""))
        if v > 0:
            return v
    except ValueError:
        pass
    return DEFAULT_CAP[provider]


def _today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def used_today(conn):
    return int(db.get_setting(conn, f"people_search_used:{_today()}", 0) or 0)


def _bump(conn):
    db.set_setting(conn, f"people_search_used:{_today()}", used_today(conn) + 1)


# ---- result parsing ----
_SUFFIX = re.compile(r"\s*[|\-–—·]\s*linkedin\s*$", re.I)
_PARTS = re.compile(r"\s+[-–—]\s+|\s*\|\s*")
_AT = re.compile(r"^(.*?)\s+(?:at|@)\s+(.+)$", re.I)
_CORP = re.compile(r"\b(?:pvt|private|ltd|limited|llp|inc|india|official|co)\b\.?", re.I)


def _norm(s):
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


_INDIA = re.compile(r"\b(?:india|indian|mumbai|bombay|delhi|new delhi|gurgaon|gurugram|noida|bengaluru|bangalore|"
                    r"hyderabad|chennai|pune|kolkata|ahmedabad|jaipur|chandigarh|kochi|indore|lucknow|surat|"
                    r"maharashtra|karnataka|haryana|telangana|tamil nadu|kerala|gujarat)\b", re.I)


def _tokens(s):
    return [t for t in re.split(r"[^a-z0-9]+", _CORP.sub(" ", (s or "").lower())) if t]


def ambiguous_brand(brand, domain):
    """Short brand names ("boAt", "Plum", "Wow") collide with ordinary words and other companies."""
    b = _norm(_CORP.sub(" ", brand or "")) or _norm((domain or "").split(".")[0])
    return len(b) <= 5


def company_matches(text, brand, domain):
    """Does this company text from a search result refer to our brand? Whole-word / prefix match only, so "boAt" no
    longer matches "Boatsetter" or "Boat House Media"."""
    ct = _tokens(text)
    cn = "".join(ct)
    if not cn:
        return False
    refs = [r for r in (_tokens(brand), _tokens((domain or "").split(".")[0])) if r]
    for rt in refs:
        rn = "".join(rt)
        if cn == rn:
            return True
        # company text starts with the brand's words: "Mamaearth (Honasa Consumer)" ok; extra trailing words allowed
        # only when the brand itself has 2+ words or is long enough not to be a common word
        if ct[:len(rt)] == rt and (len(ct) == len(rt) or len(rt) >= 2 or len(rn) >= 6):
            return True
        # spacing / hyphen variants of the domain label: "boat-lifestyle" vs "boAt Lifestyle"
        if len(rn) >= 6 and any("".join(ct[:k]) == rn for k in range(1, len(ct) + 1)):
            return True
        if len(rn) >= 6 and fuzz.ratio(cn, rn) >= 90:
            return True
    return False


def india_evidence(title, snippet, url, domain):
    """Indian LinkedIn subdomain, an Indian place in the result, or the brand's own domain mentioned."""
    host = (re.match(r"https?://([^/]+)", url or "") or [None, ""])[1].lower()
    if host.startswith("in.linkedin.com"):
        return True
    text = f"{title or ''} {snippet or ''}"
    if _INDIA.search(text):
        return True
    label = (domain or "").split(".")[0].lower()
    return bool(domain and (domain.lower() in text.lower() or (len(label) >= 6 and label in text.lower())))


def parse_result(title, snippet, url, brand, domain):
    """One search hit -> person dict (name, title, seniority, department, linkedin_url, source, source_url) or None.
    Accepts only linkedin.com/in/ profiles whose company text matches the brand, with a valid name and a title that
    classify_title accepts."""
    li = normalize_li(url or "")
    if not li:
        return None
    parts = [p.strip() for p in _PARTS.split(_SUFFIX.sub("", (title or "").strip())) if p.strip()]
    if len(parts) < 2:
        return None
    name = valid_person_name(parts[0], brand, domain)
    if not name:
        return None
    job, company = None, None
    rest = parts[1:]
    m = _AT.match(rest[0])
    if m:
        job, company = m.group(1).strip(), m.group(2).strip()
    else:
        job = rest[0]
        if len(rest) >= 2:
            company = rest[1]
    if company is None:
        # "Name - Title" only: the brand must then be named, as whole words, in the snippet text
        sn = " " + " ".join(_tokens(snippet)) + " "
        refs = [" ".join(_tokens(r)) for r in (brand, (domain or "").split(".")[0])]
        if not any(len(r.replace(" ", "")) >= 4 and f" {r} " in sn for r in refs if r):
            return None
    elif not company_matches(company, brand, domain):
        return None
    if ambiguous_brand(brand, domain) and not india_evidence(title, snippet, url, domain):
        return None  # short brand name: also needs an India signal or the brand's domain in the result
    if not job or other_brand_title(job, brand, domain):
        return None
    c = classify_title(job)
    if not c:
        return None
    return {"name": name, "title": job[:70], "seniority": c[0], "department": c[1], "linkedin_url": li,
            "source": "search", "source_url": li}


# ---- HTTP (official APIs only) ----
def _default_get(url, params, headers):
    import httpx
    r = httpx.get(url, params=params, headers=headers, timeout=20)
    return r.status_code, (r.json() if r.status_code == 200 else {})


def _default_post(url, body, headers):
    import httpx
    r = httpx.post(url, json=body, headers=headers, timeout=30)
    return r.status_code, (r.json() if r.status_code == 200 else {})


def build_query(brand, provider=None):
    if provider == "tavily":  # no site: operator; the domain filter goes in include_domains
        return f'"{brand}" ("influencer marketing" OR "social media" OR "brand manager" OR "marketing") LinkedIn'
    return ('site:linkedin.com/in ("influencer marketing" OR "social media" OR "brand manager" OR "marketing") '
            f'"{brand}"')


def search(provider, creds, query, http=None, include=None, exclude=None):
    """-> [(title, snippet, url)]. Raises RateLimited on HTTP 429 / quota 403 from Google.
    include / exclude (Tavily only): include_domains (default linkedin.com; [] = none) and exclude_domains."""
    if provider == "tavily":
        body = {"query": query, "max_results": 10, "search_depth": "basic"}
        inc = ["linkedin.com"] if include is None else include
        if inc:
            body["include_domains"] = inc
        if exclude:
            body["exclude_domains"] = exclude
        status, data = (http or _default_post)(
            TAVILY_URL, body,
            {"Authorization": f"Bearer {creds['key']}", "Content-Type": "application/json"})
        if status in (429, 432, 433):  # 432 / 433 = monthly plan or pay-as-you-go credit limit reached
            raise RateLimited()
        if status != 200:
            raise RuntimeError(f"search API HTTP {status}")
        return [(i.get("title"), i.get("content"), i.get("url")) for i in data.get("results", [])]
    http = http or _default_get
    if provider == "google":
        status, data = http(GOOGLE_URL, {"key": creds["key"], "cx": creds["cx"], "q": query, "num": 10}, {})
        items = [(i.get("title"), i.get("snippet"), i.get("link")) for i in data.get("items", [])]
    else:
        status, data = http(BRAVE_URL, {"q": query, "count": 10},
                            {"X-Subscription-Token": creds["key"], "Accept": "application/json"})
        items = [(i.get("title"), i.get("description"), i.get("url"))
                 for i in (data.get("web") or {}).get("results", [])]
    if status == 429:
        raise RateLimited()
    if status != 200:
        raise RuntimeError(f"search API HTTP {status}")
    return items


def _candidates(conn, limit):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=RESEARCH_DAYS)).isoformat(timespec="seconds")
    q = ("SELECT * FROM leads WHERE COALESCE(name,'')!='' AND status!='failed' AND "
         "(people_searched_at IS NULL OR people_searched_at < ?) "
         "ORDER BY COALESCE(hot_lead,0) DESC, COALESCE(score,0) DESC, id")
    rows = conn.execute(q, (cutoff,)).fetchall()
    return rows[:limit] if limit else rows


def run(conn, limit=None, provider=None, dry_run=False, http=None, env=None):
    """-> {"searched", "people_added", "skipped", "stopped"}. Prints how to enable when no key is set (returns None)."""
    if env is None:
        _load_env()
    picked = pick_provider(provider, env)
    if not picked:
        print(HOW_TO)
        return None
    name, creds = picked
    cap = daily_cap(name, env)
    leads = _candidates(conn, limit)
    out = {"searched": 0, "people_added": 0, "skipped": 0, "stopped": None}
    print(f"people-search [{name}]: {len(leads)} leads due, used {used_today(conn)}/{cap} queries today"
          + (" (dry run)" if dry_run else ""))
    new_leads, errors = set(), 0
    for lead in leads:
        if dry_run:
            print(f"  would search: {build_query(lead['name'], name)}   ({lead['domain']})")
            out["searched"] += 1
            continue
        if used_today(conn) >= cap:
            out["stopped"] = f"daily cap {cap} reached"
            break
        try:
            hits = search(name, creds, build_query(lead["name"], name), http)
        except RateLimited:
            out["stopped"] = "HTTP 429 / credit limit from the search API"
            break
        except Exception as e:  # noqa: BLE001 - network / API errors must not kill the run
            errors += 1
            print(f"  {lead['domain']}: search failed ({type(e).__name__}: {str(e)[:80]})")
            if errors >= 3:
                out["stopped"] = "3 search errors in a row"
                break
            continue
        errors = 0
        _bump(conn)
        out["searched"] += 1
        added = 0
        for title, snippet, url in hits:
            p = parse_result(title, snippet, url, lead["name"], lead["domain"])
            if not p:
                continue
            if db.add_person(conn, lead["id"], p["name"], p["title"], p["seniority"], p["department"],
                             p["linkedin_url"], p["source"], p["source_url"]):
                added += 1
        conn.execute("UPDATE leads SET people_searched_at=? WHERE id=?", (db.now(), lead["id"]))
        conn.commit()
        out["people_added"] += added
        if added:
            new_leads.add(lead["id"])
            print(f"  {lead['domain']}: +{added} people")
    if new_leads:
        try:
            from . import emailfinder
            res = emailfinder.find_emails_for_people(conn, new_leads)
            print(f"people-search: email finder {res}")
        except Exception as e:  # noqa: BLE001 - guessing is a bonus; never fail the search for it
            print(f"people-search: email finder skipped ({type(e).__name__})")
    if out["stopped"]:
        print(f"people-search: stopped - {out['stopped']}")
    print(f"people-search: {out['searched']} leads searched, {out['people_added']} people added")
    return out
