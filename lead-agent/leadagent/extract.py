"""Pull emails, phones, socials, JSON-LD org data and page meta out of HTML or plain text."""
import json
import re
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import phonenumbers
import extruct
from selectolax.lexbor import LexborHTMLParser

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
URL_RE = re.compile(r"""https?://[^\s"'<>\\)\]]+""", re.I)
BARE_RE = re.compile(r"(?<![\w/.@])((?:www\.)?(?:instagram|facebook|linkedin|youtube|twitter|x)\.com/[^\s\"'<>\)\]]+|wa\.me/[^\s\"'<>\)\]]+)", re.I)
JUNK_DOMAINS = {"example.com", "domain.com", "email.com", "yourdomain.com", "mysite.com", "test.com",
                "sentry.io", "wixpress.com", "sentry-next.wixpress.com", "godaddy.com", "yoursite.com"}
JUNK_LOCAL = {"noreply", "no-reply", "donotreply", "do-not-reply", "sentry", "user", "name", "yourname", "email"}
FILE_TLDS = {"png", "jpg", "jpeg", "gif", "svg", "webp", "css", "js", "woff", "woff2", "ico", "mp4", "pdf", "avif"}


def clean_email(e):
    e = e.strip().strip(".,;:()<>[]\"'").lower()
    if not EMAIL_RE.fullmatch(e):
        return None
    local, domain = e.rsplit("@", 1)
    tld = domain.rsplit(".", 1)[-1]
    if tld in FILE_TLDS or domain in JUNK_DOMAINS or domain.endswith((".sentry.io", ".wixpress.com")):
        return None
    if local in JUNK_LOCAL or len(local) > 64 or re.fullmatch(r"[0-9a-f]{24,}", local):
        return None
    return e


def find_emails(text):
    text = re.sub(r"\s*[\[(]\s*at\s*[\])]\s*", "@", text, flags=re.I)
    return {c for c in (clean_email(m) for m in EMAIL_RE.findall(text)) if c}


def find_phones(text, region, cap=10):
    out = []
    for m in phonenumbers.PhoneNumberMatcher(text[:200_000], region, leniency=phonenumbers.Leniency.VALID):
        s = phonenumbers.format_number(m.number, phonenumbers.PhoneNumberFormat.E164)
        if s not in out:
            out.append(s)
        if len(out) >= cap:
            break
    return out


def parse_phone(raw, region):
    try:
        n = phonenumbers.parse(unquote(raw), region)
        if phonenumbers.is_valid_number(n):
            return phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException:
        pass
    return None


_IG_RESERVED = {"p", "reel", "reels", "explore", "accounts", "stories", "tv", "share", "direct", "about", "legal",
                "developer", "web", "directory", "privacy", "terms"}
_FB_RESERVED = {"sharer", "sharer.php", "share", "share.php", "dialog", "tr", "plugins", "login", "policies",
                "help", "events", "watch", "photo", "permalink.php", "groups", "hashtag", "story.php", "legal"}
_X_RESERVED = {"intent", "share", "home", "search", "i", "hashtag", "login", "explore", "settings", "tos", "privacy"}
_HANDLE = re.compile(r"[A-Za-z0-9._\-]{1,60}")


def normalize_social(url):
    """-> (platform, handle, canonical_url) or None. Company-level profiles only (no personal LinkedIn)."""
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return None
    host = (p.hostname or "").lower()
    for pre in ("www.", "m.", "mobile."):
        if host.startswith(pre):
            host = host[len(pre):]
    seg = [s for s in p.path.split("/") if s]
    q = parse_qs(p.query)
    if host in ("instagram.com", "instagr.am") and seg:
        h = seg[0].lstrip("@").lower()
        if h not in _IG_RESERVED and re.fullmatch(r"[a-z0-9._]{1,30}", h):
            return "instagram", h, f"https://www.instagram.com/{h}/"
    elif host == "linkedin.com" and len(seg) >= 2 and seg[0] in ("company", "showcase", "school"):
        return "linkedin", seg[1].lower(), f"https://www.linkedin.com/{seg[0]}/{seg[1]}/"
    elif host in ("facebook.com", "fb.com", "fb.me") and seg:
        if seg[0] == "profile.php" and q.get("id"):
            return "facebook", q["id"][0], f"https://www.facebook.com/profile.php?id={q['id'][0]}"
        h = seg[-1] if seg[0] == "pages" else seg[0]
        if seg[0].lower() not in _FB_RESERVED and _HANDLE.fullmatch(h):
            return "facebook", h.lower(), f"https://www.facebook.com/{h}"
    elif host in ("youtube.com", "youtube-nocookie.com") and seg:
        if seg[0].startswith("@"):
            return "youtube", seg[0].lower(), f"https://www.youtube.com/{seg[0]}"
        if seg[0] in ("channel", "c", "user") and len(seg) > 1:
            return "youtube", seg[1], f"https://www.youtube.com/{seg[0]}/{seg[1]}"
    elif host in ("twitter.com", "x.com") and seg:
        h = seg[0].lstrip("@")
        if h.lower() not in _X_RESERVED and re.fullmatch(r"[A-Za-z0-9_]{1,15}", h):
            return "x", h.lower(), f"https://x.com/{h}"
    elif host == "wa.me" and seg and re.fullmatch(r"\+?\d{8,15}", seg[0]):
        d = seg[0].lstrip("+")
        return "whatsapp", d, f"https://wa.me/{d}"
    elif host in ("api.whatsapp.com", "whatsapp.com") and q.get("phone"):
        d = re.sub(r"\D", "", q["phone"][0])
        if 8 <= len(d) <= 15:
            return "whatsapp", d, f"https://wa.me/{d}"
    return None


