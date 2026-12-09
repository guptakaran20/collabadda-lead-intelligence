"""Team logins: users, password hashing (stdlib scrypt), cookie sessions, login throttle.

Bootstrap rule: while the users table is EMPTY the app stays in open localhost mode (no login needed). Once the first
admin exists (POST /api/auth/setup) every /api/* route needs a valid session (see web/app.py middleware).
Only a sha256 of the session token is stored; the raw token lives in the `la_session` cookie."""
import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from . import db

COOKIE = "la_session"
SESSION_DAYS = 14
MIN_PASSWORD = 10
MAX_PASSWORD = 200
ROLES = ("admin", "member")
THROTTLE_MAX, THROTTLE_WINDOW = 5, 15 * 60  # failed attempts per email per window (seconds)
_SCRYPT = (2 ** 14, 8, 1)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
      role TEXT NOT NULL DEFAULT 'member' CHECK(role IN ('admin','member')),
      password_hash TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
      created_at TEXT, last_login_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS sessions (
      token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
      created_at TEXT, expires_at TEXT NOT NULL, user_agent TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)",
    "CREATE TABLE IF NOT EXISTS login_attempts (email TEXT NOT NULL, at INTEGER NOT NULL)",
    "CREATE INDEX IF NOT EXISTS idx_login_attempts ON login_attempts(email, at)",
]


