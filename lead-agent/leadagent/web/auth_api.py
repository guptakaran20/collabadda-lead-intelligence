"""Auth endpoints (/api/auth). Included by web/app.py. See leadagent/auth.py for the rules."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from .. import auth

router = APIRouter(prefix="/api/auth")


async def _json(request):
    try:
        v = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Expected a JSON body")
    return v if isinstance(v, dict) else {}


def _fail(e):
    raise HTTPException(e.status, str(e))


def _session_response(request, user, token):
    r = JSONResponse({"ok": True, "user": user})
    auth.set_cookie(r, request, token)
    return r


def require_user(request):
    """Logged-in user or 401. In open mode (no users yet) there is no user -> 401 as well; use for auth-only routes."""
    u = auth.current_user(request)
    if not u:
        raise HTTPException(401, "Login required")
    return u


def require_admin(request):
    conn = auth.connect()
    try:
        if not auth.users_exist(conn):
            raise HTTPException(409, "Create the first admin account first")
    finally:
        conn.close()
    u = require_user(request)
    if u["role"] != "admin":
        raise HTTPException(403, "Admins only")
    return u


@router.get("/me")
def me(request: Request):
    conn = auth.connect()
    try:
        exists = auth.users_exist(conn)
        user = auth.session_user(conn, auth.request_token(request)) if exists else None
    finally:
        conn.close()
    return {"auth_enabled": exists, "setup_needed": not exists, "user": user}


@router.post("/setup")
async def setup(request: Request):
    b = await _json(request)
    conn = auth.connect()
    try:
        user = auth.create_user(conn, b.get("email"), b.get("name"), b.get("password") or "", role="admin", only_if_empty=True)
        token = auth.create_session(conn, user["id"], request.headers.get("user-agent", ""))
    except auth.AuthError as e:
        _fail(e)
    finally:
        conn.close()
    return _session_response(request, user, token)


@router.post("/login")
async def login(request: Request):
    b = await _json(request)
    conn = auth.connect()
    try:
        if not auth.users_exist(conn):
            raise HTTPException(409, "No accounts yet. Create the first admin account.")
        user, token = auth.login(conn, str(b.get("email") or ""), str(b.get("password") or ""),
                                 request.headers.get("user-agent", ""))
    except auth.AuthError as e:
        _fail(e)
    finally:
        conn.close()
    return _session_response(request, user, token)


@router.post("/logout")
def logout(request: Request):
    conn = auth.connect()
    try:
        auth.delete_session(conn, auth.request_token(request))
    finally:
        conn.close()
    r = JSONResponse({"ok": True})
    auth.clear_cookie(r, request)
    return r


@router.post("/password")
async def change_password(request: Request):
    u = require_user(request)
    b = await _json(request)
    conn = auth.connect()
    try:
        auth.change_own_password(conn, u["id"], str(b.get("current_password") or ""), b.get("new_password") or "",
                                 keep_token=auth.request_token(request))
    except auth.AuthError as e:
        _fail(e)
    finally:
        conn.close()
    return {"ok": True}


# ---------------- admin: user management ----------------
@router.get("/users")
def users(request: Request):
    require_admin(request)
    conn = auth.connect()
    try:
        return {"users": auth.list_users(conn)}
    finally:
        conn.close()


@router.post("/users")
async def create_user(request: Request):
    require_admin(request)
    b = await _json(request)
    conn = auth.connect()
    try:
        return {"user": auth.create_user(conn, b.get("email"), b.get("name"), b.get("password") or "",
                                         role=b.get("role") or "member")}
    except auth.AuthError as e:
        _fail(e)
    finally:
        conn.close()


@router.patch("/users/{user_id}")
async def update_user(request: Request, user_id: int):
    admin = require_admin(request)
    b = await _json(request)
    if user_id == admin["id"] and (b.get("active") is False or (b.get("role") and b["role"] != "admin")):
        raise HTTPException(409, "You cannot demote or deactivate yourself")
    conn = auth.connect()
    try:
        return {"user": auth.update_user(conn, user_id, name=b.get("name"), role=b.get("role"),
                                         active=b.get("active") if isinstance(b.get("active"), bool) else None,
                                         password=b.get("password"))}
    except auth.AuthError as e:
        _fail(e)
    finally:
        conn.close()


@router.delete("/users/{user_id}")
def deactivate_user(request: Request, user_id: int):
    """Deactivate (never hard-delete: notes and activity keep pointing at the user)."""
    admin = require_admin(request)
    if user_id == admin["id"]:
        raise HTTPException(409, "You cannot deactivate yourself")
    conn = auth.connect()
    try:
        return {"user": auth.update_user(conn, user_id, active=False)}
    except auth.AuthError as e:
        _fail(e)
    finally:
        conn.close()
