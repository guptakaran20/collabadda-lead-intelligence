"""Run the data agents as subprocesses from a fixed whitelist; log + before/after stats stored in the jobs table."""
import json
import os
import subprocess
import sys
import threading
import time

from .. import ai as ai_mod
from .. import db, pipeline as pipelinemod, settings as appsettings

MAX_LOG_LINES = 400
PIPELINE_LOG_LINES = 1500
_MARK = "=== "  # pipeline step/phase markers are never trimmed from the log
SEEDS = db.ROOT / "data" / "seeds"
SOURCES = ["wikidata", "csv", "osm"]
ENGINES = ["builtin", "scrapy"]

CC_TLDS = pipelinemod.CC_TLDS
LIMIT = {"name": "limit", "type": "int", "label": "Limit", "min": 1, "max": 100000}
AGENTS = {
    "discover": {
        "cmd": "discover", "title": "Discovery",
        "description": "Finds new brands from Wikidata, your brands CSV and OpenStreetMap and adds them as leads.",
        "params": [{"name": "source", "type": "select", "label": "Source", "options": ["", *SOURCES], "default": ""}, LIMIT],
    },
    "crawl": {
        "cmd": "crawl", "title": "Website reader",
        "description": "Visits each new lead's website and pulls out emails, phone numbers and social links.",
        "params": [LIMIT, {"name": "engine", "type": "select", "label": "Engine", "options": ENGINES,
                           "default": "builtin"}],
    },
    "enrich": {
        "cmd": "enrich", "title": "Scoring",
        "description": "Checks emails, flags duplicates and scores every lead; adds AI categories when a key is set.",
        "params": [],
    },
    "instagram": {
        "cmd": "instagram", "title": "Instagram",
        "description": "Looks up follower counts and bios for Instagram handles from your list and known leads.",
        "params": [LIMIT],
    },
    "pipeline": {
        "cmd": "pipeline", "title": "Pipeline",
        "description": "Runs the steps you pick (discover, read, enrich, AI, verify) in a fixed order.",
        "params": [],  # validated by leadagent.pipeline.validate (steps list + options)
    },
    "company": {
        "cmd": "enrich-company", "title": "Company profile",
        "description": "Adds founding year, employees, HQ and tech stack (Shopify, Klaviyo...) to leads.",
        "params": [LIMIT],
    },
    "people": {
        "cmd": "people", "title": "Decision makers",
        "description": "Finds founders and marketing heads on each brand's own pages, plus likely work emails.",
        "params": [LIMIT],
    },
    "recrawl": {
        "cmd": "recrawl", "title": "Re-check old leads",
        "description": "Revisits leads whose website was last read a while ago to refresh contacts.",
        "params": [{"name": "older_than_days", "type": "int", "label": "Older than (days)", "min": 1, "max": 3650,
                    "default": 30}, LIMIT],
    },
    "retry_failed": {
        "cmd": "crawl", "title": "Retry failed sites",
        "description": "Re-runs leads whose website failed, this time through a real headless browser.",
        "params": [LIMIT],
    },
    "cc_import": {
        "cmd": "commoncrawl", "module": "leadagent.discovery", "title": "Common Crawl domains",
        "description": "Download domains to screen with Common Crawl discovery. Raise the pool target to load more.",
        "params": [{"name": "top", "type": "int", "label": "Target pool size", "min": 1, "max": 1000000, "default": 100000},
                   {"name": "tld", "type": "select", "label": "TLDs", "options": list(CC_TLDS), "default": "in"}],
    },
    "discovery_cc": {
        "cmd": "qualify", "module": "leadagent.discovery", "title": "Bulk discovery",
        "description": "Samples Common Crawl domains, checks they look like Indian consumer brands, adds the good ones.",
        "params": [{"name": "n", "type": "int", "label": "Domains to check", "min": 1, "max": 100000, "default": 200},
                   {"name": "tld", "type": "select", "label": "TLDs", "options": list(CC_TLDS), "default": "in,com"}],
    },
    "ai_discovery": {
        "cmd": "enrich", "title": "AI brand check",
        "description": "Asks the AI to judge borderline discovery candidates (respects the daily free-tier cap).",
        "params": [],
    },
    "linkedin_profiles": {
        "cmd": "linkedin-profiles", "title": "LinkedIn profiles",
        "description": "Reads queued LinkedIn profile URLs with the connected account: jobs, education, visible contacts. Daily cap.",
        "params": [LIMIT],
    },
    "verify_emails": {
        "cmd": "verify-emails", "title": "Email verification",
        "description": "Checks mailboxes with the recipient's mail server (never sends a message). Off by default.",
        "params": [LIMIT],
    },
}

