"""Apollo-like email finder: learn a domain's address pattern from personal-looking emails already found there,
then generate candidates for decision makers. Pure logic here; SMTP verification lives in smtpverify.py."""
import asyncio
import re
import unicodedata
from collections import Counter

from . import db
from .roles import classify_role, looks_personal

PATTERNS = ["first.last", "first", "firstlast", "f.last", "flast", "first_last", "last", "firstl"]
# order used when nothing is learned: most common in Indian D2C/startups first
DEFAULT_ORDER = ["first", "first.last", "firstlast", "f.last", "flast"]


def _ascii(s):
    return re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower())


def split_name(name):
    """'Dr. Priya Nair Sharma' -> ('priya', 'sharma'); single token -> (first, '')."""
    toks = [_ascii(t) for t in re.split(r"\s+", name.strip()) if _ascii(t)]
    if not toks:
        return "", ""
    return toks[0], (toks[-1] if len(toks) > 1 else "")


def render(pattern, first, last):
    if not first:
        return None
    if pattern in ("first",):
        return first
    if not last:
        return None
    return {"first.last": f"{first}.{last}", "firstlast": f"{first}{last}", "f.last": f"{first[0]}.{last}",
            "flast": f"{first[0]}{last}", "first_last": f"{first}_{last}", "last": last,
            "firstl": f"{first}{last[0]}"}.get(pattern)


def match_pattern(local, first, last):
    """Which pattern(s) turns this name into this local part? -> pattern or None (most specific wins)."""
    local = local.lower()
    for p in ("first.last", "first_last", "f.last", "firstlast", "flast", "firstl", "last", "first"):
        if render(p, first, last) == local:
            return p
    return None


def infer_pattern_from_local(local):
    """Name-free hint: 'priya.nair' -> first.last, 'p.nair' -> f.last, 'priya_nair' -> first_last, else None."""
    if re.fullmatch(r"[a-z]{2,}\.[a-z]{2,}", local):
        return "first.last"
    if re.fullmatch(r"[a-z]\.[a-z]{2,}", local):
        return "f.last"
    if re.fullmatch(r"[a-z]{2,}_[a-z]{2,}", local):
        return "first_last"
    return None


def infer_domain_pattern(emails, people=()):
    """emails: addresses on one domain; people: [{'name':..}] known for that domain.
    -> (pattern or None, votes). Only personal-looking addresses count; role mailboxes are ignored."""
    votes = Counter()
    pn = [split_name(p["name"] if isinstance(p, dict) else p["name"]) for p in people]
    for e in emails:
        local, domain = e.lower().rsplit("@", 1)
        if classify_role(local, domain)[0] != "personal" or not looks_personal(local, domain):
            continue
        hit = None
        for first, last in pn:
            hit = match_pattern(local, first, last) if first else None
            if hit:
                break
        votes[hit or infer_pattern_from_local(local) or "_"] += 1
    votes.pop("_", None)
    if not votes:
        return None, 0
    pat, n = votes.most_common(1)[0]
    return pat, n


def pattern_confidence(votes):
    return 70 + 10 * min(votes, 2)  # 80 with one observation, 90 with two+


def candidates(name, domain, pattern=None, votes=0, top=5):
    """Ordered [(email, pattern, confidence)]. Learned pattern first (70-90), then default order (30-40 for the top
    blind guess, lower beyond)."""
    first, last = split_name(name)
    out, seen = [], set()
    order = ([pattern] if pattern else []) + [p for p in DEFAULT_ORDER if p != pattern]
    for rank, p in enumerate(order):
        loc = render(p, first, last)
        if not loc or loc in seen:
            continue
        seen.add(loc)
        if p == pattern:
            conf = pattern_confidence(votes)
        else:
            conf = max(35 - 4 * rank, 15) if not pattern else max(25 - 4 * rank, 10)
            if not pattern and not out:
                conf = 35
        out.append((f"{loc}@{domain}", p, conf))
        if len(out) >= top:
            break
    return out


def guess_email(name, domain, pattern=None, votes=0):
    """Single best guess: (email, pattern, confidence) or None."""
    c = candidates(name, domain, pattern, votes, top=1)
    return c[0] if c else None


def person_match_in(emails, name):
    """Does one of the site's emails clearly belong to this person? -> email or None."""
    first, last = split_name(name)
    if not first:
        return None
    for e in emails:
        local = e.split("@")[0].lower()
        p = match_pattern(local, first, last)
        if p and (p != "first" or len(first) >= 3) and p != "last":
            return e
    return None


def domain_emails(conn, lead):
    rows = conn.execute("SELECT value FROM contacts WHERE lead_id=? AND type='email' AND COALESCE(valid,1)=1",
                        (lead["id"],)).fetchall()
    return [r["value"] for r in rows if r["value"].endswith("@" + lead["domain"]) or
            r["value"].split("@")[1].endswith("." + lead["domain"])]


async def _mx_many(domains):
    import dns.asyncresolver
    from .emailcheck import _mx
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = 6
    cache, sem = {}, asyncio.Semaphore(20)
    await asyncio.gather(*(_mx(resolver, d, cache, sem) for d in domains))
    return cache


def find_emails_for_people(conn, lead_ids=None):
    """For each person with no email: attach a site-found email, else a pattern guess (needs domain MX).
    Never overwrites 'found'/'verified'. -> counts dict."""
    q = ("SELECT p.*, l.domain FROM people p JOIN leads l ON l.id=p.lead_id "
         "WHERE p.email_status IN ('none','pattern_guess') OR p.email IS NULL")
    people = conn.execute(q).fetchall()
    if lead_ids is not None:
        people = [p for p in people if p["lead_id"] in lead_ids]
    by_lead = {}
    for p in people:
        by_lead.setdefault(p["lead_id"], []).append(p)
    domains = {p["domain"] for p in people}
    mx = asyncio.run(_mx_many(domains)) if domains else {}
    res = Counter()
    for lead_id, plist in by_lead.items():
        domain = plist[0]["domain"]
        lead = {"id": lead_id, "domain": domain}
        emails = domain_emails(conn, lead)
        all_people = conn.execute("SELECT name FROM people WHERE lead_id=?", (lead_id,)).fetchall()
        pat, votes = infer_domain_pattern(emails, all_people)
        for p in plist:
            found = person_match_in(emails, p["name"])
            if found:
                conn.execute("UPDATE people SET email=?, email_status='found', email_confidence=90 WHERE id=?",
                             (found, p["id"]))
                res["found"] += 1
                continue
            if mx.get(domain) != 1:
                res["no_mx"] += 1
                continue
            g = guess_email(p["name"], domain, pat, votes)
            if g:
                conn.execute("UPDATE people SET email=?, email_status='pattern_guess', email_confidence=? WHERE id=?",
                             (g[0], g[2], p["id"]))
                res["guessed"] += 1
                res["learned" if pat else "blind"] += 1
    conn.commit()
    return dict(res)
