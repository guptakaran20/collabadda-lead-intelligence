"""Pluggable AI lead classifier: gemini (free tier), anthropic, ollama (local, keyless).

Every provider exposes classify(lead_compact) -> dict with the fields in SCHEMA_FIELDS.
Secrets are only ever sent as headers and are masked in every error/log string."""
import json
import os
import re
import time
from datetime import datetime, timezone

import httpx
import yaml

from . import db

CATEGORIES = ["beauty_skincare", "personal_care", "fashion_apparel", "footwear", "jewellery_accessories",
              "food_snacks", "beverages", "health_wellness", "electronics_gadgets", "home_decor", "baby_kids", "pet",
              "fitness_sports", "fintech", "ecommerce_marketplace", "services_b2b", "media_news", "education", "other"]

SYSTEM = ("CollabAdda is an Indian influencer-marketing and creative production agency (clients like JBL, Mastercard, "
          "Snitch, mCaffeine). You triage companies as sales leads. Decide whether the company is a consumer-facing "
          "brand that would buy influencer marketing, UGC content, creative production or launch campaigns. Consumer "
          "brands that sell to individuals fit well; pure B2B, government, heavy industry and media publishers fit "
          "poorly. suggested_pitch: which CollabAdda service to pitch (influencer campaign, UGC content, creative "
          "production, or launch campaign) and why, in one short sentence. "
          "fit_score is an integer 0-100 and MUST use the full range; do not default to 90+. Weigh four things: "
          "company size and marketing budget, social media presence (Instagram/YouTube), category fit with "
          "influencer-friendly consumer categories, and ecommerce / direct-to-consumer presence. Rubric anchors: "
          "90-100 = large, well-known consumer brand with a clear marketing budget, strong social presence and an "
          "ecommerce or retail channel (rare; at most a few in a hundred). 70-89 = strong D2C fit: consumer products "
          "in an influencer-friendly category, active socials or online store, but smaller or less proven budget. "
          "40-69 = possible: consumer angle exists but weak signals (little social presence, niche, offline-first, "
          "unclear budget). 0-39 = poor fit: B2B, services, government, industrial, publishers, or no consumer "
          "angle. When the evidence is thin, score 40-60 rather than high. Reply with JSON only.")

FIELDS = ["category", "is_consumer_brand", "fits_influencer_marketing", "fit_score", "one_line_summary", "reason",
          "suggested_pitch"]

JSON_SCHEMA = {  # OpenAPI-subset style, accepted by Gemini; lower-case types are also valid JSON Schema (Ollama)
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": CATEGORIES},
        "is_consumer_brand": {"type": "boolean"},
        "fits_influencer_marketing": {"type": "boolean"},
        "fit_score": {"type": "integer"},
        "one_line_summary": {"type": "string"},
        "reason": {"type": "string"},
        "suggested_pitch": {"type": "string"},
    },
    "required": FIELDS,
}

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_FALLBACKS = ["gemini-2.0-flash-lite", "gemini-flash-latest"]
ANTHROPIC_MODEL = "claude-haiku-5-5"
DEFAULTS = {"gemini_model": "gemini-2.5-flash-lite", "ollama_model": "qwen3:4b", "ollama_url": "http://127.0.0.1:11434",
            "requests_per_minute": 8, "requests_per_day": 450}

# test seams
_sleep = time.sleep
_monotonic = time.monotonic


class AIError(Exception):
    pass


class QuotaExhausted(AIError):
    """Daily cap reached (client side or API side). Stop the run gracefully."""


class AuthError(AIError):
    pass


# ---------------------------------------------------------------- secrets
_KEY_ENVS = ("GEMINI_API_KEY", "ANTHROPIC_API_KEY")
_KEY_RX = re.compile(r"AIza[0-9A-Za-z_\-]{20,}|sk-ant-[0-9A-Za-z_\-]{10,}|(?i:x-goog-api-key\W+)[^\s'\"]+")


def mask(text):
    """Remove any API key (from env or key-shaped) from a string."""
    s = str(text)
    for k in _KEY_ENVS:
        v = os.environ.get(k)
        if v and len(v) >= 8:
            s = s.replace(v, "***")
    return _KEY_RX.sub("***", s)


