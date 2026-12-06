"""Controlled SMTP mailbox verification (Hunter/Apollo style): MX lookup, connect to the lowest-preference MX on
port 25, EHLO, MAIL FROM:<>, RCPT TO, then QUIT. DATA is NEVER sent, so no message is ever delivered.

Safety rails: off unless config smtp_verify.enabled or CLI --yes; one connection per domain pass, max 5 RCPTs per
connection (1 catch-all probe + 4 addresses), >= 2 s between connections globally, 3 worker threads, stop a
domain on 421/blocks, global daily cap, 30-day caches (per address and per domain)."""
import random
import smtplib
import socket
import string
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import dns.exception
import dns.resolver

from . import db

DEFAULTS = {"enabled": False, "helo": None, "mail_from": "", "daily_cap": 500, "timeout": 10, "cache_days": 30,
            "global_interval": 2.0, "concurrency": 3, "max_rcpt": 5, "port": 25}
_BLOCK_WORDS = ("block", "spam", "blacklist", "denied", "policy", "reputation", "rbl", "not allowed", "refused",
                "access", "banned", "reject", "abuse", "5.7.", "authenticat", "relay", "dnsbl", "spamhaus")
_gate_lock = threading.Lock()
_last_conn = [0.0]


def smtp_cfg(cfg=None):
    c = dict(DEFAULTS)
    c.update((cfg or {}).get("smtp_verify") or {})
    if not c["helo"]:
        c["helo"] = socket.getfqdn() or "localhost"
    return c


def _gate(interval):
    with _gate_lock:
        wait = _last_conn[0] + interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_conn[0] = time.monotonic()


def random_probe(domain):
    return "zz-verify-" + "".join(random.choices(string.ascii_lowercase + string.digits, k=10)) + "@" + domain


def classify_rcpt(code, msg=""):
    """RCPT reply -> (status, stop_domain). valid / invalid / unknown; stop on 421."""
    m = (msg or "").lower()
    if code == 421:
        return "unknown", True
    if code in (250, 251):
        return "valid", False
    if code in (550, 551, 553, 511) and not any(w in m for w in _BLOCK_WORDS):
        return "invalid", False
    if code in (550, 551, 553, 554) and ("5.1.1" in m or "user unknown" in m or "no such user" in m or
                                         "does not exist" in m or "unknown user" in m or "mailbox unavailable" in m
                                         or "recipient rejected" in m and "block" not in m):
        return "invalid", False
    if code and 500 <= code < 600 and any(w in m for w in _BLOCK_WORDS):
        return "unknown", True  # blocked / policy: stop hitting this domain
    return "unknown", False


_mx_cache = {}


def lookup_mx(domain):
    """-> mx host (lowest preference) or None. Falls back to the A record (RFC 5321). Cached per process."""
    if domain in _mx_cache:
        return _mx_cache[domain]
    host = None
    try:
        ans = dns.resolver.resolve(domain, "MX", lifetime=6)
        best = min(ans, key=lambda r: r.preference)
        h = str(best.exchange).rstrip(".")
        host = h if h else None  # null MX ('.') -> None
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
        try:
            dns.resolver.resolve(domain, "A", lifetime=6)
            host = domain
        except dns.exception.DNSException:
            host = None
    except dns.exception.DNSException:
        host = None
    _mx_cache[domain] = host
    return host


