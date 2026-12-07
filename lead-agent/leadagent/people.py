"""Decision-maker extraction from a brand's own pages (JSON-LD Person, conservative text heuristics, linkedin.com/in links).
Names are validated hard: precision over recall."""
import json
import re
from urllib.parse import urlsplit

import extruct
from selectolax.lexbor import LexborHTMLParser

PEOPLE_PATH = re.compile(r"about|team|story|founder|leader|management|people|press|media|who-we-are|our-?brand|"
                         r"meet|company|crew|us$|us/", re.I)

NAME_TOKEN = re.compile(r"^(?:[A-Z][a-z]+(?:\-[A-Z]?[a-z]+|'[A-Z][a-z]+)?|Mc[A-Z][a-z]+|[A-Z]\.|[A-Z][a-z]*\.[A-Z]?)$")
STOP = set("""
our the team about us meet contact story read more shop home products product blog press media careers career jobs
privacy policy terms conditions cookie cookies refund return returns shipping faq faqs login sign signup register
cart checkout account search menu follow share subscribe newsletter join now view all see learn how why what who where
when founder cofounder co-founder ceo cmo coo cto cfo chief officer head director manager vice president vp lead senior
junior associate executive intern partner partners partnership marketing brand growth sales ecommerce e-commerce
communications pr public relations content social media digital product design operations finance human resources
customer care support service services india indian limited ltd pvt private inc llp company group global worldwide
january february march april may june july august september october november december monday tuesday wednesday
thursday friday saturday sunday new best top free get started welcome hello hi thank thanks please email phone call
address location office store stores skincare beauty fashion food beverage tea coffee organic natural health wellness
hair body face care collection collections sale offer offers gift gifts card cards rewards reviews review testimonials
customers happy clients mission vision values journey since founded established built made love crafted born
terms disclaimer copyright reserved rights powered by designed developed website page pages site map sitemap view
read watch video videos gallery awards award featured features press release releases news articles article story
stories events event careers apply open positions position role roles consultant consultants advisor advisors
est intent three lengths spices board council bios bio foundation society institute association trust ministry
department university college school consulting solutions labs ventures studio studios message note door next
limited industries enterprises traders trading exports imports foods
""".split())
# company / place words that mark a "name" as a business, not a person
COMPANY_WORDS = set("""capital street forex pvt ltd medspa technologies technology solutions clinic salon holdings
financial investments securities exchange pharma hospital bank""".split())
STOP |= COMPANY_WORDS
BAD_ENDINGS = {"and", "of", "for", "the", "to", "in", "at", "with"}


def valid_person_name(name, brand=None, domain=None):
    """2-4 capitalized tokens, no stopwords/brand words/digits. -> cleaned name or None."""
    if not name or len(name) > 50 or re.search(r"[\d@/_#:|&+()\[\]{}<>!?=]", name):
        return None
    name = re.sub(r"\s+", " ", name.strip().strip(".,;-"))
    name = re.sub(r"^(?:dr|mr|mrs|ms|shri|smt|prof)\.?\s+", "", name, flags=re.I)
    if name.isupper() and len(name) > 4:
        name = name.title()
    toks = name.split(" ")
    if not 2 <= len(toks) <= 4:
        return None
    if not all(NAME_TOKEN.match(t) for t in toks):
        return None
    low = [t.lower().strip(".") for t in toks]
    if any(t in STOP for t in low) or low[-1] in BAD_ENDINGS:
        return None
    if sum(1 for t in toks if len(t.strip(".")) >= 2) < 2:
        return None
    if len(toks[-1].strip(".")) < 2:  # last name must be a real word
        return None
    bt = {t for t in re.split(r"[^a-z0-9]+", (brand or "").lower()) if len(t) >= 3}
    if domain:
        bt.add(domain.split(".")[0].lower())
    if name.lower() == (brand or "").lower() or (bt and sum(1 for t in low if t in bt) >= len(low) - 0 and len(low) >= 1 and all(t in bt for t in low)):
        return None
    if any(len(t) >= 4 and t in bt for t in low):  # name contains the brand word ("Nykaa Fashion")
        return None
    return name


# ---- title classification ----
_DEPT = [("influencer", r"influencer|creator|collab|ambassador|affiliate|community|social media|"
                        r"brand partnerships|talent partnerships|ugc"),
         ("partnerships", r"partnership|alliance|business development|\bbd\b"),
         ("pr", r"\bpr\b|public relations|communications?|\bpress\b|corporate comm"),
         ("ecommerce", r"e-?commerce|d2c|\bdtc\b|online business|marketplace"),
         ("growth", r"growth|performance|acquisition|\bseo\b|\bcrm\b|retention"),
         ("brand", r"brand|creative|influencer|collab|community|social media|content"),
         ("marketing", r"marketing|digital|campaign"),
         ("sales", r"\bsales\b|revenue|key accounts?")]
