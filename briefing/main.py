"""Orchestrator: Module sammeln -> deduplizieren -> KI-Synthese -> Briefing.

run() liefert strukturierte Daten zurueck (dict) und speichert sie als
JSON unter data/briefings/<date>.json – Basis fuer CLI, Telegram und Web-UI.
"""
import datetime
import json
import pathlib
import re
import traceback

import yaml
from dotenv import load_dotenv

load_dotenv()

from briefing import db, notify, render, synthesize  # noqa: E402
from briefing.filters import boost_bonus, dedupe, passes_blocklist  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Dateinamen von Briefing-JSONs ("2026-12-12" oder "2026-12-12_09").
# Alles andere wird ignoriert – schuetzt load_briefing() vor Pfad-Traversal.
_BRIEFING_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(_\d{2})?$")


def load_cfg() -> dict:
    """config.yaml laden + optionale DB-Overrides (PATCH /api/settings)
    darueberlegen – so bleiben Kommentare in der YAML erhalten und
    Slider-Aenderungen wirken ohne Datei-Umbaucher und ohne Neustart."""
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        cfg = {}
    try:
        raw = db.get_kv("settings_override")
        if raw:
            override = json.loads(raw)
            if isinstance(override, dict):
                _apply_settings_override(cfg, override)
    except Exception:  # noqa: BLE001 - Overrides duerfen nie alles kippen
        pass
    return cfg


def _apply_settings_override(cfg: dict, ov: dict):
    ai = cfg.setdefault("ai", {})
    for key in ("max_items_per_section", "stored_items_per_section"):
        if key in ov:
            ai[key] = ov[key]
    if isinstance(ov.get("section_limits"), dict):
        merged = dict(ai.get("section_limits") or {})
        merged.update(ov["section_limits"])
        ai["section_limits"] = merged
    if isinstance(ov.get("modules"), dict):
        modules = cfg.setdefault("modules", {})
        for key, enabled in ov["modules"].items():
            entry = modules.get(key) if isinstance(modules.get(key), dict) else {}
            entry = {**entry, "enabled": bool(enabled)}
            modules[key] = entry
    if isinstance(ov.get("run_times"), list) and ov["run_times"]:
        run_cfg = cfg.setdefault("run", {})
        run_cfg["times"] = ov["run_times"]
        run_cfg.pop("time", None)


def _sources() -> dict:
    """Lazy Imports: ein kaputtes Modul legt nie den ganzen Lauf lahm."""
    from briefing.sources import (
        ai_news,
        auctions,
        companies,
        econ_calendar,
        fuel_prices,
        github_trending,
        kleinanzeigen,
        local_news,
        markets,
        mydealz,
        selfhosted,
        zoll_auktion,
    )
    return {
        "markets": markets,
        "econ_calendar": econ_calendar,
        "fuel_prices": fuel_prices,
        "local_news": local_news,
        "auctions": auctions,
        "zoll_auktion": zoll_auktion,
        "mydealz": mydealz,
        "companies": companies,
        "ai_news": ai_news,
        "selfhosted": selfhosted,
        "github_trending": github_trending,
        "kleinanzeigen": kleinanzeigen,
    }


def _context() -> str:
    path = ROOT / "profile" / "context.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _store_json(data: dict) -> pathlib.Path:
    out_dir = db.DATA / "briefings"
    out_dir.mkdir(parents=True, exist_ok=True)
    # Dateiname mit Stunde -> mehrere Briefings pro Tag möglich
    hour = data["generated_at"][11:13]  # "HH" aus ISO-Timestamp
    path = out_dir / f"{data['date']}_{hour}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def collect_briefings() -> list[str]:
    """Verfügbare Briefing-Daten (Datum-Strings, neueste zuerst)."""
    b_dir = db.DATA / "briefings"
    if not b_dir.exists():
        return []
    return sorted(
        (p.stem for p in b_dir.glob("*.json") if _BRIEFING_RE.match(p.stem)),
        reverse=True,
    )


def load_briefing(date_str: str) -> dict | None:
    """Gespeichertes Briefing laden; korrupte/fehlenende Datei -> None
    (statt 500er im gesamten Ablauf / Scheduler)."""
    if not date_str or not _BRIEFING_RE.match(date_str):
        return None
    path = db.DATA / "briefings" / f"{date_str}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return None
    return data if isinstance(data, dict) else None


def _section_limit(cfg: dict, sec_key: str) -> int:
    """Anzahl Items, die ins Briefing (Telegram) gehoeren – pro Sektion
    ueberschreibbar (ai.section_limits), sonst globaler Default."""
    ai = cfg.get("ai", {}) or {}
    limits = ai.get("section_limits") or {}
    try:
        return max(0, int(limits.get(sec_key, ai.get("max_items_per_section", 8))))
    except (TypeError, ValueError):
        return 8


