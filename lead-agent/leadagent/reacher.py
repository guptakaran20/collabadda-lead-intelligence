"""Client for a self-hosted Reacher backend (check-if-email-exists, MIT). Drop-in alternative to the built-in
RCPT verifier: same statuses, same columns, same daily cap / 30-day cache / off-by-default gate.
NOTE: Reacher still connects to port 25 of recipients' mail servers from this machine."""
import json
import os
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from . import db
from . import smtpverify as sv

DEFAULT_URL = "http://127.0.0.1:8080"
ENDPOINT = "/v0/check_email"
TIMEOUT = 60  # Reacher itself may spend 30s+ on slow MXs
_CODES = {"valid": 250, "invalid": 550, "catch_all": 250}


def reacher_url(cfg=None):
    url = (os.environ.get("REACHER_URL") or ((cfg or {}).get("email_verify") or {}).get("reacher_url") or DEFAULT_URL).rstrip("/")
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("email_verify.reacher_url must be an http(s) URL")
    return url


def backend_name(cfg=None):
    b = (((cfg or {}).get("email_verify") or {}).get("backend") or "builtin")
    return b if b in ("builtin", "reacher") else "builtin"


def map_result(data):
    """Reacher JSON -> (status, code). status in valid/invalid/catch_all/unknown/risky."""
    if not isinstance(data, dict):
        return "unknown", None
    reach = str(data.get("is_reachable") or "unknown").lower()
    smtp = data.get("smtp") if isinstance(data.get("smtp"), dict) else {}
    if smtp.get("is_catch_all") is True and reach in ("safe", "risky", "unknown"):
        st = "catch_all"
    else:
        st = {"safe": "valid", "invalid": "invalid", "risky": "risky"}.get(reach, "unknown")
    return st, _CODES.get(st)


def check_email(addr, base_url=DEFAULT_URL, timeout=TIMEOUT):
    """POST /v0/check_email -> (status, code). Network/HTTP/JSON errors -> ("unknown", None)."""
    req = urllib.request.Request(base_url.rstrip("/") + ENDPOINT, data=json.dumps({"to_email": addr}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return map_result(json.loads(r.read(2_000_000).decode("utf-8", "replace")))
    except (urllib.error.URLError, OSError, ValueError):
        return "unknown", None


def is_reachable(cfg=None, timeout=3):
    """True if something answers at reacher_url (any HTTP response counts)."""
    try:
        urllib.request.urlopen(reacher_url(cfg), timeout=timeout)
        return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


class ReacherVerifier:
    """Same interface as smtpverify.Verifier (run/stats/domain_status). Sequential, paced by global_interval."""

    def __init__(self, conn, cfg=None, checker=None):
        self.conn, self.c, self.cfg = conn, sv.smtp_cfg(cfg), cfg
        self.url = reacher_url(cfg)
        self.checker = checker or (lambda a: check_email(a, self.url))
        self.stats = {"valid": 0, "invalid": 0, "catch_all": 0, "unknown": 0, "risky": 0, "domains": 0, "cached": 0}
        self.domain_status = {}

    def _record(self, addr, status, code):
        sv.store_addr(self.conn, addr, status, code, source="reacher")
        self.stats[status] = self.stats.get(status, 0) + 1

    def run(self, by_domain, stop_at_valid=False):
        c, conn = self.c, self.conn
        resolved, left, last = {}, sv.budget_left(conn, c["daily_cap"]), 0.0
        for d, addrs in by_domain.items():
            cd = sv.cached_domain(conn, d, c["cache_days"])
            touched = False
            for a in addrs:
                ca = sv.cached_addr(conn, a, c["cache_days"])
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
                    if left < 1:
                        continue  # daily cap reached
                    wait = last + c["global_interval"] - time.monotonic()
                    if wait > 0:
                        time.sleep(wait)
                    st, code = self.checker(a)
                    last = time.monotonic()
                    left -= 1
                    sv._spend(conn, 1)
                    touched = True
                    resolved[a] = (st, code)
                    self._record(a, st, code)
                    if st == "catch_all":
                        self.domain_status[d] = "catch_all"
                        conn.execute("INSERT OR REPLACE INTO smtp_domains(domain,status,mx_host,checked_at,note) "
                                     "VALUES(?,?,?,?,?)", (d, "catch_all", None, db.now(), "reacher"))
                        break
                    if st == "valid" and stop_at_valid:
                        break
                conn.commit()
            if touched:
                self.stats["domains"] += 1
                self.domain_status.setdefault(d, "ok")
        conn.commit()
        return resolved