_TITLE_OK = re.compile(r"\b(co-?founders?|founders?|ceo|cmo|coo|cto|cfo|cgo|cbo|cro|managing director|"
                       r"chief [a-z]+(?: [a-z]+)? officer|president|vp|vice president|head|director|manager|lead|"
                       r"owner|proprietor|chairman|chairperson|md|executive|specialist|associate|coordinator)\b", re.I)


_BAD_WORDS = ("message", "note", "bio", "bios", "review", "verified", "customer", "story", "quote", "book", "author",
              "former", "ex", "previous", "door", "our", "the", "a", "an", "from", "with", "meet", "about", "what",
              "why", "how")
_BAD_TITLE = re.compile(r"[()\[\]\d]|(?<![\w-])(?:" + "|".join(_BAD_WORDS) + r")(?![\w-])")


def classify_title(title):
    """-> (seniority, department) for a plausible decision-maker title, else None."""
    t = re.sub(r"\s+", " ", (title or "").strip().lower())
    if not t or len(t) > 70 or not _TITLE_OK.search(t) or _BAD_TITLE.search(t):
        return None
    dept = next((d for d, p in _DEPT if re.search(p, t)), None)
    if re.search(r"co-?founder|\bfounders?\b|\bowner\b|proprietor", t):
        return "founder", dept if dept else "founders"
    if re.search(r"\bchief\b|\bceo\b|\bcmo\b|\bcoo\b|\bcto\b|\bcfo\b|\bcgo\b|\bcbo\b|\bcro\b|managing director|"
                 r"^md$|chairman|chairperson|^president", t):
        if re.search(r"\bcmo\b|chief marketing", t):
            return "c_level", "marketing"
        if re.search(r"\bcgo\b|chief growth", t):
            return "c_level", "growth"
        if re.search(r"\bcbo\b|chief brand", t):
            return "c_level", "brand"
        if re.search(r"\bcro\b|chief revenue", t):
            return "c_level", "sales"
        return "c_level", dept or "other"
    if dept is None:
        return None  # head/manager/VP of an unrelated or unknown function: not interesting, avoid noise
    if re.search(r"\bvp\b|vice president", t):
        return "vp", dept
    if re.search(r"\bhead\b|\bdirector\b", t):
        return "head", dept
    if re.search(r"\bmanager\b|\blead\b", t):
        return "manager", dept
    if dept in ("influencer", "brand") and re.search(r"\b(?:executive|specialist|associate|coordinator)\b", t):
        return "manager", dept
    return None


def persona_score(seniority, department, employees=None):
    """0-100: how likely this person is the right one for an influencer-marketing pitch."""
    if department == "influencer":
        return 100
    if department == "brand":
        return 90
    if department in ("marketing", "growth"):
        return 85 if seniority in ("c_level", "vp", "head") else 70
    if seniority == "founder":
        return 92 if employees is not None and employees < 50 else 80
    if seniority == "c_level":
        return 60
    return 40


def _clean_title(seg):
    seg = re.sub(r"\s+", " ", seg.strip(" \t,;:-–—|•·"))
    return seg[:70]


_SPLIT = re.compile(r"\s*[|•·–—,:]\s*|\s+-\s+|\s+@\s+")
_AT_OTHER = re.compile(r"\b(?:at|@)\s+([A-Z][\w&\.\-]+)")
_PROSE = [re.compile(r"(?:co-?)?founded\s+(?:in\s+\d{4}\s+)?by\s+((?:[A-Z][a-z]+\.?\s?){2,3})(?:\s+and\s+((?:[A-Z][a-z]+\s?){2,3}))?"),
          re.compile(r"((?:[A-Z][a-z]+\s){1,2}[A-Z][a-z]+),\s+(?:the\s+)?(co-?founder|founder|ceo)\b", re.I),
          re.compile(r"((?:[A-Z][a-z]+\s){1,2}[A-Z][a-z]+)\s+(?:is|was)\s+the\s+(?:co-?)?(founder|ceo)\b")]


_OTHER_BRAND = re.compile(r"\b(?:founder|co-?founder|ceo|owner|chairman|president|md)\b[\s,]*(?:of|at|@)\s+"
                          r"(?:the\s+)?([A-Za-z0-9][\w&.\-]*(?:\s+[A-Z][\w&.\-]*)?)", re.I)
_NOT_BRANDS = {"the", "our", "a", "an", "marketing", "growth", "sales", "brand", "operations", "product", "company",
               "business", "group", "team", "india", "digital", "finance", "technology"}


