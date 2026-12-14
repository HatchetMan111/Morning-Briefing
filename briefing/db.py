"""SQLite-Datenbank: gesehene Items + Feedback + Alerts + Preis-Watcher."""
import datetime
import pathlib
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
ARCHIVE = DATA / "archive"


def connect() -> sqlite3.Connection:
    DATA.mkdir(exist_ok=True)
    conn = sqlite3.connect(DATA / "briefing.db", timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS seen "
        "(id TEXT PRIMARY KEY, section TEXT, date TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS feedback "
        "(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, text TEXT, date TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS alerts "
        "(id INTEGER PRIMARY KEY AUTOINCREMENT, "
        " term TEXT NOT NULL, "
        " source_filter TEXT DEFAULT '*', "
        " active INTEGER DEFAULT 1, "
        " created_date TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS alert_seen "
        "(alert_id INTEGER, item_id TEXT, date TEXT, "
        " PRIMARY KEY (alert_id, item_id))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS price_watch "
        "(id INTEGER PRIMARY KEY AUTOINCREMENT, "
        " query TEXT NOT NULL, "
        " threshold REAL DEFAULT 0, "
        " last_price REAL, "
        " last_title TEXT, "
        " last_url TEXT, "
        " last_checked TEXT, "
        " active INTEGER DEFAULT 1, "
        " created_date TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS price_history "
        "(watch_id INTEGER, price REAL, title TEXT, url TEXT, date TEXT, "
        " PRIMARY KEY (watch_id, url, date))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS market_history "
        "(id INTEGER PRIMARY KEY AUTOINCREMENT, "
        " label TEXT NOT NULL, "
        " value REAL NOT NULL, "
        " change_pct REAL, "
        " date TEXT NOT NULL, "
        " UNIQUE(label, date))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS saved_views "
        "(id INTEGER PRIMARY KEY AUTOINCREMENT, "
        " name TEXT NOT NULL UNIQUE, filter_json TEXT NOT NULL, created TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS item_state "
        "(item_id TEXT PRIMARY KEY, read_at TEXT, starred INTEGER DEFAULT 0)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS filter_rules "
        "(id INTEGER PRIMARY KEY AUTOINCREMENT, "
        " type TEXT NOT NULL, term TEXT NOT NULL, "
        " source_filter TEXT DEFAULT '*', created TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS runs "
        "(id INTEGER PRIMARY KEY AUTOINCREMENT, "
        " started_at TEXT, finished_at TEXT, status TEXT, error TEXT, "
        " last_date TEXT, section TEXT, duration_s REAL)"
    )
    return conn


def store_market_history(label: str, value: float, change_pct: float):
    """Tageswert eines Index speichern (für Sparkline-Charts)."""
    today = datetime.date.today().isoformat()
    conn = connect()
    conn.execute(
        "INSERT OR REPLACE INTO market_history (label, value, change_pct, date) "
        "VALUES (?, ?, ?, ?)",
        (label, value, change_pct, today),
    )
    conn.commit()
    conn.close()


def get_market_history(label: str, days: int = 14) -> list[dict]:
    """Letzte N Tage eines Index zurückgeben (für Sparkline)."""
    conn = connect()
    # Wichtig: die LETZTEN `days` Tage (nicht die ersten!), aufsteigend sortiert.
    rows = conn.execute(
        "SELECT date, value, change_pct FROM ("
        "  SELECT date, value, change_pct FROM market_history "
        "  WHERE label = ? ORDER BY date DESC LIMIT ?"
        ") ORDER BY date ASC",
        (label, days),
    ).fetchall()
    conn.close()
    return [
        {"date": r[0], "value": r[1], "change_pct": r[2]}
        for r in rows
    ]


def _item_id(it: dict) -> str | None:
    """Stabile Item-ID – auch fuer Items ohne explizites 'id'-Feld
    (z. B. handgebaute Dicts der Quellen). Fallback wie _util.item()."""
    return (
        it.get("id")
        or it.get("url")
        or (f"{it.get('source', '')}:{it.get('title', '')}" if it.get("title") else None)
    )


