"""Turn a saved chat into a PDF report (questions, answers, charts; no code)."""
import base64
import hashlib
import html
import io
import time
from pathlib import Path

import markdown
import matplotlib
from xhtml2pdf import pisa
from xhtml2pdf import xhtml2pdf_reportlab
from xhtml2pdf.config.resources import ResourceAccessPolicy

from . import datasets
from .i18n import today, tr


# Workaround for an xhtml2pdf bug: the PDF writer de-duplicates images by
# str(image), and xhtml2pdf's image reader falls back to id(self) there. Python
# reuses ids once an object is freed, so a later chart could be "deduplicated"
# into an earlier one and the PDF showed the same picture twice. Name images by
# their pixel content instead.
_original_str = xhtml2pdf_reportlab.PmlImageReader.__str__


def _content_name(self) -> str:
    try:
        key = self.__dict__.get("_content_name")
        if key is None:
            data = self.getRGBData()
            if isinstance(data, str):
                data = data.encode("latin-1", "ignore")
            key = f"PmlImage_{hashlib.md5(data + repr(self.getSize()).encode()).hexdigest()}"
            self.__dict__["_content_name"] = key
        return key
    except Exception:
        return _original_str(self)


xhtml2pdf_reportlab.PmlImageReader.__str__ = _content_name

# DejaVu ships with matplotlib and covers symbols like ↔ × ≈ that the PDF
# library's built-in fonts can't draw.
FONT_DIR = Path(matplotlib.get_data_path()) / "fonts" / "ttf"

CSS = """
@font-face { font-family: Body; src: url("%(regular)s"); }
@font-face { font-family: Body; src: url("%(bold)s"); font-weight: bold; }
@font-face { font-family: Mono; src: url("%(mono)s"); }
@page {
  size: letter;
  margin: 1.8cm 1.8cm 2.2cm 1.8cm;
  @frame footer { -pdf-frame-content: footer; bottom: 0.9cm; margin-left: 1.8cm; margin-right: 1.8cm; height: 0.8cm; }
}
body { font-family: Body; font-size: 10pt; line-height: 1.4; color: #1f1f24; }
h1 { font-size: 18pt; margin: 0 0 4pt 0; }
h2 { font-size: 13pt; margin: 14pt 0 4pt 0; border-bottom: 1px solid #d8d8de; padding-bottom: 2pt; }
h3, h4 { font-size: 11pt; margin: 10pt 0 3pt 0; }
p { margin: 0 0 6pt 0; }
ul, ol { margin: 0 0 6pt 0; }
code { font-family: Mono; font-size: 9pt; background-color: #f1f2f4; }
pre { font-family: Mono; font-size: 8.5pt; background-color: #f1f2f4; padding: 6pt; }
table { border: 0.5pt solid #c9c9d1; margin: 4pt 0 8pt 0; }
th, td { border: 0.5pt solid #c9c9d1; padding: 3pt 5pt; font-size: 9pt; text-align: left; }
th { background-color: #f1f2f4; }
.meta { color: #6b6b76; font-size: 9pt; margin-bottom: 10pt; }
.question { background-color: #eef2fb; padding: 6pt 9pt; margin: 14pt 0 6pt 0; font-weight: bold; }
.note { color: #6b6b76; font-size: 9pt; }
.error { color: #b0392b; }
.chart { margin: 4pt 0 8pt 0; }
#footer { color: #8a8a94; font-size: 8pt; text-align: center; }
"""


def md(text: str) -> str:
    return markdown.markdown(text or "", extensions=["tables", "fenced_code", "sane_lists"])


def esc(text) -> str:
    return html.escape(str(text))


def chart_html(url: str, charts_dir: Path) -> str:
    name = Path(url).stem
    hires = charts_dir / f"{name}_hires.png"
    path = hires if hires.exists() else charts_dir / f"{name}.png"
    if not path.exists():
        return f'<p class="note">{tr("[chart no longer available]")}</p>'
    # Embedded as data rather than linked by path: with linked files the PDF
    # library sometimes reused the first chart's pixels for later charts.
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f'<div class="chart"><img src="data:image/png;base64,{data}" width="470"></div>'


def header_row(*titles) -> str:
    return "<tr>" + "".join(f"<th>{tr(t)}</th>" for t in titles) + "</tr>"


def dataset_section(session) -> str:
    parts = [f"<h2>{tr('Data')}</h2>"]
    if session.dataset.get("overview"):
        parts.append(md(session.dataset["overview"]))
    rows = []
    for t in session.tables:
        p = t["profile"]
        rows.append(f"<tr><td>{esc(t['name'])}</td><td>{esc(datasets.describe_source(t))}</td>"
                    f"<td>{p['rows']:,} × {p['cols']}</td><td>{esc(t.get('note') or '')}</td></tr>")
    parts.append("<table>" + header_row("Table", "Source", "Rows × columns", "Notes") + "".join(rows) + "</table>")
    hints = session.dataset.get("join_hints") or []
    if hints:
        parts.append(f"<p><b>{tr('Possible join keys')}</b></p><ul>"
                     + "".join(f"<li>{esc(datasets.hint_as_text(h))}</li>" for h in hints) + "</ul>")
    return "\n".join(parts)


