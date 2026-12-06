"""App settings stored in the DB `settings` table. config.yaml supplies the defaults / fallback.
Whitelisted keys only; values are validated here (API and CLI both go through this module)."""
from . import db

BACKENDS = ("builtin", "reacher")
KEYS = {"email_verify_enabled": ("true", "false"), "email_verify_backend": BACKENDS}


class SettingError(ValueError):
    pass


def defaults(cfg):
    cfg = cfg or {}
    en = ((cfg.get("smtp_verify") or {}).get("enabled")) is True
    be = (cfg.get("email_verify") or {}).get("backend") or "builtin"
    return {"email_verify_enabled": "true" if en else "false", "email_verify_backend": be if be in BACKENDS else "builtin"}


def get_all(conn, cfg=None):
    d = defaults(cfg)
    for k in KEYS:
        v = db.get_setting(conn, k)
        if v in KEYS[k]:
            d[k] = v
    return {"email_verify_enabled": d["email_verify_enabled"] == "true", "email_verify_backend": d["email_verify_backend"]}


def email_verify_enabled(conn, cfg=None):
    return get_all(conn, cfg)["email_verify_enabled"]


def update(conn, values):
    """values: dict of whitelisted keys -> bool / backend string. Raises SettingError. Returns nothing."""
    if not isinstance(values, dict) or not values:
        raise SettingError("Expected a JSON object of settings")
    clean = {}
    for k, v in values.items():
        if k not in KEYS:
            raise SettingError(f"Unknown setting: {k}")
        if k == "email_verify_enabled":
            if not isinstance(v, bool):
                raise SettingError("email_verify_enabled must be true or false")
            clean[k] = "true" if v else "false"
        else:
            if v not in BACKENDS:
                raise SettingError("email_verify_backend must be one of " + ", ".join(BACKENDS))
            clean[k] = v
    for k, v in clean.items():
        db.set_setting(conn, k, v)


def effective_cfg(conn, cfg):
    """Copy of cfg with the DB settings applied to smtp_verify.enabled and email_verify.backend."""
    s = get_all(conn, cfg)
    out = dict(cfg or {})
    out["smtp_verify"] = {**(out.get("smtp_verify") or {}), "enabled": s["email_verify_enabled"]}
    out["email_verify"] = {**(out.get("email_verify") or {}), "backend": s["email_verify_backend"]}
    return out
