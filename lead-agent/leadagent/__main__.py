import argparse
import asyncio
import sys

import yaml

from . import crawler, db, emailfinder, enrich, firmo, pipeline as pipelinemod, settings as appsettings, smtpverify
from . import people as peoplemod
from . import people_search
from .sources import instagram, osm, seed_csv, wikidata


def _quiet_unraisable(u):
    # Windows proactor/playwright pipes emit harmless "closed pipe" errors at interpreter shutdown
    if u.exc_type is ValueError and "closed pipe" in str(u.exc_value):
        return
    sys.__unraisablehook__(u)


sys.unraisablehook = _quiet_unraisable


def load_config():
    with open(db.ROOT / "config.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def cmd_discover(conn, cfg, limit, sources=None):
    limit = limit or cfg.get("limits", {}).get("discover", 200)
    mods = {"wikidata": wikidata, "csv": seed_csv, "osm": osm}
    names = sources or ["wikidata", "csv"] + (["osm"] if cfg.get("osm", {}).get("enabled") else [])
    for n in names:
        mods[n].discover(conn, cfg, limit)


ENGINES = ("builtin", "scrapy")


def _crawl(conn, cfg, leads, label, engine="builtin", **kw):
    lc = cfg.get("limits", {})
    print(f"{label}: {len(leads)} leads")
    if not leads:
        return 0, 0
    if engine == "scrapy":
        from .scrapy_engine import runner
        ok, failed = runner.crawl_all(conn, leads, cfg.get("default_region", "IN"), lc.get("concurrency", 10),
                                      lc.get("min_delay_seconds", 1.0), mode=kw.get("mode", "full"))
        print(f"{label}: {ok} ok, {failed} failed")
        return ok, failed
    ok, failed = asyncio.run(crawler.crawl_all(conn, leads, cfg.get("default_region", "IN"),
                                               lc.get("concurrency", 10), lc.get("min_delay_seconds", 1.0), **kw))
    print(f"{label}: {ok} ok, {failed} failed")
    return ok, failed


def cmd_crawl(conn, cfg, limit, retry_failed=False, no_browser=False, engine="builtin", recrawl=False):
    lc = cfg.get("limits", {})
    if engine not in ENGINES:
        raise SystemExit(f"unknown engine {engine!r}; use one of {', '.join(ENGINES)}")
    if recrawl:  # explicit re-crawl of already-crawled leads (benchmarking); contacts are INSERT OR IGNORE
        return _crawl(conn, cfg, db.crawled_leads(conn, limit or lc.get("crawl", 200)), f"crawl --recrawl [{engine}]",
                      engine=engine, use_browser=not no_browser)
    if retry_failed:  # re-run failed leads straight through headless Chromium
        return _crawl(conn, cfg, db.failed_leads(conn, limit), "crawl --retry-failed",
                      use_browser=not no_browser, force_browser=True)  # always the builtin (needs Chromium)
    return _crawl(conn, cfg, db.leads_to_crawl(conn, limit or lc.get("crawl", 200)), f"crawl [{engine}]",
                  engine=engine, use_browser=not no_browser)


def cmd_recrawl(conn, cfg, days, limit):
    return _crawl(conn, cfg, db.leads_to_recrawl(conn, days, limit), f"recrawl (>{days}d old)")


def cmd_company(conn, cfg, limit):
    leads = db.leads_for_company(conn, limit)
    ids = [l["id"] for l in leads]
    n, fnd = firmo.enrich(conn, lead_ids=ids) if ids else (0, 0)
    print(f"enrich-company: wikidata firmographics for {n} leads (+{fnd} founders/CEOs)")
    _crawl(conn, cfg, leads, "enrich-company (tech stack)", mode="company")
    if ids:
        conn.execute("UPDATE leads SET last_enriched_at=? WHERE last_enriched_at IS NULL AND id IN (%s)"
                     % ",".join(map(str, ids)), (db.now(),))
        conn.commit()


def cmd_prune(conn, dry_run=False):
    removed = peoplemod.prune(conn, dry_run)
    for pid, name, domain, why in removed:
        print(f"  {'would remove' if dry_run else 'removed'} #{pid} {name} ({domain}): {why}")
    print(f"people --prune: {len(removed)} {'would be ' if dry_run else ''}removed")


def cmd_people(conn, cfg, limit):
    leads = db.leads_for_people(conn, limit)
    ids = [l["id"] for l in leads]
    if not ids:
        print("people: nothing to do")
        return
    n, fnd = firmo.enrich(conn, lead_ids=ids)
    print(f"people: wikidata founders/CEOs +{fnd}")
    _crawl(conn, cfg, leads, "people (about/team pages)", mode="people")
    res = emailfinder.find_emails_for_people(conn, set(ids))
    conn.execute("UPDATE leads SET people_checked_at=? WHERE id IN (%s)" % ",".join(map(str, ids)), (db.now(),))
    conn.commit()
    print(f"people: email finder {res}")


def cmd_verify(conn, cfg, limit, guesses, yes):
    cfg = appsettings.effective_cfg(conn, cfg)  # DB setting (Agents page toggle) overrides config.yaml
    sc = smtpverify.smtp_cfg(cfg)
    if not (sc["enabled"] or yes):
        print("verify-emails is disabled (turn it on in the Agents page or set smtp_verify.enabled: true). It connects to recipients' mail servers on "
              "port 25 (RCPT TO only, never DATA). Pass --yes or enable it in config.yaml to run.")
        return
    limit = limit or 100
    v = smtpverify.verify_contacts(conn, cfg, limit)
    print(f"verify-emails contacts: {v.stats}")
    if guesses:
        v, counts = smtpverify.verify_guesses(conn, cfg, limit)
        print(f"verify-emails guesses: {counts} {v.stats}")


def cmd_pipeline(conn, cfg, a):
    steps = [x.strip() for x in a.steps.split(",") if x.strip()]
    opts = {k: v for k, v in {"engine": a.engine, "cc_candidates": a.cc_candidates, "tld": a.tld, "ai_limit": a.ai_limit,
                              "crawl_limit": a.crawl_limit, "verify_limit": a.verify_limit,
                              "recrawl_days": a.recrawl_days, "search_limit": a.search_limit, "brand_limit": a.brand_limit, "verify_backend": a.verify_backend}.items() if v is not None}
    opts["guesses"] = a.guesses
    try:
        clean = pipelinemod.validate({"steps": steps, **{k: v for k, v in opts.items() if k not in ("guesses", "verify_backend")}})
    except pipelinemod.PipelineParamError as e:
        print(f"pipeline: {e}")
        return 2
    if a.verify_backend and a.verify_backend not in appsettings.BACKENDS:
        print("pipeline: --verify-backend must be builtin or reacher")
        return 2
    results = pipelinemod.run(conn, cfg, clean["steps"], opts, a.stop_on_error, cli=sys.modules[__name__])
    return 1 if any(r["status"] == "failed" for r in results) else 0


def cmd_brands(conn, a):
    from . import brandfinder
    from .sources import brandlists
    if a.brands_cmd == "fetch":
        brandlists.fetch_lists(conn, a.which, a.file)
    elif a.brands_cmd == "resolve":
        brandfinder.resolve(conn, a.limit, a.search, a.dry_run)
    else:
        brandfinder.status(conn)
    return 0


def cmd_stats(conn):
    for k, v in {**db.stats(conn), **db.stats_extended(conn)}.items():
        print(f"{k:22} {v}")


def cmd_linkedin_profiles(conn, a):
    from . import linkedin_profiles as lp
    if a.li_cmd == "add":
        urls = list(a.urls)
        if a.file:
            with open(a.file, encoding="utf-8") as fh:
                urls += [ln.strip().split(",")[0] for ln in fh if ln.strip() and not ln.startswith("#")]
        print("linkedin-profiles:", lp.add_urls(conn, urls))
    elif a.li_cmd == "from-people":
        print("linkedin-profiles:", lp.queue_from_people(conn, a.limit))
    elif a.li_cmd == "run":
        out = lp.run(conn, a.limit)
        return 1 if out and out.get("stopped") in ("not connected", "blocked") else 0
    else:
        for k, v in lp.status(conn).items():
            print(f"{k:16} {v}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="leadagent", description="CollabAdda lead data agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("discover", "crawl", "enrich", "run", "people", "enrich-company"):
        p = sub.add_parser(name)
        p.add_argument("--limit", type=int, default=None)
        if name == "people":
            p.add_argument("--prune", action="store_true", help="delete obvious false-positive people and exit")
            p.add_argument("--dry-run", action="store_true", help="with --prune: only list what would be removed")
        if name == "crawl":
            p.add_argument("--retry-failed", action="store_true", help="re-run failed leads via headless Chromium")
            p.add_argument("--no-browser", action="store_true", help="disable the Chromium fallback")
            p.add_argument("--engine", choices=list(ENGINES), default="builtin", help="crawl engine (default builtin)")
            p.add_argument("--recrawl", action="store_true", help="re-crawl already-crawled leads (first N by id)")
        if name in ("discover", "run"):
            p.add_argument("--source", action="append", choices=["wikidata", "csv", "osm"])
        if name == "enrich":
            p.add_argument("--ai-limit", type=int, default=None, help="max leads to send to the AI provider")
            p.add_argument("--discovery", action="store_true", help="also AI-check discovery candidates (needs_ai)")
        if name == "run":
            p.add_argument("--with-instagram", action="store_true")
            p.add_argument("--people", action="store_true", help="also extract decision makers + guess emails")
            p.add_argument("--company", action="store_true", help="also firmographics + tech stack")
    p = sub.add_parser("instagram", help="Business Discovery lookups (needs IG_USER_ID + IG_ACCESS_TOKEN)")
    p.add_argument("--file", help="text file: one username or profile URL per line")
    p.add_argument("--limit", type=int, default=None)
    p = sub.add_parser("recrawl", help="refresh stale leads")
    p.add_argument("--older-than-days", type=int, default=30)
    p.add_argument("--limit", type=int, default=None)
    p = sub.add_parser("verify-emails", help="SMTP RCPT-only mailbox verification (off by default)")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--guesses", action="store_true", help="also verify pattern candidates for people")
    p.add_argument("--yes", action="store_true", help="confirm: connect to recipient mail servers on port 25")
    p = sub.add_parser("pipeline", help="run selected steps in a fixed order (discover -> crawl -> enrich -> score ...)")
    p.add_argument("--steps", required=True, help="comma list of: " + ",".join(pipelinemod.ORDER))
    p.add_argument("--engine", choices=list(pipelinemod.ENGINES), default=None, help="crawl engine (default scrapy)")
    p.add_argument("--cc-candidates", type=int, default=None, help="Common Crawl candidates to qualify (default 500)")
    p.add_argument("--tld", choices=list(pipelinemod.CC_TLDS), default=None)
    p.add_argument("--ai-limit", type=int, default=None)
    p.add_argument("--crawl-limit", type=int, default=None, help="leads per crawl/retry/company/people/recrawl step")
    p.add_argument("--verify-limit", type=int, default=None)
    p.add_argument("--verify-backend", choices=["builtin", "reacher"], default=None)
    p.add_argument("--recrawl-days", type=int, default=None)
    p.add_argument("--search-limit", type=int, default=None, help="people_search: leads to search (default 50)")
    p.add_argument("--brand-limit", type=int, default=None, help="discover_brandlists: brand names to resolve (default 200)")
    p.add_argument("--no-guesses", dest="guesses", action="store_false", help="verify_emails: skip pattern guesses")
    p.add_argument("--stop-on-error", action="store_true", help="abort at the first failed step (default: continue)")
    p = sub.add_parser("people-search", help="find marketing / influencer people via Google CSE or Brave search API (opt-in)")
    p.add_argument("--limit", type=int, default=None, help="max leads to search this run")
    p.add_argument("--provider", choices=["tavily", "brave", "google"], default=None)
    p.add_argument("--dry-run", action="store_true", help="list the queries only; no API calls, nothing saved")
    p = sub.add_parser("linkedin-profiles", help="read queued LinkedIn profile URLs with the connected account (opt-in, capped)")
    lp = p.add_subparsers(dest="li_cmd", required=True)
    q = lp.add_parser("add", help="queue profile URLs (args and/or --file with one URL per line)")
    q.add_argument("urls", nargs="*")
    q.add_argument("--file")
    q = lp.add_parser("from-people", help="queue profiles of people already in the database")
    q.add_argument("--limit", type=int, default=50)
    q = lp.add_parser("run", help="read pending profiles up to today's cap (LINKEDIN_DAILY_CAP, default 50)")
    q.add_argument("--limit", type=int, default=None)
    lp.add_parser("status")
    p = sub.add_parser("brands", help="brand-name lists (Shark Tank India, Purplle, file) -> official websites -> leads")
    bs = p.add_subparsers(dest="brands_cmd", required=True)
    q = bs.add_parser("fetch", help="download brand names into the brand_names table")
    q.add_argument("which", nargs="?", choices=["sharktank", "purplle", "all"], default="all")
    q.add_argument("--file", help=".txt (one name per line) or .csv (name[,website,category,city,description])")
    q = bs.add_parser("resolve", help="find + verify each name's official website, add leads")
    q.add_argument("--limit", type=int, default=200)
    q.add_argument("--search", type=int, default=0, help="Tavily fallback queries for names not found (default 0 = off)")
    q.add_argument("--dry-run", action="store_true", help="fetch + verify only; write nothing")
    bs.add_parser("status", help="counts by source and status, top not_found reasons")
    p = sub.add_parser("serve")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    sub.add_parser("stats")
    p = sub.add_parser("messaging", help="tick | send | status | sync-templates (WhatsApp Cloud API / email)")
    p.add_argument("rest", nargs=argparse.REMAINDER)
    p = sub.add_parser("backup", help="copy the database to data/backups (keeps the newest 14)")
    p.add_argument("--keep", type=int, default=None)
    sub.add_parser("health", help="database / disk / backup health check (exit 1 when degraded)")
    p = sub.add_parser("forget", help="erase a person / email / domain on request (DPDP) and suppress it")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--email")
    g.add_argument("--domain")
    g.add_argument("--person", type=int, help="people.id")
    p.add_argument("--no-suppress", action="store_true", help="do not keep a do-not-contact entry")
    a = ap.parse_args(argv)

    if a.cmd == "serve":
        import uvicorn
        uvicorn.run("leadagent.web.app:app", host=a.host, port=a.port)
        return
    cfg, conn = load_config(), db.connect()
    if a.cmd == "forget":
        from . import forget
        try:
            fn, val = (forget.forget_email, a.email) if a.email else (forget.forget_domain, a.domain) if a.domain                 else (forget.forget_person, a.person)
            print("forget:", fn(conn, val, suppress=not a.no_suppress))
        except Exception as e:  # noqa: BLE001 - ProspectError on bad input
            print(f"forget: {getattr(e, 'msg', e)}")
            return 1
        return
    if a.cmd == "messaging":
        from .messaging import main as messaging_main
        return messaging_main(a.rest, conn)
    if a.cmd == "backup":
        from . import ops
        print("backup:", ops.backup(conn, keep=a.keep))
        return 0
    if a.cmd == "health":
        from . import ops
        h = ops.health(conn)
        print(h)
        return 0 if h["status"] == "ok" else 1
    if a.cmd == "brands":
        return cmd_brands(conn, a)
    if a.cmd == "linkedin-profiles":
        return cmd_linkedin_profiles(conn, a)
    if a.cmd == "discover":
        cmd_discover(conn, cfg, a.limit, a.source)
    elif a.cmd == "crawl":
        cmd_crawl(conn, cfg, a.limit, a.retry_failed, a.no_browser, a.engine, a.recrawl)
    elif a.cmd == "recrawl":
        cmd_recrawl(conn, cfg, a.older_than_days, a.limit)
    elif a.cmd == "people-search":
        people_search.run(conn, a.limit, a.provider, a.dry_run)
    elif a.cmd == "people":
        cmd_prune(conn, a.dry_run) if a.prune else cmd_people(conn, cfg, a.limit)
    elif a.cmd == "enrich-company":
        cmd_company(conn, cfg, a.limit)
    elif a.cmd == "verify-emails":
        cmd_verify(conn, cfg, a.limit, a.guesses, a.yes)
    elif a.cmd == "enrich":
        enrich.run(conn, a.limit, ai_limit=a.ai_limit, discovery=a.discovery)
    elif a.cmd == "instagram":
        names = instagram.load_usernames(a.file) if a.file else []
        asyncio.run(instagram.run(conn, cfg, names, a.limit))
    elif a.cmd == "run":
        cmd_discover(conn, cfg, a.limit, a.source)
        cmd_crawl(conn, cfg, a.limit)
        if a.with_instagram:
            asyncio.run(instagram.run(conn, cfg, [], a.limit))
        if a.company:
            cmd_company(conn, cfg, a.limit)
        if a.people:
            cmd_people(conn, cfg, a.limit)
        enrich.run(conn, a.limit)
        cmd_stats(conn)
    elif a.cmd == "pipeline":
        return cmd_pipeline(conn, cfg, a)
    elif a.cmd == "stats":
        cmd_stats(conn)


if __name__ == "__main__":
    sys.exit(main())