def note(text: str) -> str:
    return f'<p class="note">{esc(text)}</p>'


def transcript_section(session, charts_dir: Path) -> str:
    parts = [f"<h2>{tr('Conversation')}</h2>"]
    if not session.transcript:
        parts.append(note(tr("No questions have been asked in this chat yet.")))
    for entry in session.transcript:
        role = entry.get("role")
        if role == "user":
            parts.append(f'<div class="question">{tr("Q:")} {esc(entry["text"])}</div>')
        elif role == "assistant":
            data = entry["data"]
            parts += [chart_html(url, charts_dir) for url in data.get("charts", [])]
            parts.append(md(data.get("answer", "")))
            for f in data.get("files", []):
                parts.append(note(tr("Exported file: {name} ({rows} rows × {cols} columns)",
                                     name=f["filename"], rows=f"{f['rows']:,}", cols=f["cols"])))
            for m in data.get("models", []):
                target = tr(", predicts {target}", target=m["target"]) if m.get("target") else ""
                parts.append(note(tr("Exported model: {name} ({task}{target})", name=m["name"], task=m["task"], target=target)))
            changed = data.get("changed_tables") or (
                {"df": data["shape"]} if data.get("dataset_changed") and data.get("shape") else {})
            for name, shape in changed.items():
                parts.append(note(tr("Data updated: {name} now {rows} rows × {cols} columns.",
                                     name=name, rows=f"{shape[0]:,}", cols=shape[1])))
        elif role == "files_added":
            names = ", ".join(f"{t['filename']} ({tr('as')} {t['name']})" for t in entry["tables"])
            parts.append(note(tr("Files added to the chat: {names}", names=names)))
        elif role == "error":
            parts.append(f'<p class="error">{esc(tr("Error: {message}", message=entry["text"]))}</p>')
        elif role == "report":
            parts.append(note(tr("Management report and slides generated: \"{title}\"", title=entry["content"]["title"])))
        elif role == "autopilot":
            parts.append(f"<h3>{esc(tr('Autopilot: {goal}', goal=entry['goal']))}</h3><ol>"
                         + "".join(f"<li>{esc(s['title'])}</li>" for s in entry["steps"]) + "</ol>")
        elif role == "cleaning":
            parts.append(f'<p class="note"><b>{tr("Data cleaning applied:")}</b></p><ul>'
                         + "".join(f"<li>{esc(c)}</li>" for c in entry["changes"]) + "</ul>")
        elif role == "document":
            d = entry["doc"]
            parts.append(f"<h3>{esc(tr('Uploaded report: {title}', title=d.get('title') or d['filename']))}</h3>"
                         + note(d["filename"] + (" · " + d["period"] if d.get("period") else ""))
                         + md(d.get("summary", "")))
            if d.get("key_figures"):
                parts.append("<table>" + header_row("Figure", "Value", "Context")
                             + "".join(f"<tr><td>{esc(f['label'])}</td><td>{esc(f['value'])}</td>"
                                       f"<td>{esc(f['context'])}</td></tr>" for f in d["key_figures"]) + "</table>")
    return "\n".join(parts)


def css() -> str:
    return CSS % {
        "regular": (FONT_DIR / "DejaVuSans.ttf").as_posix(),
        "bold": (FONT_DIR / "DejaVuSans-Bold.ttf").as_posix(),
        "mono": (FONT_DIR / "DejaVuSansMono.ttf").as_posix(),
    }


def build_html(session, charts_dir: Path) -> str:
    summary = session.summary()
    files = ", ".join(summary["filenames"])
    return f"""<html><head><meta charset="utf-8"><style>{css()}</style></head><body>
<div id="footer">{esc(summary['title'])} · {tr('page')} <pdf:pagenumber> {tr('of')} <pdf:pagecount></div>
<h1>{esc(summary['title'])}</h1>
<div class="meta">{esc(tr("AI Data Scientist report · exported {date} · data: {files}", date=today(), files=files))}<br>
{esc(tr("Answers were produced by an AI that ran Python on the data; the analysis code is available in the app."))}</div>
{dataset_section(session)}
{transcript_section(session, charts_dir)}
</body></html>"""


def html_to_pdf(html_text: str, charts_dir: Path) -> bytes:
    # The PDF may only read our chart images and the fonts, and never the
    # network: answer text comes from the model and could contain any HTML.
    policy = ResourceAccessPolicy(base_dir=charts_dir.resolve(), extra_roots=(FONT_DIR.resolve(),),
                                  allow_remote=False)
    out = io.BytesIO()
    result = pisa.CreatePDF(html_text, dest=out, encoding="utf-8", resource_policy=policy)
    if result.err:
        raise RuntimeError(f"{result.err} error(s) while laying out the PDF")
    return out.getvalue()


def build_pdf(session, charts_dir: Path) -> bytes:
    return html_to_pdf(build_html(session, charts_dir), charts_dir)
