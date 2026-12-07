"""All SQL lives here. Sqlite now; to move to Postgres swap connect()/placeholders
(`?` -> `%s`), `INSERT OR IGNORE` -> `ON CONFLICT DO NOTHING`, `group_concat` -> `string_agg`."""
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "leads.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, domain TEXT UNIQUE NOT NULL, website TEXT, country TEXT, city TEXT,
  industry TEXT, description TEXT, ai_summary TEXT, ai_category TEXT, ai_reason TEXT,
  page_text TEXT, address TEXT,
  score INTEGER DEFAULT 0, status TEXT DEFAULT 'new',
  first_seen TEXT, last_crawled_at TEXT
);
CREATE TABLE IF NOT EXISTS contacts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id INTEGER NOT NULL REFERENCES leads(id), type TEXT NOT NULL, value TEXT NOT NULL,
  source_url TEXT, source TEXT, found_at TEXT, valid INTEGER, mx_ok INTEGER,
  UNIQUE(lead_id, type, value)
);
CREATE TABLE IF NOT EXISTS socials (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id INTEGER NOT NULL REFERENCES leads(id), platform TEXT NOT NULL, handle TEXT NOT NULL,
  url TEXT, source TEXT, source_url TEXT, UNIQUE(lead_id, platform, handle)
);
CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id INTEGER NOT NULL REFERENCES leads(id), source_name TEXT, source_ref TEXT, found_at TEXT,
  UNIQUE(lead_id, source_name, source_ref)
);
CREATE TABLE IF NOT EXISTS crawl_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id INTEGER, url TEXT, status_code INTEGER, error TEXT, fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS instagram_profiles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id INTEGER REFERENCES leads(id), username TEXT UNIQUE NOT NULL, full_name TEXT,
  biography TEXT, website TEXT, followers INTEGER, following INTEGER, media_count INTEGER,
  is_business INTEGER DEFAULT 0, last_checked_at TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS possible_duplicates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_a INTEGER NOT NULL REFERENCES leads(id), lead_b INTEGER NOT NULL REFERENCES leads(id),
  score REAL, reason TEXT, status TEXT DEFAULT 'pending', found_at TEXT, UNIQUE(lead_a, lead_b)
);
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent TEXT NOT NULL, args_json TEXT, status TEXT NOT NULL DEFAULT 'queued',
  started_at TEXT, finished_at TEXT, exit_code INTEGER, log TEXT DEFAULT '', summary_json TEXT
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS schedules (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL, preset_json TEXT NOT NULL, frequency TEXT NOT NULL, time_of_day TEXT NOT NULL DEFAULT '02:00',
  weekday INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1,
  last_run_at TEXT, next_run_at TEXT, last_job_id INTEGER, last_note TEXT
);
CREATE TABLE IF NOT EXISTS scheduler_lock (
  id INTEGER PRIMARY KEY CHECK (id = 1), owner TEXT, heartbeat REAL
);
CREATE INDEX IF NOT EXISTS idx_contacts_lead ON contacts(lead_id);
CREATE INDEX IF NOT EXISTS idx_socials_lead ON socials(lead_id);
CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
"""


_PHONE_LIKE = re.compile(r"\+?\d[\d\s().;-]*")


def csv_cell(v):
    """Neutralise spreadsheet formula injection: cells starting with = + - @ (or tab/CR) get a leading '.
    Plain phone numbers (+91 98...) are left alone."""
    if isinstance(v, str) and v and (v[0] in "=+-@" or v[0] in ("\t", "\r")) and not _PHONE_LIKE.fullmatch(v):
        return "'" + v
    return v


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path=None):
    # Use a rollback journal when sharing the database through a Docker bind mount.
    journal_mode = os.environ.get("LEADAGENT_SQLITE_JOURNAL_MODE", "wal").lower()
    if journal_mode not in ("wal", "delete"):
        raise ValueError("LEADAGENT_SQLITE_JOURNAL_MODE must be WAL or DELETE")
    p = Path(path) if path else DB_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    if conn.execute("PRAGMA journal_mode").fetchone()[0] != journal_mode:
        conn.execute(f"PRAGMA journal_mode={journal_mode}")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(contacts)")}
    for c in ("valid", "mx_ok"):  # migrate older DB files
        if c not in cols:
            conn.execute(f"ALTER TABLE contacts ADD COLUMN {c} INTEGER")
    migrate_v2(conn)
    return conn


def get_setting(conn, key, default=None):
    r = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_setting(conn, key, value):
    conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, str(value)))
    conn.commit()


# ---------- writes ----------
_FILLABLE = ("name", "website", "country", "city", "industry", "description", "address")


def upsert_lead(conn, domain, source_name=None, source_ref=None, **fields):
    """Insert lead keyed by domain, or fill only the empty fields of the existing one."""
    row = conn.execute("SELECT * FROM leads WHERE domain=?", (domain,)).fetchone()
    created = row is None
    if created:
        vals = {k: fields.get(k) for k in _FILLABLE}
        cur = conn.execute(
            "INSERT INTO leads(domain,name,website,country,city,industry,description,address,status,first_seen)"
            " VALUES(?,?,?,?,?,?,?,?,'new',?)",
            (domain, vals["name"], vals["website"], vals["country"], vals["city"],
             vals["industry"], vals["description"], vals["address"], now()))
        lead_id = cur.lastrowid
    else:
        lead_id = row["id"]
        for k in _FILLABLE:
            if fields.get(k) and not row[k]:
                conn.execute(f"UPDATE leads SET {k}=? WHERE id=?", (fields[k], lead_id))
    if source_name:
        conn.execute("INSERT OR IGNORE INTO sources(lead_id,source_name,source_ref,found_at) VALUES(?,?,?,?)",
                     (lead_id, source_name, source_ref or "", now()))
    conn.commit()
    return lead_id, created


def add_contact(conn, lead_id, type_, value, source_url, source=None, lead_domain=None):
    role = prio = None
    if type_ == "email":
        from .roles import classify_role
        if lead_domain is None:
            r = conn.execute("SELECT domain FROM leads WHERE id=?", (lead_id,)).fetchone()
            lead_domain = r["domain"] if r else None
        role, prio = classify_role(value, lead_domain=lead_domain)
    conn.execute("INSERT OR IGNORE INTO contacts(lead_id,type,value,source_url,source,found_at,role,priority) "
                 "VALUES(?,?,?,?,?,?,?,?)", (lead_id, type_, value, source_url, source, now(), role, prio))


def add_social(conn, lead_id, platform, handle, url, source, source_url=None):
    conn.execute("INSERT OR IGNORE INTO socials(lead_id,platform,handle,url,source,source_url) VALUES(?,?,?,?,?,?)",
                 (lead_id, platform, handle, url, source, source_url))


def log_crawl(conn, lead_id, url, status_code, error):
    conn.execute("INSERT INTO crawl_log(lead_id,url,status_code,error,fetched_at) VALUES(?,?,?,?,?)",
                 (lead_id, url, status_code, (error or None), now()))


def update_lead(conn, lead_id, **fields):
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    conn.execute(f"UPDATE leads SET {cols} WHERE id=?", (*fields.values(), lead_id))


def fill_name(conn, lead_id, name):
    conn.execute("UPDATE leads SET name=? WHERE id=? AND (name IS NULL OR name='')", (name, lead_id))


def upsert_ig_profile(conn, username, **f):
    row = conn.execute("SELECT id FROM instagram_profiles WHERE username=?", (username,)).fetchone()
    f["last_checked_at"] = now()
    if row:
        update = ", ".join(f"{k}=?" for k in f)
        conn.execute(f"UPDATE instagram_profiles SET {update} WHERE id=?", (*f.values(), row["id"]))
    else:
        cols = ", ".join(["username", *f])
        conn.execute(f"INSERT INTO instagram_profiles({cols}) VALUES({','.join('?' * (len(f) + 1))})",
                     (username, *f.values()))
    conn.commit()


# ---------- reads ----------
def leads_to_crawl(conn, limit=None):
    q = "SELECT * FROM leads WHERE status='new' AND website IS NOT NULL AND website!='' ORDER BY id"
    if limit:
        q += f" LIMIT {int(limit)}"
    return conn.execute(q).fetchall()


def leads_for_enrich(conn):
    return conn.execute("SELECT * FROM leads ORDER BY id").fetchall()


def lead_facts(conn, lead_id):
    c = {r["type"]: 1 for r in conn.execute("SELECT DISTINCT type FROM contacts WHERE lead_id=?", (lead_id,))}
    s = {r["platform"]: 1 for r in conn.execute("SELECT DISTINCT platform FROM socials WHERE lead_id=?", (lead_id,))}
    ig = conn.execute("SELECT followers FROM instagram_profiles WHERE lead_id=? AND status='ok' LIMIT 1",
                      (lead_id,)).fetchone()
    hot = conn.execute("SELECT hot_lead FROM leads WHERE id=?", (lead_id,)).fetchone()
    inf = conn.execute("SELECT 1 FROM contacts WHERE lead_id=? AND type='email' AND role IN ('collab','partnerships',"
                       "'marketing') UNION SELECT 1 FROM people WHERE lead_id=? AND department='influencer' LIMIT 1",
                       (lead_id, lead_id)).fetchone()
    return {"email": "email" in c, "phone": "phone" in c, "socials": s,
            "followers": ig["followers"] if ig and ig["followers"] else 0,
            "hot": bool(hot and hot["hot_lead"]), "influencer_contact": bool(inf)}


def instagram_handles_pending(conn, limit=None):
    """Instagram handles known from websites/Wikidata/CSV with no instagram_profiles row yet."""
    q = ("SELECT DISTINCT s.handle, s.lead_id FROM socials s WHERE s.platform='instagram' "
         "AND NOT EXISTS (SELECT 1 FROM instagram_profiles p WHERE p.username=s.handle) ORDER BY s.lead_id")
    if limit:
        q += f" LIMIT {int(limit)}"
    return [(r["handle"], r["lead_id"]) for r in conn.execute(q)]


def ig_lead_for_handle(conn, username):
    r = conn.execute("SELECT lead_id FROM socials WHERE platform='instagram' AND handle=? LIMIT 1",
                     (username,)).fetchone()
    return r["lead_id"] if r else None


def lead_by_domain(conn, domain):
    return conn.execute("SELECT * FROM leads WHERE domain=?", (domain,)).fetchone()


def stats(conn):
    one = lambda q: conn.execute(q).fetchone()[0]
    return {
        "total leads": one("SELECT COUNT(*) FROM leads"),
        "with email": one("SELECT COUNT(DISTINCT lead_id) FROM contacts WHERE type='email'"),
        "with phone": one("SELECT COUNT(DISTINCT lead_id) FROM contacts WHERE type='phone'"),
        "with Instagram": one("SELECT COUNT(DISTINCT lead_id) FROM socials WHERE platform='instagram'"),
        "with LinkedIn": one("SELECT COUNT(DISTINCT lead_id) FROM socials WHERE platform='linkedin'"),
        "crawled": one("SELECT COUNT(*) FROM leads WHERE last_crawled_at IS NOT NULL AND status!='failed'"),
        "failed": one("SELECT COUNT(*) FROM leads WHERE status='failed'"),
        "IG profiles checked": one("SELECT COUNT(*) FROM instagram_profiles WHERE status IN ('ok','not_business')"),
    }


SORTS = {"score": "l.score DESC", "name": "l.name COLLATE NOCASE ASC", "date": "l.first_seen DESC",
         "followers": "COALESCE(p.followers,-1) DESC"}


def _where(f):
    w, a = ["1=1"], []
    if f.get("q"):
        w.append("(l.name LIKE ? OR l.domain LIKE ? OR l.description LIKE ? OR p.biography LIKE ?)")
        a += [f"%{f['q']}%"] * 4
    for col in ("country", "industry"):
        if f.get(col):
            w.append(f"l.{col}=?")
            a.append(f[col])
    for key, typ in (("has_email", "email"), ("has_phone", "phone")):
        if f.get(key):
            w.append("EXISTS(SELECT 1 FROM contacts c WHERE c.lead_id=l.id AND c.type=?)")
            a.append(typ)
    if f.get("has_instagram"):
        w.append("EXISTS(SELECT 1 FROM socials s WHERE s.lead_id=l.id AND s.platform='instagram')")
    if f.get("hot"):
        w.append("l.hot_lead=1")
    if f.get("min_score"):
        w.append("l.score>=?")
        a.append(int(f["min_score"]))
    if f.get("min_followers"):
        w.append("COALESCE(p.followers,0)>=?")
        a.append(int(f["min_followers"]))
    return " AND ".join(w), a


def query_leads(conn, f, sort="score", page=1, per_page=50):
    where, args = _where(f)
    base = f"FROM leads l LEFT JOIN instagram_profiles p ON p.id=(SELECT MIN(id) FROM instagram_profiles WHERE lead_id=l.id) WHERE {where}"
    total = conn.execute(f"SELECT COUNT(*) {base}", args).fetchone()[0]
    sel = ("SELECT l.*, p.followers AS followers, p.biography AS ig_bio, "
           "(SELECT group_concat(value || CASE WHEN valid=0 THEN ' (invalid)' WHEN mx_ok=0 THEN ' (no MX)' ELSE '' END, ', ') FROM contacts WHERE lead_id=l.id AND type='email') AS emails, "
           "(SELECT group_concat(value, ', ') FROM contacts WHERE lead_id=l.id AND type='phone') AS phones, "
           "(SELECT handle FROM socials WHERE lead_id=l.id AND platform='instagram' LIMIT 1) AS instagram, "
           "(SELECT url FROM socials WHERE lead_id=l.id AND platform='linkedin' LIMIT 1) AS linkedin ")
    q = f"{sel} {base} ORDER BY {SORTS.get(sort, SORTS['score'])}, l.id"
    if per_page:
        q += f" LIMIT {int(per_page)} OFFSET {(max(page, 1) - 1) * int(per_page)}"
    return conn.execute(q, args).fetchall(), total


def distinct_values(conn, col):
    return [r[0] for r in conn.execute(
        f"SELECT DISTINCT {col} FROM leads WHERE {col} IS NOT NULL AND {col}!='' ORDER BY {col}")]


def lead_detail(conn, lead_id):
    lead = conn.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
    if not lead:
        return None
    g = lambda q: conn.execute(q, (lead_id,)).fetchall()
    return {
        "lead": lead,
        "contacts": g("SELECT * FROM contacts WHERE lead_id=? ORDER BY type, value"),
        "socials": g("SELECT * FROM socials WHERE lead_id=? ORDER BY platform"),
        "sources": g("SELECT * FROM sources WHERE lead_id=?"),
        "crawl_log": g("SELECT * FROM crawl_log WHERE lead_id=? ORDER BY id"),
        "ig": g("SELECT * FROM instagram_profiles WHERE lead_id=?"),
    }


# ---------- email checks / duplicates ----------
def emails_unchecked(conn):
    return conn.execute("SELECT id, value FROM contacts WHERE type='email' AND (valid IS NULL OR mx_ok IS NULL)").fetchall()


def set_email_check(conn, contact_id, valid, mx_ok):
    conn.execute("UPDATE contacts SET valid=?, mx_ok=? WHERE id=?", (valid, mx_ok, contact_id))


def leads_for_dupes(conn):
    return conn.execute("SELECT id, name, city, domain FROM leads WHERE name IS NOT NULL AND name!='' "
                        "AND city IS NOT NULL AND city!=''").fetchall()


def add_possible_duplicate(conn, a, b, score, reason):
    a, b = sorted((a, b))
    cur = conn.execute("INSERT OR IGNORE INTO possible_duplicates(lead_a,lead_b,score,reason,found_at) VALUES(?,?,?,?,?)",
                       (a, b, score, reason, now()))
    return cur.rowcount


def list_possible_duplicates(conn):
    return conn.execute(
        "SELECT d.*, a.name AS a_name, a.domain AS a_domain, b.name AS b_name, b.domain AS b_domain, a.city AS city "
        "FROM possible_duplicates d JOIN leads a ON a.id=d.lead_a JOIN leads b ON b.id=d.lead_b "
        "WHERE d.status='pending' ORDER BY d.score DESC").fetchall()


# ---------- v2: roles, firmographics, people, SMTP verification (all idempotent) ----------
SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS people (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id INTEGER NOT NULL REFERENCES leads(id), name TEXT NOT NULL, title TEXT,
  seniority TEXT, department TEXT, linkedin_url TEXT, email TEXT,
  email_status TEXT DEFAULT 'none', email_confidence INTEGER DEFAULT 0,
  source TEXT, source_url TEXT, found_at TEXT,
  smtp_status TEXT, smtp_code INTEGER, smtp_checked_at TEXT,
  UNIQUE(lead_id, name)
);
CREATE INDEX IF NOT EXISTS idx_people_lead ON people(lead_id);
CREATE TABLE IF NOT EXISTS smtp_domains (
  domain TEXT PRIMARY KEY, status TEXT, mx_host TEXT, checked_at TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS smtp_budget (day TEXT PRIMARY KEY, used INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS lists (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('people','companies')), created_at TEXT
);
CREATE TABLE IF NOT EXISTS list_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT, list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
  item_id INTEGER NOT NULL, added_at TEXT, UNIQUE(list_id, item_id)
);
CREATE TABLE IF NOT EXISTS suppression (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL CHECK(kind IN ('email','domain','phone','person')),
  value TEXT NOT NULL UNIQUE, reason TEXT, added_at TEXT
);
CREATE TABLE IF NOT EXISTS outreach_tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, person_id INTEGER NOT NULL, lead_id INTEGER,
  channel TEXT NOT NULL DEFAULT 'linkedin',
  status TEXT NOT NULL DEFAULT 'todo' CHECK(status IN ('todo','sent','replied','skipped')),
  message TEXT, assigned_to TEXT DEFAULT '', due_at TEXT, sent_at TEXT, notes TEXT, created_at TEXT,
  UNIQUE(person_id, channel)
);
CREATE INDEX IF NOT EXISTS idx_outreach_status ON outreach_tasks(status);
"""
_LEAD_COLS = {"founded_year": "INTEGER", "employees": "INTEGER", "hq_city": "TEXT", "linkedin_company_url": "TEXT",
              "tech": "TEXT", "has_ecommerce": "INTEGER", "platform": "TEXT", "last_enriched_at": "TEXT",
              "people_checked_at": "TEXT", "ai_is_consumer": "INTEGER", "ai_influencer": "INTEGER",
              "ai_fit": "INTEGER", "ai_pitch": "TEXT", "ai_provider": "TEXT", "ai_scored_at": "TEXT",
              "influencer_signals": "TEXT", "hot_lead": "INTEGER", "people_searched_at": "TEXT"}
