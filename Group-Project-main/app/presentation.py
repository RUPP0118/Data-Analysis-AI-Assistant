"""Render the management report (PDF, Word) and slide deck (PowerPoint) from the
structured content produced by analyzer.presentation_content()."""
import io
import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_BREAK
from docx.shared import Inches, Pt, RGBColor
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor as PptxRGB
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu
from pptx.util import Inches as PIn
from pptx.util import Pt as PPt

from . import report
from .datasets import describe_source
from .i18n import today, tr


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def plain(text: str) -> str:
    """Strip Markdown emphasis/code marks; the outputs format text themselves."""
    return re.sub(r"\*\*|__|`", "", text or "").strip()


def chart_path(charts_dir: Path, name: str) -> Path | None:
    if not name:
        return None
    for candidate in (charts_dir / f"{name}_hires.png", charts_dir / f"{name}.png"):
        if candidate.exists():
            return candidate
    return None


def sections(content: dict) -> list[tuple[str, dict]]:
    """Findings plus the model section (if any), in presentation order."""
    items = [("finding", f) for f in content["findings"]]
    if content.get("has_model") and content["model"].get("headline"):
        items.append(("model", content["model"]))
    return items


def _num(value) -> str:
    if value is None:
        return "–"
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.2f}"


def data_dictionary(session) -> list[tuple[str, list[list[str]]]]:
    """[(table title, rows of [column, type, missing, unique, range/examples])]."""
    out = []
    for t in session.tables:
        rows = []
        for c in t["profile"]["columns"]:
            if "mean" in c:
                summary = tr("{min} – {max} (mean {mean})", min=_num(c["min"]), max=_num(c["max"]), mean=_num(c["mean"]))
            elif session.private:
                summary = ""  # privacy mode: no example values in documents either
            else:
                summary = ", ".join(str(e) for e in c["examples"])
            rows.append([str(c["name"]), c["dtype"], f"{c['missing_pct']}%", f"{c['unique']:,}", summary[:60]])
        out.append((f"{t['name']} ({describe_source(t)})", rows))
    return out


DICTIONARY_HEADER = ["Column", "Type", "Missing", "Unique", "Range / examples"]


def outline(content: dict) -> list[str]:
    """Numbered section titles shared by the PDF and Word reports (English keys;
    translated with tr() when drawn)."""
    titles = ["Executive summary", "Business question", "Data", "Approach", "Key findings"]
    if content.get("has_model"):
        titles.append("Predictive model")
    titles += ["Recommendations", "Limitations and risks", "Next steps"]
    return titles


# ---------------------------------------------------------------------------
# Written report: PDF
# ---------------------------------------------------------------------------

REPORT_CSS_EXTRA = """
.cover-title { font-size: 28pt; font-weight: bold; margin: 160pt 0 6pt 0; }
.cover-subtitle { font-size: 14pt; color: #4b4b55; margin: 0 0 18pt 0; }
.callout { background-color: #f1f2f4; border-left: 3pt solid #334155; padding: 8pt 10pt; margin: 8pt 0; }
h3 { font-size: 11.5pt; margin-top: 12pt; }
.small td, .small th { font-size: 8pt; padding: 2pt 4pt; }
"""


