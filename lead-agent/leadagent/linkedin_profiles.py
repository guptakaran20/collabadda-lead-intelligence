"""Opt-in LinkedIn profile reader (linkedin_scraper / Playwright) for profile URLs you already have.

Safety rules (do not loosen):
- One real LinkedIn account, chosen by the operator, connected from the dashboard. The password is used once to log in
  and is never stored; only the browser session (cookies) is kept in data/linkedin_session.json (gitignored).
- Hard daily cap (LINKEDIN_DAILY_CAP, default 50 profiles) plus a pause between profiles.
- No stealth / fingerprint tricks, no account rotation. If LinkedIn shows a login wall, checkpoint, CAPTCHA or
  rate-limit page the run stops, the session is marked blocked and a human has to look at the account.
- Contact info (email / phone) is only returned when the logged-in account is allowed to see it (1st-degree
  connections). For everyone else the existing email finder guesses a work email from name + company domain."""
import asyncio
import json
import os
import random
import time
from datetime import datetime, timezone

from rapidfuzz import fuzz

from . import db
from .people import classify_title, normalize_li

SESSION_FILE = db.ROOT / "data" / "linkedin_session.json"
DEFAULT_CAP = 50
DEFAULT_DELAY = 20  # seconds between profiles (each profile is ~6 page loads)
MAX_CAP = 150

SCHEMA = """
CREATE TABLE IF NOT EXISTS linkedin_profiles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  linkedin_url TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','done','failed')),
  person_id INTEGER, lead_id INTEGER,
  name TEXT, title TEXT, company TEXT, location TEXT, about TEXT,
  experiences_json TEXT, educations_json TEXT, contacts_json TEXT,
  email TEXT, phone TEXT, website TEXT,
  error TEXT, added_at TEXT, scraped_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_li_profiles_status ON linkedin_profiles(status);
"""


class NotConnected(Exception):
    pass


def ensure_schema(conn):
    conn.executescript(SCHEMA)


def _today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _env_int(env, key, default, lo, hi):
    try:
        v = int((env or os.environ).get(key, ""))
        return max(lo, min(hi, v))
    except ValueError:
        return default


def daily_cap(env=None):
    return _env_int(env, "LINKEDIN_DAILY_CAP", DEFAULT_CAP, 1, MAX_CAP)


def delay_seconds(env=None):
    return _env_int(env, "LINKEDIN_DELAY_SECONDS", DEFAULT_DELAY, 5, 600)


def used_today(conn):
    return int(db.get_setting(conn, f"linkedin_profiles_used:{_today()}", 0) or 0)


def _bump(conn):
    db.set_setting(conn, f"linkedin_profiles_used:{_today()}", used_today(conn) + 1)


# ---------------- session ----------------
def status(conn, env=None):
    ensure_schema(conn)
    counts = {r[0]: r[1] for r in conn.execute("SELECT status, COUNT(*) FROM linkedin_profiles GROUP BY 1")}
    cap = daily_cap(env)
    used = used_today(conn)
    return {
        "connected": SESSION_FILE.exists(),
        "account": db.get_setting(conn, "linkedin_account", "") or "",
        "connected_at": db.get_setting(conn, "linkedin_connected_at", "") or "",
        "blocked": db.get_setting(conn, "linkedin_blocked", "") or "",
        "cap": cap, "used_today": used, "remaining": max(0, cap - used),
        "delay_seconds": delay_seconds(env),
        "counts": {k: counts.get(k, 0) for k in ("pending", "done", "failed")},
    }


def _mark_connected(conn, account):
    db.set_setting(conn, "linkedin_account", account)
    db.set_setting(conn, "linkedin_connected_at", db.now())
    db.set_setting(conn, "linkedin_blocked", "")


def disconnect(conn):
    try:
        SESSION_FILE.unlink()
    except FileNotFoundError:
        pass
    for k in ("linkedin_account", "linkedin_connected_at", "linkedin_blocked"):
        db.set_setting(conn, k, "")