def _stored_limit(cfg: dict, sec_key: str) -> int:
    """Wie viele Items im JSON gespeichert werden (fuer spaeteres Filtern
    in der UI – die KI hat sie eh schon bewertet)."""
    ai = cfg.get("ai", {}) or {}
    try:
        stored = int(ai.get("stored_items_per_section", 15))
    except (TypeError, ValueError):
        stored = 15
    return max(stored, _section_limit(cfg, sec_key))


def _process_section(sec: dict, cfg: dict, context: str, fb_prompt: str):
    """Einzelne Sektion: filtern -> KI-Score -> Boost -> sortieren ->
    auf Anzeige-Limit (Telegram) vs. Speicher-Limit (JSON) schneiden.
    Liefert (daten_sektion_fuer_UI, telegram_body)."""
    items = [i for i in sec.get("items", []) if passes_blocklist(i, cfg)]
    items = dedupe(items)
    items = db.filter_new(items, sec["key"])
    stored: list[dict] = []
    shown: list[dict] = []
    if items:
        enriched = synthesize.enrich_items(items, context, fb_prompt, cfg)
        for it in enriched:
            bonus = boost_bonus(it, cfg)
            if bonus:
                it["ai_score"] = max(0, min(100, int(it.get("ai_score", 50)) + bonus))
        enriched.sort(key=lambda x: x.get("ai_score", 50), reverse=True)
        limit = _section_limit(cfg, sec["key"])
        stored = enriched[:_stored_limit(cfg, sec["key"])]
        shown = stored[:limit] if limit > 0 else stored
        # Alles Gespeicherte als gesehen markieren – sonst wuerde die KI
        # dieselben Items morgen erneut (kostenpflichtig) bewerten.
        db.mark_seen(stored, sec["key"])

    commentary = ""
    if (
        sec.get("comment")
        and cfg.get("ai", {}).get("commentary", True)
        and sec.get("lines")
    ):
        commentary = synthesize.commentate(sec["title"], sec["lines"], context)

    body = render.section_body(sec, shown, commentary)
    data_section = {
        "key": sec["key"],
        "title": sec["title"],
        "lines": sec.get("lines", []),
        "commentary": commentary,
        "items": [
            {
                "title": it.get("title", ""),
                "url": it.get("url", ""),
                "summary": it.get("ai_summary") or it.get("summary", ""),
                "score": it.get("ai_score", 50),
                "source": it.get("source", ""),
            }
            for it in stored
        ],
    }
    return data_section, body


def _top_stories(data_sections: list[dict], limit: int = 5) -> list[dict]:
    all_scored = []
    seen: set[str] = set()
    for sec in data_sections:
        for it in sec.get("items", []):
            if it.get("score", 0) >= 30:  # Mindestrelevanz
                key = it.get("url") or it.get("title", "")
                if key and key in seen:
                    continue  # z. B. dasselbe Item in Alert- + Original-Sektion
                seen.add(key)
                all_scored.append({**it, "section": sec["title"]})
    all_scored.sort(key=lambda x: x.get("score", 0), reverse=True)
    return all_scored[:limit]


def _stats_for(data_sections: list[dict], alert_count: int = 0) -> dict:
    return {
        "total_items": sum(len(s.get("items", [])) for s in data_sections),
        "section_count": sum(
            1 for s in data_sections
            if s.get("lines") or s.get("commentary") or s.get("items")
        ),
        "alert_count": alert_count,
    }