def build_report_pdf(session, content: dict, charts_dir: Path) -> bytes:
    esc = report.esc
    titles = outline(content)
    num = {t: i + 1 for i, t in enumerate(titles)}

    def bullets(items, ordered=False):
        tag = "ol" if ordered else "ul"
        return f"<{tag}>" + "".join(f"<li>{esc(plain(i))}</li>" for i in items if plain(i)) + f"</{tag}>"

    def h2(title):
        return f"<h2>{num[title]}. {tr(title)}</h2>"

    def section_html(index, s):
        img = report.chart_html(f"/static/charts/{s['chart']}.png", charts_dir) if s["chart"] else ""
        return (f"<h3>{index}. {esc(plain(s['headline']))}</h3>{img}"
                f"<p>{esc(plain(s['detail']))}</p>{bullets(s['bullets'])}")

    parts = [f"""<p class="cover-title">{esc(plain(content['title']))}</p>
<p class="cover-subtitle">{esc(plain(content['subtitle']))}</p>
<p class="meta">{esc(tr("{date} · Data: {files}", date=today(), files=", ".join(session.filenames())))}<br>
{esc(tr("Prepared with the AI Data Scientist; all figures come from analyses run on the data."))}</p>
<pdf:nextpage />""",
             h2("Executive summary"), bullets(content["executive_summary"]),
             f'<div class="callout"><b>{tr("Recommendation:")}</b> {esc(plain(content["recommendation"]))}</div>',
             h2("Business question"), f"<p>{esc(plain(content['business_question']))}</p>",
             h2("Data"), bullets(content["data_overview"]),
             h2("Approach"), bullets(content["approach"]),
             h2("Key findings")]
    parts += [section_html(f"{num['Key findings']}.{i}", f) for i, f in enumerate(content["findings"], start=1)]
    if content.get("has_model"):
        m = content["model"]
        parts += [h2("Predictive model"), section_html(f"{num['Predictive model']}.1", m)]
    parts += [h2("Recommendations"), bullets(content["recommendations"], ordered=True),
              h2("Limitations and risks"), bullets(content["limitations"]),
              h2("Next steps"), bullets(content["next_steps"]),
              f"<pdf:nextpage /><h2>{tr('Appendix')}</h2>"]
    if content["appendix"]:
        parts += [f"<h3>A. {tr('Technical notes')}</h3>", bullets(content["appendix"])]
    parts.append(f"<h3>{'B' if content['appendix'] else 'A'}. {tr('Data dictionary')}</h3>")
    widths = ["26%", "11%", "10%", "10%", "43%"]
    header = "".join(f"<th width='{w}'>{tr(h)}</th>" for w, h in zip(widths, DICTIONARY_HEADER))
    for title, rows in data_dictionary(session):
        parts.append(f"<p><b>{esc(title)}</b></p><table class='small'><tr>{header}</tr>"
                     + "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in r) + "</tr>" for r in rows)
                     + "</table>")

    html = f"""<html><head><meta charset="utf-8"><style>{report.css()}{REPORT_CSS_EXTRA}</style></head><body>
<div id="footer">{esc(plain(content['title']))} · {tr('page')} <pdf:pagenumber> {tr('of')} <pdf:pagecount></div>
{''.join(parts)}</body></html>"""
    return report.html_to_pdf(html, charts_dir)


# ---------------------------------------------------------------------------
# Written report: Word
# ---------------------------------------------------------------------------

DARK = RGBColor(0x1F, 0x29, 0x37)
MUTED = RGBColor(0x6B, 0x72, 0x80)


