"""Regelbasierte Vorfilter – billig, laufen vor der KI.

Quellen der Regeln:
- config.yaml: filters.blocked_keywords / filters.boosted_keywords
- DB-Regeln (PUT/POST /api/filters): type block|boost, optional mit
  source_filter ('*' = alle Quellen).
"""
from briefing.sources._util import dedupe  # noqa: F401  (re-export)

BOOST_POINTS = 15


def _haystack(item: dict) -> str:
    return (item.get("title", "") + " " + item.get("summary", "")).lower()


def _source_matches(item: dict, source_filter: str) -> bool:
    sf = (source_filter or "*").lower()
    return sf == "*" or sf in (item.get("source", "") or "").lower()


def _db_rules(rule_type: str) -> list[dict]:
    try:
        from briefing import db

        return db.get_filter_rules(rule_type)
    except Exception:  # noqa: BLE001 - Filter darf nie den Lauf kippen
        return []


def passes_blocklist(item: dict, cfg: dict) -> bool:
    haystack = _haystack(item)
    blocked = [b.lower() for b in (cfg.get("filters", {}) or {}).get("blocked_keywords", []) if b]
    if any(b in haystack for b in blocked):
        return False
    for rule in _db_rules("block"):
        if _source_matches(item, rule.get("source_filter", "*")) and rule["term"].lower() in haystack:
            return False
    return True


def boost_bonus(item: dict, cfg: dict) -> int:
    """Score-Bonus fuer Boost-Regeln (deterministisch, vor dem Sortieren)."""
    haystack = _haystack(item)
    boosted = [b.lower() for b in (cfg.get("filters", {}) or {}).get("boosted_keywords", []) if b]
    if any(b in haystack for b in boosted):
        return BOOST_POINTS
    for rule in _db_rules("boost"):
        if _source_matches(item, rule.get("source_filter", "*")) and rule["term"].lower() in haystack:
            return BOOST_POINTS
    return 0