_CONTACT_COLS = {"role": "TEXT", "priority": "INTEGER", "smtp_status": "TEXT", "smtp_code": "INTEGER",
                 "smtp_checked_at": "TEXT", "verify_source": "TEXT"}


def _add_cols(conn, table, cols):
    have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
    for c, t in cols.items():
        if c not in have:
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {c} {t}")
            except sqlite3.OperationalError:  # another process added it first
                pass


def migrate_v2(conn):
    conn.executescript(SCHEMA_V2)
    _add_cols(conn, "leads", _LEAD_COLS)
    _add_cols(conn, "contacts", _CONTACT_COLS)
    _add_cols(conn, "people", {"verify_source": "TEXT", "persona_score": "INTEGER"})
    backfill_roles(conn)
    backfill_personas(conn)
    backfill_hot(conn)
    conn.commit()


def backfill_roles(conn):
    """Fill missing roles; once per DB, also re-classify every email with its lead's domain (agency role, new
    priorities)."""
    from .roles import classify_role
    q = ("SELECT c.id, c.value, l.domain FROM contacts c JOIN leads l ON l.id=c.lead_id WHERE c.type='email'")
    if get_setting(conn, "roles_v2_done"):
        q += " AND (c.role IS NULL OR c.priority IS NULL)"
    rows = conn.execute(q).fetchall()
    for r in rows:
        role, prio = classify_role(r["value"], lead_domain=r["domain"])
        conn.execute("UPDATE contacts SET role=?, priority=? WHERE id=?", (role, prio, r["id"]))
    conn.execute("INSERT INTO settings(key,value) VALUES('roles_v2_done','1') ON CONFLICT(key) DO NOTHING")
    return len(rows)


