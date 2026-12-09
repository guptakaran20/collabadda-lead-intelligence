"""Creators database for the influencer-agency side of CollabAdda.

Stats come only from OFFICIAL APIs: YouTube Data API v3 (env YOUTUBE_API_KEY, quota tracked per day) and the Instagram
Graph API Business Discovery endpoint (env IG_USER_ID + IG_ACCESS_TOKEN, same client code as sources/instagram.py).
No scraping of instagram.com / youtube.com. All HTTP goes through an injectable `http(url, params) -> response`
callable so tests never touch the network."""
import csv
import io
import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from . import db
from .sources import instagram as ig

PLATFORMS = ("instagram", "youtube", "other")
STATUSES = ("prospect", "active", "blacklisted")
TIERS = ("nano", "micro", "mid", "macro", "mega")
GENDERS = ("female", "male", "other")
MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_IMPORT_ROWS = 20000

YT_API = "https://www.googleapis.com/youtube/v3"
YT_DEFAULT_CAP = 8000   # of the 10,000 free units per day
YT_MAX_CAP = 10000
YT_RECENT_VIDEOS = 10
IG_RECENT_MEDIA = 12
IG_DEFAULT_CAP = 200

SCHEMA = """
CREATE TABLE IF NOT EXISTS creators (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  primary_platform TEXT NOT NULL DEFAULT 'instagram' CHECK(primary_platform IN ('instagram','youtube','other')),
  instagram_handle TEXT, youtube_channel_id TEXT, youtube_handle TEXT,
  followers_ig INTEGER, followers_yt INTEGER,
  avg_views INTEGER, avg_likes INTEGER, avg_comments INTEGER, engagement_rate REAL,
  niche TEXT, city TEXT, languages TEXT, gender TEXT,
  followers INTEGER, tier TEXT,
  email TEXT, phone TEXT, whatsapp_opt_in INTEGER NOT NULL DEFAULT 0,
  rate_reel INTEGER, rate_story INTEGER, rate_post INTEGER, rate_video INTEGER,
  notes TEXT, tags TEXT,
  status TEXT NOT NULL DEFAULT 'prospect' CHECK(status IN ('prospect','active','blacklisted')),
  source TEXT, source_url TEXT, stats_updated_at TEXT, created_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_creators_ig ON creators(instagram_handle) WHERE instagram_handle IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_creators_yt ON creators(youtube_channel_id) WHERE youtube_channel_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_creators_tier ON creators(tier);
CREATE INDEX IF NOT EXISTS idx_creators_status ON creators(status);
"""

# columns a caller may set (id / derived / timestamps excluded)
INT_COLS = ("followers_ig", "followers_yt", "avg_views", "avg_likes", "avg_comments",
            "rate_reel", "rate_story", "rate_post", "rate_video")
TEXT_COLS = ("name", "primary_platform", "instagram_handle", "youtube_channel_id", "youtube_handle", "niche", "city",
             "languages", "gender", "email", "phone", "notes", "tags", "status", "source", "source_url")
EDITABLE = TEXT_COLS + INT_COLS + ("engagement_rate", "whatsapp_opt_in", "stats_updated_at")

# typical engagement-rate band (% of followers) per tier; used for colouring and fraud hints
ER_NORMS = {"nano": (4.0, 8.0), "micro": (2.5, 5.0), "mid": (1.5, 3.5), "macro": (1.0, 2.5), "mega": (0.5, 2.0)}


class CreatorError(ValueError):
    pass


class Duplicate(CreatorError):
    def __init__(self, creator_id, msg):
        super().__init__(msg)
        self.creator_id = creator_id


class ApiNotConfigured(Exception):
    pass


class QuotaExceeded(Exception):
    pass


def ensure_schema(conn):
    conn.executescript(SCHEMA)


# ------------------------------------------------------------------ parsing helpers
def tier_for(followers):
    if followers is None:
        return None
    f = int(followers)
    return "nano" if f < 10_000 else "micro" if f < 100_000 else "mid" if f < 500_000 \
        else "macro" if f < 1_000_000 else "mega"


_NUM = re.compile(r"^\s*(?:₹|rs\.?|inr)?\s*([0-9][0-9,]*\.?[0-9]*|\.[0-9]+)\s*([kKmMlL]|lakh|lac|cr|crore)?\s*\+?\s*$", re.I)
_MULT = {"k": 1e3, "m": 1e6, "l": 1e5, "lakh": 1e5, "lac": 1e5, "cr": 1e7, "crore": 1e7}


