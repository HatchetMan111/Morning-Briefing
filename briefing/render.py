"""Zusammensetzung des Briefings (Telegram-HTML) + HTML-Archiv."""
import datetime
import html
import pathlib

from briefing.db import ARCHIVE

WEEKDAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag",
            "Freitag", "Samstag", "Sonntag"]


def today_header() -> str:
    now = datetime.date.today()
    return f"{WEEKDAYS[now.weekday()]}, {now.strftime('%d.%m.%Y')}"


def _item_line(item: dict) -> str:
    # Erst kuerzen, dann escapen – sonst zerschneidet [:220] Entitys
    # wie "&amp;" und Telegram lehnt die ganze Nachricht ab.
    title = html.escape(item.get("title", "")[:220])
    url = html.escape(item.get("url", ""), quote=True)
    summary = html.escape(
        (item.get("ai_summary") or item.get("summary", "") or "")[:220]
    )
    line = f"• <a href='{url}'>{title}</a>" if url else f"• {title}"
    if summary:
        line += f" — <i>{summary}</i>"
    return line


def section_body(section: dict, scored_items: list[dict], commentary: str) -> str:
    body = []
    for line in section.get("lines", []):
        body.append(html.escape(line))
    if commentary:
        if body:
            body.append("")
        body.append(f"<i>{html.escape(commentary)}</i>")
    if scored_items:
        label = section.get("items_label")
        if label:
            if body:
                body.append("")
            body.append(f"<b>{html.escape(label)}</b>")
        body.extend(_item_line(it) for it in scored_items)
    return "\n".join(body)


def briefing_html(sections: list[tuple[str, str]]) -> str:
    parts = [
        "🌅 <b>Morning Briefing</b>",
        f"<i>{today_header()} · Creglingen &amp; 50 km · Welt · Tech · KI</i>",
    ]
    for title, body in sections:
        if not body:
            continue
        parts.append(f"\n<b>{html.escape(title)}</b>\n{body}")
    return "\n\n".join(parts)


def archive(full_html: str) -> pathlib.Path:
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    date_str = datetime.date.today().isoformat()
    page = f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Morning Briefing {date_str}</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;line-height:1.5}}
a{{color:#0b6bcb}}
</style></head><body>
{full_html.replace(chr(10), "<br>" + chr(10))}
</body></html>"""
    path = ARCHIVE / f"{date_str}.html"
    path.write_text(page, encoding="utf-8")
    return path

def _md_escape(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def briefing_markdown(data: dict) -> str:
    """Gespeichertes Briefing als Markdown (Export / Notizen)."""
    out = [f"# Morning Briefing – {data.get('date', '')}", ""]
    if data.get("generated_at"):
        out.append(f"_{data['generated_at']}_\n")
    for sec in data.get("sections", []):
        lines = sec.get("lines") or []
        items = sec.get("items") or []
        if not lines and not sec.get("commentary") and not items:
            continue
        out.append(f"## {sec.get('title', '')}")
        out.append("")
        for line in lines:
            out.append(f"- {_md_escape(str(line))}")
        if sec.get("commentary"):
            out.append(f"\n_{_md_escape(sec['commentary'])}_")
        for it in items:
            title = _md_escape(it.get("title", ""))
            url = it.get("url", "")
            label = f"[{title}]({url})" if url else title
            score = it.get("score")
            suffix = f" ({score})" if isinstance(score, (int, float)) else ""
            summary = it.get("summary", "")
            out.append(f"- {label}{suffix}" + (f" — {_md_escape(summary)}" if summary else ""))
        out.append("")
    return "\n".join(out)


def briefing_export_html(data: dict) -> str:
    """Gespeichertes Briefing als eigenstaendige HTML-Seite (Export)."""
    parts = [
        "<!doctype html>",
        '<html lang="de"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Morning Briefing {html.escape(str(data.get('date', '')))}</title>",
        "<style>body{font-family:system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;line-height:1.5}"
        "a{color:#0b6bcb}.muted{color:#666}</style></head><body>",
        f"<h1>🌅 Morning Briefing – {html.escape(str(data.get('date', '')))}</h1>",
    ]
    if data.get("generated_at"):
        parts.append(f'<p class="muted">{html.escape(str(data["generated_at"]))}</p>')
    for sec in data.get("sections", []):
        items = sec.get("items") or []
        if not sec.get("lines") and not sec.get("commentary") and not items:
            continue
        parts.append(f"<h2>{html.escape(sec.get('title', ''))}</h2>")
        for line in sec.get("lines", []):
            parts.append(f"<p>{html.escape(str(line))}</p>")
        if sec.get("commentary"):
            parts.append(f"<p><i>{html.escape(sec['commentary'])}</i></p>")
        if items:
            parts.append("<ul>")
            for it in items:
                url = html.escape(it.get("url", ""), quote=True)
                title = html.escape(it.get("title", ""))
                text = f"<a href='{url}'>{title}</a>" if url else title
                if it.get("summary"):
                    text += f" — {html.escape(it['summary'])}"
                parts.append(f"<li>{text}</li>")
            parts.append("</ul>")
    parts.append("</body></html>")
    return "\n".join(parts)