def verify_domain(domain, addrs, cfg=None, mx_lookup=None, stop_at_valid=False):
    """One connection. -> {"domain_status": ok|catch_all|blocked|unreachable|no_mx, "mx_host": str|None,
    "results": {addr: (status, code)}, "rcpts": int}. Addresses beyond the RCPT limit are simply not in results."""
    c = smtp_cfg(cfg)
    mx = (mx_lookup or lookup_mx)(domain)
    out = {"domain_status": "no_mx", "mx_host": mx, "results": {}, "rcpts": 0, "note": ""}
    if not mx:
        return out
    _gate(c["global_interval"])
    smtp = smtplib.SMTP(local_hostname=c["helo"], timeout=c["timeout"])
    try:
        try:
            code, msg = smtp.connect(mx, int(c["port"]))
        except (OSError, smtplib.SMTPException) as e:
            out.update(domain_status="unreachable", note=f"connect: {type(e).__name__}")
            return out
        if code != 220:
            out.update(domain_status="blocked" if code != 421 else "unreachable", note=f"banner {code}")
            return out
        try:
            code, _ = smtp.ehlo()
            if code >= 400:
                code, _ = smtp.helo()
            code, msg = smtp.mail(c["mail_from"] or "")  # "" -> MAIL FROM:<>
        except (OSError, smtplib.SMTPException) as e:
            out.update(domain_status="unreachable", note=f"handshake: {type(e).__name__}")
            return out
        if code != 250:
            out.update(domain_status="blocked", note=f"MAIL FROM {code}")
            return out

        def rcpt(addr):
            out["rcpts"] += 1
            try:
                code, msg = smtp.rcpt(addr)
            except smtplib.SMTPServerDisconnected:
                return 421, "disconnected"
            except (OSError, smtplib.SMTPException) as e:
                return 0, f"{type(e).__name__}"
            return code, msg.decode("utf-8", "replace") if isinstance(msg, bytes) else str(msg)

        # catch-all probe first
        pcode, pmsg = rcpt(random_probe(domain))
        pst, stop = classify_rcpt(pcode, pmsg)
        if pst == "valid":
            out["domain_status"] = "catch_all"
            for a in addrs[: c["max_rcpt"] - 1]:
                out["results"][a] = ("catch_all", pcode)
            return out
        if stop:
            out.update(domain_status="blocked", note=f"probe {pcode}")
            for a in addrs[: c["max_rcpt"] - 1]:
                out["results"][a] = ("unknown", pcode)
            return out
        if pst == "unknown":  # 4xx greylisting / odd reply on probe: can't trust the domain's answers
            out.update(domain_status="blocked", note=f"probe {pcode}")
            for a in addrs[: c["max_rcpt"] - 1]:
                out["results"][a] = ("unknown", pcode)
            return out
        out["domain_status"] = "ok"
        for a in addrs[: c["max_rcpt"] - 1]:
            code, msg = rcpt(a)
            st, stop = classify_rcpt(code, msg)
            out["results"][a] = (st, code)
            if stop:
                out["domain_status"] = "blocked"
                break
            if st == "valid" and stop_at_valid:
                break
        return out
    finally:
        try:
            smtp.quit()  # QUIT only; DATA is never issued
        except Exception:
            try:
                smtp.close()
            except Exception:
                pass


# ---------------- DB-backed orchestration ----------------
def _today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def budget_left(conn, cap):
    r = conn.execute("SELECT used FROM smtp_budget WHERE day=?", (_today(),)).fetchone()
    return max(cap - (r["used"] if r else 0), 0)


def _spend(conn, n):
    conn.execute("INSERT INTO smtp_budget(day,used) VALUES(?,?) ON CONFLICT(day) DO UPDATE SET used=used+?",
                 (_today(), n, n))