def filter_new(items: list[dict], section: str) -> list[dict]:
    """Nur Items zurückgeben, die noch nie im Briefing waren."""
    ids = [_item_id(it) for it in items]
    wanted = sorted({i for i in ids if i})
    seen: set[str] = set()
    if wanted:
        conn = connect()
        try:
            for i in range(0, len(wanted), 900):
                chunk = wanted[i:i + 900]
                ph = ",".join("?" * len(chunk))
                seen |= {row[0] for row in conn.execute(
                    f"SELECT id FROM seen WHERE section = ? AND id IN ({ph})",
                    (section, *chunk),
                )}
        finally:
            conn.close()
    return [it for it, iid in zip(items, ids) if not iid or iid not in seen]


def mark_seen(items: list[dict], section: str):
    today = datetime.date.today().isoformat()
    conn = connect()
    rows = [(iid, section, today) for it in items
            if (iid := _item_id(it)) is not None]
    if rows:
        conn.executemany(
            "INSERT OR IGNORE INTO seen (id, section, date) VALUES (?, ?, ?)",
            rows,
        )
    conn.commit()
    conn.close()


def add_feedback(kind: str, text: str):
    today = datetime.date.today().isoformat()
    conn = connect()
    conn.execute(
        "INSERT INTO feedback (kind, text, date) VALUES (?, ?, ?)",
        (kind, text, today),
    )
    conn.commit()
    conn.close()


def load_feedback() -> dict:
    conn = connect()
    rows = conn.execute(
        "SELECT kind, text FROM feedback ORDER BY id ASC"
    ).fetchall()
    conn.close()
    fb = {"positive": [], "negative": []}
    for kind, text in rows:
        if kind in fb:
            fb[kind].append(text)
    return fb


# ==================== KEYWORD-ALERTS ====================

def get_alerts(active_only: bool = True) -> list[dict]:
    conn = connect()
    query = "SELECT id, term, source_filter, active FROM alerts"
    if active_only:
        query += " WHERE active = 1"
    rows = conn.execute(query).fetchall()
    conn.close()
    return [
        {"id": r[0], "term": r[1], "source_filter": r[2], "active": bool(r[3])}
        for r in rows
    ]


def add_alert(term: str, source_filter: str = "*") -> int:
    today = datetime.date.today().isoformat()
    conn = connect()
    cursor = conn.execute(
        "INSERT INTO alerts (term, source_filter, active, created_date) "
        "VALUES (?, ?, 1, ?)",
        (term.strip(), source_filter.strip() or "*", today),
    )
    conn.commit()
    alert_id = cursor.lastrowid
    conn.close()
    return alert_id


def delete_alert(alert_id: int) -> bool:
    conn = connect()
    cursor = conn.execute("DELETE FROM alerts WHERE id = ?", (alert_id,))
    conn.execute("DELETE FROM alert_seen WHERE alert_id = ?", (alert_id,))
    conn.commit()
    conn.close()
    return cursor.rowcount > 0


def alert_already_fired(alert_id: int, item_id: str) -> bool:
    conn = connect()
    row = conn.execute(
        "SELECT 1 FROM alert_seen WHERE alert_id = ? AND item_id = ?",
        (alert_id, item_id),
    ).fetchone()
    conn.close()
    return row is not None


def mark_alert_fired(alert_id: int, item_id: str):
    today = datetime.date.today().isoformat()
    conn = connect()
    conn.execute(
        "INSERT OR IGNORE INTO alert_seen (alert_id, item_id, date) "
        "VALUES (?, ?, ?)",
        (alert_id, item_id, today),
    )
    conn.commit()
    conn.close()


# ==================== PREIS-WATCHER ====================

