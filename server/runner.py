"""Fuehrt Briefing-Laeufe in einem Hintergrund-Thread aus.

Faelle vollstaendig (Stacktrace, stdout/stderr) in state['log'] –
Anforderung: nie nur die letzte Fehlerzeile, immer die ganze Kette.
"""
import contextlib
import io
import threading
import traceback

from briefing.main import run as run_briefing

_lock = threading.Lock()
state = {
    "running": False,
    "section": None,
    "started_at": None,
    "finished_at": None,
    "error": None,
    "log": "",
    "last_date": None,
    "runs_total": 0,
}


def run_now_async(section: str | None = None) -> bool:
    """Lauf im Hintergrund starten. False, wenn schon einer laeuft.
    Optional nur ein einzelnes Modul (section-Key)."""
    with _lock:
        if state["running"]:
            return False
        state["running"] = True
        state["section"] = section
        state["started_at"] = _now()
        state["error"] = None
    thread = threading.Thread(target=_execute, args=(section,), daemon=True)
    thread.start()
    return True


def _now() -> str:
    import datetime

    return datetime.datetime.now().isoformat(timespec="seconds")


def _execute(section: str | None = None):
    """Lauf mit kompletter Ausgabe-Aufzeichnung ausfuehren."""
    import datetime

    buffer = io.StringIO()
    error = None
    data = {}
    started_iso = _now()
    started_dt = datetime.datetime.now()
    try:
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            data = run_briefing(only_section=section) or {}
    except Exception as exc:  # noqa: BLE001 - komplette Kette aufschnappen
        error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
        buffer.write(error)
    with _lock:
        state["running"] = False
        state["finished_at"] = _now()
        state["error"] = error
        log = buffer.getvalue()
        if len(log) > 8000:  # Anfang (Ursache) + Ende (Traceback) behalten
            log = log[:2000] + "\n…[Log gekürzt]…\n" + log[-5500:]
        state["log"] = log
        # Bei Fehlschlag kein falsches "heute erstellt" behaupten
        state["last_date"] = data.get("date") or state["last_date"]
        state["runs_total"] += 1
        state["section"] = None
    # Persistente Historie (ueberlebt Neustarts) – Fehler hier nie fatal
    try:
        from briefing import db as _db

        _db.log_run(
            started_at=started_iso,
            finished_at=state["finished_at"],
            status="error" if error else "ok",
            error=error,
            last_date=data.get("date") or state["last_date"],
            section=section,
            duration_s=round((datetime.datetime.now() - started_dt).total_seconds(), 1),
        )
    except Exception:  # noqa: BLE001
        pass
    if error:
        print(f"[runner] Lauf fehlgeschlagen:\n{error}")


def status() -> dict:
    with _lock:
        return dict(state)
