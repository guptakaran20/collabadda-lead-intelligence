"""Firmographics + founders from Wikidata for leads that came from Wikidata (QID in `sources`).
Cheap VALUES queries over item QIDs only, POST, 2 s apart (heavy queries get IPs banned)."""
import re
import time

import httpx

from . import db
from .net import UA
from .people import valid_person_name

ENDPOINT = "https://query.wikidata.org/sparql"
BATCH = 40


def build_query(qids):
    items = " ".join(f"wd:{q}" for q in qids)
    return f"""SELECT ?item ?inc ?emp ?cityLabel ?founderLabel ?fli ?ceoLabel ?cli ?li WHERE {{
  VALUES ?item {{ {items} }}
  OPTIONAL {{ ?item wdt:P571 ?inc }} OPTIONAL {{ ?item wdt:P1128 ?emp }} OPTIONAL {{ ?item wdt:P159 ?city }}
  OPTIONAL {{ ?item wdt:P112 ?founder . OPTIONAL {{ ?founder wdt:P6634 ?fli }} }}
  OPTIONAL {{ ?item wdt:P169 ?ceo . OPTIONAL {{ ?ceo wdt:P6634 ?cli }} }}
  OPTIONAL {{ ?item wdt:P4264 ?li }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}"""


def _post(query, retries=3):
    for attempt in range(retries):
        try:
            r = httpx.post(ENDPOINT, data={"query": query}, timeout=90,
                           headers={"User-Agent": UA, "Accept": "application/sparql-results+json"})
            if r.status_code == 429:
                wait = int(r.headers.get("retry-after", "10"))
                if wait > 120:
                    print(f"  wikidata rate-limited us for {wait}s - try again later")
                    return None
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r.json()["results"]["bindings"]
        except httpx.HTTPError as e:
            print(f"  wikidata error ({type(e).__name__}), retry {attempt + 1}")
            time.sleep(5 * (attempt + 1))
    return None


def parse_rows(rows):
    """-> {qid: {founded_year, employees, hq_city, li, founders: {name: li_id}, ceos: {name: li_id}}}"""
    out = {}
    for r in rows:
        v = lambda k: r.get(k, {}).get("value")
        q = v("item").rsplit("/", 1)[-1]
        it = out.setdefault(q, {"founders": {}, "ceos": {}, "founded_year": None, "employees": None,
                                "hq_city": None, "li": None})
        inc = v("inc")
        if inc and re.match(r"-?\d{4}", inc) and not inc.startswith("-"):
            y = int(inc[:4])
            it["founded_year"] = min(y, it["founded_year"]) if it["founded_year"] else y
        emp = v("emp")
        if emp and re.fullmatch(r"\d+(\.\d+)?", emp):
            it["employees"] = max(int(float(emp)), it["employees"] or 0)
        c = v("cityLabel")
        if c and not re.fullmatch(r"Q\d+", c):
            it["hq_city"] = it["hq_city"] or c
        if v("li"):
            it["li"] = it["li"] or v("li")
        for key, nk, lk in (("founders", "founderLabel", "fli"), ("ceos", "ceoLabel", "cli")):
            n = v(nk)
            if n and not re.fullmatch(r"Q\d+", n):
                it[key].setdefault(n, v(lk))
    return out


def lead_qids(conn, limit=None, stale_only=True, lead_ids=None):
    q = ("SELECT l.id, l.domain, s.source_ref AS qid FROM leads l JOIN sources s ON s.lead_id=l.id "
         "WHERE s.source_name='wikidata' AND s.source_ref LIKE 'Q%'")
    if lead_ids is not None:
        q += " AND l.id IN (%s)" % ",".join(str(int(i)) for i in lead_ids)
    elif stale_only:
        q += " AND l.last_enriched_at IS NULL"
    q += " ORDER BY l.id"
    if limit:
        q += f" LIMIT {int(limit)}"
    return conn.execute(q).fetchall()


def apply(conn, lead, data):
    qid = lead["qid"]
    src = f"https://www.wikidata.org/wiki/{qid}"
    upd = {"last_enriched_at": db.now()}
    for k in ("founded_year", "employees", "hq_city"):
        if data[k]:
            upd[k] = data[k]
    if data["li"]:
        upd["linkedin_company_url"] = f"https://www.linkedin.com/company/{data['li'].strip('/')}/"
    # keep website-found company page if already set
    row = conn.execute("SELECT linkedin_company_url FROM leads WHERE id=?", (lead["id"],)).fetchone()
    if row["linkedin_company_url"]:
        upd.pop("linkedin_company_url", None)
    db.update_lead(conn, lead["id"], **upd)
    n = 0
    for key, title, sen in (("founders", "Founder", "founder"), ("ceos", "CEO", "c_level")):
        for name, li_id in data[key].items():
            nm = valid_person_name(name)
            if not nm:
                continue
            li = f"https://www.linkedin.com/in/{li_id}/" if li_id else None
            n += db.add_person(conn, lead["id"], nm, title, sen, "founders" if sen == "founder" else "other", li,
                               "wikidata", src)
    return n


def enrich(conn, limit=None, stale_only=True, lead_ids=None):
    """-> (leads updated, people added). Leads without a QID just get last_enriched_at stamped by the caller."""
    leads = lead_qids(conn, limit, stale_only, lead_ids)
    by_qid = {l["qid"]: l for l in leads}
    qids = list(by_qid)
    updated = people = 0
    for i in range(0, len(qids), BATCH):
        rows = _post(build_query(qids[i:i + BATCH]))
        if rows is None:
            break
        parsed = parse_rows(rows)
        for q in qids[i:i + BATCH]:
            data = parsed.get(q) or {"founders": {}, "ceos": {}, "founded_year": None, "employees": None,
                                     "hq_city": None, "li": None}
            people += apply(conn, by_qid[q], data)
            updated += 1
        conn.commit()
        time.sleep(2)
    return updated, people