def backfill_personas(conn):
    """persona_score for people that have none; titles are re-classified so old 'brand' rows can become 'influencer'."""
    from .people import classify_title, persona_score
    rows = conn.execute("SELECT p.id, p.title, p.seniority, p.department, l.employees FROM people p "
                        "JOIN leads l ON l.id=p.lead_id WHERE p.persona_score IS NULL").fetchall()
    for r in rows:
        dept = r["department"]
        c = classify_title(r["title"]) if r["title"] else None
        if c and c[1] and dept != "founders":
            dept = c[1]
        conn.execute("UPDATE people SET department=?, persona_score=? WHERE id=?",
                     (dept, persona_score(r["seniority"], dept, r["employees"]), r["id"]))
    return len(rows)


def backfill_hot(conn):
    """hot_lead / influencer_signals from the stored tech list, for leads crawled before the signal existed."""
    import json
    from .tech import INFLUENCER_TOOLS
    rows = conn.execute("SELECT id, tech FROM leads WHERE influencer_signals IS NULL AND tech IS NOT NULL "
                        "AND tech!=''").fetchall()
    for r in rows:
        try:
            sig = sorted(t for t in json.loads(r["tech"]) if t in INFLUENCER_TOOLS)
        except (ValueError, TypeError):
            sig = []
        conn.execute("UPDATE leads SET influencer_signals=?, hot_lead=? WHERE id=?",
                     (json.dumps(sig), int(bool(sig)), r["id"]))
    return len(rows)