_lock = threading.Lock()
_running = {}  # job_id -> {"proc", "agent", "cancel"}


class JobError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status, self.msg = status, msg


def _conn():
    return db.connect(os.environ.get("LEADAGENT_DB") or None)


def mark_stale_failed():
    conn = _conn()
    conn.execute("UPDATE jobs SET status='failed', finished_at=?, log=COALESCE(log,'')||char(10)||'[server restarted]' "
                 "WHERE status IN ('running','queued')", (db.now(),))
    conn.commit()
    conn.close()


def readiness(agent):
    conn = _conn()
    try:
        st = ai_mod.status(conn)
    finally:
        conn.close()
    ai = st["enabled"]
    ig = bool(os.environ.get("IG_USER_ID") and os.environ.get("IG_ACCESS_TOKEN"))
    if agent == "instagram":
        return ("ready", "Ready") if ig else ("needs_token", "Needs IG_USER_ID and IG_ACCESS_TOKEN")
    if agent == "enrich":
        return ("ready", st["text"]) if ai else (
            "ready", "Free rule-based scoring active; AI off (add GEMINI_API_KEY to .env to enable)")
    if agent == "verify_emails":
        if not smtp_enabled():
            return "off", "Off - switch on Email verification above"
        from .. import reacher
        cfg = effective_cfg()
        if reacher.backend_name(cfg) == "reacher":
            if reacher.is_reachable(cfg):
                return "ready", "Backend: Reacher (reachable)"
            return "unreachable", "Backend: Reacher (NOT reachable - start docker/reacher)"
        return "ready", "Backend: built-in SMTP checker"
    if agent == "linkedin_profiles":
        from .. import linkedin_profiles as lp
        conn = _conn()
        try:
            st = lp.status(conn)
        finally:
            conn.close()
        if not st["connected"]:
            return "needs_token", "Connect a LinkedIn account on the LinkedIn data page"
        if st["blocked"]:
            return "off", "Paused: LinkedIn blocked the session - check the account, then reconnect"
        return "ready", f"{st['account']} - {st['used_today']}/{st['cap']} today, {st['counts']['pending']} queued"
    if agent == "pipeline":
        if not ig:
            return ("rule_based", "Instagram step needs a token; scoring is rule-based" if not ai else "Instagram step needs a token")
        return ("ready", "Ready") if ai else ("rule_based", "Scoring is rule-based (no AI key)")
    return "ready", "Ready"


