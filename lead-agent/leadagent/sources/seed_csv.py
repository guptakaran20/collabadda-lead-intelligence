"""Import user CSVs from data/seeds/*.csv. Columns (any subset): name, website, instagram, linkedin,
facebook, twitter/x, youtube, email, phone, country, city, industry."""
import csv

from .. import db, dedupe
from ..extract import clean_email, normalize_social, parse_phone

SEEDS = db.ROOT / "data" / "seeds"
URL_FMT = {"instagram": "https://instagram.com/{}", "linkedin": "https://linkedin.com/company/{}",
           "facebook": "https://facebook.com/{}", "twitter": "https://x.com/{}", "x": "https://x.com/{}",
           "youtube": "https://youtube.com/@{}"}


def discover(conn, cfg, limit):
    region = cfg.get("default_region", "IN")
    created = 0
    for path in sorted(SEEDS.glob("*.csv")):
        with open(path, newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                if created >= limit:
                    break
                r = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
                if not r.get("website"):
                    continue
                lead_id, new = dedupe.add_lead(
                    conn, r["website"], "csv", path.name, name=r.get("name") or None, country=r.get("country") or None,
                    city=r.get("city") or None, industry=r.get("industry") or None)
                if lead_id is None:
                    continue
                created += new
                src = f"csv:{path.name}"
                for col, fmt in URL_FMT.items():
                    val = r.get(col)
                    if val:
                        n = normalize_social(val if val.startswith("http") else fmt.format(val.lstrip("@")))
                        if n:
                            db.add_social(conn, lead_id, n[0], n[1], n[2], "csv", src)
                if clean_email(r.get("email", "")):
                    db.add_contact(conn, lead_id, "email", clean_email(r["email"]), src, "csv")
                if r.get("phone") and parse_phone(r["phone"], region):
                    db.add_contact(conn, lead_id, "phone", parse_phone(r["phone"], region), src, "csv")
                conn.commit()
    print(f"csv: {created} new leads")
    return created