def best_contacts(conn, lead_id, limit=None):
    from .roles import best_contacts as _bc
    return _bc(conn, lead_id, limit)


def add_person(conn, lead_id, name, title=None, seniority=None, department=None, linkedin_url=None,
               source=None, source_url=None):
    """Insert a person; on conflict (lead_id,name) fill empty fields and keep the stronger title."""
    row = conn.execute("SELECT * FROM people WHERE lead_id=? AND name=? COLLATE NOCASE", (lead_id, name)).fetchone()
    if row is None:
        conn.execute("INSERT INTO people(lead_id,name,title,seniority,department,linkedin_url,source,source_url,found_at,"
                     "persona_score) VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (lead_id, name, title, seniority, department, linkedin_url, source, source_url, now(),
                      _persona(conn, lead_id, seniority, department)))
        return True
    upd = {}
    for k, v in (("title", title), ("seniority", seniority), ("department", department),
                 ("linkedin_url", linkedin_url), ("source_url", source_url)):
        if v and not row[k]:
            upd[k] = v
    if upd:
        conn.execute(f"UPDATE people SET {', '.join(k + '=?' for k in upd)} WHERE id=?", (*upd.values(), row["id"]))
        if "seniority" in upd or "department" in upd:
            conn.execute("UPDATE people SET persona_score=? WHERE id=?",
                         (_persona(conn, lead_id, upd.get("seniority") or row["seniority"],
                                   upd.get("department") or row["department"]), row["id"]))
    return False


