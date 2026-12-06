"""Instagram data via the OFFICIAL Graph API Business Discovery endpoint only. No instagram.com scraping, no login.
Needs env IG_USER_ID + IG_ACCESS_TOKEN (see README). Skips cleanly if missing."""
import asyncio
import json
import os
import re
from urllib.parse import urlsplit

import httpx

from .. import db, dedupe
from ..crawler import save_extraction
from ..extract import URL_RE, extract_from_html, extract_from_text, socials_from_urls
from ..net import Fetcher

API = "https://graph.facebook.com/v21.0"
FIELDS = "username,name,biography,website,followers_count,follows_count,media_count,profile_picture_url"
USAGE_SLEEP = 300  # seconds to back off when usage > 80%


def parse_username(line):
    s = line.strip()
    if not s or s.startswith("#"):
        return None
    if not s.lower().startswith("http"):
        s = s.split("#")[0].strip()
    if "instagram.com" in s.lower() or s.lower().startswith("http"):
        seg = [x for x in urlsplit(s if "://" in s else "https://" + s).path.split("/") if x]
        s = seg[0] if seg else ""
    s = s.lstrip("@").strip().lower()
    return s if re.fullmatch(r"[a-z0-9._]{1,30}", s) else None


def load_usernames(path):
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            u = parse_username(line)
            if u and u not in out:
                out.append(u)
    return out


def usage_pct(headers):
    """Highest usage percentage in X-App-Usage / X-Business-Use-Case-Usage."""
    best = 0
    for h in ("x-app-usage", "x-business-use-case-usage"):
        try:
            data = json.loads(headers.get(h, "") or "{}")
        except ValueError:
            continue
        dicts = [data] if h == "x-app-usage" else [d for v in data.values() if isinstance(v, list) for d in v]
        for d in dicts:
            for k in ("call_count", "total_cputime", "total_time"):
                if isinstance(d.get(k), (int, float)):
                    best = max(best, d[k])
    return best


def _classify_error(resp):
    """-> ('not_business'|'rate'|'token'|'error', message)"""
    try:
        e = resp.json().get("error", {})
    except ValueError:
        return "error", f"http {resp.status_code}"
    code, msg = e.get("code"), str(e.get("message", ""))[:200]
    if code == 190:
        return "token", msg
    if code in (4, 17, 32, 613, 80002, 80006):
        return "rate", msg
    low = msg.lower()
    if code in (110, 24) or "invalid user id" in low or "not a business" in low or "unsupported get request" in low \
            or "cannot be found" in low:
        return "not_business", msg
    return "error", msg


async def lookup(client, ig_user_id, token, username):
    """-> (status, data_or_message, usage_pct)"""
    params = {"fields": f"business_discovery.username({username}){{{FIELDS}}}", "access_token": token}
    try:
        r = await client.get(f"{API}/{ig_user_id}", params=params)
    except httpx.HTTPError as e:
        return "error", type(e).__name__, 0  # never echo URL (contains token)
    pct = usage_pct(r.headers)
    if r.status_code == 200:
        bd = r.json().get("business_discovery")
        return ("ok", bd, pct) if bd else ("not_business", "no business_discovery in response", pct)
    kind, msg = _classify_error(r)
    return kind, msg, pct


LINKINBIO_SKIP = {"google.com", "apple.com", "spotify.com", "youtube.com", "youtu.be", "amazon.com"}


async def crawl_linkinbio(conn, fetcher, lead_id, url, region):
    """Fetch a link-in-bio page (robots respected), save contacts/socials; return real brand website URL or None."""
    res = await fetcher.fetch(url)
    db.log_crawl(conn, lead_id, res.url, res.status, res.error)
    if res.error or not res.text:
        return None
    ex = extract_from_html(res.text, res.url, region)
    # JS-rendered pages (linktree etc.) embed links in JSON: scan raw html too
    raw_urls = [u.replace("\\u002F", "/").replace("\\/", "/") for u in URL_RE.findall(res.text)]
    extra = socials_from_urls(raw_urls)
    known = {(p, h) for p, h, _ in ex["socials"]}
    ex["socials"] += [s for s in extra if (s[0], s[1]) not in known]
    save_extraction(conn, lead_id, ex, res.url, "linkinbio")
    for href in [h for h, _ in ex["links"]] + raw_urls:
        d = dedupe.normalize_domain(href)
        if d and not dedupe.is_non_brand(d) and not any(d == s or d.endswith("." + s) for s in LINKINBIO_SKIP) \
                and not d.endswith(("linktr.ee", "cloudfront.net", "w3.org", "schema.org")):
            return href
    return None


