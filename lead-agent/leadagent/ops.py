"""Operations: consistent SQLite backups (online backup API, safe while the app runs), retention, and a health report
used by /api/health, the Docker healthcheck and `python -m leadagent health`."""
import os
import shutil
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from . import db

BACKUP_DIR = db.ROOT / "data" / "backups"
DEFAULT_KEEP = 14
_STARTED = time.time()


def _db_path(conn):
    row = conn.execute("PRAGMA database_list").fetchone()
    return Path(row["file"] if hasattr(row, "keys") else row[2])


def backup(conn, dest_dir=None, keep=None):
    """Copy the live database to data/backups/leads-YYYYmmdd-HHMMSS.db and prune old copies. -> dict."""
    dest_dir = Path(dest_dir or os.environ.get("LEADAGENT_BACKUP_DIR") or BACKUP_DIR)
    keep = keep if keep is not None else int(os.environ.get("LEADAGENT_BACKUP_KEEP") or DEFAULT_KEEP)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = dest_dir / f"leads-{stamp}.db"
    out = sqlite3.connect(target)
    try:
        conn.backup(out)
    finally:
        out.close()
    chk = sqlite3.connect(target)
    try:
        ok = chk.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    finally:
        chk.close()
    if not ok:
        target.unlink(missing_ok=True)
        raise RuntimeError("backup failed integrity check")
    pruned = prune(dest_dir, keep)
    db.set_setting(conn, "last_backup_at", db.now())
    db.set_setting(conn, "last_backup_file", target.name)
    return {"file": str(target), "bytes": target.stat().st_size, "pruned": pruned}


def prune(dest_dir, keep):
    files = sorted(Path(dest_dir).glob("leads-*.db"), key=lambda p: p.name, reverse=True)
    removed = 0
    for f in files[max(1, keep):]:
        f.unlink(missing_ok=True)
        removed += 1
    return removed


def list_backups(dest_dir=None):
    d = Path(dest_dir or os.environ.get("LEADAGENT_BACKUP_DIR") or BACKUP_DIR)
    return [{"name": f.name, "bytes": f.stat().st_size,
             "modified": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds")}
            for f in sorted(d.glob("leads-*.db"), key=lambda p: p.name, reverse=True)] if d.exists() else []


def backup_due(conn, hours=24):
    last = db.get_setting(conn, "last_backup_at", "") or ""
    if not last:
        return True
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(last)
    except ValueError:
        return True
    return age.total_seconds() >= hours * 3600


def health(conn):
    """Cheap checks only (safe to poll every 30 s)."""
    checks = {}
    try:
        conn.execute("SELECT 1").fetchone()
        checks["database"] = "ok"
    except sqlite3.Error as e:
        checks["database"] = f"error: {e}"
    path = _db_path(conn)
    size = path.stat().st_size if path.exists() else 0
    free = shutil.disk_usage(path.parent).free if path.parent.exists() else 0
    checks["disk"] = "ok" if free > 500 * 1024 * 1024 else "low"
    last_backup = db.get_setting(conn, "last_backup_at", "") or None
    checks["backup"] = "ok" if last_backup and not backup_due(conn, 48) else "stale"
    status = "ok" if checks["database"] == "ok" and checks["disk"] == "ok" else "degraded"
    return {"status": status, "checks": checks, "db_bytes": size, "disk_free_bytes": free,
            "last_backup_at": last_backup, "uptime_seconds": int(time.time() - _STARTED),
            "time": db.now()}