async def _login_async(email=None, password=None, li_at=None):
    from linkedin_scraper import BrowserManager, login_with_cookie, login_with_credentials
    async with BrowserManager(headless=True) as browser:
        if li_at:
            await login_with_cookie(browser.page, li_at)
        else:
            # warm_up=False: no "act human" browsing first; a checkpoint / 2FA page makes this fail, by design.
            await login_with_credentials(browser.page, email=email, password=password, warm_up=False)
        SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
        await browser.save_session(str(SESSION_FILE))


def _run_in_new_loop(coro):
    """Playwright needs its own event loop (Proactor on Windows); safe to call from a FastAPI worker thread."""
    return asyncio.run(coro)


def connect(conn, email=None, password=None, li_at=None, account_label=None):
    """Log in once and save the browser session. The password is never written anywhere."""
    email = (email or "").strip()
    li_at = (li_at or "").strip()
    if not li_at and not (email and password):
        raise ValueError("Give an email + password, or an li_at session cookie")
    try:
        _run_in_new_loop(_login_async(email=email, password=password, li_at=li_at))
    except Exception as e:  # noqa: BLE001 - surface a short reason to the UI
        raise RuntimeError(_login_error(e)) from None
    finally:
        password = None  # noqa: F841 - drop the reference
    _mark_connected(conn, (account_label or email or "session cookie").strip()[:80])
    return status(conn)


def _login_error(e):
    msg = str(e)
    low = msg.lower()
    if "checkpoint" in low or "challenge" in low or "verification" in low or "captcha" in low:
        return ("LinkedIn asked for a verification step (code / CAPTCHA). Log in to this account in your normal browser, "
                "finish the check, then connect with the li_at cookie instead.")
    if "cookie" in low:
        return "The li_at cookie was rejected (expired or wrong). Copy a fresh one from your browser."
    return f"Login failed: {msg[:200]}"


# ---------------- queue ----------------
def add_urls(conn, urls):
    ensure_schema(conn)
    added = invalid = dupes = 0
    for u in urls or []:
        url = normalize_li(str(u)) if u else None
        if not url:
            invalid += 1
            continue
        cur = conn.execute("INSERT OR IGNORE INTO linkedin_profiles(linkedin_url, added_at) VALUES(?,?)", (url, db.now()))
        if cur.rowcount:
            added += 1
        else:
            dupes += 1
    conn.commit()
    return {"added": added, "already_queued": dupes, "invalid": invalid}


def queue_from_people(conn, limit=50, person_ids=None):
    """Queue profiles of people we already have (best persona first)."""
    ensure_schema(conn)
    q = ("SELECT linkedin_url FROM people WHERE COALESCE(linkedin_url,'')!='' "
         "AND linkedin_url NOT IN (SELECT linkedin_url FROM linkedin_profiles)")
    args = []
    if person_ids:
        ids = [int(i) for i in person_ids][:1000]
        q += f" AND id IN ({','.join('?' * len(ids))})"
        args += ids
    q += " ORDER BY COALESCE(persona_score,0) DESC, id LIMIT ?"
    args.append(max(1, min(int(limit or 50), 1000)))
    return add_urls(conn, [r[0] for r in conn.execute(q, args)])


def retry_failed(conn):
    ensure_schema(conn)
    n = conn.execute("UPDATE linkedin_profiles SET status='pending', error=NULL WHERE status='failed'").rowcount
    conn.commit()
    return {"requeued": n}


def remove(conn, profile_id):
    ensure_schema(conn)
    n = conn.execute("DELETE FROM linkedin_profiles WHERE id=?", (int(profile_id),)).rowcount
    conn.commit()
    return {"deleted": n}