def _persona(conn, lead_id, seniority, department):
    from .people import persona_score
    r = conn.execute("SELECT employees FROM leads WHERE id=?", (lead_id,)).fetchone()
    return persona_score(seniority, department, r["employees"] if r else None)


def people_for_lead(conn, lead_id):
    order = "COALESCE(persona_score,0) DESC, CASE seniority WHEN 'founder' THEN 0 WHEN 'c_level' THEN 1 WHEN 'vp' THEN 2 WHEN 'head' THEN 3 WHEN 'manager' THEN 4 ELSE 5 END"
    return conn.execute(f"SELECT * FROM people WHERE lead_id=? ORDER BY {order}, id", (lead_id,)).fetchall()


def stats_extended(conn):
    """People / role / tech counts for `stats` (db.stats() is unchanged for the dashboard)."""
    import json
    one = lambda q: conn.execute(q).fetchone()[0]
    out = {
        "people": one("SELECT COUNT(*) FROM people"),
        "leads with people": one("SELECT COUNT(DISTINCT lead_id) FROM people"),
        "people emails found": one("SELECT COUNT(*) FROM people WHERE email_status='found'"),
        "people emails verified": one("SELECT COUNT(*) FROM people WHERE email_status='verified'"),
        "people emails guessed": one("SELECT COUNT(*) FROM people WHERE email_status IN ('pattern_guess','catch_all_guess')"),
        "leads firmographics": one("SELECT COUNT(*) FROM leads WHERE last_enriched_at IS NOT NULL"),
    }
    roles = conn.execute("SELECT COALESCE(role,'?') r, COUNT(*) n FROM contacts WHERE type='email' GROUP BY r ORDER BY n DESC")
    out["emails by role"] = ", ".join(f"{r['r']}={r['n']}" for r in roles)
    smtp = conn.execute("SELECT COALESCE(smtp_status,'unchecked') s, COUNT(*) n FROM contacts WHERE type='email' GROUP BY s ORDER BY n DESC")
    out["emails by smtp"] = ", ".join(f"{r['s']}={r['n']}" for r in smtp)
    cnt = {}
    for r in conn.execute("SELECT tech FROM leads WHERE tech IS NOT NULL AND tech!=''"):
        try:
            for t in json.loads(r["tech"]):
                cnt[t] = cnt.get(t, 0) + 1
        except ValueError:
            pass
    out["top tech"] = ", ".join(f"{k}={v}" for k, v in sorted(cnt.items(), key=lambda kv: -kv[1])[:15])
    plat = conn.execute("SELECT platform p, COUNT(*) n FROM leads WHERE platform IS NOT NULL GROUP BY p ORDER BY n DESC")
    out["platforms"] = ", ".join(f"{r['p']}={r['n']}" for r in plat)
    return out