def get_price_watches(active_only: bool = True) -> list[dict]:
    conn = connect()
    query = (
        "SELECT id, query, threshold, last_price, last_title, "
        "last_url, last_checked, active FROM price_watch"
    )
    if active_only:
        query += " WHERE active = 1"
    rows = conn.execute(query).fetchall()
    conn.close()
    return [
        {
            "id": r[0], "query": r[1], "threshold": r[2],
            "last_price": r[3], "last_title": r[4], "last_url": r[5],
            "last_checked": r[6], "active": bool(r[7]),
        }
        for r in rows
    ]


def add_price_watch(query: str, threshold: float = 0) -> int:
    today = datetime.date.today().isoformat()
    conn = connect()
    cursor = conn.execute(
        "INSERT INTO price_watch (query, threshold, active, created_date) "
        "VALUES (?, ?, 1, ?)",
        (query.strip(), float(threshold), today),
    )
    conn.commit()
    watch_id = cursor.lastrowid
    conn.close()
    return watch_id


def delete_price_watch(watch_id: int) -> bool:
    conn = connect()
    cursor = conn.execute("DELETE FROM price_watch WHERE id = ?", (watch_id,))
    conn.execute("DELETE FROM price_history WHERE watch_id = ?", (watch_id,))
    conn.commit()
    conn.close()
    return cursor.rowcount > 0


def update_price_watch(watch_id: int, price: float, title: str, url: str):
    today = datetime.date.today().isoformat()
    conn = connect()
    conn.execute(
        "UPDATE price_watch SET last_price = ?, last_title = ?, "
        "last_url = ?, last_checked = ? WHERE id = ?",
        (price, title[:200], url, today, watch_id),
    )
    conn.execute(
        "INSERT OR IGNORE INTO price_history (watch_id, price, title, url, date) "
        "VALUES (?, ?, ?, ?, ?)",
        (watch_id, price, title[:200], url, today),
    )
    conn.commit()
    conn.close()


# ==================== KV / PREFERENCES / SETTINGS-OVERRIDES ====================

def get_kv(key: str) -> str | None:
    conn = connect()
    try:
        row = conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
    finally:
        conn.close()
    return row[0] if row else None


