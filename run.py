"""CLI-Starter: einmalig (--once) oder taeglich zu den konfigurierten
Zeiten laufen (config.yaml: run.times, z. B. ["09:00", "18:00"];
Legacy: run.time). Der Web-Server nutzt server/scheduler.py.

Beim Start ohne --once laeuft sofort ein Briefing (damit du beim ersten
Start direkt eins bekommst), danach wird auf den naechsten Slot gewartet.
"""
import argparse
import datetime
import pathlib
import time
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

load_dotenv()

from briefing.main import run  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent


def seconds_until(cfg_time: str, tz: ZoneInfo) -> float:
    now = datetime.datetime.now(tz)
    hh, mm = (int(x) for x in str(cfg_time).split(":")[:2])
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if target <= now:
        target += datetime.timedelta(days=1)
    return (target - now).total_seconds()


def configured_times(cfg: dict) -> list[str]:
    """run.times (Liste) oder run.time (Legacy) – nie KeyError."""
    run_cfg = cfg.get("run") or {}
    times = run_cfg.get("times") or ([run_cfg["time"]] if "time" in run_cfg else [])
    return [str(t) for t in times] or ["09:00"]


def main():
    parser = argparse.ArgumentParser(description="Morning Briefing")
    parser.add_argument("--once", action="store_true",
                        help="Einmal laufen und beenden (Test)")
    args = parser.parse_args()

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    tz = ZoneInfo((cfg.get("run") or {}).get("timezone", "Europe/Berlin"))
    times = configured_times(cfg)

    while True:
        try:
            run()
        except Exception as exc:  # noqa: BLE001 - Scheduler darf nie sterben
            print(f"Lauf-Fehler: {exc}")
        if args.once:
            break
        wait = min(seconds_until(t, tz) for t in times)
        print(f"Nächster Lauf {', '.join(times)} (in {wait / 3600:.1f} h)")
        time.sleep(max(wait, 60))


if __name__ == "__main__":
    main()