def other_brand_title(title, brand, domain):
    """'Founder of Zomato' on another brand's page -> True (wrong company). Same-brand / generic -> False."""
    m = _OTHER_BRAND.search(title or "")
    if not m:
        return False
    other = re.sub(r"[^a-z0-9]+", "", m.group(1).lower())
    if not other or other in _NOT_BRANDS:
        return False
    mine = re.sub(r"[^a-z0-9]+", "", (brand or "").lower()) + "|" + re.sub(r"[^a-z0-9]+", "", (domain or "").split(".")[0].lower())
    mine = [x for x in mine.split("|") if x]
    return not any(other in x or x in other for x in mine)


def _person(name, title, brand, domain, url, source, linkedin=None):
    n = valid_person_name(name, brand, domain)
    if not n or other_brand_title(title, brand, domain):
        return None
    c = classify_title(title)
    if not c:
        return None
    return {"name": n, "title": _clean_title(title), "seniority": c[0], "department": c[1],
            "linkedin_url": linkedin, "source": source, "source_url": url}


def _jsonld_people(html, url, brand, domain):
    out = []
    try:
        data = extruct.extract(html, base_url=url, syntaxes=["json-ld"], uniform=True, errors="ignore")
    except Exception:
        return out
    stack = list(data.get("json-ld", []))
    seen = 0
    while stack and seen < 400:
        it = stack.pop()
        seen += 1
        if isinstance(it, list):
            stack.extend(it)
            continue
        if not isinstance(it, dict):
            continue
        t = it.get("@type")
        ts = [x.lower() for x in ([t] if isinstance(t, str) else (t or [])) if isinstance(x, str)]
        if "person" in ts and isinstance(it.get("name"), str):
            title = it.get("jobTitle") if isinstance(it.get("jobTitle"), str) else ""
            same = it.get("sameAs")
            same = [same] if isinstance(same, str) else (same or [])
            li = next((s for s in same if isinstance(s, str) and "linkedin.com/in/" in s), None)
            p = _person(it["name"], title, brand, domain, url, "jsonld", normalize_li(li) if li else None)
            if p:
                out.append(p)
        if any(x in ts for x in ("organization", "corporation", "onlinestore", "localbusiness", "brand")):
            for key, title in (("founder", "Founder"), ("founders", "Founder"), ("employee", None), ("member", None)):
                v = it.get(key)
                for x in ([v] if isinstance(v, dict) else (v if isinstance(v, list) else [])):
                    if isinstance(x, dict) and isinstance(x.get("name"), str):
                        tt = title or (x.get("jobTitle") if isinstance(x.get("jobTitle"), str) else "")
                        p = _person(x["name"], tt, brand, domain, url, "jsonld")
                        if p:
                            out.append(p)
        for v in it.values():
            if isinstance(v, (dict, list)):
                stack.append(v)
    return out


def normalize_li(url):
    """Personal LinkedIn profile URL -> canonical, else None. Never fetched, only stored."""
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return None
    host = (p.hostname or "").lower().replace("www.", "")
    seg = [s for s in p.path.split("/") if s]
    if host.endswith("linkedin.com") and len(seg) >= 2 and seg[0] == "in" and re.fullmatch(r"[\w\-%.]{3,100}", seg[1]):
        return f"https://www.linkedin.com/in/{seg[1]}/"
    return None


def _text_lines(tree):
    tree.strip_tags(["script", "style", "noscript", "svg"])
    if not tree.body:
        return []
    raw = tree.body.text(separator="\n", strip=True)
    return [l.strip() for l in raw.split("\n") if l.strip()]


def _heuristic_people(lines, brand, domain, url, is_people_page):
    out = []
    for i, line in enumerate(lines):
        if len(line) > 90 or not _TITLE_OK.search(line):
            continue
        m = _AT_OTHER.search(line)
        if m and brand and m.group(1).lower() not in (brand or "").lower() and m.group(1).lower() != domain.split(".")[0]:
            continue  # "Head of Marketing at SomeOtherCo" (testimonial / quote)
        segs = [s for s in _SPLIT.split(line) if s]
        name = title = None
        for s in segs:
            if not name and valid_person_name(s, brand, domain):
                name = s
            elif not title and classify_title(s):
                title = s
        if name and not title and classify_title(line.replace(name, "")):
            title = line.replace(name, "").strip(" ,-|:")
        if not name:
            # title-only line (card layout): the name is on a neighbouring line
            title = title or (line if classify_title(line) else None)
            if not title:
                continue
            for j in (i - 1, i + 1, i - 2):
                if 0 <= j < len(lines) and valid_person_name(lines[j], brand, domain) and len(lines[j]) <= 40:
                    name = lines[j]
                    break
        if name and title and (is_people_page or classify_title(title)[0] in ("founder", "c_level")):
            p = _person(name, title, brand, domain, url, "website")
            if p:
                out.append(p)
    return out