def load_env():
    try:
        from dotenv import load_dotenv
        load_dotenv(db.ROOT / ".env", override=False)
    except ImportError:
        pass


def config():
    try:
        with open(db.ROOT / "config.yaml", encoding="utf-8") as fh:
            c = (yaml.safe_load(fh) or {}).get("ai") or {}
    except OSError:
        c = {}
    return {**DEFAULTS, **{k: v for k, v in c.items() if v is not None}}


# ---------------------------------------------------------------- quota
def _day():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _usage_table(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS ai_usage (day TEXT, provider TEXT, requests INTEGER DEFAULT 0, "
                 "PRIMARY KEY(day, provider))")


def used_today(conn, provider):
    _usage_table(conn)
    r = conn.execute("SELECT requests FROM ai_usage WHERE day=? AND provider=?", (_day(), provider)).fetchone()
    return r[0] if r else 0


def _bump(conn, provider):
    _usage_table(conn)
    conn.execute("INSERT INTO ai_usage(day,provider,requests) VALUES(?,?,1) "
                 "ON CONFLICT(day,provider) DO UPDATE SET requests=requests+1", (_day(), provider))
    conn.commit()


class Limiter:
    """Per-minute sliding window (in process) + per-day counter (persisted in ai_usage, shared across processes)."""

    def __init__(self, conn, provider, per_min, per_day):
        self.conn, self.provider, self.per_min, self.per_day = conn, provider, per_min, per_day
        self.stamps = []

    def remaining_today(self):
        return max(0, self.per_day - used_today(self.conn, self.provider))

    def acquire(self):
        if self.remaining_today() <= 0:
            raise QuotaExhausted(f"daily cap of {self.per_day} requests reached")
        while True:
            now = _monotonic()
            self.stamps = [t for t in self.stamps if now - t < 60]
            if len(self.stamps) < self.per_min:
                break
            _sleep(max(0.05, 60 - (now - self.stamps[0]) + 0.05))
        self.stamps.append(_monotonic())
        _bump(self.conn, self.provider)


# ---------------------------------------------------------------- normalisation
def compact(lead):
    """Small dict for the prompt from a lead row/dict."""
    g = lambda k: (lead[k] if k in lead.keys() else None) if hasattr(lead, "keys") else lead.get(k)
    out = {"name": g("name"), "domain": g("domain"), "industry": g("industry"), "description": g("description"),
           "page_text": (g("page_text") or "")[:1200]}
    for k in ("platform", "has_ecommerce", "employees", "founded_year"):  # size / ecommerce hints when known
        v = g(k) if hasattr(lead, "keys") else None
        if v not in (None, ""):
            out[k] = v
    return out


def prompt_for(c):
    return "\n".join(f"{k}: {(v or '')}" for k, v in c.items())


def _bool(v):
    if isinstance(v, str):
        return v.strip().lower() in ("true", "yes", "1")
    return bool(v)


def normalize(raw):
    if not isinstance(raw, dict):
        raise AIError("response is not a JSON object")
    cat = str(raw.get("category", "other")).strip().lower()
    try:
        fit = int(round(float(raw.get("fit_score", 0))))
    except (TypeError, ValueError):
        fit = 0
    return {"category": cat if cat in CATEGORIES else "other",
            "is_consumer_brand": _bool(raw.get("is_consumer_brand")),
            "fits_influencer_marketing": _bool(raw.get("fits_influencer_marketing")),
            "fit_score": max(0, min(100, fit)),
            "one_line_summary": str(raw.get("one_line_summary") or "")[:160],
            "reason": str(raw.get("reason") or "")[:200],
            "suggested_pitch": str(raw.get("suggested_pitch") or "")[:200]}


def parse_json_text(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise AIError("no JSON in model output")
        try:
            return json.loads(m.group(0))
        except ValueError:
            raise AIError("invalid JSON in model output")


# ---------------------------------------------------------------- providers
def _retry_delay(resp):
    """Seconds to wait after a 429: RetryInfo.retryDelay ('34s' / '0.5s') or Retry-After header."""
    try:
        for d in resp.json().get("error", {}).get("details", []):
            m = re.fullmatch(r"([\d.]+)s", str(d.get("retryDelay", "")))
            if m:
                return float(m.group(1))
    except Exception:
        pass
    try:
        return float(resp.headers.get("retry-after"))
    except (TypeError, ValueError):
        return 30.0


def _is_daily_429(resp):
    try:
        return "perday" in json.dumps(resp.json()).lower().replace("_", "").replace(" ", "")
    except Exception:
        return False


class Gemini:
    name = "gemini"
    label = "Gemini (free tier)"

    def __init__(self, key, limiter, model=None, client=None, max_retries=3):
        self.key, self.limiter, self.client, self.max_retries = key, limiter, client or httpx.Client(timeout=60), max_retries
        self.models = [model or DEFAULTS["gemini_model"]] + [m for m in GEMINI_FALLBACKS if m != model]
        self.mi = 0

    def _post(self, model, body):
        return self.client.post(GEMINI_URL.format(model=model), json=body,
                                headers={"x-goog-api-key": self.key, "content-type": "application/json"})

    def classify(self, lead_compact):
        body = {"systemInstruction": {"parts": [{"text": SYSTEM}]},
                "contents": [{"role": "user", "parts": [{"text": prompt_for(lead_compact)}]}],
                "generationConfig": {"responseMimeType": "application/json", "responseSchema": JSON_SCHEMA,
                                     "temperature": 0.2}}
        tries = 0
        while True:
            self.limiter.acquire()
            try:
                r = self._post(self.models[self.mi], body)
            except httpx.HTTPError as e:
                raise AIError(mask(f"network error: {type(e).__name__}: {e}"))
            if r.status_code == 200:
                return normalize(self._extract(r))
            if r.status_code == 404 and self.mi + 1 < len(self.models):
                self.mi += 1  # model-not-found: try the next fallback model
                continue
            if r.status_code == 429:
                if _is_daily_429(r):
                    raise QuotaExhausted("Gemini reports the daily quota is used up")
                tries += 1
                if tries > self.max_retries:
                    raise AIError("rate limited (429) after retries")
                _sleep(min(_retry_delay(r), 120) + 1)
                continue
            if r.status_code in (401, 403):
                raise AuthError(f"Gemini rejected the API key (HTTP {r.status_code})")
            if r.status_code >= 500 and tries < self.max_retries:
                tries += 1
                _sleep(2 * tries)
                continue
            raise AIError(mask(f"Gemini HTTP {r.status_code}: {r.text[:150]}"))

    @staticmethod
    def _extract(r):
        try:
            data = r.json()
            text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except (ValueError, KeyError, IndexError, TypeError):
            raise AIError("unexpected Gemini response shape (blocked or empty)")
        return parse_json_text(text)


class Anthropic:
    name = "anthropic"
    label = "Anthropic Claude"

    def __init__(self, limiter=None, client=None):
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        self.client, self.limiter = client, limiter

    def classify(self, lead_compact):
        if self.limiter:
            self.limiter.acquire()
        try:
            msg = self.client.messages.create(
                model=ANTHROPIC_MODEL, max_tokens=1024, system=SYSTEM + " Schema: " + json.dumps(JSON_SCHEMA["properties"]),
                messages=[{"role": "user", "content": prompt_for(lead_compact)}])
        except Exception as e:
            if type(e).__name__ in ("AuthenticationError", "PermissionDeniedError"):
                raise AuthError("Anthropic rejected the API key")
            raise AIError(mask(f"{type(e).__name__}: {str(e)[:150]}"))
        if getattr(msg, "stop_reason", "") == "refusal":
            raise AIError("model refused")
        return normalize(parse_json_text("".join(b.text for b in msg.content if getattr(b, "type", "") == "text")))


class Ollama:
    name = "ollama"
    label = "Ollama (local)"

    def __init__(self, model=None, url=None, client=None):
        self.model = model or DEFAULTS["ollama_model"]
        self.url = (url or DEFAULTS["ollama_url"]).rstrip("/")
        self.client = client or httpx.Client(timeout=300)

    def reachable(self):
        try:
            return self.client.get(self.url + "/api/tags", timeout=2).status_code == 200
        except httpx.HTTPError:
            return False

    def classify(self, lead_compact):
        body = {"model": self.model, "stream": False, "format": JSON_SCHEMA, "options": {"temperature": 0.2},
                "messages": [{"role": "system", "content": SYSTEM},
                             {"role": "user", "content": prompt_for(lead_compact)}]}
        try:
            r = self.client.post(self.url + "/api/chat", json=body)
            r.raise_for_status()
            return normalize(parse_json_text(r.json()["message"]["content"]))
        except httpx.HTTPError as e:
            raise AIError(mask(f"ollama error: {type(e).__name__}: {e}"))
        except (KeyError, ValueError):
            raise AIError("unexpected Ollama response")


# ---------------------------------------------------------------- selection
def get_provider(conn, cfg=None, env=None):
    """-> (provider|None, note). Gemini default if key set; AI_PROVIDER overrides; ollama as keyless fallback."""
    env = os.environ if env is None else env
    cfg = cfg or config()
    want = (env.get("AI_PROVIDER") or "").strip().lower()
    gkey, akey = env.get("GEMINI_API_KEY"), env.get("ANTHROPIC_API_KEY")

    def gem():
        lim = Limiter(conn, "gemini", int(cfg["requests_per_minute"]), int(cfg["requests_per_day"]))
        return Gemini(gkey, lim, cfg["gemini_model"])

    def oll():
        o = Ollama(cfg["ollama_model"], cfg["ollama_url"])
        return o if o.reachable() else None

    if want == "anthropic":
        if akey:
            return Anthropic(), "anthropic"
        return None, "AI_PROVIDER=anthropic but ANTHROPIC_API_KEY is not set"
    if want == "ollama":
        o = oll()
        return (o, "ollama") if o else (None, "AI_PROVIDER=ollama but Ollama is not reachable")
    if want in ("", "gemini"):
        if gkey:
            return gem(), "gemini"
        o = oll()
        if o:
            return o, "ollama (no GEMINI_API_KEY)"
        return None, "no AI provider available (set GEMINI_API_KEY in .env, or run Ollama)"
    return None, f"unknown AI_PROVIDER '{want}'"


def status(conn, cfg=None, env=None):
    """Safe-to-expose summary: no key material. Does not probe the network for gemini/anthropic."""
    env = os.environ if env is None else env
    cfg = cfg or config()
    want = (env.get("AI_PROVIDER") or "").strip().lower()
    gkey, akey = bool(env.get("GEMINI_API_KEY")), bool(env.get("ANTHROPIC_API_KEY"))
    prov = None
    if want == "anthropic" and akey:
        prov = "anthropic"
    elif want in ("", "gemini") and gkey:
        prov = "gemini"
    elif want == "ollama":
        prov = "ollama"
    if prov == "gemini":
        cap, used = int(cfg["requests_per_day"]), used_today(conn, "gemini")
        return {"enabled": True, "provider": "gemini", "label": "Gemini (free tier)", "used_today": used,
                "daily_cap": cap, "remaining_today": max(0, cap - used),
                "text": f"AI: Gemini (free tier) · {used}/{cap} today"}
    if prov == "anthropic":
        return {"enabled": True, "provider": "anthropic", "label": "Anthropic Claude", "used_today": None,
                "daily_cap": None, "remaining_today": None, "text": "AI: Anthropic Claude"}
    if prov == "ollama":
        return {"enabled": True, "provider": "ollama", "label": "Ollama (local)", "used_today": None,
                "daily_cap": None, "remaining_today": None, "text": f"AI: Ollama local ({cfg['ollama_model']})"}
    return {"enabled": False, "provider": None, "label": None, "used_today": None, "daily_cap": None,
            "remaining_today": None, "text": "AI off (add GEMINI_API_KEY to .env)"}