def _run_single_section(key: str, cfg: dict, context: str, fb_prompt: str) -> dict:
    """Nur EIN Modul neu ziehen und ins neueste Briefing mergen
    (kein Telegram-Versand, keine anderen Module)."""
    sources = _sources()
    if key not in sources:
        raise ValueError(f"Unbekanntes Modul: {key}")
    try:
        result = sources[key].fetch(cfg)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"[{key}] {exc}") from exc
    if not result:
        raise RuntimeError(f"[{key}] keine Daten geliefert")
    data_section, _body = _process_section(result, cfg, context, fb_prompt)

    dates = collect_briefings()
    base = load_briefing(dates[0]) if dates else None
    today = datetime.date.today().isoformat()
    if base is None:
        base = {
            "date": today, "sources": {}, "sections": [],
            "top_stories": [], "market_chart": [], "stats": {},
        }
    sections = base.get("sections", [])
    for i, sec in enumerate(sections):
        if sec.get("key") == key:
            sections[i] = data_section
            break
    else:
        sections.append(data_section)
    base["sections"] = sections
    base["sources"] = {**(base.get("sources") or {}), key: "ok"}
    base["date"] = today
    base["generated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    base["top_stories"] = _top_stories(sections)
    if key == "markets" and result.get("chart_data"):
        base["market_chart"] = result["chart_data"]
    base["stats"] = {
        **(base.get("stats") or {}),
        **_stats_for(sections, int((base.get("stats") or {}).get("alert_count", 0))),
    }
    json_path = _store_json(base)
    print(f"[{key}] Einzel-Lauf fertig – JSON: {json_path}")
    return base


def run(only_section: str | None = None) -> dict:
    cfg = load_cfg()
    context = _context()
    fb_prompt = synthesize.build_feedback_prompt(db.load_feedback())
    if only_section:
        return _run_single_section(only_section, cfg, context, fb_prompt)
    modules_cfg = cfg.get("modules", {})
    today = datetime.date.today().isoformat()

    sections = []
    sources_status: dict[str, str] = {}
    for key, module in _sources().items():
        if not modules_cfg.get(key, {}).get("enabled", False):
            continue
        try:
            result = module.fetch(cfg)
            if result:
                sections.append(result)
                sources_status[key] = "ok"
                print(f"[{key}] ok")
        except Exception as exc:  # noqa: BLE001 - Fehlerprotokoll, Lauf geht weiter
            sources_status[key] = f"fehler: {exc}"
            print(f"[{key}] FEHLER: {exc}")
            traceback.print_exc()

    # ==================== WOCHENRÜCKBLICK ====================
    from briefing import weekly as weekly_mod
    if weekly_mod.should_generate(cfg):
        try:
            wr_sec = weekly_mod.generate(cfg)
            if wr_sec:
                sections.append(wr_sec)
                sources_status["weekly_review"] = "ok"
                print("[weekly_review] ok")
        except Exception as exc:  # noqa: BLE001
            sources_status["weekly_review"] = f"fehler: {exc}"
            print(f"[weekly_review] FEHLER: {exc}")

    # ==================== ALERTS & PREIS-TRACKER ====================
    from briefing import alerts as alerts_mod
    from briefing import price_watch as pw_mod

    # Alle Items aus allen Sektionen für Alert-Prüfung sammeln
    all_raw_items = []
    for sec in sections:
        all_raw_items.extend(sec.get("items", []))

    # Keyword-Alerts prüfen
    alert_hits = alerts_mod.check_alerts(all_raw_items)
    alert_sec = alerts_mod.alert_section(alert_hits)
    if alert_sec:
        sections.insert(0, alert_sec)
        sources_status["alerts"] = f"{len(alert_hits)} Treffer"
        print(f"[alerts] {len(alert_hits)} Treffer")

    # Sofortige Telegram-Benachrichtigung bei Alerts
    if alert_hits:
        alert_msg = alerts_mod.format_alert_notification(alert_hits)
        notify.send(alert_msg)

    # Preis-Tracker (eBay)
    pw_triggered = pw_mod.check_price_watches()
    pw_sec = pw_mod.price_watch_section(pw_triggered)
    if pw_sec:
        sections.insert(0, pw_sec)
        sources_status["price_watch"] = f"{len(pw_triggered)} unter Limit"
        print(f"[price_watch] {len(pw_triggered)} unter Limit")
        pw_msg = pw_mod.format_price_alert(pw_triggered)
        notify.send(pw_msg)

    # ==================== BRIEFING-RENDERING ====================
    section_bodies = []   # (titel, html-body) für Telegram/Archiv
    data_sections = []    # strukturierte Daten für Web-UI (gespeicherte Items)
    for sec in sections:
        data_section, body = _process_section(sec, cfg, context, fb_prompt)
        if body:
            section_bodies.append((sec["title"], body))
        data_sections.append(data_section)

    # ==================== TOP STORIES & CHARTS ====================
    top_stories = _top_stories(data_sections)

    # Chart-Daten: vom markets-Modul direkt mitgeliefert
    market_chart = []
    for sec in sections:
        if sec.get("chart_data"):
            market_chart = sec["chart_data"]
            break

    # ==================== ZUSAMMENFASSUNG ====================
    total_items = sum(len(s.get("items", [])) for s in data_sections)  # gespeichert
    full_html = render.briefing_html(section_bodies)
    if section_bodies:  # keine leere Header-Nachricht an Telegram schicken
        notify.send(full_html)
    render.archive(full_html)

    data = {
        "date": today,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "sources": sources_status,
        "sections": data_sections,
        "top_stories": top_stories,
        "market_chart": market_chart,
        "stats": _stats_for(data_sections, len(alert_hits)),
    }
    json_path = _store_json(data)
    stats = ", ".join(f"{t}: ok" for t, _ in section_bodies) or "keine Sektionen"
    print(f"Briefing fertig ({stats}) – JSON: {json_path}")
    return data


if __name__ == "__main__":
    run()