def parse_int(v):
    """'12,500' / '85.4K' / '1.2M' / '2 lakh' / 12500.0 -> int; blanks and junk -> None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v) if v == v and v >= 0 else None
    m = _NUM.match(str(v))
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    n *= _MULT.get((m.group(2) or "").lower(), 1)
    return int(round(n))


def parse_float(v):
    if v is None or isinstance(v, bool) or v == "":
        return None
    try:
        return float(str(v).replace("%", "").replace(",", "").strip())
    except ValueError:
        return None


def parse_bool(v):
    if isinstance(v, str):
        return 1 if v.strip().lower() in ("1", "true", "yes", "y", "opt-in", "opted in", "ok") else 0
    return 1 if v else 0


_HANDLE = re.compile(r"[a-z0-9._]{1,30}")


def norm_ig_handle(v):
    if not v or not isinstance(v, str):
        return None
    s = v.strip()
    if "instagram.com" in s.lower() or s.lower().startswith("http"):
        seg = [x for x in urlsplit(s if "://" in s else "https://" + s).path.split("/") if x]
        s = seg[0] if seg else ""
    s = s.lstrip("@").strip().lower()
    return s if _HANDLE.fullmatch(s) else None


_CHANNEL_ID = re.compile(r"UC[0-9A-Za-z_-]{22}")


def norm_yt(v):
    """-> (channel_id|None, handle|None) from an id, @handle or youtube.com URL."""
    if not v or not isinstance(v, str):
        return None, None
    s = v.strip()
    if "youtube.com" in s.lower() or s.lower().startswith("http"):
        seg = [x for x in urlsplit(s if "://" in s else "https://" + s).path.split("/") if x]
        if seg and seg[0] == "channel" and len(seg) > 1:
            s = seg[1]
        elif seg and seg[0].startswith("@"):
            s = seg[0]
        else:
            return None, None
    if _CHANNEL_ID.fullmatch(s):
        return s, None
    h = s.lstrip("@").strip()
    return (None, "@" + h) if re.fullmatch(r"[A-Za-z0-9._-]{3,60}", h) else (None, None)


def norm_tags(v):
    if isinstance(v, (list, tuple)):
        v = ",".join(str(x) for x in v)
    if not v or not isinstance(v, str):
        return None
    out = []
    for t in re.split(r"[,;|/]+", v.lower()):
        t = re.sub(r"\s+", " ", t).strip()
        if t and t not in out:
            out.append(t)
    return ",".join(out) or None


def _clean_text(v, n=500):
    if v is None:
        return None
    s = str(v).strip()
    return s[:n] or None


def primary_followers(d):
    ig_f, yt_f = d.get("followers_ig"), d.get("followers_yt")
    pp = d.get("primary_platform")
    if pp == "instagram" and ig_f is not None:
        return ig_f
    if pp == "youtube" and yt_f is not None:
        return yt_f
    vals = [x for x in (ig_f, yt_f) if x is not None]
    return max(vals) if vals else None


def compute_er(followers, avg_likes, avg_comments, avg_views=None, platform="instagram"):
    """ER %: Instagram = (likes+comments)/followers; YouTube = (likes+comments)/views (the usual per-view measure)."""
    eng = (avg_likes or 0) + (avg_comments or 0)
    if avg_likes is None and avg_comments is None:
        return None
    base = avg_views if platform == "youtube" else followers
    if not base:
        return None
    return round(100.0 * eng / base, 2)


def clean_input(raw):
    """Normalise a loose dict (API body / CSV row) into column values. Only keys present in `raw` are returned."""
    out = {}
    g = raw.get
    if "name" in raw:
        out["name"] = _clean_text(g("name"), 120)
    if "primary_platform" in raw:
        p = (g("primary_platform") or "").strip().lower() if isinstance(g("primary_platform"), str) else ""
        out["primary_platform"] = {"ig": "instagram", "yt": "youtube"}.get(p, p) or None
        if out["primary_platform"] not in PLATFORMS:
            raise CreatorError("primary_platform must be instagram, youtube or other")
    if "instagram_handle" in raw:
        out["instagram_handle"] = norm_ig_handle(g("instagram_handle"))
        if g("instagram_handle") and not out["instagram_handle"]:
            raise CreatorError("Invalid Instagram handle")
    if "youtube_channel_id" in raw or "youtube_handle" in raw:
        cid, h = norm_yt(g("youtube_channel_id") or "")
        cid2, h2 = norm_yt(g("youtube_handle") or "")
        if "youtube_channel_id" in raw or cid or cid2:
            out["youtube_channel_id"] = cid or cid2
        if "youtube_handle" in raw or h or h2:
            out["youtube_handle"] = h or h2
        if (g("youtube_channel_id") or g("youtube_handle")) and not (cid or cid2 or h or h2):
            raise CreatorError("Invalid YouTube channel id / handle")
    for c in INT_COLS:
        if c in raw:
            out[c] = parse_int(g(c))
    if "engagement_rate" in raw:
        out["engagement_rate"] = parse_float(g("engagement_rate"))
    if "whatsapp_opt_in" in raw:
        out["whatsapp_opt_in"] = parse_bool(g("whatsapp_opt_in"))
    for c in ("niche", "tags"):
        if c in raw:
            out[c] = norm_tags(g(c))
    if "languages" in raw:
        out["languages"] = norm_tags(g("languages"))
    if "gender" in raw:
        gv = (_clean_text(g("gender"), 20) or "").lower()
        gv = {"f": "female", "woman": "female", "m": "male", "man": "male"}.get(gv, gv)
        out["gender"] = gv if gv in GENDERS else None
    if "status" in raw:
        sv = (_clean_text(g("status"), 20) or "prospect").lower()
        if sv not in STATUSES:
            raise CreatorError("status must be prospect, active or blacklisted")
        out["status"] = sv
    if "email" in raw:
        e = (_clean_text(g("email"), 200) or "").lower()
        out["email"] = e if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e) else None
    if "phone" in raw:
        p = re.sub(r"[^0-9+]", "", str(g("phone") or ""))
        out["phone"] = p[:16] if len(re.sub(r"\D", "", p)) >= 7 else None
    for c in ("city", "source"):
        if c in raw:
            out[c] = _clean_text(g(c), 80)
    for c in ("notes",):
        if c in raw:
            out[c] = _clean_text(g(c), 2000)
    if "source_url" in raw:
        u = _clean_text(g("source_url"), 500)
        out["source_url"] = u if u and u.lower().startswith(("http://", "https://")) else None
    if "stats_updated_at" in raw:
        out["stats_updated_at"] = _clean_text(g("stats_updated_at"), 40)
    return out


# ------------------------------------------------------------------ quality hints
def quality_flags(c, now=None):
    """Local, explainable hints. `c` is a dict/row with creator columns."""
    c = dict(c)
    flags = []
    fol = c.get("followers") if c.get("followers") is not None else primary_followers(c)
    tier = c.get("tier") or tier_for(fol)
    er = c.get("engagement_rate")
    if er is not None and tier in ER_NORMS:
        lo, hi = ER_NORMS[tier]
        if er < lo * 0.4:
            flags.append("low_engagement")
        elif er > hi * 2.5:
            flags.append("engagement_unusually_high")
    views = c.get("avg_views")
    if fol and views is not None and fol >= 10_000:
        ratio = views / fol
        if ratio < 0.02:
            flags.append("views_far_below_followers")
        elif ratio > 3:
            flags.append("views_far_above_followers")
    if fol is not None and fol >= 5_000 and er is None and not c.get("stats_updated_at"):
        flags.append("no_stats")
    if not c.get("email") and not c.get("phone"):
        flags.append("no_contact")
    if all(c.get(k) is None for k in ("rate_reel", "rate_story", "rate_post", "rate_video")):
        flags.append("no_rates")
    ts = c.get("stats_updated_at")
    if ts:
        try:
            age = (now or datetime.now(timezone.utc)) - datetime.fromisoformat(ts.replace("Z", "+00:00"))
            if age.days > 90:
                flags.append("stale_stats")
        except (ValueError, TypeError):
            pass
    return flags


def cpv_estimate(c):
    rate, views = c.get("rate_reel"), c.get("avg_views")
    return round(rate / views, 3) if rate and views else None


def public_row(r):
    d = dict(r)
    d["whatsapp_opt_in"] = bool(d.get("whatsapp_opt_in"))
    d["quality_flags"] = quality_flags(d)
    d["cpv_estimate"] = cpv_estimate(d)
    return d


# ------------------------------------------------------------------ CRUD
def _derive(d):
    d["followers"] = primary_followers(d)
    d["tier"] = tier_for(d["followers"])
    if d.get("engagement_rate") is None and d.get("followers"):
        er = compute_er(d["followers"], d.get("avg_likes"), d.get("avg_comments"), d.get("avg_views"),
                        d.get("primary_platform") or "instagram")
        if er is not None:
            d["engagement_rate"] = er
    return d


def find_existing(conn, d):
    for col in ("instagram_handle", "youtube_channel_id"):
        if d.get(col):
            r = conn.execute(f"SELECT id FROM creators WHERE {col}=?", (d[col],)).fetchone()
            if r:
                return r["id"]
    if d.get("youtube_handle"):
        r = conn.execute("SELECT id FROM creators WHERE lower(youtube_handle)=lower(?)", (d["youtube_handle"],)).fetchone()
        if r:
            return r["id"]
    return None


def get(conn, creator_id):
    ensure_schema(conn)
    r = conn.execute("SELECT * FROM creators WHERE id=?", (creator_id,)).fetchone()
    return public_row(r) if r else None


def create(conn, raw, source=None):
    ensure_schema(conn)
    d = clean_input(raw)
    if not d.get("name"):
        d["name"] = d.get("instagram_handle") or d.get("youtube_handle") or d.get("youtube_channel_id")
    if not d.get("name"):
        raise CreatorError("name or a handle is required")
    d.setdefault("primary_platform", "youtube" if (d.get("youtube_channel_id") or d.get("youtube_handle"))
                 and not d.get("instagram_handle") else "instagram" if d.get("instagram_handle") else "other")
    d.setdefault("status", "prospect")
    if source and not d.get("source"):
        d["source"] = source
    dup = find_existing(conn, d)
    if dup:
        raise Duplicate(dup, "A creator with this Instagram handle / YouTube channel already exists")
    _derive(d)
    d["created_at"] = db.now()
    cols = list(d)
    cur = conn.execute(f"INSERT INTO creators({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                       [d[c] for c in cols])
    conn.commit()
    return cur.lastrowid


def update(conn, creator_id, raw):
    ensure_schema(conn)
    cur_row = conn.execute("SELECT * FROM creators WHERE id=?", (creator_id,)).fetchone()
    if not cur_row:
        return None
    d = {k: v for k, v in clean_input({k: v for k, v in raw.items() if k in EDITABLE}).items()}
    if "name" in d and not d["name"]:
        raise CreatorError("name cannot be empty")
    merged = {**dict(cur_row), **d}
    for col in ("instagram_handle", "youtube_channel_id"):
        if merged.get(col):
            o = conn.execute(f"SELECT id FROM creators WHERE {col}=? AND id<>?", (merged[col], creator_id)).fetchone()
            if o:
                raise Duplicate(o["id"], f"Another creator already uses this {col.replace('_', ' ')}")
    # recompute the derived columns when inputs changed
    if "engagement_rate" not in raw and any(k in d for k in ("avg_likes", "avg_comments", "avg_views", "followers_ig", "followers_yt")):
        merged["engagement_rate"] = None
    _derive(merged)
    sets = {k: merged[k] for k in set(d) | {"followers", "tier", "engagement_rate"}}
    conn.execute(f"UPDATE creators SET {','.join(f'{k}=?' for k in sets)} WHERE id=?", [*sets.values(), creator_id])
    conn.commit()
    return get(conn, creator_id)


def delete(conn, creator_id):
    ensure_schema(conn)
    try:
        conn.execute("DELETE FROM campaign_creators WHERE creator_id=?", (creator_id,))
    except Exception:  # noqa: BLE001 - campaigns table may not exist yet
        pass
    n = conn.execute("DELETE FROM creators WHERE id=?", (creator_id,)).rowcount
    conn.commit()
    return n


def merge_into(conn, creator_id, d):
    """Fill blanks of an existing creator from `d`; never overwrite a value that is already set."""
    row = conn.execute("SELECT * FROM creators WHERE id=?", (creator_id,)).fetchone()
    cur = dict(row)
    changes = {k: v for k, v in d.items() if v is not None and cur.get(k) in (None, "") and k != "name"}
    for tcol in ("niche", "tags", "languages"):  # tag lists are unioned
        if d.get(tcol):
            union = norm_tags((cur.get(tcol) or "") + "," + d[tcol])
            if union != cur.get(tcol):
                changes[tcol] = union
    if not changes:
        return False
    merged = _derive({**cur, **changes})
    changes.update(followers=merged["followers"], tier=merged["tier"], engagement_rate=merged["engagement_rate"])
    conn.execute(f"UPDATE creators SET {','.join(f'{k}=?' for k in changes)} WHERE id=?", [*changes.values(), creator_id])
    return True


# ------------------------------------------------------------------ CSV import / export
HEADER_ALIASES = {
    "name": ("name", "creator", "creator name", "full name", "influencer", "influencer name", "channel name"),
    "instagram_handle": ("instagram", "instagram handle", "ig", "ig handle", "insta", "instagram id", "instagram url",
                         "instagram link", "handle", "username"),
    "youtube_channel_id": ("youtube channel id", "channel id", "yt channel id", "youtube id"),
    "youtube_handle": ("youtube", "youtube handle", "yt", "yt handle", "youtube url", "youtube link", "channel", "channel url"),
    "primary_platform": ("platform", "primary platform", "main platform"),
    "followers_ig": ("followers", "ig followers", "instagram followers", "followers ig", "followers_ig"),
    "followers_yt": ("subscribers", "yt subscribers", "youtube subscribers", "yt followers", "followers yt", "followers_yt"),
    "avg_views": ("avg views", "average views", "avg_views", "views"),
    "avg_likes": ("avg likes", "average likes", "avg_likes", "likes"),
    "avg_comments": ("avg comments", "average comments", "avg_comments", "comments"),
    "engagement_rate": ("er", "er %", "engagement", "engagement rate", "engagement_rate", "eng rate"),
    "niche": ("niche", "category", "categories", "vertical", "content type"),
    "city": ("city", "location", "base city"),
    "languages": ("language", "languages", "lang"),
    "gender": ("gender", "sex"),
    "email": ("email", "e-mail", "email id", "mail", "business email"),
    "phone": ("phone", "mobile", "whatsapp", "contact", "contact number", "phone number", "mobile number"),
    "whatsapp_opt_in": ("whatsapp opt in", "whatsapp_opt_in", "wa opt in", "opt in", "opt-in"),
    "rate_reel": ("rate reel", "reel rate", "reel", "reel price", "rate_reel", "reel fee"),
    "rate_story": ("rate story", "story rate", "story", "story price", "rate_story"),
    "rate_post": ("rate post", "post rate", "post", "static post rate", "rate_post"),
    "rate_video": ("rate video", "video rate", "youtube rate", "integration rate", "rate_video", "yt rate"),
    "notes": ("notes", "remarks", "comment"),
    "tags": ("tags", "labels"),
    "status": ("status",),
    "source": ("source",),
    "source_url": ("source url", "source_url", "profile url", "url", "link"),
}
_ALIAS_INDEX = {}
for _col, _names in HEADER_ALIASES.items():
    for _n in _names:
        _ALIAS_INDEX.setdefault(_n, _col)
    _ALIAS_INDEX.setdefault(_col, _col)


def _hkey(h):
    return re.sub(r"[\s_\-]+", " ", (h or "").strip().lower().lstrip("﻿"))


def map_headers(headers):
    """-> {csv header: column}; first header claiming a column wins, so extra duplicates are ignored."""
    used, out = set(), {}
    for h in headers:
        col = _ALIAS_INDEX.get(_hkey(h)) or _ALIAS_INDEX.get(_hkey(h).replace(" ", "_"))
        if col and col not in used:
            out[h] = col
            used.add(col)
    return out


def check_upload_bytes(raw):
    """Same hardening as /api/seeds/upload: size cap, no NULs, UTF-8 only. Returns decoded text."""
    if len(raw) > MAX_IMPORT_BYTES:
        raise CreatorError("File too large (max 5 MB)")
    if b"\x00" in raw:
        raise CreatorError("File must be plain text")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CreatorError("File must be UTF-8 text")


def import_csv(conn, text, source="csv import"):
    """Create or merge creators from CSV text. Existing creators (same IG handle / YT channel) get blanks filled."""
    ensure_schema(conn)
    try:
        sample = text[:4096]
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t") if sample.strip() else csv.excel
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    try:
        headers = next(reader)
    except StopIteration:
        raise CreatorError("The file is empty")
    mapping = map_headers(headers)
    if not mapping:
        raise CreatorError("No recognised columns. Expected headers such as name, instagram, followers, niche, city, email")
    if not ({"name", "instagram_handle", "youtube_handle", "youtube_channel_id"} & set(mapping.values())):
        raise CreatorError("Need at least a name, instagram or youtube column")
    res = {"created": 0, "merged": 0, "skipped": 0, "errors": [], "columns": {h: c for h, c in mapping.items()},
           "ignored_columns": [h for h in headers if h not in mapping]}
    for n, row in enumerate(reader, start=2):
        if n - 1 > MAX_IMPORT_ROWS:
            res["errors"].append(f"Stopped after {MAX_IMPORT_ROWS} rows")
            break
        if not any((x or "").strip() for x in row):
            continue
        raw = {col: row[i] for i, h in enumerate(headers) if h in mapping and i < len(row)
               for col in [mapping[h]] if (row[i] or "").strip()}
        # a single "followers" column feeds the platform the row is mainly about
        try:
            d = clean_input(raw)
            if not d.get("name") and not (d.get("instagram_handle") or d.get("youtube_handle") or d.get("youtube_channel_id")):
                res["skipped"] += 1
                continue
            if raw.get("followers_ig") is not None and not d.get("instagram_handle") \
                    and (d.get("youtube_handle") or d.get("youtube_channel_id")) and "followers_yt" not in d \
                    and "followers" in {_hkey(h) for h in headers}:
                d["followers_yt"], d["followers_ig"] = d.get("followers_ig"), None
            if not d.get("name"):
                d["name"] = d.get("instagram_handle") or d.get("youtube_handle") or d.get("youtube_channel_id")
            d.setdefault("source", source)
            dup = find_existing(conn, d)
            if dup:
                if merge_into(conn, dup, d):
                    res["merged"] += 1
                else:
                    res["skipped"] += 1
                continue
            d.setdefault("primary_platform", "instagram" if d.get("instagram_handle") else
                         "youtube" if d.get("youtube_handle") or d.get("youtube_channel_id") else "other")
            d.setdefault("status", "prospect")
            _derive(d)
            d["created_at"] = db.now()
            cols = list(d)
            conn.execute(f"INSERT INTO creators({','.join(cols)}) VALUES({','.join('?' * len(cols))})", [d[c] for c in cols])
            res["created"] += 1
        except (CreatorError, ValueError) as e:
            res["errors"].append(f"Row {n}: {e}")
    conn.commit()
    res["errors"] = res["errors"][:50]
    return res


EXPORT_COLS = ["id", "name", "primary_platform", "instagram_handle", "youtube_channel_id", "youtube_handle",
               "followers_ig", "followers_yt", "tier", "avg_views", "avg_likes", "avg_comments", "engagement_rate",
               "niche", "city", "languages", "gender", "email", "phone", "whatsapp_opt_in", "rate_reel", "rate_story",
               "rate_post", "rate_video", "status", "tags", "notes", "source", "source_url", "stats_updated_at"]


def export_csv(conn, rows=None):
    ensure_schema(conn)
    if rows is None:
        rows = conn.execute("SELECT * FROM creators ORDER BY id").fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(EXPORT_COLS)
    for r in rows:
        r = dict(r)
        w.writerow([db.csv_cell(r.get(c)) for c in EXPORT_COLS])
    return buf.getvalue()


# ------------------------------------------------------------------ search
SORTS = {
    "followers": "COALESCE(followers,0)", "er": "COALESCE(engagement_rate,-1)", "name": "name COLLATE NOCASE",
    "rate": "COALESCE(rate_reel, rate_video, rate_post, rate_story, 1e18)",
    "cpv": "CASE WHEN avg_views>0 AND rate_reel>0 THEN rate_reel*1.0/avg_views ELSE 1e18 END",
    "recent": "id", "views": "COALESCE(avg_views,0)",
}
_RATE = "COALESCE(rate_reel, rate_video, rate_post, rate_story)"


def _split(v):
    return [x.strip().lower() for x in re.split(r"[,;|]", v or "") if x.strip()]


def _where(p):
    w, a = [], []
    q = (p.get("q") or "").strip().lower()
    if q:
        like = f"%{q.replace('%', '').replace('_', ' ')}%"
        w.append("(lower(name) LIKE ? OR lower(COALESCE(instagram_handle,'')) LIKE ? OR lower(COALESCE(youtube_handle,'')) LIKE ? "
                 "OR lower(COALESCE(niche,'')) LIKE ? OR lower(COALESCE(tags,'')) LIKE ? OR lower(COALESCE(city,'')) LIKE ?)")
        a += [like] * 6
    if p.get("platform") in PLATFORMS:
        w.append("primary_platform=?")
        a.append(p["platform"])
    niches = _split(p.get("niche"))
    if niches:
        w.append("(" + " OR ".join("(',' || replace(lower(COALESCE(niche,'')), ' ', '') || ',') LIKE ?" for _ in niches) + ")")
        a += [f"%,{n.replace(' ', '')},%" for n in niches]
    tiers = [t for t in _split(p.get("tier")) if t in TIERS]
    if tiers:
        w.append(f"tier IN ({','.join('?' * len(tiers))})")
        a += tiers
    if p.get("city"):
        w.append("lower(COALESCE(city,'')) = ?")
        a.append(str(p["city"]).strip().lower())
    langs = _split(p.get("language"))
    if langs:
        w.append("(" + " OR ".join("(',' || replace(lower(COALESCE(languages,'')), ' ', '') || ',') LIKE ?" for _ in langs) + ")")
        a += [f"%,{x.replace(' ', '')},%" for x in langs]
    for key, op, col in (("min_followers", ">=", "followers"), ("max_followers", "<=", "followers"),
                         ("min_er", ">=", "engagement_rate"), ("max_rate", "<=", _RATE)):
        v = parse_float(p.get(key)) if key in ("min_er",) else parse_int(p.get(key))
        if v is not None:
            w.append(f"{col} {op} ?")
            a.append(v)
    sts = [s for s in _split(p.get("status")) if s in STATUSES]
    if sts:
        w.append(f"status IN ({','.join('?' * len(sts))})")
        a += sts
    return (" WHERE " + " AND ".join(w)) if w else "", a


def search(conn, p):
    ensure_schema(conn)
    where, args = _where(p)
    sort = p.get("sort") if p.get("sort") in SORTS else "followers"
    desc = str(p.get("order") or ("asc" if sort in ("name", "rate", "cpv") else "desc")).lower() != "asc"
    page = max(parse_int(p.get("page")) or 1, 1)
    size = min(max(parse_int(p.get("per_page")) or 25, 1), 200)
    total = conn.execute(f"SELECT COUNT(*) FROM creators{where}", args).fetchone()[0]
    rows = conn.execute(f"SELECT * FROM creators{where} ORDER BY {SORTS[sort]} {'DESC' if desc else 'ASC'}, id DESC "
                        f"LIMIT {size} OFFSET {(page - 1) * size}", args).fetchall()
    return {"rows": [public_row(r) for r in rows], "total": total, "page": page, "per_page": size,
            "pages": max(1, -(-total // size)), "facets": facets(conn)}


def facets(conn):
    ensure_schema(conn)
    niches, langs = {}, {}
    for r in conn.execute("SELECT niche, languages FROM creators"):
        for t in _split(r["niche"]):
            niches[t] = niches.get(t, 0) + 1
        for t in _split(r["languages"]):
            langs[t] = langs.get(t, 0) + 1
    cnt = lambda col: {r[0]: r[1] for r in conn.execute(
        f"SELECT {col}, COUNT(*) FROM creators WHERE {col} IS NOT NULL AND {col}<>'' GROUP BY 1 ORDER BY 2 DESC")}
    return {"niches": niches, "languages": langs, "cities": cnt("city"), "tiers": cnt("tier"),
            "platforms": cnt("primary_platform"), "statuses": cnt("status")}


# ------------------------------------------------------------------ API quota
def _today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _env_cap(env, key, default, hi):
    try:
        return max(1, min(hi, int((env or os.environ).get(key, ""))))
    except ValueError:
        return default


class Quota:
    """Per-day counter in the settings table. YouTube: units (default cap 8000 of the 10,000 free)."""

    def __init__(self, conn, name, cap):
        self.conn, self.name, self.cap = conn, name, cap

    @property
    def key(self):
        return f"{self.name}_used:{_today()}"

    def used(self):
        return int(db.get_setting(self.conn, self.key, 0) or 0)

    def remaining(self):
        return max(0, self.cap - self.used())

    def spend(self, n=1):
        if self.used() + n > self.cap:
            raise QuotaExceeded(f"Daily {self.name} cap of {self.cap} reached")
        db.set_setting(self.conn, self.key, self.used() + n)


def yt_quota(conn, env=None):
    return Quota(conn, "youtube_units", _env_cap(env, "YOUTUBE_DAILY_UNIT_CAP", YT_DEFAULT_CAP, YT_MAX_CAP))


def ig_quota(conn, env=None):
    return Quota(conn, "creator_ig_calls", _env_cap(env, "CREATORS_IG_DAILY_CAP", IG_DEFAULT_CAP, 5000))


class Resp:
    """Minimal httpx.Response stand-in (used for transport errors and by tests)."""

    def __init__(self, status_code=0, data=None, headers=None):
        self.status_code, self._data, self.headers = status_code, data if data is not None else {}, headers or {}

    def json(self):
        return self._data


def default_http(url, params):
    try:
        return httpx.get(url, params=params, timeout=30)
    except httpx.HTTPError as e:
        return Resp(0, {"error": {"message": type(e).__name__}})  # never echo the URL: it carries the key


def status(conn, env=None):
    env = os.environ if env is None else env
    yq, iq = yt_quota(conn, env), ig_quota(conn, env)
    return {"youtube": {"configured": bool(env.get("YOUTUBE_API_KEY")), "units_used_today": yq.used(), "units_cap": yq.cap,
                        "env": "YOUTUBE_API_KEY"},
            "instagram": {"configured": bool(env.get("IG_USER_ID") and env.get("IG_ACCESS_TOKEN")),
                          "calls_used_today": iq.used(), "calls_cap": iq.cap, "env": "IG_USER_ID, IG_ACCESS_TOKEN"}}


# ------------------------------------------------------------------ YouTube Data API v3
def _yt_get(http, quota, path, params, key, units=1):
    quota.spend(units)
    r = http(f"{YT_API}/{path}", {**params, "key": key})
    if r.status_code == 200:
        return r.json()
    try:
        err = r.json().get("error", {})
        reason = (err.get("errors") or [{}])[0].get("reason", "")
        msg = str(err.get("message", ""))[:160]
    except (ValueError, AttributeError):
        reason, msg = "", ""
    if reason in ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"):
        raise QuotaExceeded("YouTube reports the daily quota is used up")
    if r.status_code in (400, 401, 403) and reason in ("keyInvalid", "forbidden", "accessNotConfigured", "ipRefererBlocked") \
            or "API key" in msg:
        raise ApiNotConfigured("YouTube rejected YOUTUBE_API_KEY. Check the key and that YouTube Data API v3 is enabled.")
    raise RuntimeError(f"YouTube HTTP {r.status_code}: {ig_mask(msg)}")


def parse_yt_stats(channel_item, videos):
    """channel item + list of video items (statistics) -> creator field dict."""
    st = channel_item.get("statistics") or {}
    out = {}
    if not st.get("hiddenSubscriberCount") and st.get("subscriberCount") is not None:
        out["followers_yt"] = parse_int(st["subscriberCount"])
    views, likes, comments = [], [], []
    for v in videos:
        s = v.get("statistics") or {}
        if s.get("viewCount") is not None:
            views.append(int(s["viewCount"]))
        if s.get("likeCount") is not None:
            likes.append(int(s["likeCount"]))
        if s.get("commentCount") is not None:
            comments.append(int(s["commentCount"]))
    if views:
        out["avg_views"] = round(sum(views) / len(views))
    if likes:
        out["avg_likes"] = round(sum(likes) / len(likes))
    if comments:
        out["avg_comments"] = round(sum(comments) / len(comments))
    return out


def refresh_youtube(conn, creator_id, http=None, env=None):
    """1 unit for channels.list (+1 playlistItems +1 videos.list for recent-video averages). -> field dict applied."""
    env = os.environ if env is None else env
    key = env.get("YOUTUBE_API_KEY")
    if not key:
        raise ApiNotConfigured("Add YOUTUBE_API_KEY to .env to refresh YouTube stats")
    http = http or default_http
    row = conn.execute("SELECT * FROM creators WHERE id=?", (creator_id,)).fetchone()
    if not row:
        raise CreatorError("creator not found")
    q = yt_quota(conn, env)
    if row["youtube_channel_id"]:
        ident = {"id": row["youtube_channel_id"]}
    elif row["youtube_handle"]:
        ident = {"forHandle": row["youtube_handle"]}
    else:
        raise CreatorError("no YouTube channel id / handle on this creator")
    data = _yt_get(http, q, "channels", {"part": "snippet,statistics,contentDetails", **ident}, key)
    items = data.get("items") or []
    if not items:
        raise CreatorError("YouTube channel not found")
    ch = items[0]
    videos = []
    uploads = ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
    if uploads:
        pl = _yt_get(http, q, "playlistItems", {"part": "contentDetails", "playlistId": uploads,
                                                "maxResults": YT_RECENT_VIDEOS}, key)
        ids = [i["contentDetails"]["videoId"] for i in pl.get("items", []) if i.get("contentDetails", {}).get("videoId")]
        if ids:
            videos = _yt_get(http, q, "videos", {"part": "statistics", "id": ",".join(ids)}, key).get("items", [])
    fields = parse_yt_stats(ch, videos)
    fields["youtube_channel_id"] = ch.get("id") or row["youtube_channel_id"]
    if not row["name"] or row["name"] == row["youtube_handle"]:
        fields["name"] = (ch.get("snippet") or {}).get("title") or row["name"]
    fields["_yt_er"] = None
    if row["primary_platform"] == "youtube":
        fields["_yt_er"] = compute_er(None, fields.get("avg_likes"), fields.get("avg_comments"),
                                      fields.get("avg_views"), "youtube")
    return _apply_stats(conn, row, fields)


# ------------------------------------------------------------------ Instagram Business Discovery
IG_FIELDS = (f"username,name,followers_count,media_count,"
             f"media.limit({IG_RECENT_MEDIA}){{like_count,comments_count,media_type,timestamp}}")


def parse_ig_stats(bd):
    out = {}
    if bd.get("followers_count") is not None:
        out["followers_ig"] = parse_int(bd["followers_count"])
    media = (bd.get("media") or {}).get("data") or []
    likes = [m["like_count"] for m in media if isinstance(m.get("like_count"), int)]
    comments = [m["comments_count"] for m in media if isinstance(m.get("comments_count"), int)]
    if likes:
        out["avg_likes"] = round(sum(likes) / len(likes))
    if comments:
        out["avg_comments"] = round(sum(comments) / len(comments))
    return out


def refresh_instagram(conn, creator_id, http=None, env=None):
    env = os.environ if env is None else env
    uid, token = env.get("IG_USER_ID"), env.get("IG_ACCESS_TOKEN")
    if not uid or not token:
        raise ApiNotConfigured("Add IG_USER_ID and IG_ACCESS_TOKEN to .env to refresh Instagram stats")
    http = http or default_http
    row = conn.execute("SELECT * FROM creators WHERE id=?", (creator_id,)).fetchone()
    if not row:
        raise CreatorError("creator not found")
    if not row["instagram_handle"]:
        raise CreatorError("no Instagram handle on this creator")
    ig_quota(conn, env).spend(1)
    r = http(f"{ig.API}/{uid}", {"fields": f"business_discovery.username({row['instagram_handle']}){{{IG_FIELDS}}}",
                                 "access_token": token})
    if r.status_code != 200:
        kind, msg = ig._classify_error(r)  # reuse the existing error classifier
        if kind == "token":
            raise ApiNotConfigured("Instagram rejected IG_ACCESS_TOKEN. Generate a fresh long-lived token.")
        if kind == "rate":
            raise QuotaExceeded("Instagram rate limit reached; try again later")
        if kind == "not_business":
            raise CreatorError("Not a Business/Creator account, so Business Discovery cannot read it")
        raise RuntimeError(ig_mask(msg))
    bd = r.json().get("business_discovery")
    if not bd:
        raise CreatorError("Instagram returned no data for this handle")
    fields = parse_ig_stats(bd)
    if not row["name"] or row["name"] == row["instagram_handle"]:
        fields["name"] = bd.get("name") or row["name"]
    return _apply_stats(conn, row, fields)


def ig_mask(s):
    return re.sub(r"(access_token|key)=[^&\s]+", lambda m: m.group(1) + "=***", str(s))[:200]


def _apply_stats(conn, row, fields):
    yt_er = fields.pop("_yt_er", None)
    cur = dict(row)
    new = {k: v for k, v in fields.items() if v is not None}
    merged = {**cur, **new}
    merged["engagement_rate"] = None
    if cur["primary_platform"] == "youtube":
        merged["engagement_rate"] = yt_er if yt_er is not None else cur.get("engagement_rate")
    _derive(merged)
    if cur["primary_platform"] != "youtube" and merged["engagement_rate"] is None:
        merged["engagement_rate"] = cur.get("engagement_rate")
    new.update(followers=merged["followers"], tier=merged["tier"], engagement_rate=merged["engagement_rate"],
               stats_updated_at=db.now())
    conn.execute(f"UPDATE creators SET {','.join(f'{k}=?' for k in new)} WHERE id=?", [*new.values(), cur["id"]])
    conn.commit()
    return {k: v for k, v in new.items() if k != "stats_updated_at"}


def refresh_stats(conn, ids, http=None, env=None):
    """Refresh each creator on every platform it has a handle for. Stops cleanly on quota / auth problems."""
    ensure_schema(conn)
    env = os.environ if env is None else env
    yt_ok = bool(env.get("YOUTUBE_API_KEY"))
    ig_ok = bool(env.get("IG_USER_ID") and env.get("IG_ACCESS_TOKEN"))
    missing = []
    if not yt_ok:
        missing.append("YOUTUBE_API_KEY")
    if not ig_ok:
        missing.append("IG_USER_ID and IG_ACCESS_TOKEN")
    out = {"configured": yt_ok or ig_ok, "results": [], "updated": 0, "stopped": None}
    if not (yt_ok or ig_ok):
        out["message"] = "Add YOUTUBE_API_KEY (YouTube) and/or IG_USER_ID + IG_ACCESS_TOKEN (Instagram) to .env to refresh stats."
        return out
    if missing:
        out["note"] = "Not configured: add " + " and ".join(missing) + " to .env."
    halted = set()
    for cid in ids:
        row = conn.execute("SELECT * FROM creators WHERE id=?", (cid,)).fetchone()
        if not row:
            out["results"].append({"id": cid, "status": "error", "message": "not found"})
            continue
        res = {"id": cid, "name": row["name"], "status": "skipped", "message": "no handle for a configured platform"}
        for plat, fn, ok, has in (("youtube", refresh_youtube, yt_ok, row["youtube_channel_id"] or row["youtube_handle"]),
                                  ("instagram", refresh_instagram, ig_ok, row["instagram_handle"])):
            if not ok or not has or plat in halted:
                continue
            try:
                res = {"id": cid, "name": row["name"], "status": "ok", "platform": plat,
                       "fields": fn(conn, cid, http=http, env=env)}
                out["updated"] += 1
            except QuotaExceeded as e:
                halted.add(plat)
                out["stopped"] = str(e)
                res = {"id": cid, "name": row["name"], "status": "quota", "platform": plat, "message": str(e)}
            except ApiNotConfigured as e:
                halted.add(plat)
                out["stopped"] = str(e)
                res = {"id": cid, "name": row["name"], "status": "auth", "platform": plat, "message": str(e)}
            except (CreatorError, RuntimeError) as e:
                res = {"id": cid, "name": row["name"], "status": "error", "platform": plat, "message": str(e)}
        out["results"].append(res)
        if halted >= {p for p, o in (("youtube", yt_ok), ("instagram", ig_ok)) if o}:
            break
    return out
