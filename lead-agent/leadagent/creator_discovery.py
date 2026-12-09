"""Discover new creators by niche through the OFFICIAL YouTube Data API v3 only (search.list + channels.list).

Costs: search.list = 100 units, one batched channels.list = 1 unit. Both count against the same daily budget as
creators.refresh_youtube (YOUTUBE_DAILY_UNIT_CAP). No scraping, no Instagram."""
import os
import re

from . import creators as cr

SEARCH_COST = 100
CHANNELS_COST = 1
_CH_ID = re.compile(r"UC[\w-]{22}")


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def search_youtube(conn, query, *, region="IN", language=None, max_results=25, min_subscribers=0, http=None, env=None):
    env = os.environ if env is None else env
    key = env.get("YOUTUBE_API_KEY")
    if not key:
        raise cr.ApiNotConfigured("Add YOUTUBE_API_KEY to .env to discover creators on YouTube")
    query = (query or "").strip()[:100]
    if not query:
        raise cr.CreatorError("Enter a search query, e.g. 'skincare reviews'")
    try:
        max_results = max(1, min(50, int(max_results)))
        min_subscribers = max(0, int(min_subscribers or 0))
    except (TypeError, ValueError):
        raise cr.CreatorError("max_results and min_subscribers must be numbers")
    cr.ensure_schema(conn)
    http = http or cr.default_http
    q = cr.yt_quota(conn, env)
    need = SEARCH_COST + CHANNELS_COST
    if q.remaining() < need:
        raise cr.QuotaExceeded(f"Not enough YouTube quota left today: discovery needs {need} units, "
                               f"{q.remaining()} remaining of {q.cap}")
    params = {"part": "snippet", "type": "channel", "q": query, "maxResults": max_results}
    if region:
        params["regionCode"] = str(region).strip().upper()[:2]
    if language:
        params["relevanceLanguage"] = str(language).strip().lower()[:8]
    found = cr._yt_get(http, q, "search", params, key, units=SEARCH_COST)
    ids = []
    for it in found.get("items") or []:
        cid = (it.get("id") or {}).get("channelId") or (it.get("snippet") or {}).get("channelId")
        if cid and cid not in ids:
            ids.append(cid)
    items = []
    if ids:
        data = cr._yt_get(http, q, "channels", {"part": "snippet,statistics", "id": ",".join(ids[:50]), "maxResults": 50},
                          key, units=CHANNELS_COST)
        items = data.get("items") or []
    out = []
    for ch in items:
        sn, st = ch.get("snippet") or {}, ch.get("statistics") or {}
        subs = None if st.get("hiddenSubscriberCount") else _int(st.get("subscriberCount"))
        if subs is not None and subs < min_subscribers:  # hidden counts (None) are kept
            continue
        views, videos = _int(st.get("viewCount")), _int(st.get("videoCount"))
        thumbs = sn.get("thumbnails") or {}
        thumb = ((thumbs.get("medium") or thumbs.get("default") or thumbs.get("high") or {}).get("url"))
        cid, handle = ch.get("id"), sn.get("customUrl") or None
        _, h = cr.norm_yt(handle or "")
        out.append({
            "channel_id": cid, "title": sn.get("title") or handle or cid, "handle": handle,
            "description": (sn.get("description") or "").strip()[:200], "country": sn.get("country"),
            "subscribers": subs, "views": views, "videos": videos,
            "avg_views": round(views / videos) if views is not None and videos else None,
            "thumbnail": thumb,
            "existing_creator_id": cr.find_existing(conn, {"youtube_channel_id": cid, "youtube_handle": h}),
        })
    out.sort(key=lambda c: c["subscribers"] or 0, reverse=True)
    return {"candidates": out, "units_spent": SEARCH_COST + (CHANNELS_COST if ids else 0),
            "units_used_today": q.used(), "units_cap": q.cap, "units_remaining": q.remaining()}


def add_candidates(conn, candidates, niche=None):
    """Create creators from chosen candidates. Duplicates (by channel id / handle) are skipped."""
    cr.ensure_schema(conn)
    if not isinstance(candidates, list) or not candidates:
        raise cr.CreatorError("candidates must be a non-empty list")
    if len(candidates) > 100:
        raise cr.CreatorError("At most 100 candidates at once")
    added, skipped = [], []
    for c in candidates:
        if not isinstance(c, dict):
            continue
        cid = c.get("channel_id")
        if not isinstance(cid, str) or not _CH_ID.fullmatch(cid):
            skipped.append({"channel_id": cid if isinstance(cid, str) else None, "reason": "invalid channel id"})
            continue
        raw = {"name": c.get("title") or c.get("handle") or cid, "primary_platform": "youtube", "youtube_channel_id": cid,
               "youtube_handle": c.get("handle") or "", "followers_yt": c.get("subscribers"),
               "source": "youtube_search", "source_url": f"https://www.youtube.com/channel/{cid}"}
        if niche:
            raw["niche"] = niche
        try:
            added.append(cr.create(conn, raw, source="youtube_search"))
        except cr.Duplicate as e:
            skipped.append({"channel_id": cid, "reason": "already in database", "creator_id": e.creator_id})
        except cr.CreatorError as e:
            skipped.append({"channel_id": cid, "reason": str(e)})
    return {"added": len(added), "skipped": len(skipped), "ids": added, "skipped_details": skipped}