async def process(conn, fetcher, region, username, lead_hint, bd):
    """Persist one successful business_discovery result. Returns lead_id."""
    bio = bd.get("biography") or ""
    site = (bd.get("website") or "").strip()
    ig_url = f"https://www.instagram.com/{username}/"
    lead_id = lead_hint
    brand_site = site
    linkinbio_url = None
    if site:
        d = dedupe.normalize_domain(site)
        if d and d in dedupe.LINK_IN_BIO_HOSTS or (d and any(d.endswith("." + h) for h in dedupe.LINK_IN_BIO_HOSTS)):
            linkinbio_url, brand_site = site, ""
    if lead_id is None:
        if brand_site:
            lead_id, _ = dedupe.add_lead(conn, brand_site, "instagram", username, name=bd.get("name"))
        if lead_id is None:
            lead_id, _ = db.upsert_lead(conn, f"instagram.com/{username}", "instagram", username, name=bd.get("name"))
    elif bd.get("name"):
        db.fill_name(conn, lead_id, bd["name"])
    db.add_social(conn, lead_id, "instagram", username, ig_url, "instagram", ig_url)
    ex = extract_from_text(bio, region)
    save_extraction(conn, lead_id, ex, ig_url, "instagram_bio")
    if linkinbio_url:
        real = await crawl_linkinbio(conn, fetcher, lead_id, linkinbio_url, region)
        if real:
            brand_site = real
    if brand_site:
        # create/merge by domain; new leads go to the normal crawl queue (status 'new')
        other, _ = dedupe.add_lead(conn, brand_site, "instagram", username, name=bd.get("name"))
        if other and other != lead_id:
            pass  # separate lead (e.g. hint lead was a different domain); never merge by name
    conn.commit()
    return lead_id


async def run(conn, cfg, usernames=None, limit=None):
    uid, token = os.environ.get("IG_USER_ID"), os.environ.get("IG_ACCESS_TOKEN")
    if not uid or not token:
        print("instagram: skipped - set IG_USER_ID and IG_ACCESS_TOKEN env vars (Instagram Graph API "
              "Business Discovery). See README 'Instagram setup'.")
        return 0
    region = cfg.get("default_region", "IN")
    interval = float(cfg.get("instagram", {}).get("min_interval_seconds", 20))
    queue = []  # (username, lead_id hint)
    for u in usernames or []:
        queue.append((u, db.ig_lead_for_handle(conn, u)))
    have = {u for u, _ in queue}
    queue += [(u, l) for u, l in db.instagram_handles_pending(conn) if u not in have]
    queue = [(u, l) for u, l in queue
             if not conn.execute("SELECT 1 FROM instagram_profiles WHERE username=?", (u,)).fetchone()]
    if limit:
        queue = queue[: int(limit)]
    print(f"instagram: {len(queue)} usernames to check")
    fetcher = Fetcher()
    checked = 0
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            for i, (username, hint) in enumerate(queue):
                status, data, pct = await lookup(client, uid, token, username)
                if status == "rate":
                    print(f"  rate limited ({data}); sleeping {USAGE_SLEEP}s then retrying once")
                    await asyncio.sleep(USAGE_SLEEP)
                    status, data, pct = await lookup(client, uid, token, username)
                if status == "token":
                    print(f"instagram: token rejected ({data}). Stopping.")
                    break
                if status == "rate":
                    print("instagram: still rate limited, stopping.")
                    break
                if status == "ok":
                    lead_id = await process(conn, fetcher, region, username, hint, data)
                    db.upsert_ig_profile(conn, username, lead_id=lead_id, full_name=data.get("name"),
                                         biography=data.get("biography"), website=data.get("website"),
                                         followers=data.get("followers_count"), following=data.get("follows_count"),
                                         media_count=data.get("media_count"), is_business=1, status="ok")
                    print(f"  {username}: ok ({data.get('followers_count')} followers)")
                elif status == "not_business":
                    db.upsert_ig_profile(conn, username, lead_id=hint, is_business=0, status="not_business")
                    print(f"  {username}: not a business/creator account")
                else:
                    db.upsert_ig_profile(conn, username, lead_id=hint, status="error")
                    print(f"  {username}: error - {data}")
                checked += 1
                if pct > 80:
                    print(f"  API usage {pct}% > 80%, sleeping {USAGE_SLEEP}s")
                    await asyncio.sleep(USAGE_SLEEP)
                elif i < len(queue) - 1:
                    await asyncio.sleep(interval)
    finally:
        await fetcher.close()
    print(f"instagram: checked {checked}")
    return checked