def list_profiles(conn, status_=None, page=1, per_page=50):
    ensure_schema(conn)
    w, a = "", []
    if status_ in ("pending", "done", "failed"):
        w, a = "WHERE status=?", [status_]
    total = conn.execute(f"SELECT COUNT(*) FROM linkedin_profiles {w}", a).fetchone()[0]
    per_page = max(1, min(int(per_page), 200))
    rows = conn.execute(f"SELECT * FROM linkedin_profiles {w} ORDER BY COALESCE(scraped_at, added_at) DESC, id DESC "
                        f"LIMIT ? OFFSET ?", (*a, per_page, (max(1, int(page)) - 1) * per_page)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("experiences", "educations", "contacts"):
            d[k] = json.loads(d.pop(f"{k}_json") or "[]")
        out.append(d)
    return {"total": total, "profiles": out}


# ---------------- saving ----------------
def _first_contact(contacts, kind):
    return next((c.get("value") for c in contacts if c.get("type") == kind and c.get("value")), None)


def _match_lead(conn, company):
    if not company:
        return None
    best, best_score = None, 0
    for r in conn.execute("SELECT id, name FROM leads WHERE COALESCE(name,'')!=''"):
        s = fuzz.token_sort_ratio(company.lower(), r["name"].lower())
        if s > best_score:
            best, best_score = r["id"], s
    return best if best_score >= 92 else None


def save_profile(conn, row_id, url, data):
    """data = Person.model_dump(). Updates the profile row, links/creates a people row when we can."""
    exps = data.get("experiences") or []
    contacts = data.get("contacts") or []
    title = exps[0].get("position_title") if exps else None
    company = exps[0].get("institution_name") if exps else None
    email = _first_contact(contacts, "email")
    phone = _first_contact(contacts, "phone")
    website = _first_contact(contacts, "website")
    person = conn.execute("SELECT id, lead_id FROM people WHERE linkedin_url=? LIMIT 1", (url,)).fetchone()
    lead_id = person["lead_id"] if person else _match_lead(conn, company)
    person_id = person["id"] if person else None
    name = (data.get("name") or "").strip()
    if not person and lead_id and name:
        sen_dep = classify_title(title) or (None, None)
        db.add_person(conn, lead_id, name, title, sen_dep[0], sen_dep[1], url, "linkedin_profile", url)
        r = conn.execute("SELECT id FROM people WHERE lead_id=? AND name=? COLLATE NOCASE", (lead_id, name)).fetchone()
        person_id = r["id"] if r else None
    if person_id:
        if title:
            conn.execute("UPDATE people SET title=COALESCE(NULLIF(title,''), ?) WHERE id=?", (title, person_id))
        if email:  # seen on the profile itself = strongest evidence we have
            conn.execute("UPDATE people SET email=?, email_status='found', email_confidence=95, source_url=? "
                         "WHERE id=? AND COALESCE(email_status,'none') NOT IN ('verified','found')",
                         (email, url, person_id))
    conn.execute(
        "UPDATE linkedin_profiles SET status='done', error=NULL, person_id=?, lead_id=?, name=?, title=?, company=?, "
        "location=?, about=?, experiences_json=?, educations_json=?, contacts_json=?, email=?, phone=?, website=?, "
        "scraped_at=? WHERE id=?",
        (person_id, lead_id, name or None, title, company, data.get("location"), (data.get("about") or "")[:4000] or None,
         json.dumps(exps), json.dumps(data.get("educations") or []), json.dumps(contacts), email, phone, website,
         db.now(), row_id))
    conn.commit()
    return lead_id


# ---------------- run ----------------
class _Stop(Exception):
    pass


def _is_block(e):
    from linkedin_scraper import AuthenticationError, RateLimitError
    if isinstance(e, (AuthenticationError, RateLimitError)):
        return True
    low = str(e).lower()
    return any(k in low for k in ("not logged in", "authwall", "checkpoint", "captcha", "rate limit", "too many requests"))


async def _scrape_all(conn, rows, cap, delay, sleep):
    from linkedin_scraper import BrowserManager, PersonScraper
    out = {"scraped": 0, "failed": 0, "stopped": None, "lead_ids": set()}
    async with BrowserManager(headless=True) as browser:
        await browser.load_session(str(SESSION_FILE))
        scraper = PersonScraper(browser.page)
        for i, row in enumerate(rows):
            if used_today(conn) >= cap:
                out["stopped"] = f"daily cap {cap} reached"
                break
            if i:
                await sleep(delay + random.uniform(0, delay * 0.5))
            _bump(conn)  # count the attempt: LinkedIn counts page views, not successes
            try:
                person = await scraper.scrape(row["linkedin_url"])
            except Exception as e:  # noqa: BLE001
                cause = e.__cause__ or e.__context__ or e
                if _is_block(e) or _is_block(cause):
                    reason = f"LinkedIn blocked or logged out the session: {str(cause)[:160]}"
                    db.set_setting(conn, "linkedin_blocked", f"{db.now()} {reason}")
                    out["stopped"] = reason
                    break
                conn.execute("UPDATE linkedin_profiles SET status='failed', error=? WHERE id=?",
                             (f"{type(cause).__name__}: {str(cause)[:200]}", row["id"]))
                conn.commit()
                out["failed"] += 1
                print(f"  {row['linkedin_url']}: failed ({type(cause).__name__})")
                continue
            data = person.model_dump()
            lead_id = save_profile(conn, row["id"], row["linkedin_url"], data)
            if lead_id:
                out["lead_ids"].add(lead_id)
            out["scraped"] += 1
            exps = data.get("experiences") or []
            print(f"  {row['linkedin_url']}: {data.get('name') or '?'} - {len(exps)} jobs, "
                  f"{len(data.get('contacts') or [])} contact fields")
    return out


def run(conn, limit=None, env=None, sleep=None):
    """Scrape pending profiles up to today's cap. -> summary dict."""
    ensure_schema(conn)
    if not SESSION_FILE.exists():
        print("linkedin-profiles: no LinkedIn account connected. Connect one on the dashboard (LinkedIn data page).")
        return {"scraped": 0, "failed": 0, "stopped": "not connected"}
    blocked = db.get_setting(conn, "linkedin_blocked", "")
    if blocked:
        print(f"linkedin-profiles: paused - {blocked}\n  Check the account in a normal browser, then reconnect it.")
        return {"scraped": 0, "failed": 0, "stopped": "blocked"}
    cap = daily_cap(env)
    left = cap - used_today(conn)
    if left <= 0:
        print(f"linkedin-profiles: daily cap {cap} already used today, try tomorrow")
        return {"scraped": 0, "failed": 0, "stopped": f"daily cap {cap} reached"}
    n = min(left, limit) if limit else left
    rows = conn.execute("SELECT id, linkedin_url FROM linkedin_profiles WHERE status='pending' ORDER BY id LIMIT ?",
                        (n,)).fetchall()
    print(f"linkedin-profiles: {len(rows)} to read now, {used_today(conn)}/{cap} used today, "
          f"~{delay_seconds(env)}s pause between profiles")
    if not rows:
        return {"scraped": 0, "failed": 0, "stopped": None}
    t0 = time.time()
    out = _run_in_new_loop(_scrape_all(conn, rows, cap, delay_seconds(env), sleep or asyncio.sleep))
    lead_ids = out.pop("lead_ids")
    if lead_ids:
        try:
            from . import emailfinder
            print(f"linkedin-profiles: email finder {emailfinder.find_emails_for_people(conn, lead_ids)}")
        except Exception as e:  # noqa: BLE001 - bonus step
            print(f"linkedin-profiles: email finder skipped ({type(e).__name__})")
    if out["stopped"]:
        print(f"linkedin-profiles: stopped - {out['stopped']}")
    print(f"linkedin-profiles: {out['scraped']} read, {out['failed']} failed in {int(time.time() - t0)}s")
    return out