class AuthError(Exception):
    """Carries an HTTP status so routers can turn it into an HTTPException."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def ensure_schema(conn):
    for stmt in SCHEMA:
        conn.execute(stmt)
    conn.commit()


def connect():
    """Light connection (no lead-schema migrations) for the per-request auth check."""
    p = os.environ.get("LEADAGENT_DB") or str(db.DB_PATH)
    conn = sqlite3.connect(p, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    ensure_schema(conn)
    return conn


def _now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.isoformat(timespec="seconds")


# ---------------- passwords ----------------
def hash_password(password, n=None, r=None, p=None):
    n, r, p = n or _SCRYPT[0], r or _SCRYPT[1], p or _SCRYPT[2]
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)
    b = lambda x: base64.b64encode(x).decode("ascii")  # noqa: E731
    return f"scrypt${n}${r}${p}${b(salt)}${b(h)}"


def verify_password(password, stored):
    try:
        scheme, n, r, p, salt, want = stored.split("$")
        if scheme != "scrypt":
            return False
        n, r, p = int(n), int(r), int(p)
        if n > 2 ** 16 or r > 16 or p > 4:  # never let a tampered row pick a huge cost
            return False
        salt, want = base64.b64decode(salt), base64.b64decode(want)
        got = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=len(want))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, want)


_DUMMY = None


def _burn_time(password):
    """Spend the same time on an unknown email as on a real one."""
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = hash_password("not-a-real-password")
    verify_password(password, _DUMMY)


def check_password_rules(password):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise AuthError(f"Password must be at least {MIN_PASSWORD} characters", 400)
    if len(password) > MAX_PASSWORD:
        raise AuthError("Password is too long", 400)


# ---------------- users ----------------
PUBLIC_COLS = "id, email, name, role, active, created_at, last_login_at"


def norm_email(email):
    e = (email or "").strip().lower()
    if len(e) > 254 or not _EMAIL.match(e):
        raise AuthError("Enter a valid email address", 400)
    return e


def _clean_name(name, email):
    n = " ".join(str(name or "").split())[:80]
    return n or email.split("@")[0]


def user_count(conn):
    return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def users_exist(conn):
    ensure_schema(conn)
    return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def public(u):
    return None if u is None else {k: u[k] for k in ("id", "email", "name", "role", "active", "created_at", "last_login_at")}


def get_user(conn, user_id):
    r = conn.execute(f"SELECT {PUBLIC_COLS} FROM users WHERE id=?", (user_id,)).fetchone()
    return dict(r) if r else None


def list_users(conn):
    ensure_schema(conn)
    return [dict(r) for r in conn.execute(f"SELECT {PUBLIC_COLS} FROM users ORDER BY active DESC, name COLLATE NOCASE")]


def create_user(conn, email, name, password, role="member", only_if_empty=False):
    ensure_schema(conn)
    if role not in ROLES:
        raise AuthError("Role must be admin or member", 400)
    email = norm_email(email)
    check_password_rules(password)
    ph = hash_password(password)
    try:
        conn.execute("BEGIN IMMEDIATE")
        if only_if_empty and user_count(conn):
            conn.rollback()
            raise AuthError("Setup is already done", 409)
        cur = conn.execute("INSERT INTO users(email,name,role,password_hash,active,created_at) VALUES(?,?,?,?,1,?)",
                           (email, _clean_name(name, email), role, ph, _iso(_now())))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        raise AuthError("A user with that email already exists", 409)
    return get_user(conn, cur.lastrowid)


def active_admins(conn):
    return conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]


def update_user(conn, user_id, name=None, role=None, active=None, password=None):
    u = get_user(conn, user_id)
    if not u:
        raise AuthError("User not found", 404)
    sets, args = [], []
    if name is not None:
        sets.append("name=?"); args.append(_clean_name(name, u["email"]))
    if role is not None:
        if role not in ROLES:
            raise AuthError("Role must be admin or member", 400)
        sets.append("role=?"); args.append(role)
    if active is not None:
        sets.append("active=?"); args.append(1 if active else 0)
    new_role = role if role is not None else u["role"]
    new_active = bool(active) if active is not None else bool(u["active"])
    if u["role"] == "admin" and u["active"] and not (new_role == "admin" and new_active) and active_admins(conn) <= 1:
        raise AuthError("There must be at least one active admin", 409)
    if password is not None:
        check_password_rules(password)
        sets.append("password_hash=?"); args.append(hash_password(password))
    if sets:
        conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id=?", (*args, user_id))
    if password is not None or active is False:
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))  # reset / deactivate signs the user out
    conn.commit()
    return get_user(conn, user_id)


def change_own_password(conn, user_id, current, new, keep_token=None):
    row = conn.execute("SELECT password_hash FROM users WHERE id=?", (user_id,)).fetchone()
    if not row or not verify_password(current or "", row["password_hash"]):
        raise AuthError("Current password is wrong", 400)
    check_password_rules(new)
    conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(new), user_id))
    if keep_token:  # sign out every other device, keep this one
        conn.execute("DELETE FROM sessions WHERE user_id=? AND token_hash!=?", (user_id, hash_token(keep_token)))
    else:
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
    conn.commit()


# ---------------- sessions ----------------
def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(conn, user_id, user_agent=""):
    token = secrets.token_urlsafe(32)  # 32 random bytes
    now = _now()
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (_iso(now),))
    conn.execute("INSERT INTO sessions(token_hash,user_id,created_at,expires_at,user_agent) VALUES(?,?,?,?,?)",
                 (hash_token(token), user_id, _iso(now), _iso(now + timedelta(days=SESSION_DAYS)), (user_agent or "")[:300]))
    conn.execute("UPDATE users SET last_login_at=? WHERE id=?", (_iso(now), user_id))
    conn.commit()
    return token


def session_user(conn, token):
    if not token:
        return None
    r = conn.execute(
        "SELECT u.id,u.email,u.name,u.role,u.active,u.created_at,u.last_login_at FROM sessions s "
        "JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires_at>? AND u.active=1",
        (hash_token(token), _iso(_now()))).fetchone()
    return dict(r) if r else None


def delete_session(conn, token):
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash=?", (hash_token(token),))
        conn.commit()


# ---------------- login + throttle ----------------
def _recent_failures(conn, email):
    return conn.execute("SELECT COUNT(*) FROM login_attempts WHERE email=? AND at>?",
                        (email, int(time.time()) - THROTTLE_WINDOW)).fetchone()[0]


def login(conn, email, password, user_agent=""):
    """Returns (user, token). Raises AuthError(401) or AuthError(429)."""
    ensure_schema(conn)
    email = (email or "").strip().lower()[:254]
    if _recent_failures(conn, email) >= THROTTLE_MAX:
        raise AuthError("Too many failed attempts. Try again in 15 minutes.", 429)
    row = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    ok = False
    if row is None:
        _burn_time(password or "")
    else:
        ok = verify_password(password or "", row["password_hash"]) and bool(row["active"])
    if not ok:
        conn.execute("INSERT INTO login_attempts(email,at) VALUES(?,?)", (email, int(time.time())))
        conn.execute("DELETE FROM login_attempts WHERE at<?", (int(time.time()) - 2 * THROTTLE_WINDOW,))
        conn.commit()
        raise AuthError("Wrong email or password", 401)
    conn.execute("DELETE FROM login_attempts WHERE email=?", (email,))
    token = create_session(conn, row["id"], user_agent)
    return get_user(conn, row["id"]), token


# ---------------- request helpers ----------------
def request_token(request):
    return request.cookies.get(COOKIE)


def is_https(request):
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https"


def set_cookie(response, request, token):
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", path="/",
                        secure=is_https(request))


def clear_cookie(response, request):
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax", secure=is_https(request))


def current_user(request):
    """The logged-in user dict (id, email, name, role, ...) or None (not logged in, or open mode with no users).
    Other routers: `from ..auth import current_user`."""
    st = getattr(request, "state", None)
    if st is not None and hasattr(st, "user"):
        return st.user
    conn = connect()
    try:
        u = session_user(conn, request_token(request))
    finally:
        conn.close()
    if st is not None:
        st.user = u
    return u


def auth_enabled(conn):
    return users_exist(conn)
