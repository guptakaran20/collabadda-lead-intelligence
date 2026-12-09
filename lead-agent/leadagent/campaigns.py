"""Campaign management for the influencer-agency side: campaigns, the creators attached to them (pipeline stages,
agreed fees, content links, post metrics), a performance report, and AI helpers (suggest creators, draft proposal,
draft outreach). Nothing here sends anything: drafts are returned as text for a human to edit and send."""
import csv
import io
import json
import re
from datetime import date

from . import ai, creators as cr, db

OBJECTIVES = ("awareness", "engagement", "conversions", "ugc")
STATUSES = ("draft", "planning", "outreach", "live", "completed", "cancelled")
STAGES = ("shortlisted", "contacted", "negotiating", "confirmed", "content_submitted", "approved", "live", "paid", "dropped")
COMMITTED = ("confirmed", "content_submitted", "approved", "live", "paid")  # fee is owed from here on
METRIC_COLS = ("views", "likes", "comments", "shares", "saves", "clicks", "conversions")
CC_TEXT = ("deliverables", "content_due", "content_url", "post_url", "paid_at", "notes")
OUTREACH_MAX = 700

SCHEMA = """
CREATE TABLE IF NOT EXISTS campaigns (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  lead_id INTEGER REFERENCES leads(id) ON DELETE SET NULL,
  objective TEXT NOT NULL DEFAULT 'awareness' CHECK(objective IN ('awareness','engagement','conversions','ugc')),
  platforms TEXT, budget INTEGER, start_date TEXT, end_date TEXT,
  status TEXT NOT NULL DEFAULT 'draft'
    CHECK(status IN ('draft','planning','outreach','live','completed','cancelled')),
  brief TEXT, deliverables_template TEXT, target_niches TEXT, target_tiers TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS campaign_creators (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  campaign_id INTEGER NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
  creator_id INTEGER NOT NULL REFERENCES creators(id) ON DELETE CASCADE,
  stage TEXT NOT NULL DEFAULT 'shortlisted'
    CHECK(stage IN ('shortlisted','contacted','negotiating','confirmed','content_submitted','approved','live','paid','dropped')),
  deliverables TEXT, agreed_fee INTEGER, content_due TEXT, content_url TEXT, post_url TEXT,
  views INTEGER, likes INTEGER, comments INTEGER, shares INTEGER, saves INTEGER, clicks INTEGER, conversions INTEGER,
  paid_at TEXT, notes TEXT, added_at TEXT,
  UNIQUE(campaign_id, creator_id)
);
CREATE INDEX IF NOT EXISTS idx_cc_campaign ON campaign_creators(campaign_id);
"""


class CampaignError(ValueError):
    pass


def ensure_schema(conn):
    cr.ensure_schema(conn)
    conn.executescript(SCHEMA)


# ------------------------------------------------------------------ formatting (Indian grouping)
def fmt_inr(v):
    if v is None:
        return "-"
    n = int(round(v))
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return ("-" if n < 0 else "") + "₹" + s


def fmt_compact(v):
    if v is None:
        return "-"
    v = float(v)
    for lim, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(v) >= lim:
            x = round(v / lim, 1)
            return (str(int(x)) if x == int(x) else str(x)) + suf
    return str(int(round(v)))


# ------------------------------------------------------------------ campaigns CRUD
def _date(v, label):
    if v in (None, ""):
        return None
    try:
        return date.fromisoformat(str(v)[:10]).isoformat()
    except ValueError:
        raise CampaignError(f"{label} must be YYYY-MM-DD")


def _tags(v, allowed=None):
    t = cr.norm_tags(v)
    if allowed and t:
        t = ",".join(x for x in t.split(",") if x in allowed) or None
    return t