def build_report_docx(session, content: dict, charts_dir: Path) -> bytes:
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    for style_name in ("Title", "Heading 1", "Heading 2"):
        doc.styles[style_name].font.color.rgb = DARK
    for section in doc.sections:
        section.left_margin = section.right_margin = Inches(1)

    titles = outline(content)
    num = {t: i + 1 for i, t in enumerate(titles)}

    def bullets(items, style="List Bullet"):
        for item in items:
            if plain(item):
                doc.add_paragraph(plain(item), style=style)

    def heading(title):
        doc.add_heading(f"{num[title]}. {tr(title)}", level=1)

    def add_section(index, s):
        doc.add_heading(f"{index}. {plain(s['headline'])}", level=2)
        path = chart_path(charts_dir, s["chart"])
        if path:
            doc.add_picture(str(path), width=Inches(6))
        doc.add_paragraph(plain(s["detail"]))
        bullets(s["bullets"])

    # Cover page
    doc.add_paragraph().add_run().add_break()
    doc.add_paragraph(plain(content["title"]), style="Title")
    sub = doc.add_paragraph()
    run = sub.add_run(plain(content["subtitle"]))
    run.font.size = Pt(14)
    run.font.color.rgb = MUTED
    meta = doc.add_paragraph()
    run = meta.add_run(tr("{date} · Data: {files}", date=today(), files=", ".join(session.filenames())) + "\n"
                       + tr("Prepared with the AI Data Scientist; all figures come from analyses run on the data."))
    run.font.size = Pt(10)
    run.font.color.rgb = MUTED
    meta.add_run().add_break(WD_BREAK.PAGE)

    heading("Executive summary")
    bullets(content["executive_summary"])
    rec = doc.add_paragraph()
    rec.add_run(tr("Recommendation:") + " ").bold = True
    rec.add_run(plain(content["recommendation"]))
    heading("Business question")
    doc.add_paragraph(plain(content["business_question"]))
    heading("Data")
    bullets(content["data_overview"])
    heading("Approach")
    bullets(content["approach"])
    heading("Key findings")
    for i, f in enumerate(content["findings"], start=1):
        add_section(f"{num['Key findings']}.{i}", f)
    if content.get("has_model"):
        heading("Predictive model")
        add_section(f"{num['Predictive model']}.1", content["model"])
    heading("Recommendations")
    bullets(content["recommendations"], style="List Number")
    heading("Limitations and risks")
    bullets(content["limitations"])
    heading("Next steps")
    bullets(content["next_steps"])

    doc.add_page_break()
    doc.add_heading(tr("Appendix"), level=1)
    if content["appendix"]:
        doc.add_heading(f"A. {tr('Technical notes')}", level=2)
        bullets(content["appendix"])
    doc.add_heading(f"{'B' if content['appendix'] else 'A'}. {tr('Data dictionary')}", level=2)
    for title, rows in data_dictionary(session):
        doc.add_paragraph().add_run(title).bold = True
        table = doc.add_table(rows=1, cols=5)
        table.style = "Table Grid"
        for cell, text in zip(table.rows[0].cells, DICTIONARY_HEADER):
            cell.text = tr(text)
            cell.paragraphs[0].runs[0].bold = True
        for r in rows:
            for cell, text in zip(table.add_row().cells, r):
                cell.text = text
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(9)

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


# ---------------------------------------------------------------------------
# Slide deck: PowerPoint, 16:9, neutral design
# ---------------------------------------------------------------------------

INK = PptxRGB(0x1F, 0x29, 0x37)      # body text
GREY = PptxRGB(0x6B, 0x72, 0x80)     # secondary text
ACCENT = PptxRGB(0x33, 0x41, 0x55)   # slate accent bar / headings
PANEL = PptxRGB(0xF1, 0xF2, 0xF4)    # light panels
SLIDE_W, SLIDE_H = 13.333, 7.5