def _load_cfg():
    try:
        import yaml
        with open(db.ROOT / "config.yaml", encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    except Exception:  # noqa: BLE001
        return {}


def effective_cfg():
    conn = _conn()
    try:
        return appsettings.effective_cfg(conn, _load_cfg())
    finally:
        conn.close()


def smtp_enabled():
    """Email verification gate: the DB setting `email_verify_enabled` (Agents page toggle), falling back to
    config.yaml smtp_verify.enabled when the setting was never saved. Read fresh on every call."""
    try:
        conn = _conn()
        try:
            return appsettings.email_verify_enabled(conn, _load_cfg())
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return False


def _int(params, key, lo=1, hi=100000):
    v = params.get(key)
    if v in (None, ""):
        return None
    if isinstance(v, bool) or not isinstance(v, (int, str)):
        raise JobError(400, f"{key} must be an integer")
    try:
        v = int(v)
    except ValueError:
        raise JobError(400, f"{key} must be an integer")
    if not lo <= v <= hi:
        raise JobError(400, f"{key} must be between {lo} and {hi}")
    return v


def build_args(agent, params):
    spec = AGENTS.get(agent)
    if not spec:
        raise JobError(404, "Unknown agent")
    params = params if isinstance(params, dict) else {}
    if agent == "pipeline":
        try:
            clean = pipelinemod.validate(params)
        except pipelinemod.PipelineParamError as e:
            raise JobError(400, str(e))
        return pipelinemod.to_argv(clean), clean
    allowed = {p["name"] for p in spec["params"]}
    clean = {}
    argv = [spec["cmd"]] + (["run"] if agent == "linkedin_profiles" else [])
    if "source" in allowed and params.get("source"):
        if params["source"] not in SOURCES:
            raise JobError(400, "source must be one of " + ", ".join(SOURCES))
        clean["source"] = params["source"]
        argv += ["--source", params["source"]]
    if "engine" in allowed and params.get("engine") not in (None, ""):
        if params["engine"] not in ENGINES:  # strict whitelist (also rejects non-strings / lists)
            raise JobError(400, "engine must be one of " + ", ".join(ENGINES))
        clean["engine"] = params["engine"]
        argv += ["--engine", params["engine"]]
    if "limit" in allowed:
        lim = _int(params, "limit")
        if lim:
            clean["limit"] = lim
            argv += ["--limit", str(lim)]
    if "with_instagram" in allowed and params.get("with_instagram") is True:
        clean["with_instagram"] = True
        argv.append("--with-instagram")
    if agent == "recrawl":
        days = _int(params, "older_than_days", 1, 3650) or 30
        clean["older_than_days"] = days
        argv += ["--older-than-days", str(days)]
    if agent == "retry_failed":
        argv.append("--retry-failed")
    if agent == "ai_discovery":
        argv.append("--discovery")
    if agent == "verify_emails":
        argv += ["--guesses", "--yes"]  # --yes is safe here: start() refuses unless smtp_verify.enabled is true
    if agent in ("cc_import", "discovery_cc"):
        tld = params.get("tld") or ("in" if agent == "cc_import" else "in,com")
        if tld not in CC_TLDS:
            raise JobError(400, "tld must be one of " + ", ".join(CC_TLDS))
        clean["tld"] = tld
        if agent == "cc_import":
            top = _int(params, "top", 1, 1000000) or 100000
            clean["top"] = top
            argv += ["--top", str(top), "--tld", tld]
        else:
            n = _int(params, "n") or 200
            clean["n"] = n
            argv = ["qualify", "commoncrawl", str(n), "--random", "--tld", tld]
    if agent == "instagram":
        f = SEEDS / "instagram.txt"
        if f.exists():
            argv += ["--file", str(f)]
    return argv, clean


def _stats(conn, agent):
    stats = dict(db.stats(conn))
    if agent == "cc_import":
        exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='discovery_candidates'").fetchone()
        stats["candidate domains"] = conn.execute(
            "SELECT COUNT(*) FROM discovery_candidates WHERE source='commoncrawl'").fetchone()[0] if exists else 0
    return stats


def _summary(before, after, exit_code):
    delta = {k: after[k] - before.get(k, 0) for k in after}
    parts = []
    for key, label in (("candidate domains", "candidate domains"), ("total leads", "leads"),
                       ("crawled", "crawled"), ("with email", "with email"),
                       ("IG profiles checked", "IG profiles")):
        if delta.get(key):
            parts.append(f"{delta[key]:+d} {label}")
    if delta.get("failed", 0) > 0:
        parts.append(f"{delta['failed']} failed")
    return {"before": before, "after": after, "delta": delta,
            "headline": ", ".join(parts) or ("no changes" if exit_code == 0 else "")}


def _trim(lines, cap):
    """Keep at most `cap` lines, dropping the oldest ordinary lines first (step markers stay)."""
    while len(lines) > cap:
        k = next((i for i, ln in enumerate(lines) if not ln.startswith(_MARK)), None)
        if k is None:
            del lines[0]
        else:
            del lines[k]


def _kill_tree(proc):
    if proc.poll() is not None:
        return
    if sys.platform == "win32":  # also stops child processes (e.g. the scrapy crawl); argv list, no shell
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    else:
        proc.terminate()


def _worker(job_id, argv, agent=None):
    conn = _conn()
    lines, status, code, summary = [], "failed", None, None
    try:
        before = _stats(conn, agent)
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        mod = AGENTS.get(agent, {}).get("module", "leadagent")
        proc = subprocess.Popen([sys.executable, "-m", mod, *argv], cwd=str(db.ROOT), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        with _lock:
            if job_id in _running:
                _running[job_id]["proc"] = proc
                if _running[job_id]["cancel"]:
                    _kill_tree(proc)
        last = 0.0
        for raw in proc.stdout:
            lines.append(raw.rstrip("\r\n"))
            del lines[:-MAX_LOG_LINES]
            if time.time() - last > 1:
                conn.execute("UPDATE jobs SET log=? WHERE id=?", ("\n".join(lines), job_id))
                conn.commit()
                last = time.time()
        code = proc.wait()
        with _lock:
            cancelled = _running.get(job_id, {}).get("cancel")
        status = "cancelled" if cancelled else ("done" if code == 0 else "failed")
        summary = _summary(before, _stats(conn, agent), code)
    except Exception as e:  # noqa: BLE001
        lines.append(f"[runner error] {e}")
    try:
        conn.execute("UPDATE jobs SET status=?, finished_at=?, exit_code=?, log=?, summary_json=? WHERE id=?",
                     (status, db.now(), code, "\n".join(lines), json.dumps(summary) if summary else None, job_id))
        conn.commit()
    finally:
        conn.close()
        with _lock:
            _running.pop(job_id, None)


def start(agent, params):
    argv, clean = build_args(agent, params)
    if (agent == "verify_emails" or (agent == "pipeline" and "verify_emails" in clean.get("steps", [])))             and not smtp_enabled():
        raise JobError(409, "Email verification is off. Switch it on in the Agents page to run it.")
    with _lock:
        if any(r["agent"] == agent for r in _running.values()):
            raise JobError(409, f"{AGENTS[agent]['title']} is already running")
        conn = _conn()
        cur = conn.execute("INSERT INTO jobs(agent,args_json,status,started_at,log) VALUES(?,?,'running',?,'')",
                           (agent, json.dumps(clean), db.now()))
        conn.commit()
        job_id = cur.lastrowid
        conn.close()
        _running[job_id] = {"proc": None, "agent": agent, "cancel": False}
    threading.Thread(target=_worker, args=(job_id, argv, agent), daemon=True).start()
    return job_id


def cancel(job_id):
    with _lock:
        r = _running.get(job_id)
        if not r:
            return False
        r["cancel"] = True
        if r["proc"] and r["proc"].poll() is None:
            _kill_tree(r["proc"])
    return True


def running_agents():
    with _lock:
        return {r["agent"] for r in _running.values()}


def job_dict(row, with_log=False):
    d = dict(row)
    d["args"] = json.loads(d.pop("args_json") or "{}")
    d["summary"] = json.loads(d.pop("summary_json") or "null")
    if d.get("agent") == "pipeline":
        d["steps"] = pipelinemod.parse_steps(d.get("log") or "")
    if not with_log:
        d.pop("log", None)
    return d


def list_seeds():
    SEEDS.mkdir(parents=True, exist_ok=True)
    out = []
    for f in sorted(SEEDS.iterdir()):
        if f.is_file() and f.suffix.lower() in (".csv", ".txt"):
            with open(f, "rb") as fh:
                n = sum(1 for ln in fh if ln.strip() and not ln.lstrip().startswith(b"#"))
            if f.suffix.lower() == ".csv":
                n = max(0, n - 1)
            out.append({"name": f.name, "rows": n, "bytes": f.stat().st_size,
                        "modified": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(f.stat().st_mtime))})
    return out