def clean_campaign(conn, raw):
    out = {}
    if "name" in raw:
        n = (str(raw["name"] or "")).strip()[:140]
        if not n:
            raise CampaignError("name is required")
        out["name"] = n
    if "lead_id" in raw:
        lid = raw["lead_id"]
        if lid in (None, ""):
            out["lead_id"] = None
        else:
            if isinstance(lid, bool) or not isinstance(lid, int) and not str(lid).isdigit():
                raise CampaignError("lead_id must be an integer")
            lid = int(lid)
            if not conn.execute("SELECT 1 FROM leads WHERE id=?", (lid,)).fetchone():
                raise CampaignError("Brand (lead) not found")
            out["lead_id"] = lid
    if "objective" in raw:
        if raw["objective"] not in OBJECTIVES:
            raise CampaignError("objective must be one of " + ", ".join(OBJECTIVES))
        out["objective"] = raw["objective"]
    if "status" in raw:
        if raw["status"] not in STATUSES:
            raise CampaignError("status must be one of " + ", ".join(STATUSES))
        out["status"] = raw["status"]
    if "platforms" in raw:
        out["platforms"] = _tags(raw["platforms"], cr.PLATFORMS)
    if "budget" in raw:
        b = cr.parse_int(raw["budget"])
        if raw["budget"] not in (None, "") and b is None:
            raise CampaignError("budget must be a number of rupees")
        out["budget"] = b
    for k in ("start_date", "end_date"):
        if k in raw:
            out[k] = _date(raw[k], k)
    for k, n in (("brief", 6000), ("deliverables_template", 1000)):
        if k in raw:
            out[k] = (str(raw[k] or "").strip()[:n]) or None
    if "target_niches" in raw:
        out["target_niches"] = _tags(raw["target_niches"])
    if "target_tiers" in raw:
        out["target_tiers"] = _tags(raw["target_tiers"], cr.TIERS)
    s, e = out.get("start_date"), out.get("end_date")
    if s and e and e < s:
        raise CampaignError("end_date is before start_date")
    return out


def create_campaign(conn, raw):
    ensure_schema(conn)
    d = clean_campaign(conn, raw)
    if not d.get("name"):
        raise CampaignError("name is required")
    d["created_at"] = db.now()
    cols = list(d)
    cur = conn.execute(f"INSERT INTO campaigns({','.join(cols)}) VALUES({','.join('?' * len(cols))})", [d[c] for c in cols])
    conn.commit()
    return cur.lastrowid


def update_campaign(conn, cid, raw):
    ensure_schema(conn)
    if not conn.execute("SELECT 1 FROM campaigns WHERE id=?", (cid,)).fetchone():
        return None
    d = clean_campaign(conn, raw)
    cur = conn.execute("SELECT start_date, end_date FROM campaigns WHERE id=?", (cid,)).fetchone()
    s, e = d.get("start_date", cur["start_date"]), d.get("end_date", cur["end_date"])
    if s and e and e < s:
        raise CampaignError("end_date is before start_date")
    if d:
        conn.execute(f"UPDATE campaigns SET {','.join(f'{k}=?' for k in d)} WHERE id=?", [*d.values(), cid])
        conn.commit()
    return get_campaign(conn, cid)


def delete_campaign(conn, cid):
    ensure_schema(conn)
    conn.execute("DELETE FROM campaign_creators WHERE campaign_id=?", (cid,))
    n = conn.execute("DELETE FROM campaigns WHERE id=?", (cid,)).rowcount
    conn.commit()
    return n


def _brand(conn, lead_id):
    if not lead_id:
        return None
    r = conn.execute("SELECT id, name, domain, industry FROM leads WHERE id=?", (lead_id,)).fetchone()
    return dict(r) if r else None


def _stage_counts(conn, cid):
    cnt = {s: 0 for s in STAGES}
    for r in conn.execute("SELECT stage, COUNT(*) n FROM campaign_creators WHERE campaign_id=? GROUP BY 1", (cid,)):
        cnt[r["stage"]] = r["n"]
    return cnt


def committed_spend(conn, cid):
    q = ",".join("?" * len(COMMITTED))
    return conn.execute(f"SELECT COALESCE(SUM(agreed_fee),0) FROM campaign_creators WHERE campaign_id=? AND stage IN ({q})",
                        (cid, *COMMITTED)).fetchone()[0]


def _campaign_dict(conn, r):
    d = dict(r)
    d["brand"] = _brand(conn, d["lead_id"])
    d["stage_counts"] = _stage_counts(conn, d["id"])
    d["creator_count"] = sum(v for k, v in d["stage_counts"].items() if k != "dropped")
    d["spend"] = committed_spend(conn, d["id"])
    d["paid"] = conn.execute("SELECT COALESCE(SUM(agreed_fee),0) FROM campaign_creators WHERE campaign_id=? AND stage='paid'",
                             (d["id"],)).fetchone()[0]
    return d


