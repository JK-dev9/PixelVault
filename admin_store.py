"""Privacy-conscious SQLite analytics for the PixelVault admin dashboard."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path


def connect(db_path):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con


@contextmanager
def db_connection(db_path):
    """Commit/rollback a transaction and always close the SQLite handle."""
    con = connect(db_path)
    try:
        with con:
            yield con
    finally:
        con.close()


def init_db(db_path):
    with db_connection(db_path) as con:
        con.execute("""CREATE TABLE IF NOT EXISTS activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_activity_created ON activity(created_at)")


def record(db_path, kind):
    if kind not in {"visit", "image_encrypt", "image_decrypt", "text_encrypt", "text_decrypt"}:
        return
    with db_connection(db_path) as con:
        con.execute("INSERT INTO activity(kind, created_at) VALUES (?, ?)",
                    (kind, datetime.now(timezone.utc).isoformat()))


def dashboard_data(db_path, days=7):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with db_connection(db_path) as con:
        rows = con.execute("SELECT kind, COUNT(*) AS n FROM activity WHERE created_at >= ? GROUP BY kind", (since,)).fetchall()
        totals = {r["kind"]: r["n"] for r in rows}
        daily = con.execute("""SELECT substr(created_at,1,10) AS day, kind, COUNT(*) AS n
            FROM activity WHERE created_at >= ? GROUP BY day, kind ORDER BY day""", (since,)).fetchall()
        recent = con.execute("SELECT kind, created_at FROM activity ORDER BY id DESC LIMIT 8").fetchall()
        all_time = con.execute("SELECT COUNT(*) FROM activity WHERE kind='visit'").fetchone()[0]
    day_map = {}
    for r in daily:
        day_map.setdefault(r["day"], {"visits": 0, "images": 0, "texts": 0})
        if r["kind"] == "visit": day_map[r["day"]]["visits"] = r["n"]
        elif r["kind"].startswith("image_"): day_map[r["day"]]["images"] += r["n"]
        elif r["kind"].startswith("text_"): day_map[r["day"]]["texts"] += r["n"]
    labels = []
    for i in range(days - 1, -1, -1):
        d = (datetime.now(timezone.utc) - timedelta(days=i)).date().isoformat()
        labels.append({"date": d, **day_map.get(d, {"visits": 0, "images": 0, "texts": 0})})
    names = {"visit": "Website visit", "image_encrypt": "Image encryption request", "image_decrypt": "Image decryption request", "text_encrypt": "Text encryption request", "text_decrypt": "Text decryption request"}
    activity = [{"label": names.get(r["kind"], r["kind"]), "kind": r["kind"], "time": r["created_at"]} for r in recent]
    return {
        "visitors": totals.get("visit", 0),
        "image_encryptions": totals.get("image_encrypt", 0) + totals.get("image_decrypt", 0),
        "text_encryptions": totals.get("text_encrypt", 0) + totals.get("text_decrypt", 0),
        "all_time_visits": all_time,
        "daily": labels,
        "recent": activity,
        "period_days": days,
    }