def _prose_people(text, brand, domain, url):
    out = []
    for rx in _PROSE:
        for m in rx.finditer(text[:60_000]):
            g = [x for x in m.groups() if x]
            if rx is _PROSE[0]:
                names, title = g, "Founder"
            else:
                names, title = g[:1], g[1].title() if len(g) > 1 else "Founder"
            for n in names:
                p = _person(n.strip(), "Co-founder" if "co" in title.lower() else title, brand, domain, url, "website")
                if p:
                    out.append(p)
    return out


def extract_people(html, url, brand=None, domain=None):
    """-> (people list of dicts, linkedin_people list of profile URLs found on the page)."""
    path = urlsplit(url).path
    is_people = bool(PEOPLE_PATH.search(path))
    li_urls = []
    tree = LexborHTMLParser(html)
    for a in tree.css("a[href]"):
        li = normalize_li(a.attributes.get("href") or "")
        if li and li not in li_urls:
            li_urls.append(li)
    people = _jsonld_people(html, url, brand, domain or "")
    for node in tree.css("blockquote, [class*=testimonial], [id*=testimonial], [class*=review], [id*=review], "
                         "[class*=Testimonial], [class*=Review]"):
        node.decompose()  # customer quotes: the "name - Head of X" in there is not this brand's team
    lines = _text_lines(tree)
    if is_people or path in ("", "/"):
        people += _heuristic_people(lines, brand, domain or "", url, is_people)
        people += _prose_people(" ".join(lines), brand, domain or "", url)
    # de-dup by name, prefer richer record
    best = {}
    for p in people:
        k = p["name"].lower()
        if k not in best or (not best[k].get("linkedin_url") and p.get("linkedin_url")):
            best[k] = {**best.get(k, {}), **{a: b for a, b in p.items() if b}}
    return list(best.values())[:12], li_urls[:20]


def link_li_to_people(people, li_urls):
    """Attach a /in/ URL to a person when the slug resembles the name (first/last tokens)."""
    for p in people:
        if p.get("linkedin_url"):
            continue
        toks = [t.lower().strip(".") for t in p["name"].split()]
        for u in li_urls:
            slug = u.rstrip("/").rsplit("/", 1)[-1].lower()
            if toks[0] in slug and (len(toks[-1]) < 2 or toks[-1] in slug):
                p["linkedin_url"] = u
                break
    return people


# ---- cleanup of already-stored people ----
_TESTIMONIAL = re.compile(r"testimonial|reviews?\b|verified (?:buyer|purchase|customer)|what (?:our )?customers|"
                          r"customers? (?:say|love)|happy customers|rated|stars?\b", re.I)


def prune_reason(person, lead):
    """Why a stored person looks like a false positive, or None. `person`/`lead` are rows/dicts."""
    name = person["name"] or ""
    toks = {t.lower().strip(".,") for t in name.split()}
    bad = toks & COMPANY_WORDS
    if bad:
        return "company word in name: " + ", ".join(sorted(bad))
    if other_brand_title(person["title"], lead["name"], lead["domain"]):
        return "title names a different brand"
    text = lead["page_text"] or ""
    if name and text and person["source"] == "website":
        for m in re.finditer(re.escape(name), text):
            window = text[max(0, m.start() - 160): m.end() + 160]
            if _TESTIMONIAL.search(window):
                return "name inside a testimonial/review block"
    return None


def prune(conn, dry_run=False):
    """Delete obvious false positives from `people` (plus queued tasks / list rows pointing at them).
    -> list of (person_id, name, lead domain, reason)."""
    removed = []
    rows = conn.execute("SELECT p.id, p.name, p.title, p.source, l.name AS lname, l.domain, l.page_text "
                        "FROM people p JOIN leads l ON l.id=p.lead_id").fetchall()
    for r in rows:
        why = prune_reason({"name": r["name"], "title": r["title"], "source": r["source"]},
                           {"name": r["lname"], "domain": r["domain"], "page_text": r["page_text"]})
        if why:
            removed.append((r["id"], r["name"], r["domain"], why))
    if removed and not dry_run:
        ids = [x[0] for x in removed]
        mark = ",".join("?" * len(ids))
        conn.execute(f"DELETE FROM outreach_tasks WHERE person_id IN ({mark})", ids)
        conn.execute(f"DELETE FROM list_items WHERE item_id IN ({mark}) AND list_id IN "
                     "(SELECT id FROM lists WHERE kind='people')", ids)
        conn.execute(f"DELETE FROM people WHERE id IN ({mark})", ids)
        conn.commit()
    return removed