def get_campaign(conn, cid):
    ensure_schema(conn)
    r = conn.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
    return _campaign_dict(conn, r) if r else None


def list_campaigns(conn, status=None, q=None):
    ensure_schema(conn)
    w, a = [], []
    if status in STATUSES:
        w.append("status=?")
        a.append(status)
    if q:
        w.append("lower(name) LIKE ?")
        a.append(f"%{q.strip().lower()}%")
    rows = conn.execute("SELECT * FROM campaigns" + (" WHERE " + " AND ".join(w) if w else "") + " ORDER BY id DESC", a).fetchall()
    return [_campaign_dict(conn, r) for r in rows]


def search_brands(conn, q, limit=10):
    """Brand picker: leads matching name/domain."""
    like = f"%{(q or '').strip().lower()}%"
    rows = conn.execute("SELECT id, name, domain, industry FROM leads WHERE lower(COALESCE(name,'')) LIKE ? OR domain LIKE ? "
                        "ORDER BY score DESC, id LIMIT ?", (like, like, max(1, min(limit, 30)))).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------ campaign creators
def _cc_rows(conn, cid):
    return conn.execute(
        "SELECT cc.*, c.name AS creator_name, c.instagram_handle, c.youtube_handle, c.youtube_channel_id, "
        "c.primary_platform, c.followers, c.tier, c.engagement_rate, c.niche, c.avg_views, c.rate_reel, c.email, c.phone "
        "FROM campaign_creators cc JOIN creators c ON c.id=cc.creator_id WHERE cc.campaign_id=? ORDER BY cc.id", (cid,)).fetchall()


def list_campaign_creators(conn, cid):
    ensure_schema(conn)
    return [dict(r) for r in _cc_rows(conn, cid)]


def add_creators(conn, cid, creator_ids, stage="shortlisted"):
    ensure_schema(conn)
    if stage not in STAGES:
        raise CampaignError("Unknown stage")
    if not conn.execute("SELECT 1 FROM campaigns WHERE id=?", (cid,)).fetchone():
        raise CampaignError("Campaign not found")
    added = existing = missing = blocked = 0
    for creator_id in dict.fromkeys(creator_ids):
        row = conn.execute("SELECT status FROM creators WHERE id=?", (creator_id,)).fetchone()
        if not row:
            missing += 1
        elif row["status"] == "blacklisted":
            blocked += 1
        elif conn.execute("INSERT OR IGNORE INTO campaign_creators(campaign_id, creator_id, stage, added_at) VALUES(?,?,?,?)",
                          (cid, creator_id, stage, db.now())).rowcount:
            added += 1
        else:
            existing += 1
    conn.commit()
    return {"added": added, "already_in_campaign": existing, "not_found": missing, "blacklisted_skipped": blocked}


def remove_creators(conn, cid, creator_ids):
    ensure_schema(conn)
    n = 0
    for creator_id in creator_ids:
        n += conn.execute("DELETE FROM campaign_creators WHERE campaign_id=? AND creator_id=?", (cid, creator_id)).rowcount
    conn.commit()
    return {"removed": n}


def _url(v):
    v = (str(v).strip() if v is not None else "")
    if not v:
        return None
    if not v.lower().startswith(("http://", "https://")):
        raise CampaignError("Links must start with http:// or https://")
    return v[:500]


