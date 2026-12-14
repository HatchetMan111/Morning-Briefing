"""FastAPI: Web-UI (statisch) + REST-API fuer Briefings, Laeufe, Konfig."""
import copy
import json
import pathlib
from contextlib import asynccontextmanager

import yaml
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from briefing import db, notify
from briefing.main import (
    collect_briefings,
    load_briefing,
    load_cfg,
)
from server import runner, scheduler

ROOT = pathlib.Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"

@asynccontextmanager
async def lifespan(_app):
    scheduler.start()
    yield


app = FastAPI(title="Morning Briefing", version="1.0.0", lifespan=lifespan)


class Feedback(BaseModel):
    kind: str  # "positive" | "negative"
    text: str


class ConfigUpdate(BaseModel):
    yaml: str


class EnvUpdate(BaseModel):
    env: str


class AlertCreate(BaseModel):
    term: str
    source_filter: str = "*"


class PriceWatchCreate(BaseModel):
    query: str
    threshold: float = 0


class SettingsUpdate(BaseModel):
    max_items_per_section: int | None = None
    stored_items_per_section: int | None = None
    section_limits: dict[str, int] | None = None
    modules: dict[str, bool] | None = None
    run_times: list[str] | None = None


class PreferencesUpdate(BaseModel):
    default_min_score: float | None = None
    default_limit_per_section: int | None = None
    hidden_sections: list[str] | None = None


class ViewCreate(BaseModel):
    name: str
    filter: dict = {}


class ProfileUpdate(BaseModel):
    content: str


class FilterRuleCreate(BaseModel):
    type: str  # "block" | "boost"
    term: str
    source_filter: str = "*"


class ItemFeedback(BaseModel):
    kind: str  # "up" | "down" (auch "positive"/"negative")
    item_id: str | None = None
    url: str | None = None
    title: str | None = None
    source: str | None = None


class ItemStateUpdate(BaseModel):
    item_id: str
    read: bool | None = None
    starred: bool | None = None


# Scheduler startet per lifespan (on_event ist deprecated).


# ---------------- Briefing-Filterung (Anzeigezeit) ----------------

def _item_key(it: dict) -> str:
    return it.get("url") or f"{it.get('source', '')}:{it.get('title', '')}"


def _as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [v.strip() for v in str(value).split(",") if v.strip()]


