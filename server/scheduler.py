"""Scheduler: prueft jede Minute, ob eine konfigurierte Laufzeit erreicht ist.

Unterstützt MEHRERE Laufzeiten pro Tag (z.B. 09:00 + 18:00).
Prüft den Zeitstempel des letzten Briefings: Ist eine konfigurierte
Zeit erreicht, ohne dass danach ein Briefing erzeugt wurde -> Lauf.
"""
import datetime
import threading
import time
from zoneinfo import ZoneInfo

from briefing.main import collect_briefings, load_briefing, load_cfg
from server import runner

_started = False
_thread = None
_last_attempt: dict[str, datetime.datetime] = {}
RETRY_AFTER_MINUTES = 30


def start():
    global _started, _thread
    if _started:
        return
    _started = True
    _thread = threading.Thread(target=_loop, daemon=True, name="scheduler")
    _thread.start()
    print("[scheduler] gestartet")


def _get_times(cfg: dict) -> list[tuple[int, int]]:
    """Laufzeiten aus config.yaml lesen (unterstützt 'times' und 'time').
    Ungültige Einträge werden übersprungen statt den Scheduler zu töten."""
    run_cfg = cfg.get("run") or {}
    raw = run_cfg.get("times") or ([run_cfg["time"]] if "time" in run_cfg else [])
    times = []
    for t in raw:
        try:
            hh, mm = (int(x) for x in str(t).split(":")[:2])
            if 0 <= hh < 24 and 0 <= mm < 60:
                times.append((hh, mm))
        except (TypeError, ValueError):
            print(f"[scheduler] Ungültige Laufzeit ignoriert: {t!r}")
    return times or [(9, 0)]


def _latest_generated_at() -> datetime.datetime | None:
    """Zeitstempel des letzten Briefings (naive Ortszeit) oder None."""
    dates = collect_briefings()
    if not dates:
        return None
    data = load_briefing(dates[0])
    if not data:
        return None
    try:
        dt = datetime.datetime.fromisoformat(data.get("generated_at", ""))
        # Naive Ortszeit sicherstellen (Timezone-Info entfernen falls vorhanden)
        return dt.replace(tzinfo=None)
    except (ValueError, TypeError):
        return None


def _loop():
    while True:
        try:
            cfg = load_cfg()
            times = _get_times(cfg)
            tz = ZoneInfo((cfg.get("run") or {}).get("timezone", "Europe/Berlin"))
            # Naive Ortszeit für Vergleiche (generated_at ist auch Ortszeit)
            now = datetime.datetime.now(tz).replace(tzinfo=None)

            latest = _latest_generated_at()

            for hh, mm in times:
                scheduled = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if now >= scheduled and (latest is None or latest < scheduled):
                    if runner.status()["running"]:
                        break
                    # Fehlgeschlagener Lauf darf nicht jede Minute erneut
                    # starten (API-Hammer) – pro Slot erst nach 30 Min. wieder.
                    slot = f"{scheduled.date()}T{hh:02d}:{mm:02d}"
                    last_try = _last_attempt.get(slot)
                    if last_try and now - last_try < datetime.timedelta(
                        minutes=RETRY_AFTER_MINUTES
                    ):
                        break
                    _last_attempt[slot] = now
                    print(f"[scheduler] Starte Lauf ({hh:02d}:{mm:02d})")
                    runner.run_now_async()
                    break
        except Exception as exc:  # noqa: BLE001 - Scheduler darf nie sterben
            print(f"[scheduler] Fehler (ignoriert): {exc}")
        time.sleep(60)

def alive() -> bool:
    return bool(_started and _thread is not None and _thread.is_alive())


def next_runs(cfg: dict, count: int = 3) -> list[datetime.datetime]:
    """Naechste `count` geplanten Laufzeitpunkte (mit TZ)."""
    tz = ZoneInfo((cfg.get("run") or {}).get("timezone", "Europe/Berlin"))
    now = datetime.datetime.now(tz)
    out: list[datetime.datetime] = []
    for offset in range(8):
        day = (now + datetime.timedelta(days=offset)).date()
        for hh, mm in sorted(_get_times(cfg)):
            cand = datetime.datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
            if cand > now:
                out.append(cand)
        if len(out) >= count:
            break
    return sorted(out)[:count]