def update_campaign_creator(conn, cid, creator_id, raw):
    """Move stage / set deliverables, fee, content links and post metrics. Only keys present are changed."""
    ensure_schema(conn)
    if not conn.execute("SELECT 1 FROM campaign_creators WHERE campaign_id=? AND creator_id=?", (cid, creator_id)).fetchone():
        return None
    d = {}
    if "stage" in raw:
        if raw["stage"] not in STAGES:
            raise CampaignError("stage must be one of " + ", ".join(STAGES))
        d["stage"] = raw["stage"]
    if "agreed_fee" in raw:
        d["agreed_fee"] = cr.parse_int(raw["agreed_fee"])
    for k in METRIC_COLS:
        if k in raw:
            v = cr.parse_int(raw[k])
            if raw[k] not in (None, "") and v is None:
                raise CampaignError(f"{k} must be a number")
            d[k] = v
    for k in CC_TEXT:
        if k in raw:
            if k in ("content_url", "post_url"):
                d[k] = _url(raw[k])
            elif k in ("content_due", "paid_at"):
                d[k] = _date(raw[k], k)
            else:
                d[k] = (str(raw[k] or "").strip()[:2000]) or None
    if d.get("stage") == "paid" and "paid_at" not in d:
        cur = conn.execute("SELECT paid_at FROM campaign_creators WHERE campaign_id=? AND creator_id=?", (cid, creator_id)).fetchone()
        if not cur["paid_at"]:
            d["paid_at"] = date.today().isoformat()
    if d:
        conn.execute(f"UPDATE campaign_creators SET {','.join(f'{k}=?' for k in d)} WHERE campaign_id=? AND creator_id=?",
                     [*d.values(), cid, creator_id])
        conn.commit()
    r = [x for x in _cc_rows(conn, cid) if x["creator_id"] == creator_id]
    return dict(r[0])


def move_stage(conn, cid, creator_id, stage):
    return update_campaign_creator(conn, cid, creator_id, {"stage": stage})


# ------------------------------------------------------------------ report
def _div(a, b, nd=2):
    return round(a / b, nd) if b else None


def report(conn, cid):
    """Spend vs budget, reach, engagement and cost metrics.
    spend = agreed fees of creators at 'confirmed' or later. CPV / CPE / cost-per-conversion divide the spend of creators
    that already have numbers (views>0 / engagements>0 / conversions>0) by those numbers, so creators whose content is
    not live yet do not inflate costs."""
    camp = get_campaign(conn, cid)
    if not camp:
        return None
    rows = []
    tot = {k: 0 for k in METRIC_COLS}
    spend = spend_v = spend_e = spend_c = 0
    for r in _cc_rows(conn, cid):
        r = dict(r)
        eng = sum(r[k] or 0 for k in ("likes", "comments", "shares", "saves"))
        fee = r["agreed_fee"] or 0
        committed = r["stage"] in COMMITTED
        row = {"creator_id": r["creator_id"], "name": r["creator_name"], "handle": r["instagram_handle"] or r["youtube_handle"],
               "platform": r["primary_platform"], "followers": r["followers"], "stage": r["stage"], "agreed_fee": r["agreed_fee"],
               "post_url": r["post_url"], "engagements": eng,
               "er": _div(100.0 * eng, r["views"]) if r["views"] else None,
               "cpv": _div(fee, r["views"], 3) if committed and fee and r["views"] else None,
               "cpe": _div(fee, eng) if committed and fee and eng else None,
               "cost_per_conversion": _div(fee, r["conversions"]) if committed and fee and r["conversions"] else None}
        for k in METRIC_COLS:
            row[k] = r[k]
            tot[k] += r[k] or 0
        rows.append(row)
        if committed:
            spend += fee
            if r["views"]:
                spend_v += fee
            if eng:
                spend_e += fee
            if r["conversions"]:
                spend_c += fee
    engagements = sum(x["engagements"] for x in rows)
    budget = camp["budget"]
    live = [x for x in rows if x["views"]]
    best = {
        "most_views": [x["creator_id"] for x in sorted(live, key=lambda x: -x["views"])[:3]],
        "best_er": [x["creator_id"] for x in sorted([x for x in live if x["er"] is not None], key=lambda x: -x["er"])[:3]],
        "lowest_cpv": [x["creator_id"] for x in sorted([x for x in live if x["cpv"] is not None], key=lambda x: x["cpv"])[:3]],
    }
    stage_counts = camp["stage_counts"]
    return {
        "campaign": camp, "creators": rows, "best": best,
        "totals": {**tot, "engagements": engagements, "reach": tot["views"]},
        "spend": spend, "budget": budget, "budget_used_pct": _div(100.0 * spend, budget, 1) if budget else None,
        "budget_remaining": (budget - spend) if budget is not None else None,
        "paid": camp["paid"],
        "confirmed_creators": sum(stage_counts[s] for s in COMMITTED),
        "er": _div(100.0 * engagements, tot["views"]),
        "cpv": _div(spend_v, tot["views"], 3), "cpe": _div(spend_e, engagements),
        "cost_per_conversion": _div(spend_c, tot["conversions"]),
        "cpc": _div(spend, tot["clicks"]),
    }


