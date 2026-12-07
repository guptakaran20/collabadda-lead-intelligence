"""One-click full pipeline: runs the selected steps in a fixed order, each as its own phase with a log header,
per-step timing and a before/after stats delta. A failing step is recorded and the run continues unless
stop_on_error. Used by `python -m leadagent pipeline` and (as a subprocess) by the `pipeline` web job."""
import asyncio
import os
import re
import subprocess
import sys
import time

from . import db, settings

CC_TLDS = ("in,com", "in", "com")
ENGINES = ("scrapy", "builtin")

# fixed execution order; also the whitelist of step names
STEPS = [
    {"key": "discover_wikidata", "label": "Wikidata discovery", "group": "Discover", "opts": []},
    {"key": "discover_csv", "label": "Brands CSV import", "group": "Discover", "opts": []},
    {"key": "discover_brandlists", "label": "Brand lists (Shark Tank, Purplle)", "group": "Discover", "opts": ["brand_limit"]},
    {"key": "discover_commoncrawl", "label": "Common Crawl discovery", "group": "Discover", "opts": ["cc_candidates", "tld"]},
    {"key": "ai_brand_check", "label": "AI brand check", "group": "AI", "opts": ["ai_limit"]},
    {"key": "crawl", "label": "Read websites", "group": "Read & enrich", "opts": ["engine", "crawl_limit"]},
    {"key": "retry_failed", "label": "Retry failed sites (browser)", "group": "Read & enrich", "opts": ["crawl_limit"]},
    {"key": "company", "label": "Company profile", "group": "Read & enrich", "opts": ["crawl_limit"]},
    {"key": "people", "label": "Decision makers", "group": "Read & enrich", "opts": ["crawl_limit"]},
    {"key": "people_search", "label": "Influencer managers (search API)", "group": "Read & enrich", "opts": ["search_limit"]},
    {"key": "ai_score", "label": "Scoring + AI", "group": "AI", "opts": ["ai_limit"]},
    {"key": "verify_emails", "label": "Email verification", "group": "Verify & social", "opts": ["verify_limit"]},
    {"key": "instagram", "label": "Instagram lookup", "group": "Verify & social", "opts": []},
    {"key": "recrawl_old", "label": "Re-check old leads", "group": "Read & enrich", "opts": ["recrawl_days", "crawl_limit"]},
]
ORDER = [s["key"] for s in STEPS]
LABELS = {s["key"]: s["label"] for s in STEPS}

INT_OPTS = {"cc_candidates": (1, 100000), "ai_limit": (1, 100000), "crawl_limit": (1, 100000),
            "verify_limit": (1, 100000), "recrawl_days": (1, 3650),
            "search_limit": (1, 10000), "brand_limit": (1, 5000)}

PRESETS = {
    "full": {"label": "Full (recommended)",
             "params": {"steps": ["discover_wikidata", "discover_csv", "discover_brandlists", "discover_commoncrawl",
                                  "ai_brand_check", "crawl",
                                  "retry_failed", "company", "people", "ai_score"],
                        "engine": "scrapy", "cc_candidates": 500, "tld": "in,com", "ai_limit": 100, "brand_limit": 200}},
    "quick": {"label": "Quick refresh",
              "params": {"steps": ["crawl", "company", "people", "ai_score"], "engine": "scrapy", "ai_limit": 100}},
    "discovery": {"label": "Discovery only",
                  "params": {"steps": ["discover_wikidata", "discover_csv", "discover_brandlists", "discover_commoncrawl",
                                       "ai_brand_check"],
                             "cc_candidates": 500, "tld": "in,com", "ai_limit": 100, "brand_limit": 200}},
}


class PipelineParamError(ValueError):
    pass


class Skip(Exception):
    """Raised by a step to mark itself skipped (with a note)."""


def validate(params):
    """Strict whitelist validation -> clean dict (steps in fixed order). Raises PipelineParamError."""
    if not isinstance(params, dict):
        raise PipelineParamError("params must be an object")
    allowed = {"steps", "engine", "tld", "guesses", "stop_on_error", *INT_OPTS}
    extra = set(params) - allowed
    if extra:
        raise PipelineParamError("Unknown option: " + ", ".join(sorted(map(str, extra))))
    steps = params.get("steps")
    if not isinstance(steps, list) or not steps:
        raise PipelineParamError("steps must be a non-empty list")
    bad = [s for s in steps if not isinstance(s, str) or s not in ORDER]
    if bad:
        raise PipelineParamError("Unknown step: " + ", ".join(map(str, bad[:3])))
    clean = {"steps": [k for k in ORDER if k in steps]}
    if params.get("engine") not in (None, ""):
        if params["engine"] not in ENGINES:
            raise PipelineParamError("engine must be one of " + ", ".join(ENGINES))
        clean["engine"] = params["engine"]
    if params.get("tld") not in (None, ""):
        if not isinstance(params["tld"], str) or params["tld"] not in CC_TLDS:
            raise PipelineParamError("tld must be one of " + ", ".join(CC_TLDS))
        clean["tld"] = params["tld"]
    for k, (lo, hi) in INT_OPTS.items():
        v = params.get(k)
        if v in (None, ""):
            continue
        if isinstance(v, bool) or not isinstance(v, (int, str)):
            raise PipelineParamError(f"{k} must be an integer")
        try:
            v = int(v)
        except ValueError:
            raise PipelineParamError(f"{k} must be an integer")
        if not lo <= v <= hi:
            raise PipelineParamError(f"{k} must be between {lo} and {hi}")
        clean[k] = v
    for k in ("guesses", "stop_on_error"):
        if k in params:
            if not isinstance(params[k], bool):
                raise PipelineParamError(f"{k} must be true or false")
            clean[k] = params[k]
    return clean