class Deck:
    def __init__(self, title: str):
        self.prs = Presentation()
        self.prs.slide_width = PIn(SLIDE_W)
        self.prs.slide_height = PIn(SLIDE_H)
        self.blank = self.prs.slide_layouts[6]
        self.title = title
        self.number = 0

    # -- primitives --------------------------------------------------------
    def text(self, slide, x, y, w, h, text, size=18, bold=False, color=INK, align=PP_ALIGN.LEFT):
        box = slide.shapes.add_textbox(PIn(x), PIn(y), PIn(w), PIn(h))
        frame = box.text_frame
        frame.word_wrap = True
        p = frame.paragraphs[0]
        p.alignment = align
        run = p.add_run()
        run.text = text
        run.font.size = PPt(size)
        run.font.bold = bold
        run.font.color.rgb = color
        run.font.name = "Calibri"
        return box

    def bullets(self, slide, x, y, w, h, items, size=None, numbered=False):
        items = [plain(i) for i in items if plain(i)]
        if not items:
            return
        if size is None:  # shrink long lists so they fit (PowerPoint won't auto-fit generated text)
            chars = sum(len(i) for i in items)
            size = 14 if chars > 520 else 16 if chars > 360 else 18
        box = slide.shapes.add_textbox(PIn(x), PIn(y), PIn(w), PIn(h))
        frame = box.text_frame
        frame.word_wrap = True
        for n, item in enumerate(items):
            p = frame.paragraphs[0] if n == 0 else frame.add_paragraph()
            p.space_after = PPt(10)
            run = p.add_run()
            run.text = item
            run.font.size = PPt(size)
            run.font.color.rgb = INK
            run.font.name = "Calibri"
            # Real hanging-indent bullets / numbers (python-pptx has no API for this).
            pPr = p._p.get_or_add_pPr()
            pPr.set("marL", str(Emu(PIn(0.3))))
            pPr.set("indent", str(-Emu(PIn(0.3))))
            if numbered:
                pPr.append(pPr.makeelement(qn("a:buAutoNum"), {"type": "arabicPeriod"}))
            else:
                pPr.append(pPr.makeelement(qn("a:buChar"), {"char": "•"}))

    def slide(self, headline: str, notes: str = ""):
        """A content slide with an action-title headline, accent rule and footer."""
        slide = self.prs.slides.add_slide(self.blank)
        self.number += 1
        headline = plain(headline)
        title = self.text(slide, 0.6, 0.3, SLIDE_W - 1.2, 1.05, headline, size=24 if len(headline) > 70 else 28,
                          bold=True, color=ACCENT)
        # Sit one-line titles on the accent rule; two-line titles fill the box upward.
        title.text_frame.vertical_anchor = MSO_ANCHOR.BOTTOM
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, PIn(0.6), PIn(1.45), PIn(1.2), PIn(0.06))
        bar.fill.solid()
        bar.fill.fore_color.rgb = ACCENT
        bar.line.fill.background()
        self.text(slide, 0.6, SLIDE_H - 0.5, 9, 0.35, self.title, size=10, color=GREY)
        self.text(slide, SLIDE_W - 1.6, SLIDE_H - 0.5, 1.0, 0.35, str(self.number + 1), size=10, color=GREY,
                  align=PP_ALIGN.RIGHT)
        if notes:
            slide.notes_slide.notes_text_frame.text = plain(notes)
        return slide

    def picture(self, slide, path: Path, x, y, max_w, max_h):
        """Place an image as large as fits in the box, keeping its proportions, centered."""
        with Image.open(path) as im:
            ratio = im.width / im.height
        w, h = (max_w, max_w / ratio) if max_w / ratio <= max_h else (max_h * ratio, max_h)
        slide.shapes.add_picture(str(path), PIn(x + (max_w - w) / 2), PIn(y + (max_h - h) / 2), PIn(w), PIn(h))

    def panel(self, slide, x, y, w, h, label, body):
        shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, PIn(x), PIn(y), PIn(w), PIn(h))
        shape.fill.solid()
        shape.fill.fore_color.rgb = PANEL
        shape.line.fill.background()
        self.text(slide, x + 0.3, y + 0.25, w - 0.6, 0.4, label.upper(), size=12, bold=True, color=GREY)
        self.text(slide, x + 0.3, y + 0.7, w - 0.6, h - 0.9, plain(body), size=18, color=INK)

    def two_columns(self, slide, left_label, left_items, right_label, right_items):
        for x, label, items in ((0.6, left_label, left_items), (6.9, right_label, right_items)):
            self.text(slide, x, 1.8, 5.8, 0.4, label.upper(), size=12, bold=True, color=GREY)
            if isinstance(items, str):
                self.text(slide, x, 2.3, 5.8, 4.4, plain(items), size=18)
            else:
                self.bullets(slide, x, 2.3, 5.8, 4.4, items)