def socials_from_urls(urls):
    seen, out = set(), []
    for u in urls:
        r = normalize_social(u)
        if r and (r[0], r[1]) not in seen:
            seen.add((r[0], r[1]))
            out.append(r)
    return out


def extract_from_text(text, region):
    """Plain text (e.g. an Instagram bio): emails, phones, social links."""
    return {"emails": sorted(find_emails(text)), "phones": find_phones(text, region),
            "socials": socials_from_urls(URL_RE.findall(text) + ["https://" + b for b in BARE_RE.findall(text)])}


_ORG_TYPES = ("organization", "corporation", "localbusiness", "store", "onlinestore", "brand", "onlinebusiness")


def _addr(a):
    if isinstance(a, str):
        return a.strip()
    if isinstance(a, dict):
        parts = [a.get(k) for k in ("streetAddress", "addressLocality", "addressRegion", "postalCode", "addressCountry")]
        return ", ".join(str(x) for x in parts if x and isinstance(x, (str, int)))
    return ""


def structured_org(html, base_url, region):
    """JSON-LD / microdata Organization data via extruct -> emails, phones, socials, name, address; plus og: meta."""
    out = {"emails": [], "phones": [], "socials": [], "name": "", "address": "", "og_desc": "", "og_name": ""}
    try:
        data = extruct.extract(html, base_url=base_url, syntaxes=["json-ld", "microdata", "opengraph"],
                               uniform=True, errors="ignore")
    except Exception:
        return out
    for og in data.get("opengraph", []):
        out["og_desc"] = out["og_desc"] or og.get("og:description", "")
        out["og_name"] = out["og_name"] or og.get("og:site_name", "")
    items = []
    for key in ("json-ld", "microdata"):
        for it in data.get(key, []):
            items.append(it)
            items.extend(x for x in it.get("@graph", []) if isinstance(x, dict))
    urls = []
    for it in items:
        t = it.get("@type")
        ts = [t] if isinstance(t, str) else (t if isinstance(t, list) else [])
        if not any(isinstance(x, str) and x.lower() in _ORG_TYPES for x in ts):
            continue
        out["name"] = out["name"] or (it.get("name") if isinstance(it.get("name"), str) else "")
        for k, kind in (("email", "emails"), ("telephone", "phones")):
            v = it.get(k)
            for x in ([v] if isinstance(v, str) else (v or [])):
                if not isinstance(x, str):
                    continue
                c = clean_email(x.replace("mailto:", "")) if kind == "emails" else parse_phone(x, region)
                if c and c not in out[kind]:
                    out[kind].append(c)
        same = it.get("sameAs")
        urls += [same] if isinstance(same, str) else [x for x in (same or []) if isinstance(x, str)]
        addr = it.get("address")
        if isinstance(addr, list) and addr:
            addr = addr[0]
        out["address"] = out["address"] or _addr(addr)
    out["socials"] = socials_from_urls(urls)
    return out


def extract_from_html(html, base_url, region):
    tree = LexborHTMLParser(html)
    links = []
    for a in tree.css("a[href]"):
        href = (a.attributes.get("href") or "").strip()
        if href.startswith(("mailto:", "tel:")):
            links.append((href, ""))
        elif href.startswith(("http", "/")) or (":" not in href[:12] and href):
            links.append((urljoin(base_url, href), a.text(separator=" ", strip=True)[:80]))
    emails, phones = set(), []
    for href, _ in links:
        if href.startswith("mailto:"):
            for e in href[7:].split("?")[0].split(","):
                c = clean_email(unquote(e))
                if c:
                    emails.add(c)
        elif href.startswith("tel:"):
            n = parse_phone(href[4:], region)
            if n and n not in phones:
                phones.append(n)
    ld = structured_org(html, base_url, region)
    title_n = tree.css_first("title")
    title = title_n.text(strip=True) if title_n else ""
    desc = ""
    for m in tree.css("meta"):
        nm = (m.attributes.get("name") or m.attributes.get("property") or "").lower()
        if nm in ("description", "og:description") and m.attributes.get("content"):
            desc = desc or m.attributes["content"].strip()
    desc = desc or ld["og_desc"]
    address = ld["address"]
    if not address:
        at = tree.css_first("address")
        address = at.text(separator=" ", strip=True)[:300] if at else ""
    tree.strip_tags(["script", "style", "noscript", "svg"])
    text = tree.body.text(separator=" ", strip=True) if tree.body else ""
    emails |= find_emails(text)
    for n in find_phones(text, region):
        if n not in phones:
            phones.append(n)
    socials = socials_from_urls([h for h, _ in links])
    return {"emails": sorted(emails), "phones": phones[:15], "socials": socials, "title": title,
            "description": desc, "address": address, "org_name": ld["name"] or ld["og_name"], "text": text,
            "links": links, "jsonld": {"emails": ld["emails"], "phones": ld["phones"], "socials": ld["socials"]}}
