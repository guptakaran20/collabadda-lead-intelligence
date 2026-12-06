"""Shops/businesses with a website tag from OpenStreetMap via Overpass (ODbL data). Off by default."""
import time

import httpx

from .. import dedupe, db
from ..net import UA

ENDPOINT = "https://overpass-api.de/api/interpreter"


def discover(conn, cfg, limit):
    osm = cfg.get("osm", {})
    created = 0
    for city in osm.get("cities", []):
        if created >= limit:
            break
        q = (f'[out:json][timeout:90];area["name"="{city}"]["boundary"="administrative"]->.a;'
             f'(nwr["shop"]["website"](area.a);nwr["office"]["website"](area.a););'
             f'out tags {int(limit) * 3};')
        try:
            r = httpx.post(ENDPOINT, data={"data": q}, timeout=120, headers={"User-Agent": UA})
            r.raise_for_status()
            els = r.json().get("elements", [])
        except httpx.HTTPError as e:
            print(f"  osm {city}: {type(e).__name__}")
            continue
        for el in els:
            t = el.get("tags", {})
            lead_id, new = dedupe.add_lead(
                conn, t.get("website", ""), "osm", f"{el.get('type')}/{el.get('id')}", name=t.get("name"),
                city=t.get("addr:city") or city, country=osm.get("country_name"),
                industry=t.get("shop") or t.get("office"))
            if lead_id:
                for plat, key in (("instagram", "contact:instagram"), ("facebook", "contact:facebook")):
                    if t.get(key):
                        from ..extract import normalize_social
                        n = normalize_social(t[key] if "/" in t[key] else f"https://{plat}.com/{t[key]}")
                        if n:
                            db.add_social(conn, lead_id, n[0], n[1], n[2], "osm",
                                          f"https://www.openstreetmap.org/{el.get('type')}/{el.get('id')}")
                for key in ("email", "contact:email"):
                    if t.get(key):
                        db.add_contact(conn, lead_id, "email", t[key].lower(),
                                       f"https://www.openstreetmap.org/{el.get('type')}/{el.get('id')}", "osm")
                conn.commit()
            created += new
            if created >= limit:
                break
        time.sleep(5)
    print(f"osm: {created} new leads")
    return created