def to_argv(clean):
    argv = ["pipeline", "--steps", ",".join(clean["steps"])]
    flags = {"engine": "--engine", "tld": "--tld", "cc_candidates": "--cc-candidates", "ai_limit": "--ai-limit",
             "crawl_limit": "--crawl-limit", "verify_limit": "--verify-limit", "recrawl_days": "--recrawl-days",
             "search_limit": "--search-limit", "brand_limit": "--brand-limit"}
    for k, f in flags.items():
        if k in clean:
            argv += [f, str(clean[k])]
    if clean.get("guesses") is False:
        argv.append("--no-guesses")
    if clean.get("stop_on_error"):
        argv.append("--stop-on-error")
    return argv


def ig_token_present():
    return bool(os.environ.get("IG_USER_ID") and os.environ.get("IG_ACCESS_TOKEN"))


# ---------- step implementations: f(ctx) ----------
class Ctx:
    def __init__(self, conn, cfg, opts, cli):
        self.conn, self.cfg, self.opts, self.cli = conn, cfg, opts, cli


def _s_wikidata(c):
    c.cli.cmd_discover(c.conn, c.cfg, None, ["wikidata"])


def _s_csv(c):
    c.cli.cmd_discover(c.conn, c.cfg, None, ["csv"])


def _s_brandlists(c):
    from . import brandfinder
    from .sources import brandlists
    brandlists.fetch_due(c.conn)
    brandfinder.resolve(c.conn, c.opts.get("brand_limit") or 200)


def _s_commoncrawl(c):
    from . import discovery
    n, tld = c.opts.get("cc_candidates", 500), c.opts.get("tld", "in,com")
    print(f"commoncrawl: qualifying up to {n} random candidates (tld {tld})")
    discovery.qualify(c.conn, "commoncrawl", n, True, tuple(tld.split(",")))


def _s_ai_brand(c):
    from . import enrich
    enrich.run(c.conn, None, ai_limit=c.opts.get("ai_limit"), discovery=True)


def _tree_kill(proc):
    if proc.poll() is None:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        else:
            proc.terminate()


