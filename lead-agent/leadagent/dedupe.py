"""Domain is the primary key. Never merge on fuzzy name."""
from urllib.parse import urlsplit

import tldextract
from rapidfuzz import fuzz

from . import db

SOCIAL_HOSTS = {"instagram.com", "facebook.com", "fb.com", "linkedin.com", "twitter.com", "x.com", "youtube.com",
                "youtu.be", "wa.me", "whatsapp.com", "t.me", "pinterest.com", "tiktok.com", "threads.net"}
LINK_IN_BIO_HOSTS = {"linktr.ee", "beacons.ai", "bio.link", "linkin.bio", "taplink.cc", "taplink.at", "lnk.bio",
                     "campsite.bio", "solo.to", "carrd.co", "stan.store", "bio.site", "linktree.com", "milkshake.app"}
NON_BRAND_HOSTS = SOCIAL_HOSTS | LINK_IN_BIO_HOSTS | {
    "google.com", "goo.gl", "bit.ly", "wikipedia.org", "wikidata.org", "apple.com", "play.google.com",
    "apps.apple.com", "amazon.in", "amazon.com", "flipkart.com", "wa.link", "forms.gle", "docs.google.com",
    "tinyurl.com", "g.page", "maps.app.goo.gl", "open.spotify.com", "medium.com", "wordpress.com", "blogspot.com"}


# bundled public-suffix snapshot only: no network fetch at runtime
_TLD = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)


def normalize_domain(url):
    """Registrable domain (shop.brand.co.in -> brand.co.in), lowercase, no www."""
    s = (url or "").strip().lower()
    if not s or " " in s:
        return None
    if "://" not in s:
        s = "http://" + s
    try:
        host = urlsplit(s).hostname
    except ValueError:
        return None
    if not host:
        return None
    host = host.rstrip(".")
    reg = _TLD(host).top_domain_under_public_suffix
    return reg or None


def is_non_brand(domain):
    return any(domain == h or domain.endswith("." + h) for h in NON_BRAND_HOSTS)


def website_url(url):
    u = url.strip()
    return u if "://" in u else "https://" + u


def add_lead(conn, website, source_name, source_ref, **fields):
    """Create or merge a lead by domain. Returns (lead_id, created) or (None, False)."""
    domain = normalize_domain(website)
    if not domain or is_non_brand(domain):
        return None, False
    u = urlsplit(website_url(website))
    host = (u.hostname or domain).lower()
    scheme = u.scheme if u.scheme in ("http", "https") else "https"
    home = f"{scheme}://{host}/"
    return db.upsert_lead(conn, domain, source_name, source_ref, website=home, **fields)


def flag_possible_duplicates(conn, threshold=92):
    """Similar name + same city, different domain -> possible_duplicates table for human review. Never merges."""
    by_city = {}
    for r in db.leads_for_dupes(conn):
        by_city.setdefault(r["city"].strip().lower(), []).append(r)
    added = 0
    for rows in by_city.values():
        for i, a in enumerate(rows):
            for b in rows[i + 1:]:
                if a["domain"] == b["domain"]:
                    continue
                sc = fuzz.token_sort_ratio(a["name"].lower(), b["name"].lower())
                if sc >= threshold:
                    added += db.add_possible_duplicate(conn, a["id"], b["id"], sc, "similar name, same city")
    conn.commit()
    return added