def report_csv(conn, cid):
    rep = report(conn, cid)
    if not rep:
        return None
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["creator", "handle", "platform", "followers", "stage", "agreed_fee_inr", "views", "likes", "comments", "shares",
                "saves", "clicks", "conversions", "engagements", "er_pct", "cpv_inr", "cpe_inr", "cost_per_conversion_inr", "post_url"])
    for x in rep["creators"]:
        w.writerow([db.csv_cell(v) for v in (x["name"], x["handle"], x["platform"], x["followers"], x["stage"], x["agreed_fee"],
                                             x["views"], x["likes"], x["comments"], x["shares"], x["saves"], x["clicks"],
                                             x["conversions"], x["engagements"], x["er"], x["cpv"], x["cpe"],
                                             x["cost_per_conversion"], x["post_url"])])
    t = rep["totals"]
    w.writerow([])
    w.writerow(["TOTAL", "", "", "", "", rep["spend"], t["views"], t["likes"], t["comments"], t["shares"], t["saves"], t["clicks"],
                t["conversions"], t["engagements"], rep["er"], rep["cpv"], rep["cpe"], rep["cost_per_conversion"], ""])
    w.writerow(["Budget", "", "", "", "", rep["budget"]])
    return buf.getvalue()


# ------------------------------------------------------------------ suggest creators
def _niche_set(v):
    return {x.replace(" ", "") for x in (v or "").split(",") if x}


def rule_score(camp, c, now=None):
    """0-100 fit score + human reasons. niche 35, tier 15, engagement vs norm 20, budget 20, platform 10, minus quality flags."""
    reasons, score = [], 0.0
    want = _niche_set(camp.get("target_niches"))
    have = _niche_set(c.get("niche"))
    if want:
        hit = want & have
        score += 35 * len(hit) / len(want)
        if hit:
            reasons.append("niche: " + ", ".join(sorted(hit)))
    else:
        score += 15
    tiers = set((camp.get("target_tiers") or "").split(",")) - {""}
    if tiers:
        if c.get("tier") in tiers:
            score += 15
            reasons.append(f"{c['tier']} tier fits")
    else:
        score += 8
    er, tier = c.get("engagement_rate"), c.get("tier")
    if er is not None and tier in cr.ER_NORMS:
        lo, hi = cr.ER_NORMS[tier]
        pts = 20 * min(1.0, er / ((lo + hi) / 2))
        score += pts
        if er >= lo:
            reasons.append(f"ER {er:g}% (tier norm {lo:g}-{hi:g}%)")
    else:
        score += 5
    rate = c.get("rate_reel") or c.get("rate_video") or c.get("rate_post") or c.get("rate_story")
    budget = camp.get("budget")
    if rate and budget:
        if rate <= budget / 6:
            score += 20
            reasons.append(f"fee {fmt_inr(rate)} fits budget")
        elif rate <= budget / 3:
            score += 12
        elif rate <= budget / 2:
            score += 5
        else:
            reasons.append("fee is a big share of the budget")
    elif rate:
        score += 10
    else:
        score += 6
    plats = set((camp.get("platforms") or "").split(",")) - {""}
    on = {p for p, k in (("instagram", "instagram_handle"), ("youtube", "youtube_handle")) if c.get(k)}
    if c.get("youtube_channel_id"):
        on.add("youtube")
    if not plats:
        score += 5
    elif c.get("primary_platform") in plats:
        score += 10
        reasons.append(f"active on {c['primary_platform']}")
    elif on & plats:
        score += 6
    flags = cr.quality_flags(c, now)
    score -= 4 * len([f for f in flags if f in ("low_engagement", "engagement_unusually_high", "views_far_below_followers",
                                                  "views_far_above_followers")]) + 1.5 * len([f for f in flags if f == "no_contact"])
    return max(0, min(100, round(score))), reasons, flags