def _cutoff(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def cached_domain(conn, domain, days):
    r = conn.execute("SELECT * FROM smtp_domains WHERE domain=?", (domain,)).fetchone()
    if not r:
        return None
    ttl = days if r["status"] in ("ok", "catch_all") else 7  # transient blocks retried sooner
    return r if r["checked_at"] and r["checked_at"] >= _cutoff(ttl) else None


def cached_addr(conn, addr, days):
    """Fresh stored smtp result for an address on contacts or people -> (status, code) or None."""
    for t in ("contacts", "people"):
        col = "value" if t == "contacts" else "email"
        r = conn.execute(f"SELECT smtp_status, smtp_code FROM {t} WHERE {col}=? AND smtp_status IS NOT NULL "
                         "AND smtp_checked_at >= ? ORDER BY smtp_checked_at DESC LIMIT 1", (addr, _cutoff(days))).fetchone()
        if r:
            return r["smtp_status"], r["smtp_code"]
    return None


def store_addr(conn, addr, status, code, source="builtin"):
    ts = db.now()
    conn.execute("UPDATE contacts SET smtp_status=?, smtp_code=?, smtp_checked_at=?, verify_source=? "
                 "WHERE type='email' AND value=?", (status, code, ts, source, addr))
    conn.execute("UPDATE people SET smtp_status=?, smtp_code=?, smtp_checked_at=?, verify_source=? WHERE email=?",
                 (status, code, ts, source, addr))


def make_verifier(conn, cfg):
    """Builtin RCPT verifier, or Reacher when config email_verify.backend: reacher."""
    from . import reacher
    if reacher.backend_name(cfg) == "reacher":
        return reacher.ReacherVerifier(conn, cfg)
    return Verifier(conn, cfg)


class Verifier:
    """Runs verify_domain over many domains with 3 worker threads; DB writes stay on the calling thread."""

    def __init__(self, conn, cfg=None, mx_lookup=None):
        self.conn, self.c, self.mx_lookup = conn, smtp_cfg(cfg), mx_lookup
        self.stats = {"valid": 0, "invalid": 0, "catch_all": 0, "unknown": 0, "domains": 0, "cached": 0}
        self.domain_status = {}

    def _record(self, addr, status, code):
        store_addr(self.conn, addr, status, code)
        self.stats[status] = self.stats.get(status, 0) + 1

    def run(self, by_domain, stop_at_valid=False):
        """by_domain: {domain: [addr,...] in priority order}. -> {addr: (status, code)} for everything resolved."""
        c, conn = self.c, self.conn
        resolved, jobs = {}, {}
        for d, addrs in by_domain.items():
            cd = cached_domain(conn, d, c["cache_days"])
            todo = []
            for a in addrs:
                ca = cached_addr(conn, a, c["cache_days"])
                if ca:
                    resolved[a] = ca
                    self.stats["cached"] += 1
                elif cd and cd["status"] == "catch_all":
                    resolved[a] = ("catch_all", 250)
                    self._record(a, "catch_all", 250)
                elif cd and cd["status"] in ("blocked", "unreachable", "no_mx"):
                    resolved[a] = ("unknown", None)
                    self._record(a, "unknown", None)
                else:
                    todo.append(a)
            if stop_at_valid:
                for a in addrs:
                    if resolved.get(a, (None,))[0] == "valid":
                        todo = []  # a cached valid candidate already wins
                        break
            if todo:
                jobs[d] = todo
        conn.commit()
        left = budget_left(conn, c["daily_cap"])
        with ThreadPoolExecutor(max_workers=int(c["concurrency"])) as ex:
            futs = {}
            for d, todo in jobs.items():
                n = min(len(todo), c["max_rcpt"] - 1)
                if left < n + 1:
                    break  # daily cap reached
                left -= n + 1
                futs[ex.submit(verify_domain, d, todo, {"smtp_verify": self.c}, self.mx_lookup, stop_at_valid)] = d
            for f in as_completed(futs):
                d = futs[f]
                try:
                    r = f.result()
                except Exception as e:
                    r = {"domain_status": "unreachable", "mx_host": None, "results": {}, "rcpts": 1,
                         "note": type(e).__name__}
                self.stats["domains"] += 1
                self.domain_status[d] = r["domain_status"]
                _spend(conn, max(r["rcpts"], 1))
                conn.execute("INSERT OR REPLACE INTO smtp_domains(domain,status,mx_host,checked_at,note) VALUES(?,?,?,?,?)",
                             (d, r["domain_status"], r["mx_host"], db.now(), r.get("note", "")))
                for a, (st, code) in r["results"].items():
                    resolved[a] = (st, code)
                    self._record(a, st, code)
                conn.commit()
        return resolved


def verify_contacts(conn, cfg, limit):
    """SMTP-verify website-found contact emails (valid syntax + MX ok), best role first."""
    c = smtp_cfg(cfg)
    rows = conn.execute(
        "SELECT value, MAX(COALESCE(priority,0)) p FROM contacts WHERE type='email' AND COALESCE(valid,1)=1 "
        "AND mx_ok=1 AND (smtp_status IS NULL OR smtp_checked_at < ?) GROUP BY value ORDER BY p DESC LIMIT ?",
        (_cutoff(c["cache_days"]), int(limit))).fetchall()
    by_domain = {}
    for r in rows:
        by_domain.setdefault(r["value"].rsplit("@", 1)[1], []).append(r["value"])
    v = make_verifier(conn, cfg)
    v.run(by_domain)
    return v


def verify_guesses(conn, cfg, limit):
    """Email finder + SMTP: for people without a found/verified email, verify top-4 pattern candidates in order
    (domain's learned pattern first). valid -> verified/95; catch-all -> catch_all_guess (best guess kept);
    all rejected -> no email."""
    from . import emailfinder as ef
    c = smtp_cfg(cfg)
    people = conn.execute(
        "SELECT p.*, l.domain FROM people p JOIN leads l ON l.id=p.lead_id "
        "WHERE p.email_status IN ('none','pattern_guess','catch_all_guess') AND "
        "(p.smtp_checked_at IS NULL OR p.smtp_checked_at < ?) ORDER BY p.lead_id, p.id LIMIT ?",
        (_cutoff(c["cache_days"]), int(limit))).fetchall()
    v = make_verifier(conn, cfg)
    cands, mxok = {}, {}
    for p in people:
        d = p["domain"]
        if d not in mxok:
            mxok[d] = bool(lookup_mx(d))
        if not mxok[d]:
            continue
        emails = ef.domain_emails(conn, {"id": p["lead_id"], "domain": d})
        allp = conn.execute("SELECT name FROM people WHERE lead_id=?", (p["lead_id"],)).fetchall()
        pat, votes = ef.infer_domain_pattern(emails, allp)
        cands[p["id"]] = (ef.candidates(p["name"], d, pat, votes, top=c["max_rcpt"] - 1), pat)
    # one verification pass per domain; people of the same domain are processed in successive passes
    pending = {p["id"]: p for p in people if p["id"] in cands}
    counts = {"verified": 0, "catch_all_guess": 0, "rejected": 0, "unknown": 0}
    while pending:
        batch, seen = {}, set()
        for pid, p in list(pending.items()):
            if p["domain"] in seen:
                continue
            seen.add(p["domain"])
            batch[p["domain"]] = [e for e, _, _ in cands[pid][0]]
            owner = pid
            batch[p["domain"]] = (owner, batch[p["domain"]])
        res = v.run({d: addrs for d, (_, addrs) in batch.items()}, stop_at_valid=True)
        for d, (pid, addrs) in batch.items():
            p = pending.pop(pid)
            clist = cands[pid][0]
            ts = db.now()
            chosen = next(((e, pt, cf) for e, pt, cf in clist if res.get(e, ("",))[0] == "valid"), None)
            if chosen:
                conn.execute("UPDATE people SET email=?, email_status='verified', email_confidence=95, smtp_status='valid',"
                             " smtp_code=?, smtp_checked_at=? WHERE id=?", (chosen[0], res[chosen[0]][1], ts, pid))
                counts["verified"] += 1
            elif any(res.get(e, ("",))[0] == "catch_all" for e, _, _ in clist):
                e, pt, cf = clist[0]
                conf = min(cf, 75) if cands[pid][1] else min(cf, 40)
                conn.execute("UPDATE people SET email=?, email_status='catch_all_guess', email_confidence=?, "
                             "smtp_status='catch_all', smtp_code=250, smtp_checked_at=? WHERE id=?", (e, conf, ts, pid))
                counts["catch_all_guess"] += 1
            elif clist and all(res.get(e, ("",))[0] == "invalid" for e, _, _ in clist):
                conn.execute("UPDATE people SET email=NULL, email_status='none', email_confidence=0, smtp_status='invalid', "
                             "smtp_checked_at=? WHERE id=?", (ts, pid))
                counts["rejected"] += 1
            else:
                # unknown / partial: keep the best pattern guess, remember we tried
                e, pt, cf = clist[0] if clist else (None, None, 0)
                if e:
                    conn.execute("UPDATE people SET email=COALESCE(email,?), email_status=CASE WHEN email_status='none' "
                                 "THEN 'pattern_guess' ELSE email_status END, email_confidence=CASE WHEN email_confidence=0 "
                                 "THEN ? ELSE email_confidence END, smtp_status='unknown', smtp_checked_at=? WHERE id=?",
                                 (e, cf, ts, pid))
                counts["unknown"] += 1
            conn.commit()
        if budget_left(conn, c["daily_cap"]) < 2:
            print("smtp: daily cap reached")
            break
    return v, counts