def leads_to_recrawl(conn, older_than_days, limit=None):
    q = ("SELECT * FROM leads WHERE website IS NOT NULL AND website!='' AND status!='failed' AND "
         "(last_crawled_at IS NULL OR last_crawled_at < datetime('now', ?)) ORDER BY last_crawled_at, id")
    if limit:
        q += f" LIMIT {int(limit)}"
    return conn.execute(q, (f"-{int(older_than_days)} days",)).fetchall()


def crawled_leads(conn, limit=None):
    """Already-crawled leads, oldest id first (explicit re-crawl, e.g. engine benchmarks)."""
    q = "SELECT * FROM leads WHERE status IN ('crawled','enriched') AND website IS NOT NULL AND website!='' ORDER BY id"
    if limit:
        q += f" LIMIT {int(limit)}"
    return conn.execute(q).fetchall()


def failed_leads(conn, limit=None):
    q = "SELECT * FROM leads WHERE status='failed' AND website IS NOT NULL AND website!='' ORDER BY id"
    if limit:
        q += f" LIMIT {int(limit)}"
    return conn.execute(q).fetchall()


def leads_for_company(conn, limit=None):
    q = ("SELECT * FROM leads WHERE website IS NOT NULL AND website!='' AND status!='failed' "
         "AND last_enriched_at IS NULL ORDER BY id")
    if limit:
        q += f" LIMIT {int(limit)}"
    return conn.execute(q).fetchall()


def leads_for_people(conn, limit=None):
    q = ("SELECT * FROM leads WHERE website IS NOT NULL AND website!='' AND status!='failed' "
         "AND people_checked_at IS NULL ORDER BY id")
    if limit:
        q += f" LIMIT {int(limit)}"
    return conn.execute(q).fetchall()