def set_kv(key: str, value: str):
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO kv (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        conn.commit()
    finally:
        conn.close()


def delete_kv(key: str) -> bool:
    conn = connect()
    try:
        cur = conn.execute("DELETE FROM kv WHERE key = ?", (key,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


# ==================== GESPEICHERTE ANSICHTEN ====================

def create_view(name: str, filter_json: str) -> int:
    today = datetime.date.today().isoformat()
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO saved_views (name, filter_json, created) VALUES (?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET filter_json = excluded.filter_json",
            (name.strip(), filter_json, today),
        )
        conn.commit()
        row = conn.execute("SELECT id FROM saved_views WHERE name = ?", (name.strip(),)).fetchone()
        return row[0] if row else 0
    finally:
        conn.close()


def list_views() -> list[dict]:
    import json as _json

    conn = connect()
    try:
        rows = conn.execute(
            "SELECT id, name, filter_json, created FROM saved_views ORDER BY name"
        ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        try:
            filt = _json.loads(r[2])
        except (ValueError, TypeError):
            filt = {}
        out.append({"id": r[0], "name": r[1], "filter": filt, "created": r[3]})
    return out


def get_view_by_name(name: str) -> dict | None:
    for v in list_views():
        if v["name"] == name:
            return v
    return None


def delete_view(view_id: int) -> bool:
    conn = connect()
    try:
        cur = conn.execute("DELETE FROM saved_views WHERE id = ?", (view_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


# ==================== ITEM-STATUS (gelesen / Stern) ====================

def set_item_state(item_id: str, read: bool | None = None, starred: bool | None = None):
    now = datetime.datetime.now().isoformat(timespec="seconds")
    conn = connect()
    try:
        row = conn.execute(
            "SELECT read_at, starred FROM item_state WHERE item_id = ?", (item_id,)
        ).fetchone()
        cur_read = row[0] if row else None
        cur_star = bool(row[1]) if row else False
        new_read = (now if read else None) if read is not None else cur_read
        new_star = (1 if starred else 0) if starred is not None else (1 if cur_star else 0)
        conn.execute(
            "INSERT INTO item_state (item_id, read_at, starred) VALUES (?, ?, ?) "
            "ON CONFLICT(item_id) DO UPDATE SET read_at = excluded.read_at, "
            "starred = excluded.starred",
            (item_id, new_read, new_star),
        )
        conn.commit()
    finally:
        conn.close()


def get_item_states(item_ids: list[str] | None = None) -> dict[str, dict]:
    conn = connect()
    try:
        if item_ids:
            out = {}
            for i in range(0, len(item_ids), 900):
                chunk = item_ids[i:i + 900]
                ph = ",".join("?" * len(chunk))
                for iid, read_at, star in conn.execute(
                    f"SELECT item_id, read_at, starred FROM item_state "
                    f"WHERE item_id IN ({ph})", chunk,
                ):
                    out[iid] = {"read": bool(read_at), "starred": bool(star)}
            return out
        return {
            iid: {"read": bool(read_at), "starred": bool(star)}
            for iid, read_at, star in conn.execute(
                "SELECT item_id, read_at, starred FROM item_state"
            )
        }
    finally:
        conn.close()


def count_unread(item_ids: list[str]) -> int:
    unique = {i for i in item_ids if i}
    if not unique:
        return 0
    states = get_item_states(sorted(unique))
    return sum(1 for i in unique if not states.get(i, {}).get("read"))


# ==================== FILTER-REGELN (Block / Boost) ====================

def add_filter_rule(rule_type: str, term: str, source_filter: str = "*") -> int:
    today = datetime.date.today().isoformat()
    conn = connect()
    try:
        cur = conn.execute(
            "INSERT INTO filter_rules (type, term, source_filter, created) "
            "VALUES (?, ?, ?, ?)",
            (rule_type, term.strip(), source_filter.strip() or "*", today),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_filter_rules(rule_type: str | None = None) -> list[dict]:
    conn = connect()
    try:
        if rule_type:
            rows = conn.execute(
                "SELECT id, type, term, source_filter FROM filter_rules "
                "WHERE type = ? ORDER BY id", (rule_type,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, type, term, source_filter FROM filter_rules ORDER BY id"
            ).fetchall()
    finally:
        conn.close()
    return [
        {"id": r[0], "type": r[1], "term": r[2], "source_filter": r[3]} for r in rows
    ]


def delete_filter_rule(rule_id: int) -> bool:
    conn = connect()
    try:
        cur = conn.execute("DELETE FROM filter_rules WHERE id = ?", (rule_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


# ==================== LAUF-HISTORIE ====================

def log_run(started_at, finished_at, status, error=None, last_date=None,
            section=None, duration_s=None):
    conn = connect()
    try:
        conn.execute(
            "INSERT INTO runs (started_at, finished_at, status, error, "
            "last_date, section, duration_s) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (started_at, finished_at, status,
             (error or "")[:2000] or None, last_date, section, duration_s),
        )
        conn.commit()
    finally:
        conn.close()


def get_runs(limit: int = 20) -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT id, started_at, finished_at, status, error, last_date, "
            "section, duration_s FROM runs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    finally:
        conn.close()
    return [
        {"id": r[0], "started_at": r[1], "finished_at": r[2], "status": r[3],
         "error": r[4], "last_date": r[5], "section": r[6], "duration_s": r[7]}
        for r in rows
    ]


# ==================== FEEDBACK MIT IDS ====================

def feedback_entries() -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT id, kind, text, date FROM feedback ORDER BY id ASC"
        ).fetchall()
    finally:
        conn.close()
    return [
        {"id": r[0], "kind": r[1], "text": r[2], "date": r[3]} for r in rows
    ]


def delete_feedback(feedback_id: int) -> bool:
    conn = connect()
    try:
        cur = conn.execute("DELETE FROM feedback WHERE id = ?", (feedback_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()
