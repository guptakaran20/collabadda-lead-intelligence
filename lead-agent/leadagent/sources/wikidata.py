"""Companies/brands from Wikidata (public SPARQL endpoint, CC0 data)."""
import time

import httpx

from .. import db, dedupe
from ..net import UA

ENDPOINT = "https://query.wikidata.org/sparql"
PAGE = 100


def items_query(country_qid, industry_qid, limit=1000):
    # Cheap query: one industry + one country, no sorting/paging (heavier shapes time out on WDQS).
    return f"""SELECT DISTINCT ?item WHERE {{
  ?item wdt:P452 wd:{industry_qid} .
  ?item wdt:P17 wd:{country_qid} .
  ?item wdt:P856 ?w .
}} LIMIT {limit}"""


def build_query(item_qids):
    items = " ".join(f"wd:{q}" for q in item_qids)
    return f"""
SELECT ?item ?itemLabel ?website ?ig ?li ?fb ?tw ?yt ?indLabel ?cityLabel ?countryLabel WHERE {{
  VALUES ?item {{ {items} }}
  ?item wdt:P856 ?website .
  OPTIONAL {{ ?item wdt:P2003 ?ig }} OPTIONAL {{ ?item wdt:P4264 ?li }} OPTIONAL {{ ?item wdt:P2013 ?fb }}
  OPTIONAL {{ ?item wdt:P2002 ?tw }} OPTIONAL {{ ?item wdt:P2397 ?yt }}
  OPTIONAL {{ ?item wdt:P452 ?ind }} OPTIONAL {{ ?item wdt:P159 ?city }} OPTIONAL {{ ?item wdt:P17 ?country }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}"""


def _run(query, retries=3):
    for attempt in range(retries):
        try:
            r = httpx.post(ENDPOINT, data={"query": query}, timeout=90,
                          headers={"User-Agent": UA, "Accept": "application/sparql-results+json"})
            if r.status_code == 429:
                wait = int(r.headers.get("retry-after", "10"))
                if wait > 120:
                    print(f"  wikidata rate-limited us for {wait}s - try again later")
                    return []
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r.json()["results"]["bindings"]
        except httpx.HTTPError as e:
            print(f"  wikidata error ({type(e).__name__}), retry {attempt + 1}")
            time.sleep(5 * (attempt + 1))
    return []


def _group(rows):
    items = {}
    for r in rows:
        v = lambda k: r.get(k, {}).get("value")
        it = items.setdefault(v("item"), {"websites": [], "ind": [], "ig": set(), "li": set(), "fb": set(),
                                          "tw": set(), "yt": set()})
        it["name"] = v("itemLabel")
        it["city"] = it.get("city") or v("cityLabel")
        it["country"] = it.get("country") or v("countryLabel")
        for k, key in (("website", "websites"), ("indLabel", "ind")):
            if v(k) and v(k) not in it[key]:
                it[key].append(v(k))
        for k in ("ig", "li", "fb", "tw", "yt"):
            if v(k):
                it[k].add(v(k))
    return items


def discover(conn, cfg, limit):
    wd = cfg.get("wikidata", {})
    countries = [c["qid"] for c in cfg["target_countries"]]
    industries = [i["qid"] for i in cfg["industries"]]
    created = seen = 0
    qids = []
    for c in countries:
        for ind in industries:
            for r in _run(items_query(c, ind)):
                q = r["item"]["value"].rsplit("/", 1)[-1]
                if q not in qids:
                    qids.append(q)
            time.sleep(2)
    print(f"  wikidata: {len(qids)} candidate items")
    for start in range(0, len(qids), PAGE):
        if created >= limit:
            break
        rows = _run(build_query(qids[start:start + PAGE]))
        if not rows:
            continue
        for ref, it in _group(rows).items():
            seen += 1
            if not it["websites"]:
                continue
            name = it["name"] if it["name"] and not it["name"].startswith("Q") else None
            lead_id, new = dedupe.add_lead(
                conn, it["websites"][0], "wikidata", ref.rsplit("/", 1)[-1], name=name,
                country=it["country"], city=it["city"], industry=", ".join(it["ind"][:2]) or None)
            if lead_id is None:
                continue
            src = f"https://www.wikidata.org/wiki/{ref.rsplit('/', 1)[-1]}"
            for plat, key, fmt in (("instagram", "ig", "https://www.instagram.com/{}/"),
                                   ("linkedin", "li", "https://www.linkedin.com/company/{}/"),
                                   ("facebook", "fb", "https://www.facebook.com/{}"),
                                   ("x", "tw", "https://x.com/{}"),
                                   ("youtube", "yt", "https://www.youtube.com/channel/{}")):
                for h in it[key]:
                    h = h.strip().strip("/")
                    db.add_social(conn, lead_id, plat, h.lower() if plat != "youtube" else h, fmt.format(h),
                                  "wikidata", src)
            conn.commit()
            created += new
            if created >= limit:
                break
        time.sleep(2)
    print(f"wikidata: {created} new leads ({seen} items seen)")
    return created