def _s_crawl(c):
    limit, engine = c.opts.get("crawl_limit"), c.opts.get("engine", "scrapy")
    if engine == "scrapy":  # Twisted reactor is not restartable / clashes with asyncio: own process, output relayed
        argv = [sys.executable, "-m", "leadagent", "crawl", "--engine", "scrapy"] + (["--limit", str(limit)] if limit else [])
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        proc = subprocess.Popen(argv, cwd=str(db.ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        try:
            for ln in proc.stdout:
                print(ln.rstrip("\r\n"), flush=True)
            if proc.wait() != 0:
                raise RuntimeError(f"scrapy crawl exited with code {proc.returncode}")
        finally:
            _tree_kill(proc)
        return
    c.cli.cmd_crawl(c.conn, c.cfg, limit, engine="builtin")


def _s_retry(c):
    c.cli.cmd_crawl(c.conn, c.cfg, c.opts.get("crawl_limit"), retry_failed=True)


def _s_company(c):
    c.cli.cmd_company(c.conn, c.cfg, c.opts.get("crawl_limit"))


def _s_people(c):
    c.cli.cmd_people(c.conn, c.cfg, c.opts.get("crawl_limit"))


def _s_people_search(c):
    from . import people_search
    if people_search.run(c.conn, limit=c.opts.get("search_limit") or 50) is None:
        raise Skip("no search API key (set GOOGLE_CSE_KEY + GOOGLE_CSE_CX or BRAVE_SEARCH_KEY)")


def _s_score(c):
    from . import enrich
    enrich.run(c.conn, None, ai_limit=c.opts.get("ai_limit"))


def _s_verify(c):
    from . import smtpverify
    eff = settings.effective_cfg(c.conn, c.cfg)
    if c.opts.get("verify_backend") in settings.BACKENDS:
        eff["email_verify"] = {**eff.get("email_verify", {}), "backend": c.opts["verify_backend"]}
    if not eff["smtp_verify"]["enabled"]:
        raise Skip("email verification is switched off (Email verification toggle)")
    limit = c.opts.get("verify_limit") or 100
    v = smtpverify.verify_contacts(c.conn, eff, limit)
    print(f"verify-emails contacts: {v.stats}")
    if c.opts.get("guesses", True):
        v, counts = smtpverify.verify_guesses(c.conn, eff, limit)
        print(f"verify-emails guesses: {counts} {v.stats}")


def _s_instagram(c):
    if not ig_token_present():
        raise Skip("no Instagram token (set IG_USER_ID and IG_ACCESS_TOKEN)")
    from .sources import instagram
    asyncio.run(instagram.run(c.conn, c.cfg, [], None))


def _s_recrawl(c):
    c.cli.cmd_recrawl(c.conn, c.cfg, c.opts.get("recrawl_days", 30), c.opts.get("crawl_limit"))


STEP_FUNCS = {"discover_wikidata": _s_wikidata, "discover_csv": _s_csv, "discover_brandlists": _s_brandlists,
              "discover_commoncrawl": _s_commoncrawl,
              "ai_brand_check": _s_ai_brand, "crawl": _s_crawl, "retry_failed": _s_retry, "company": _s_company,
              "people": _s_people, "people_search": _s_people_search, "ai_score": _s_score, "verify_emails": _s_verify, "instagram": _s_instagram,
              "recrawl_old": _s_recrawl}

_STAT_LABELS = {"total leads": "leads", "with email": "with email", "with phone": "with phone",
                "with Instagram": "with IG", "with LinkedIn": "with LinkedIn", "crawled": "crawled",
                "failed": "failed", "IG profiles checked": "IG profiles"}


def delta_text(before, after):
    parts = [f"{after[k] - before.get(k, 0):+d} {_STAT_LABELS.get(k, k)}" for k in after if after[k] != before.get(k, 0)]
    return ", ".join(parts) or "no change"


def run(conn, cfg, steps, opts=None, stop_on_error=False, cli=None, stats_fn=None, funcs=None):
    """Run `steps` in the fixed order. Returns list of {key,status,seconds,note,delta}; status ok|failed|skipped."""
    opts = dict(opts or {})
    funcs = funcs or STEP_FUNCS
    stats_fn = stats_fn or (lambda: dict(db.stats(conn)))
    unknown = set(steps) - set(ORDER)
    if unknown:
        raise PipelineParamError("Unknown step: " + ", ".join(sorted(unknown)))
    chosen = [k for k in ORDER if k in set(steps)]
    n = len(chosen)
    print(f"=== PIPELINE START steps={','.join(chosen)} ===", flush=True)
    ctx = Ctx(conn, cfg, opts, cli)
    results, t_all, start_stats = [], time.time(), stats_fn()
    for i, key in enumerate(chosen, 1):
        head = f"=== [{i}/{n}] {key} ({LABELS[key]})"
        print(f"{head} START ===", flush=True)
        before, t0, status, note = stats_fn(), time.time(), "ok", ""
        try:
            funcs[key](ctx)
        except Skip as e:
            status, note = "skipped", str(e)
        except (Exception, SystemExit) as e:  # noqa: BLE001 - record and carry on
            status, note = "failed", (str(e) or type(e).__name__).replace("\n", " ")[:300]
        secs = round(time.time() - t0, 1)
        try:
            after = stats_fn()
        except Exception:  # noqa: BLE001
            after = before
        d = delta_text(before, after)
        results.append({"key": key, "status": status, "seconds": secs, "note": note, "delta": d})
        tail = {"ok": f"OK {secs}s | {d}", "failed": f"FAILED {secs}s | {note}", "skipped": f"SKIPPED | {note}"}[status]
        print(f"{head} {tail} ===", flush=True)
        if status == "failed" and stop_on_error:
            print("=== PIPELINE STOPPED (--stop-on-error) ===", flush=True)
            break
    c = {s: sum(1 for r in results if r["status"] == s) for s in ("ok", "failed", "skipped")}
    print(f"=== PIPELINE DONE {c['ok']} ok, {c['failed']} failed, {c['skipped']} skipped in "
          f"{round(time.time() - t_all, 1)}s | {delta_text(start_stats, stats_fn())} ===", flush=True)
    return results


_LINE = re.compile(r"^=== \[(\d+)/(\d+)\] (\w+) \(.*?\) (START|OK|FAILED|SKIPPED)(?: ([\d.]+)s)?(?: \|)? ?(.*?) ===$")


def parse_steps(log):
    """Reconstruct per-step state from a job log: [{key,label,status,seconds,note}];
    status pending|running|ok|failed|skipped."""
    if not log:
        return []
    planned, by_key = [], {}
    for ln in log.splitlines():
        m = re.match(r"^=== PIPELINE START steps=(\S+) ===$", ln)
        if m:
            planned = [k for k in m.group(1).split(",") if k in LABELS]
            by_key = {k: {"key": k, "label": LABELS[k], "status": "pending", "seconds": None, "note": ""} for k in planned}
            continue
        m = _LINE.match(ln)
        if m and m.group(3) in LABELS:
            k, kind = m.group(3), m.group(4)
            e = by_key.setdefault(k, {"key": k, "label": LABELS[k], "status": "pending", "seconds": None, "note": ""})
            if k not in planned:
                planned.append(k)
            e["status"] = "running" if kind == "START" else kind.lower()
            if m.group(5):
                e["seconds"] = float(m.group(5))
            if kind != "START":
                e["note"] = m.group(6)
    return [by_key[k] for k in planned]
