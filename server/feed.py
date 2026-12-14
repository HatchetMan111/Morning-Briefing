"""RSS 2.0 Feed – /feed.xml – Briefing in jedem RSS-Reader abonnierbar."""
import datetime
import html
import pathlib
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from briefing.main import collect_briefings, load_briefing

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _section_to_html(section: dict) -> str:
    """Einzelnen Briefing-Abschnitt als HTML formatieren."""
    parts = [f"<h3>{html.escape(section.get('title', ''))}</h3>"]
    for line in section.get("lines", []):
        parts.append(f"<p>{html.escape(line)}</p>")
    if section.get("commentary"):
        parts.append(f"<p><i>{html.escape(section['commentary'])}</i></p>")
    items = section.get("items", [])
    if items:
        parts.append("<ul>")
        for it in items:
            url = html.escape(it.get("url", ""), quote=True)
            title = html.escape(it.get("title", ""))
            summary = html.escape(it.get("summary", ""))
            line = f"<li><a href='{url}'>{title}</a>"
            if summary:
                line += f" – {summary}"
            line += "</li>"
            parts.append(line)
        parts.append("</ul>")
    return "\n".join(parts)


def _filtered_sections(data: dict, min_score: float = 0, sections=None) -> list[dict]:
    out = []
    for sec in data.get("sections", []):
        if sections and sec.get("key") not in sections:
            continue
        items = [it for it in sec.get("items", []) if it.get("score", 0) >= min_score]
        out.append({**sec, "items": items})
    return out


def generate_feed(base_url: str = "", min_score: float = 0, sections=None) -> str:
    """RSS 2.0 XML aus den letzten 10 Briefings generieren.
    Optional gefiltert (min_score / sections als Key-Liste)."""
    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "Morning Briefing – Creglingen & Welt"
    ET.SubElement(channel, "link").text = base_url or "http://localhost:8080"
    ET.SubElement(
        channel, "description"
    ).text = "Tägliches Briefing: Lokales, Märkte, KI, Self-Hosting & mehr"
    ET.SubElement(channel, "language").text = "de-DE"

    dates = collect_briefings()[:10]
    for date_str in dates:
        data = load_briefing(date_str)
        if not data:
            continue

        xitem = ET.SubElement(channel, "item")
        ET.SubElement(xitem, "title").text = f"Morning Briefing – {date_str}"
        ET.SubElement(xitem, "link").text = f"{base_url}/api/briefings/{date_str}"

        # Inhalt als HTML
        html_parts = []
        for section in _filtered_sections(data, min_score, sections):
            html_parts.append(_section_to_html(section))
        description = "\n".join(html_parts)
        ET.SubElement(xitem, "description").text = description

        # Datum
        try:
            dt = datetime.datetime.fromisoformat(data.get("generated_at", ""))
            if dt.tzinfo is None:  # naive Ortszeit (Europe/Berlin) annehmen
                dt = dt.replace(tzinfo=ZoneInfo("Europe/Berlin"))
            dt_utc = dt.astimezone(datetime.timezone.utc)
            ET.SubElement(xitem, "pubDate").text = dt_utc.strftime(
                "%a, %d %b %Y %H:%M:%S +0000"
            )
        except (ValueError, TypeError):
            pass

        ET.SubElement(xitem, "guid").text = f"morning-briefing-{date_str}"

    return ET.tostring(rss, encoding="unicode", xml_declaration=False)

def generate_json_feed(base_url: str = "", min_score: float = 0, sections=None) -> dict:
    """JSON Feed 1.1 aus den letzten 10 Briefings (optional gefiltert)."""
    feed = {
        "version": "https://jsonfeed.org/version/1.1",
        "title": "Morning Briefing – Creglingen & Welt",
        "home_page_url": base_url or "http://localhost:8080",
        "feed_url": f"{base_url}/feed.json" if base_url else "/feed.json",
        "language": "de-DE",
        "items": [],
    }
    for date_str in collect_briefings()[:10]:
        data = load_briefing(date_str)
        if not data:
            continue
        html_parts = [
            _section_to_html(s) for s in _filtered_sections(data, min_score, sections)
        ]
        entry = {
            "id": f"morning-briefing-{date_str}",
            "url": f"{base_url}/api/briefings/{date_str}" if base_url else f"/api/briefings/{date_str}",
            "title": f"Morning Briefing – {date_str}",
            "content_html": "\n".join(html_parts),
        }
        if data.get("generated_at"):
            entry["date_published"] = data["generated_at"]
        feed["items"].append(entry)
    return feed