def suggest(conn, cid, limit=20, use_ai=False, provider=None, now=None):
    """Rank creators not yet in the campaign. Rule score always; with use_ai the top candidates are re-ranked by the AI
    provider (daily caps respected). Returns {"suggestions": [...], "ai_used": bool, "note": str|None}."""
    camp = get_campaign(conn, cid)
    if not camp:
        return None
    limit = max(1, min(int(limit), 100))
    taken = {r["creator_id"] for r in conn.execute("SELECT creator_id FROM campaign_creators WHERE campaign_id=?", (cid,))}
    ranked = []
    for r in conn.execute("SELECT * FROM creators WHERE status<>'blacklisted' LIMIT 5000"):
        if r["id"] in taken:
            continue
        c = dict(r)
        s, reasons, flags = rule_score(camp, c, now)
        ranked.append({"creator_id": c["id"], "name": c["name"], "handle": c["instagram_handle"] or c["youtube_handle"],
                       "platform": c["primary_platform"], "followers": c["followers"], "tier": c["tier"],
                       "engagement_rate": c["engagement_rate"], "niche": c["niche"], "city": c["city"],
                       "rate_reel": c["rate_reel"], "avg_views": c["avg_views"], "score": s, "reasons": reasons,
                       "quality_flags": flags, "ai_reason": None})
    ranked.sort(key=lambda x: (-x["score"], -(x["followers"] or 0)))
    out = {"suggestions": ranked[:limit], "ai_used": False, "note": None}
    if use_ai and ranked:
        top = ranked[: min(len(ranked), max(limit, 15))]
        try:
            out["suggestions"] = _ai_rerank(conn, camp, top, provider)[:limit]
            out["ai_used"] = True
        except (ai.AIError, AIUnavailable) as e:
            out["note"] = f"AI re-rank skipped: {e}"
    return out


def _ai_rerank(conn, camp, top, provider):
    if not top:
        return top
    cand = [{"id": t["creator_id"], "name": t["name"], "platform": t["platform"], "followers": t["followers"],
             "tier": t["tier"], "er_pct": t["engagement_rate"], "niche": t["niche"], "city": t["city"],
             "fee_inr": t["rate_reel"], "avg_views": t["avg_views"], "rule_score": t["score"], "flags": t["quality_flags"]}
            for t in top]
    brief = {k: camp.get(k) for k in ("name", "objective", "platforms", "budget", "target_niches", "target_tiers", "brief")}
    brief["brand"] = (camp.get("brand") or {}).get("name")
    system = ("You are a senior influencer-marketing strategist at an Indian agency. Pick the best creators for the campaign. "
              "Use only the data given; never invent facts. Reply with JSON only: "
              '{"ranked":[{"id":<creator id>,"reason":"<=140 chars"}]} listing the best creators first.')
    text = text_gen(conn, system, "Campaign: " + json.dumps(brief, ensure_ascii=False) + "\nCandidates: " +
                    json.dumps(cand, ensure_ascii=False), json_mode=True, provider=provider)
    data = ai.parse_json_text(text)
    by_id = {t["creator_id"]: t for t in top}
    first, seen = [], set()
    for item in (data.get("ranked") if isinstance(data, dict) else None) or []:
        try:
            i = int(item.get("id"))
        except (TypeError, ValueError, AttributeError):
            continue
        if i in by_id and i not in seen:
            seen.add(i)
            by_id[i]["ai_reason"] = str(item.get("reason") or "")[:200] or None
            first.append(by_id[i])
    if not first:
        raise ai.AIError("AI returned no usable ranking")
    return first + [t for t in top if t["creator_id"] not in seen]


# ------------------------------------------------------------------ AI text generation
class AIUnavailable(Exception):
    pass


