import csv
import io
import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import auth, db
from . import analytics
from .api import router as api_router
from .auth_api import router as auth_router
from .crm_api import router as crm_router

app = FastAPI(title="Lead agent")


@app.on_event("startup")
def _startup():
    from . import jobs
    jobs.mark_stale_failed()
    if not os.environ.get("LEADAGENT_NO_SCHEDULER"):
        from . import scheduler
        scheduler.start()


@app.on_event("shutdown")
def _shutdown():
    from . import scheduler
    scheduler.stop()

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"} | {
    h.strip().lower() for h in os.environ.get("LEADAGENT_ALLOWED_HOSTS", "").split(",") if h.strip()}
CSRF_HEADER, CSRF_VALUE = "x-requested-with", "leadagent"


def _host_only(hostport):
    h = (hostport or "").strip().lower()
    return h[1:h.index("]")] if h.startswith("[") and "]" in h else h.rsplit(":", 1)[0] if h.count(":") == 1 else h


_PUBLIC_API = {"/api/auth/login", "/api/auth/me", "/api/auth/setup", "/api/health"}
_PUBLIC_PREFIXES = ("/api/webhooks/", "/static/")


@app.middleware("http")
async def session_guard(request: Request, call_next):
    """Open localhost mode while the users table is empty. Once a user exists every route needs a valid session,
    except login / me / setup / health, /api/webhooks/* (messaging webhooks) and static files. Registered before
    local_only_guard, so the Host + CSRF check still runs first."""
    path = request.url.path.rstrip("/") or "/"
    if request.method == "OPTIONS" or path in _PUBLIC_API or path.startswith(_PUBLIC_PREFIXES):
        return await call_next(request)
    conn = auth.connect()
    try:
        if not auth.users_exist(conn):
            request.state.user = None
            return await call_next(request)
        request.state.user = auth.session_user(conn, auth.request_token(request))
    finally:
        conn.close()
    if request.state.user is None:
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Login required"}, status_code=401)
        return Response("Login required", status_code=401)
    return await call_next(request)


@app.middleware("http")
async def local_only_guard(request: Request, call_next):
    """No auth here, so (1) refuse non-local Host headers (DNS rebinding) and (2) require a custom header on every
    state-changing request - browsers can't send it cross-site without a CORS preflight, which we never grant -
    plus an Origin check when the browser supplies one."""
    if request.url.path.startswith("/api/webhooks/"):
        # Meta calls this from the internet with our public Host and no CSRF header. Every POST there is verified
        # with the X-Hub-Signature-256 HMAC (WA_APP_SECRET) in webhooks_api, and rejected when the secret is unset.
        return await call_next(request)
    if _host_only(request.headers.get("host")) not in _LOCAL_HOSTS:
        return Response("Forbidden host", status_code=403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if request.headers.get(CSRF_HEADER) != CSRF_VALUE or (
                origin and origin != "null" and _host_only(urlsplit(origin).netloc) not in _LOCAL_HOSTS) or origin == "null":
            return Response("Forbidden: missing or cross-site request", status_code=403)
    return await call_next(request)


app.include_router(api_router)
app.include_router(auth_router)
app.include_router(crm_router)
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
PER_PAGE = 50


def _conn():
    return db.connect(os.environ.get("LEADAGENT_DB") or None)


def _filters(request):
    q = request.query_params
    f = {k: q.get(k, "").strip() for k in ("q", "country", "industry", "min_score", "min_followers")}
    for k in ("has_email", "has_phone", "has_instagram"):
        f[k] = q.get(k, "")
    f["min_score"] = f["min_score"] if f["min_score"].isdigit() else ""
    f["min_followers"] = f["min_followers"] if f["min_followers"].isdigit() else ""
    return f


def _qs(f, **extra):
    from urllib.parse import urlencode
    d = {k: v for k, v in {**f, **extra}.items() if v not in ("", None)}
    return urlencode(d)


@app.get("/")
def overview(request: Request):
    conn = _conn()
    d = analytics.overview(conn)
    conn.close()
    return templates.TemplateResponse(request, "overview.html", {"d": d, "nav": "overview"})


@app.get("/instagram")
def instagram(request: Request):
    conn = _conn()
    d = analytics.instagram(conn)
    conn.close()
    return templates.TemplateResponse(request, "instagram.html", {"d": d, "nav": "instagram"})


@app.get("/quality")
def quality(request: Request):
    conn = _conn()
    d = analytics.quality(conn)
    conn.close()
    return templates.TemplateResponse(request, "quality.html", {"d": d, "nav": "quality"})


@app.get("/leads")
def leads(request: Request):
    f = _filters(request)
    sort = request.query_params.get("sort", "score")
    page = int(request.query_params.get("page", "1")) if request.query_params.get("page", "1").isdigit() else 1
    conn = _conn()
    rows, total = db.query_leads(conn, f, sort, page, PER_PAGE)
    ctx = {"rows": rows, "total": total, "page": page, "pages": max(1, -(-total // PER_PAGE)), "f": f, "sort": sort,
           "stats": db.stats(conn), "countries": db.distinct_values(conn, "country"),
           "industries": db.distinct_values(conn, "industry"), "nav": "leads", "qs": _qs(f), "qs_sort": _qs(f, sort=sort)}
    conn.close()
    return templates.TemplateResponse(request, "leads.html", ctx)


@app.get("/lead/{lead_id}")
def detail(request: Request, lead_id: int):
    conn = _conn()
    d = db.lead_detail(conn, lead_id)
    conn.close()
    if not d:
        raise HTTPException(404, "Lead not found")
    return templates.TemplateResponse(request, "detail.html", {**d, "nav": "leads"})


@app.get("/export.csv")
def export(request: Request):
    f = _filters(request)
    conn = _conn()
    rows, _ = db.query_leads(conn, f, request.query_params.get("sort", "score"), 1, None)
    conn.close()
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = ["name", "domain", "website", "emails", "phones", "instagram", "followers", "linkedin", "industry",
            "city", "country", "score", "status", "ig_bio"]
    w.writerow(cols)
    for r in rows:
        w.writerow([db.csv_cell(r[c] if r[c] is not None else "") for c in cols])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=leads.csv"})


@app.get("/duplicates")
def duplicates(request: Request):
    conn = _conn()
    rows = db.list_possible_duplicates(conn)
    conn.close()
    return templates.TemplateResponse(request, "duplicates.html", {"rows": rows, "nav": "duplicates"})