def build_deck_pptx(session, content: dict, charts_dir: Path) -> bytes:
    title = plain(content["title"])
    deck = Deck(title)

    # 1. Title slide
    s = deck.prs.slides.add_slide(deck.blank)
    bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, PIn(0), PIn(0), PIn(0.35), PIn(SLIDE_H))
    bar.fill.solid()
    bar.fill.fore_color.rgb = ACCENT
    bar.line.fill.background()
    deck.text(s, 1.0, 2.3, 11, 1.6, title, size=40, bold=True, color=INK)
    deck.text(s, 1.0, 3.9, 11, 0.8, plain(content["subtitle"]), size=20, color=GREY)
    deck.text(s, 1.0, 5.6, 11, 0.8, tr("{date} · Data: {files}", date=today(), files=", ".join(session.filenames())),
              size=12, color=GREY)

    # 2. Executive summary with the main recommendation alongside
    s = deck.slide(tr("Executive summary"), " ".join(plain(b) for b in content["executive_summary"]))
    deck.bullets(s, 0.6, 1.8, 7.4, 5.0, content["executive_summary"])
    deck.panel(s, 8.5, 1.8, 4.2, 4.6, tr("Recommendation"), content["recommendation"])

    # 3. Question and data
    s = deck.slide(tr("What we set out to answer"))
    deck.two_columns(s, tr("Business question"), content["business_question"], tr("Data"), content["data_overview"])

    # 4. Approach
    if content["approach"]:
        s = deck.slide(tr("How we approached it"))
        deck.bullets(s, 0.6, 1.8, 12, 5.0, content["approach"])

    # 5. One slide per finding (and the model): chart left, takeaways right
    for _, sec in sections(content):
        s = deck.slide(sec["headline"], sec["speaker_notes"])
        path = chart_path(charts_dir, sec["chart"])
        if path:
            deck.picture(s, path, 0.6, 1.75, 7.6, 5.05)
            deck.bullets(s, 8.6, 1.9, 4.2, 4.9, sec["bullets"], size=16)
        else:
            deck.bullets(s, 0.6, 1.9, 12, 4.9, sec["bullets"])

    # 6. Recommendations, then limitations + next steps
    s = deck.slide(tr("Recommendations"))
    deck.bullets(s, 0.6, 1.8, 12, 5.0, content["recommendations"], numbered=True)
    s = deck.slide(tr("Limitations and next steps"))
    deck.two_columns(s, tr("Limitations"), content["limitations"], tr("Next steps"), content["next_steps"])

    # 7. Appendix: technical notes and data dictionary (split across slides as needed)
    if content["appendix"]:
        s = deck.slide(tr("Appendix: technical notes"))
        deck.bullets(s, 0.6, 1.8, 12, 5.0, content["appendix"], size=16)
    for table_title, rows in data_dictionary(session):
        for start in range(0, len(rows), 12):
            chunk = rows[start:start + 12]
            more = f" ({start // 12 + 1})" if len(rows) > 12 else ""
            s = deck.slide(tr("Appendix: data dictionary - {table}", table=table_title) + more)
            shape = s.shapes.add_table(len(chunk) + 1, 5, PIn(0.6), PIn(1.8), PIn(12.1), PIn(0.35 * (len(chunk) + 1)))
            table = shape.table
            for col, width in enumerate((3.0, 1.4, 1.2, 1.2, 5.3)):
                table.columns[col].width = PIn(width)
            for r, values in enumerate([[tr(h) for h in DICTIONARY_HEADER]] + chunk):
                for c, value in enumerate(values):
                    cell = table.cell(r, c)
                    cell.text = value or " "  # an empty cell has no run to format
                    # Neutral styling instead of PowerPoint's default blue table theme.
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = ACCENT if r == 0 else (PANEL if r % 2 == 0 else PptxRGB(0xFF, 0xFF, 0xFF))
                    run = cell.text_frame.paragraphs[0].runs[0]
                    run.font.size = PPt(11)
                    run.font.bold = r == 0
                    run.font.color.rgb = PptxRGB(0xFF, 0xFF, 0xFF) if r == 0 else INK

    out = io.BytesIO()
    deck.prs.save(out)
    return out.getvalue()