def _get_prefs() -> dict:
    try:
        raw = db.get_kv("preferences")
        parsed = json.loads(raw) if raw else {}
        return parsed if isinstance(parsed, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _config_default_limit() -> int:
    try:
        ai = load_cfg().get("ai", {}) or {}
        return int(ai.get("max_items_per_section", 8))
    except Exception:  # noqa: BLE001
        return 8


def _resolve_filter(min_score=None, limit_per_section=None, sections=None,
                    exclude_sources=None, q=None, state=None, view=None) -> dict:
    """Prioritaet: explizite Parameter > gespeicherte Ansicht > Preferences
    > Config-Default (max_items_per_section). limit=0 heisst 'unbegrenzt'."""
    filt: dict = {}
    if view:
        saved = db.get_view_by_name(view)
        if saved is None:
            raise HTTPException(404, f"Ansicht '{view}' nicht gefunden.")
        filt.update(saved.get("filter") or {})
    prefs = _get_prefs()
    if "default_min_score" in prefs and "min_score" not in filt:
        filt["min_score"] = prefs["default_min_score"]
    if "default_limit_per_section" in prefs and "limit_per_section" not in filt:
        filt["limit_per_section"] = prefs["default_limit_per_section"]
    if min_score is not None:
        filt["min_score"] = min_score
    if limit_per_section is not None:
        filt["limit_per_section"] = limit_per_section
    if sections is not None:
        filt["sections"] = _as_list(sections)
    if exclude_sources is not None:
        filt["exclude_sources"] = _as_list(exclude_sources)
    if q is not None:
        filt["q"] = q
    if state is not None:
        filt["state"] = state
    if "limit_per_section" not in filt:
        filt["limit_per_section"] = _config_default_limit()
    filt["sections"] = _as_list(filt.get("sections"))
    filt["exclude_sources"] = _as_list(filt.get("exclude_sources"))
    hidden = prefs.get("hidden_sections") or []
    # Explizite Sektions-Auswahl schlaegt hidden_sections
    filt["hidden_sections"] = [] if filt["sections"] else _as_list(hidden)
    return filt


def _filter_briefing(data: dict, filt: dict) -> dict:
    data = copy.deepcopy(data)
    min_score = float(filt.get("min_score") or 0)
    limit = filt.get("limit_per_section")
    sections = filt.get("sections") or []
    hidden = set(filt.get("hidden_sections") or [])
    exclude = {s.lower() for s in (filt.get("exclude_sources") or [])}
    query = (filt.get("q") or "").lower()
    state = filt.get("state")
    states: dict = {}
    if state:
        all_keys = [_item_key(it) for sec in data.get("sections", [])
                    for it in sec.get("items", [])]
        states = db.get_item_states(all_keys)

    def item_ok(it: dict) -> bool:
        if (it.get("score", 0) or 0) < min_score:
            return False
        if (it.get("source", "") or "").lower() in exclude:
            return False
        if query and query not in (it.get("title", "") + " " + it.get("summary", "")).lower():
            return False
        if state:
            st = states.get(_item_key(it), {})
            if state == "unread" and st.get("read"):
                return False
            if state == "read" and not st.get("read"):
                return False
            if state == "starred" and not st.get("starred"):
                return False
        return True

    new_sections = []
    for sec in data.get("sections", []):
        key = sec.get("key", "")
        if sections and key not in sections:
            continue
        if key in hidden:
            continue
        items = [it for it in sec.get("items", []) if item_ok(it)]
        if limit is not None and int(limit) > 0:
            items = items[:int(limit)]
        new_sections.append({**sec, "items": items})
    data["sections"] = new_sections
    data["top_stories"] = [t for t in (data.get("top_stories") or []) if item_ok(t)][:5]
    if (sections and "markets" not in sections) or "markets" in hidden:
        data["market_chart"] = []
    active = bool(min_score or query or state or sections or hidden or exclude
                  or (limit is not None and int(limit) != 8))
    if active:
        stats = dict(data.get("stats") or {})
        stats["total_items"] = sum(len(s.get("items", [])) for s in new_sections)
        stats["section_count"] = sum(
            1 for s in new_sections if s.get("lines") or s.get("commentary") or s.get("items")
        )
        stats["filtered"] = True
        data["stats"] = stats
    return data


# ---------------- Briefings ----------------
@app.get("/api/briefings")
def api_briefings():
    return {"briefings": collect_briefings()}


@app.get("/api/briefing/latest")
def api_latest(min_score: float | None = None, limit_per_section: int | None = None,
               sections: str | None = None, exclude_sources: str | None = None,
               q: str | None = None, state: str | None = None, view: str | None = None):
    dates = collect_briefings()
    data = load_briefing(dates[0]) if dates else None
    if data is None:
        raise HTTPException(404, "Noch kein Briefing vorhanden – starte einen Lauf.")
    filt = _resolve_filter(min_score, limit_per_section, sections,
                           exclude_sources, q, state, view)
    return _filter_briefing(data, filt)


@app.get("/api/briefings/{date}")
def api_briefing(date: str, min_score: float | None = None,
                 limit_per_section: int | None = None, sections: str | None = None,
                 exclude_sources: str | None = None, q: str | None = None,
                 state: str | None = None, view: str | None = None):
    data = load_briefing(date)
    if data is None:
        raise HTTPException(404, f"Kein Briefing für {date}.")
    filt = _resolve_filter(min_score, limit_per_section, sections,
                           exclude_sources, q, state, view)
    return _filter_briefing(data, filt)


# ---------------- Lauf steuern ----------------
@app.post("/api/run")
def api_run():
    started = runner.run_now_async()
    if not started:
        raise HTTPException(409, "Es läuft bereits ein Briefing-Lauf.")
    return {"started": True}


@app.post("/api/run/{section}")
def api_run_section(section: str):
    """Nur EIN Modul neu ziehen und ins neueste Briefing mergen."""
    try:
        known = (load_cfg().get("modules") or {}).keys()
    except Exception:  # noqa: BLE001
        known = []
    if section not in known:
        raise HTTPException(404, f"Unbekanntes Modul: {section}")
    started = runner.run_now_async(section=section)
    if not started:
        raise HTTPException(409, "Es läuft bereits ein Briefing-Lauf.")
    return {"started": True, "section": section}


@app.get("/api/run")
def api_run_status():
    return runner.status()


@app.get("/api/runs")
def api_runs(limit: int = 20):
    return {"runs": db.get_runs(limit=max(1, min(limit, 100)))}


# ---------------- Status ----------------
@app.get("/api/status")
def api_status():
    import os

    from briefing.ai_client import provider_info

    try:
        cfg = load_cfg()
    except Exception:  # kaputte config.yaml -> UI degradiert statt 500
        cfg = {}
    run_cfg = cfg.get("run") or {}
    latest = collect_briefings()
    latest_data = (load_briefing(latest[0]) if latest else None) or {}
    return {
        "app": "Morning Briefing",
        "version": app.version,
        "run_times": run_cfg.get("times") or [run_cfg.get("time", "09:00")],
        "region": (cfg.get("region") or {}).get("center_city", "–"),
        "modules": {
            k: (v.get("enabled", False) if isinstance(v, dict) else bool(v))
            for k, v in (cfg.get("modules") or {}).items()
        },
        "telegram_configured": bool(os.environ.get("TELEGRAM_BOT_TOKEN")),
        "gemini_configured": bool(os.environ.get("GEMINI_API_KEY")),
        "llm": provider_info(),
        "weekly_review_enabled": (cfg.get("weekly_review") or {}).get("enabled", False),
        "latest_briefing": latest[0] if latest else None,
        "latest_sources": latest_data.get("sources", {}) if isinstance(latest_data, dict) else {},
        "runner": runner.status(),
    }


# ---------------- Feedback ----------------
def _feedback_payload() -> dict:
    payload = db.load_feedback()
    payload["entries"] = db.feedback_entries()
    return payload


@app.get("/api/feedback")
def api_feedback():
    return _feedback_payload()


@app.post("/api/feedback")
def api_feedback_add(fb: Feedback):
    if fb.kind not in ("positive", "negative"):
        raise HTTPException(400, "kind muss 'positive' oder 'negative' sein.")
    if not fb.text.strip():
        raise HTTPException(400, "text darf nicht leer sein.")
    db.add_feedback(fb.kind, fb.text.strip())
    return _feedback_payload()


@app.delete("/api/feedback/{feedback_id}")
def api_feedback_delete(feedback_id: int):
    if not db.delete_feedback(feedback_id):
        raise HTTPException(404, f"Feedback {feedback_id} nicht gefunden.")
    return _feedback_payload()


# ---------------- Keyword-Alerts ----------------
@app.get("/api/alerts")
def api_alerts():
    return {"alerts": db.get_alerts(active_only=False)}


@app.post("/api/alerts")
def api_alert_add(a: AlertCreate):
    if not a.term.strip():
        raise HTTPException(400, "term darf nicht leer sein.")
    db.add_alert(a.term, a.source_filter)
    return {"alerts": db.get_alerts(active_only=False)}


@app.delete("/api/alerts/{alert_id}")
def api_alert_delete(alert_id: int):
    if not db.delete_alert(alert_id):
        raise HTTPException(404, f"Alert {alert_id} nicht gefunden.")
    return {"alerts": db.get_alerts(active_only=False)}


# ---------------- Preis-Tracker ----------------
@app.get("/api/price-watch")
def api_price_watch():
    return {"watches": db.get_price_watches(active_only=False)}


@app.post("/api/price-watch")
def api_price_watch_add(pw: PriceWatchCreate):
    if not pw.query.strip():
        raise HTTPException(400, "query darf nicht leer sein.")
    db.add_price_watch(pw.query, pw.threshold)
    return {"watches": db.get_price_watches(active_only=False)}


@app.delete("/api/price-watch/{watch_id}")
def api_price_watch_delete(watch_id: int):
    if not db.delete_price_watch(watch_id):
        raise HTTPException(404, f"Watch {watch_id} nicht gefunden.")
    return {"watches": db.get_price_watches(active_only=False)}


# ---------------- RSS-/JSON-Feed ----------------
@app.get("/feed.xml")
def rss_feed(request: Request, min_score: float = 0, sections: str | None = None):
    from server.feed import generate_feed

    base_url = str(request.base_url).rstrip("/")
    sec_list = _as_list(sections) or None
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + generate_feed(
        base_url, min_score=min_score, sections=sec_list
    )
    return Response(content=xml, media_type="application/rss+xml")


@app.get("/feed.json")
def json_feed(request: Request, min_score: float = 0, sections: str | None = None):
    from server.feed import generate_json_feed

    base_url = str(request.base_url).rstrip("/")
    sec_list = _as_list(sections) or None
    return JSONResponse(generate_json_feed(base_url, min_score=min_score, sections=sec_list))


# ---------------- LLM-Provider Info ----------------
@app.get("/api/llm")
def api_llm_info():
    from briefing.ai_client import provider_info
    info = provider_info()
    info["hint"] = "Provider via .env LLM_PROVIDER setzen (gemini|openrouter|ollama)"
    return info


# ---------------- Markt-Historie (Sparkline) ----------------
@app.get("/api/market-history/{label}")
def api_market_history(label: str, days: int = 14):
    days = max(1, min(days, 90))  # Begrenzung gegen absurde LIMITs
    history = db.get_market_history(label, days)
    return {"label": label, "history": history}


# ---------------- Konfiguration (config.yaml) ----------------
@app.get("/api/config")
def api_config():
    return {"yaml": (ROOT / "config.yaml").read_text(encoding="utf-8")}


@app.put("/api/config")
def api_config_update(update: ConfigUpdate):
    try:
        parsed = yaml.safe_load(update.yaml)
        if not isinstance(parsed, dict) or "run" not in parsed or "region" not in parsed:
            raise ValueError("Pflicht-Sektionen fehlen: run, region")
        if not isinstance(parsed.get("run"), dict) or not isinstance(parsed.get("region"), dict):
            raise ValueError("'run' und 'region' müssen Abschnitte (YAML-Objekte) sein.")
    except yaml.YAMLError as exc:
        raise HTTPException(400, f"Ungültiges YAML: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    backup = ROOT / "config.yaml.bak"
    source = ROOT / "config.yaml"
    if source.exists():
        backup.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    source.write_text(update.yaml, encoding="utf-8")
    return {"ok": True, "backup": str(backup)}


# ---------------- .env (Token) ----------------
ALLOWED_ENV_KEYS = {
    "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID",
    "GEMINI_API_KEY", "EBAY_BEARER_TOKEN",
    "LLM_PROVIDER", "OPENROUTER_API_KEY", "OPENROUTER_MODEL",
    "OLLAMA_BASE_URL", "OLLAMA_MODEL", "TANKERKOENIG_API_KEY",
}


@app.get("/api/env")
def api_env():
    path = ROOT / ".env"
    if not path.exists():
        return {"env": ""}
    raw = path.read_text(encoding="utf-8")
    # Werte maskieren: nur anzeigen, ob gesetzt
    masked = []
    for line in raw.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            masked.append(f"{key}={'***' if value.strip() else ''}")
        else:
            masked.append(line)
    return {"env": "\n".join(masked)}


@app.put("/api/env")
def api_env_update(update: EnvUpdate):
    keep_values = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                keep_values[key.strip()] = value
    new_lines = []
    for line in update.env.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            raise HTTPException(400, f"Ungültige Zeile (kein KEY=WERT): {stripped}")
        key, value = (part.strip() for part in stripped.split("=", 1))
        if key not in ALLOWED_ENV_KEYS:
            raise HTTPException(400, f"Unbekannter Schlüssel: {key}")
        if value == "***":
            continue  # maskierter Bestandswert – unverändert übernehmen
        # Leer = bewusst geleert (Token entfernen). Zuvor konnte man
        # gesetzte Secrets über die UI gar nicht wieder löschen.
        keep_values[key] = value
    content = "\n".join(f"{k}={v}" for k, v in keep_values.items()) + "\n"
    backup = ROOT / ".env.bak"
    if path.exists():
        backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    path.write_text(content, encoding="utf-8")
    return {"ok": True, "hint": "Neustart erforderlich: systemctl restart morning-briefing"}


# ---------------- Items / Suche / Export ----------------
@app.get("/api/briefings/{date}/items")
def api_briefing_items(date: str, q: str | None = None, source: str | None = None,
                       section: str | None = None, min_score: float = 0,
                       state: str | None = None, limit: int = 50, offset: int = 0,
                       sort: str = "score"):
    data = load_briefing(date)
    if data is None:
        raise HTTPException(404, f"Kein Briefing für {date}.")
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    flat: list[dict] = []
    states: dict = {}
    if state:
        states = db.get_item_states(
            [_item_key(it) for sec in data.get("sections", []) for it in sec.get("items", [])]
        )
    query = (q or "").lower()
    for sec in data.get("sections", []):
        if section and sec.get("key") != section:
            continue
        for it in sec.get("items", []):
            if (it.get("score", 0) or 0) < min_score:
                continue
            if source and source.lower() not in (it.get("source", "") or "").lower():
                continue
            if query and query not in (it.get("title", "") + " " + it.get("summary", "")).lower():
                continue
            if state:
                st = states.get(_item_key(it), {})
                if state == "unread" and st.get("read"):
                    continue
                if state == "read" and not st.get("read"):
                    continue
                if state == "starred" and not st.get("starred"):
                    continue
            flat.append({**it, "section_key": sec.get("key", ""),
                         "section_title": sec.get("title", "")})
    if sort == "title":
        flat.sort(key=lambda x: (x.get("title", "") or "").lower())
    else:
        flat.sort(key=lambda x: x.get("score", 0) or 0, reverse=True)
    return {"date": data.get("date", date), "total": len(flat),
            "limit": limit, "offset": offset, "items": flat[offset:offset + limit]}


@app.get("/api/search")
def api_search(q: str, from_: str | None = Query(default=None, alias="from"),
               to: str | None = None, limit: int = 50, offset: int = 0):
    if not q.strip():
        raise HTTPException(400, "q darf nicht leer sein.")
    query = q.strip().lower()
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    results: list[dict] = []
    for date_str in collect_briefings():
        day = date_str[:10]
        if from_ and day < from_:
            continue
        if to and day > to:
            continue
        data = load_briefing(date_str)
        if not data:
            continue
        for sec in data.get("sections", []):
            sec_title = (sec.get("title", "") or "").lower()
            for it in sec.get("items", []):
                hay = (it.get("title", "") + " " + it.get("summary", "")).lower()
                if query in hay or query in sec_title:
                    results.append({
                        "date": date_str, "section_key": sec.get("key", ""),
                        "section_title": sec.get("title", ""), **it,
                    })
    return {"q": q, "total": len(results), "limit": limit, "offset": offset,
            "results": results[offset:offset + limit]}


@app.get("/api/briefings/{date}/export")
def api_briefing_export(date: str, format: str = "json"):
    from briefing.render import briefing_export_html, briefing_markdown

    data = load_briefing(date)
    if data is None:
        raise HTTPException(404, f"Kein Briefing für {date}.")
    fmt = (format or "json").lower()
    fname = f"briefing-{date}"
    disp = {"Content-Disposition": f'attachment; filename="{fname}"'}
    if fmt == "json":
        return Response(content=json.dumps(data, ensure_ascii=False, indent=2),
                        media_type="application/json",
                        headers={**disp, "Content-Disposition": f'attachment; filename="{fname}.json"'})
    if fmt == "md":
        return Response(content=briefing_markdown(data), media_type="text/markdown; charset=utf-8",
                        headers={**disp, "Content-Disposition": f'attachment; filename="{fname}.md"'})
    if fmt == "html":
        return Response(content=briefing_export_html(data), media_type="text/html; charset=utf-8",
                        headers={**disp, "Content-Disposition": f'attachment; filename="{fname}.html"'})
    raise HTTPException(400, "format muss json, md oder html sein.")


@app.delete("/api/briefings/{date}")
def api_briefing_delete(date: str):
    if load_briefing(date) is None:
        raise HTTPException(404, f"Kein Briefing für {date}.")
    path = db.DATA / "briefings" / f"{date}.json"
    path.unlink(missing_ok=True)
    (db.ARCHIVE / f"{date[:10]}.html").unlink(missing_ok=True)
    return {"deleted": date, "briefings": collect_briefings()}


# ---------------- Item-Feedback & Item-Status ----------------
@app.post("/api/items/feedback")
def api_item_feedback(item: ItemFeedback):
    kind = {"up": "positive", "down": "negative",
            "positive": "positive", "negative": "negative"}.get(item.kind.lower())
    if kind is None:
        raise HTTPException(400, "kind muss 'up'/'down' sein.")
    title, source, url = item.title, item.source, item.url
    wanted = item.item_id or url
    if wanted and not title:
        for date_str in collect_briefings():
            data = load_briefing(date_str)
            if not data:
                continue
            found = None
            for sec in data.get("sections", []):
                for it in sec.get("items", []):
                    if _item_key(it) == wanted or it.get("url") == wanted:
                        found = it
                        break
                if found:
                    break
            if found:
                title, source, url = found.get("title"), found.get("source"), found.get("url")
                break
    if not title and not url:
        raise HTTPException(404, "Item nicht gefunden – item_id, url oder title angeben.")
    text = f"{'👍' if kind == 'positive' else '👎'} {(title or url)[:120]}"
    if source:
        text += f" (Quelle: {source})"
    db.add_feedback(kind, text)
    return _feedback_payload()


@app.post("/api/items/state")
def api_item_state(update: ItemStateUpdate):
    if not update.item_id.strip():
        raise HTTPException(400, "item_id darf nicht leer sein.")
    if update.read is None and update.starred is None:
        raise HTTPException(400, "read oder starred angeben.")
    db.set_item_state(update.item_id.strip(), read=update.read, starred=update.starred)
    state = db.get_item_states([update.item_id.strip()]).get(
        update.item_id.strip(), {"read": False, "starred": False}
    )
    return {"item_id": update.item_id.strip(), "state": state}


@app.get("/api/items/states")
def api_item_states(ids: str | None = None):
    id_list = _as_list(ids) if ids else None
    return {"states": db.get_item_states(id_list)}


@app.get("/api/items/unread-count")
def api_unread_count(date: str | None = None):
    dates = collect_briefings()
    target = date or (dates[0] if dates else None)
    if not target:
        return {"date": None, "total": 0, "unread": 0}
    data = load_briefing(target)
    if data is None:
        raise HTTPException(404, f"Kein Briefing für {target}.")
    keys = [_item_key(it) for sec in data.get("sections", []) for it in sec.get("items", [])]
    return {"date": target, "total": len({k for k in keys if k}),
            "unread": db.count_unread(keys)}


# ---------------- Filter-Regeln (Block/Boost) ----------------
@app.get("/api/filters")
def api_filters():
    cfg = {}
    try:
        cfg = load_cfg().get("filters", {}) or {}
    except Exception:  # noqa: BLE001
        pass
    return {
        "rules": db.get_filter_rules(),
        "config_blocked": cfg.get("blocked_keywords", []) or [],
        "config_boosted": cfg.get("boosted_keywords", []) or [],
    }


@app.post("/api/filters")
def api_filter_add(rule: FilterRuleCreate):
    if rule.type not in ("block", "boost"):
        raise HTTPException(400, "type muss 'block' oder 'boost' sein.")
    if not rule.term.strip():
        raise HTTPException(400, "term darf nicht leer sein.")
    db.add_filter_rule(rule.type, rule.term, rule.source_filter)
    return api_filters()


@app.delete("/api/filters/{rule_id}")
def api_filter_delete(rule_id: int):
    if not db.delete_filter_rule(rule_id):
        raise HTTPException(404, f"Regel {rule_id} nicht gefunden.")
    return api_filters()


# ---------------- Preferences & gespeicherte Ansichten ----------------
@app.get("/api/preferences")
def api_preferences():
    prefs = _get_prefs()
    return {
        "default_min_score": prefs.get("default_min_score", 0),
        "default_limit_per_section": prefs.get(
            "default_limit_per_section", _config_default_limit()),
        "hidden_sections": prefs.get("hidden_sections", []),
        "raw": prefs,
    }


@app.put("/api/preferences")
def api_preferences_update(update: PreferencesUpdate):
    prefs = _get_prefs()
    if update.default_min_score is not None:
        if not 0 <= update.default_min_score <= 100:
            raise HTTPException(400, "default_min_score muss 0–100 sein.")
        prefs["default_min_score"] = update.default_min_score
    if update.default_limit_per_section is not None:
        if not 0 <= update.default_limit_per_section <= 50:
            raise HTTPException(400, "default_limit_per_section muss 0–50 sein.")
        prefs["default_limit_per_section"] = update.default_limit_per_section
    if update.hidden_sections is not None:
        prefs["hidden_sections"] = _as_list(update.hidden_sections)
    db.set_kv("preferences", json.dumps(prefs))
    return api_preferences()


_VIEW_FILTER_KEYS = {"min_score", "limit_per_section", "sections",
                     "exclude_sources", "q", "state"}


@app.get("/api/views")
def api_views():
    return {"views": db.list_views()}


@app.post("/api/views")
def api_view_create(view: ViewCreate):
    if not view.name.strip():
        raise HTTPException(400, "name darf nicht leer sein.")
    unknown = set(view.filter or {}) - _VIEW_FILTER_KEYS
    if unknown:
        raise HTTPException(400, f"Unbekannte Filter-Felder: {', '.join(sorted(unknown))}")
    db.create_view(view.name.strip(), json.dumps(view.filter or {}))
    return {"views": db.list_views()}


@app.delete("/api/views/{view_id}")
def api_view_delete(view_id: int):
    if not db.delete_view(view_id):
        raise HTTPException(404, f"Ansicht {view_id} nicht gefunden.")
    return {"views": db.list_views()}


# ---------------- Strukturierte Settings (Overrides, ohne YAML-Umbau) ----------------
_TIME_RE = __import__("re").compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_EXTRA_SECTION_KEYS = {"alerts", "price_watch", "weekly_review"}


def _settings_payload() -> dict:
    cfg = load_cfg()
    ai = cfg.get("ai", {}) or {}
    run_cfg = cfg.get("run", {}) or {}
    try:
        override = json.loads(db.get_kv("settings_override") or "{}")
    except (ValueError, TypeError):
        override = {}
    return {
        "max_items_per_section": ai.get("max_items_per_section", 8),
        "stored_items_per_section": ai.get("stored_items_per_section", 15),
        "section_limits": ai.get("section_limits", {}) or {},
        "modules": {
            k: (v.get("enabled", False) if isinstance(v, dict) else bool(v))
            for k, v in (cfg.get("modules") or {}).items()
        },
        "run_times": run_cfg.get("times") or [run_cfg.get("time", "09:00")],
        "timezone": run_cfg.get("timezone", "Europe/Berlin"),
        "override_active": bool(override),
    }


@app.get("/api/settings")
def api_settings():
    return _settings_payload()


@app.patch("/api/settings")
def api_settings_update(update: SettingsUpdate):
    cfg = load_cfg()
    known_modules = set((cfg.get("modules") or {}).keys())
    try:
        override = json.loads(db.get_kv("settings_override") or "{}")
        if not isinstance(override, dict):
            override = {}
    except (ValueError, TypeError):
        override = {}
    if update.max_items_per_section is not None:
        if not 0 <= update.max_items_per_section <= 50:
            raise HTTPException(400, "max_items_per_section muss 0–50 sein.")
        override["max_items_per_section"] = update.max_items_per_section
    if update.stored_items_per_section is not None:
        if not 0 <= update.stored_items_per_section <= 50:
            raise HTTPException(400, "stored_items_per_section muss 0–50 sein.")
        override["stored_items_per_section"] = update.stored_items_per_section
    if update.section_limits is not None:
        unknown = set(update.section_limits) - known_modules - _EXTRA_SECTION_KEYS
        if unknown:
            raise HTTPException(400, f"Unbekannte Sektionen: {', '.join(sorted(unknown))}")
        for key, val in update.section_limits.items():
            if not isinstance(val, (int, float)) or not 0 <= val <= 50:
                raise HTTPException(400, f"section_limits[{key}] muss 0–50 sein.")
        merged = dict(override.get("section_limits") or {})
        merged.update({k: int(v) for k, v in update.section_limits.items()})
        override["section_limits"] = merged
    if update.modules is not None:
        unknown = set(update.modules) - known_modules
        if unknown:
            raise HTTPException(400, f"Unbekannte Module: {', '.join(sorted(unknown))}")
        merged_m = dict(override.get("modules") or {})
        merged_m.update({k: bool(v) for k, v in update.modules.items()})
        override["modules"] = merged_m
    if update.run_times is not None:
        if not update.run_times or len(update.run_times) > 10 or not all(
            _TIME_RE.match(t) for t in update.run_times
        ):
            raise HTTPException(400, "run_times: 1–10 Zeiten im Format HH:MM.")
        override["run_times"] = list(update.run_times)
    db.set_kv("settings_override", json.dumps(override))
    return _settings_payload()


@app.delete("/api/settings")
def api_settings_reset():
    db.delete_kv("settings_override")
    return _settings_payload()


# ---------------- Profil (Interessenkontext der KI) ----------------
_PROFILE_PATH = ROOT / "profile" / "context.md"


@app.get("/api/profile")
def api_profile():
    content = _PROFILE_PATH.read_text(encoding="utf-8") if _PROFILE_PATH.exists() else ""
    return {"content": content}


@app.put("/api/profile")
def api_profile_update(update: ProfileUpdate):
    if len(update.content) > 50000:
        raise HTTPException(400, "Profil zu lang (max. 50000 Zeichen).")
    _PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _PROFILE_PATH.write_text(update.content, encoding="utf-8")
    return {"ok": True, "chars": len(update.content)}


# ---------------- Health / Sources / Schedule / Stats / Notify-Test ----------------
@app.get("/api/health")
def api_health():
    import os

    from briefing.ai_client import provider_info

    checks: dict = {}
    try:
        conn = db.connect()
        conn.execute("SELECT 1 FROM seen LIMIT 1").fetchone()
        conn.close()
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["database"] = f"fehler: {exc}"
    try:
        load_cfg()
        checks["config"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["config"] = f"fehler: {exc}"
    checks["scheduler"] = "ok" if scheduler.alive() else "nicht gestartet"
    ok = checks["database"] == "ok" and checks["config"] == "ok"
    return {
        "status": "ok" if ok else "degraded",
        "checks": checks,
        "scheduler_alive": scheduler.alive(),
        "llm_provider": provider_info().get("provider"),
        "telegram_configured": bool(os.environ.get("TELEGRAM_BOT_TOKEN")),
        "latest_briefing": (collect_briefings() or [None])[0],
        "runner_running": runner.status().get("running", False),
    }


@app.get("/api/sources")
def api_sources():
    try:
        cfg = load_cfg()
    except Exception:  # noqa: BLE001
        cfg = {}
    modules = cfg.get("modules") or {}
    dates = collect_briefings()
    latest = load_briefing(dates[0]) if dates else None
    per_section: dict[str, int] = {}
    per_source: dict[str, int] = {}
    last_status: dict = {}
    if latest:
        last_status = latest.get("sources", {}) or {}
        for sec in latest.get("sections", []):
            per_section[sec.get("key", "")] = len(sec.get("items", []))
            for it in sec.get("items", []):
                src = it.get("source", "") or "(ohne)"
                per_source[src] = per_source.get(src, 0) + 1
    return {
        "latest_briefing": latest.get("date") if latest else None,
        "modules": [
            {
                "key": key,
                "enabled": (v.get("enabled", False) if isinstance(v, dict) else bool(v)),
                "last_status": last_status.get(key),
                "items_in_latest": per_section.get(key, 0),
            }
            for key, v in modules.items()
        ],
        "sources": per_source,
    }


@app.get("/api/schedule")
def api_schedule():
    try:
        cfg = load_cfg()
    except Exception:  # noqa: BLE001
        cfg = {}
    run_cfg = cfg.get("run", {}) or {}
    return {
        "times": run_cfg.get("times") or [run_cfg.get("time", "09:00")],
        "timezone": run_cfg.get("timezone", "Europe/Berlin"),
        "next_runs": [d.isoformat() for d in scheduler.next_runs(cfg, 3)] if cfg else [],
        "last_briefing": (collect_briefings() or [None])[0],
        "scheduler_alive": scheduler.alive(),
    }


@app.get("/api/stats")
def api_stats(days: int = 30):
    import datetime as _dt

    days = max(1, min(days, 365))
    cutoff = (_dt.date.today() - _dt.timedelta(days=days - 1)).isoformat()
    per_section: dict[str, int] = {}
    per_source: dict[str, int] = {}
    per_date: dict[str, dict] = {}
    scores: list[float] = []
    total = 0
    count = 0
    for date_str in collect_briefings():
        day = date_str[:10]
        if day < cutoff:
            continue
        data = load_briefing(date_str)
        if not data:
            continue
        count += 1
        day_items = 0
        for sec in data.get("sections", []):
            skey = sec.get("key", "")
            per_section[skey] = per_section.get(skey, 0) + len(sec.get("items", []))
            for it in sec.get("items", []):
                day_items += 1
                src = it.get("source", "") or "(ohne)"
                per_source[src] = per_source.get(src, 0) + 1
                if isinstance(it.get("score"), (int, float)):
                    scores.append(it["score"])
        total += day_items
        per_date[date_str] = {
            "items": day_items,
            "alerts": (data.get("stats") or {}).get("alert_count", 0),
        }
    return {
        "days": days, "briefings": count, "total_items": total,
        "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
        "per_section": per_section, "per_source": per_source, "per_date": per_date,
    }


@app.post("/api/notify/test")
def api_notify_test():
    sent = notify.send("🧪 Morning Briefing – Testnachricht (API /api/notify/test)")
    return {
        "sent": sent,
        "hint": None if sent else "Kein Telegram-Token gesetzt – Nachricht nur im Server-Log.",
    }


# ---------------- Web-UI (zuletzt gemountet, API gewinnt) ----------------
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="ui")
else:
    @app.get("/")
    def _fallback_root():
        return {"error": "frontend/dist fehlt – Web-UI nicht gebaut."}