def text_gen(conn, system, prompt, json_mode=False, provider=None):
    """Free-text generation through the configured ai.py provider (so its daily caps apply). Raises AIUnavailable when no
    provider is configured; AIError / QuotaExhausted from the provider otherwise. `provider` may be any object with
    generate(system, prompt, json_mode) (used by tests)."""
    if provider is None:
        provider, note = ai.get_provider(conn)
        if provider is None:
            raise AIUnavailable(note)
    if hasattr(provider, "generate"):
        return provider.generate(system, prompt, json_mode)
    name = getattr(provider, "name", "")
    if name == "gemini":
        provider.limiter.acquire()
        gen = {"temperature": 0.7}
        if json_mode:
            gen["responseMimeType"] = "application/json"
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": gen}
        try:
            r = provider._post(provider.models[provider.mi], body)
        except ai.httpx.HTTPError as e:
            raise ai.AIError(ai.mask(f"network error: {type(e).__name__}"))
        if r.status_code == 429:
            raise ai.QuotaExhausted("Gemini rate/daily limit reached; try again later")
        if r.status_code in (401, 403):
            raise ai.AuthError(f"Gemini rejected the API key (HTTP {r.status_code})")
        if r.status_code != 200:
            raise ai.AIError(ai.mask(f"Gemini HTTP {r.status_code}"))
        try:
            return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
        except (ValueError, KeyError, IndexError, TypeError):
            raise ai.AIError("unexpected Gemini response (blocked or empty)")
    if name == "anthropic":
        lim = provider.limiter or ai.Limiter(conn, "anthropic", 20, 300)
        lim.acquire()
        try:
            msg = provider.client.messages.create(model=ai.ANTHROPIC_MODEL, max_tokens=1500, system=system,
                                                  messages=[{"role": "user", "content": prompt}])
        except Exception as e:  # noqa: BLE001
            if type(e).__name__ in ("AuthenticationError", "PermissionDeniedError"):
                raise ai.AuthError("Anthropic rejected the API key")
            raise ai.AIError(ai.mask(f"{type(e).__name__}: {str(e)[:150]}"))
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    if name == "ollama":
        body = {"model": provider.model, "stream": False, "options": {"temperature": 0.7},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        if json_mode:
            body["format"] = "json"
        try:
            r = provider.client.post(provider.url + "/api/chat", json=body)
            r.raise_for_status()
            return r.json()["message"]["content"]
        except ai.httpx.HTTPError as e:
            raise ai.AIError(ai.mask(f"ollama error: {type(e).__name__}"))
        except (KeyError, ValueError):
            raise ai.AIError("unexpected Ollama response")
    raise AIUnavailable("No usable AI provider")


def _clean_ai_text(t):
    return re.sub(r"<think>.*?</think>", "", t or "", flags=re.S).strip().strip("`").strip()


# ------------------------------------------------------------------ proposal + outreach
def _handle_str(c):
    return ("@" + c["instagram_handle"]) if c.get("instagram_handle") else c.get("youtube_handle") or ""


def proposal_facts(conn, cid):
    camp = get_campaign(conn, cid)
    if not camp:
        return None
    rows = [r for r in _cc_rows(conn, cid) if r["stage"] != "dropped"]
    lines, est_views, est_cost = [], 0, 0
    for r in map(dict, rows):
        fee = r["agreed_fee"] or r["rate_reel"]
        views = r["avg_views"]
        est_views += views or 0
        est_cost += fee or 0
        lines.append({"name": r["creator_name"], "handle": _handle_str(r), "platform": r["primary_platform"],
                      "followers": r["followers"], "er": r["engagement_rate"], "fee": fee, "avg_views": views,
                      "deliverables": r["deliverables"] or camp.get("deliverables_template")})
    return {"campaign": camp, "creators": lines, "est_views": est_views, "est_cost": est_cost,
            "est_cpv": round(est_cost / est_views, 2) if est_views and est_cost else None}


def _proposal_template(f):
    camp, brand = f["campaign"], (f["campaign"].get("brand") or {})
    bn = brand.get("name") or brand.get("domain") or "your brand"
    out = [f"Influencer campaign proposal: {camp['name']} x {bn}", ""]
    out.append(f"Objective: {camp['objective']}" + (f" | Platforms: {camp['platforms'].replace(',', ', ')}" if camp.get("platforms") else ""))
    if camp.get("budget"):
        out.append(f"Budget: {fmt_inr(camp['budget'])}")
    if camp.get("start_date"):
        out.append(f"Timeline: {camp['start_date']}" + (f" to {camp['end_date']}" if camp.get("end_date") else ""))
    out += ["", "Campaign idea:", camp.get("brief") or f"A creator-led {camp['objective']} campaign for {bn}, with content "
            "built to feel native to each creator's audience.", ""]
    if camp.get("deliverables_template"):
        out += [f"Deliverables per creator: {camp['deliverables_template']}", ""]
    if f["creators"]:
        out.append("Proposed creators:")
        for c in f["creators"]:
            bits = [f"{fmt_compact(c['followers'])} followers" if c["followers"] else None,
                    f"ER {c['er']:g}%" if c["er"] is not None else None,
                    f"avg views {fmt_compact(c['avg_views'])}" if c["avg_views"] else None,
                    f"fee {fmt_inr(c['fee'])}" if c["fee"] else None]
            out.append(f"- {c['name']} {c['handle']}".rstrip() + " - " + ", ".join(b for b in bits if b))
        out.append("")
        if f["est_views"]:
            line = f"Estimated reach: about {fmt_compact(f['est_views'])} views"
            if f["est_cpv"]:
                line += f" at an estimated cost of {fmt_inr(f['est_cpv'])} per view (total fees {fmt_inr(f['est_cost'])})"
            out.append(line + ". Estimates use each creator's recent average views.")
    else:
        out.append("Creator shortlist: to be added.")
    return "\n".join(out).strip()


def draft_proposal(conn, cid, provider=None, use_ai=True):
    f = proposal_facts(conn, cid)
    if not f:
        return None
    base = _proposal_template(f)
    res = {"text": base, "ai_used": False, "note": None, "estimated_reach": f["est_views"], "estimated_cpv": f["est_cpv"]}
    if not use_ai:
        return res
    system = ("You write short, persuasive brand proposals for CollabAdda, an Indian influencer-marketing agency. Rewrite the "
              "draft below into a clean proposal under 350 words, plain text, no markdown tables. Keep every number, name and "
              "fee exactly as given and do not invent facts, results or guarantees. Keep INR amounts with the rupee sign.")
    try:
        t = _clean_ai_text(text_gen(conn, system, base, provider=provider))
        if len(t) > 80:
            res.update(text=t, ai_used=True)
        else:
            res["note"] = "AI returned too little text; showing the template draft."
    except (ai.AIError, AIUnavailable) as e:
        res["note"] = f"AI not used ({e}). Showing the template draft."
    return res


def _first_name(n):
    return (n or "there").strip().split()[0].title() if (n or "").strip() else "there"


def _trim(text, n=OUTREACH_MAX):
    text = text.strip()
    if len(text) <= n:
        return text
    cut = text[:n - 1].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut + "…"


def draft_outreach(conn, cid, creator_id, provider=None, use_ai=True):
    camp = get_campaign(conn, cid)
    c = cr.get(conn, creator_id)
    if not camp or not c:
        return None
    link = conn.execute("SELECT * FROM campaign_creators WHERE campaign_id=? AND creator_id=?", (cid, creator_id)).fetchone()
    brand = (camp.get("brand") or {}).get("name") or "a brand we work with"
    niche = (c.get("niche") or "").split(",")[0] or "content"
    deliver = (link["deliverables"] if link else None) or camp.get("deliverables_template")
    fee = (link["agreed_fee"] if link else None)
    tmpl = (f"Hi {_first_name(c['name'])}, this is the CollabAdda team. We love your {niche} content and are putting together "
            f"a campaign for {brand}"
            + (f" ({camp['objective']} focus)" if camp.get("objective") else "")
            + ". " + (f"We'd like you to create {deliver}. " if deliver else "We'd like to collaborate with you. ")
            + (f"Budget for this is {fmt_inr(fee)}. " if fee else "We'd love to hear your rates. ")
            + "Are you open to it? Reply and we'll share the full brief and timeline.")
    res = {"text": _trim(tmpl), "ai_used": False, "note": None, "creator_id": creator_id}
    if not use_ai:
        return res
    system = ("You write short WhatsApp/DM outreach messages from CollabAdda, an Indian influencer-marketing agency, to a "
              f"creator. Max {OUTREACH_MAX - 100} characters, friendly and professional, plain text, at most one emoji, no "
              "hashtags. Mention the creator's niche and the brand, say what we want from them, and end with a clear yes/no "
              "question. Do not invent facts, rates or promises. Output only the message.")
    info = {"creator_name": c["name"], "niche": c.get("niche"), "followers": c.get("followers"), "brand": brand,
            "objective": camp.get("objective"), "deliverables": deliver, "fee_inr": fee, "brief": (camp.get("brief") or "")[:500]}
    try:
        t = _clean_ai_text(text_gen(conn, system, json.dumps(info, ensure_ascii=False), provider=provider))
        if len(t) > 30:
            res.update(text=_trim(t), ai_used=True)
    except (ai.AIError, AIUnavailable) as e:
        res["note"] = f"AI not used ({e}). Showing the template draft."
    return res
