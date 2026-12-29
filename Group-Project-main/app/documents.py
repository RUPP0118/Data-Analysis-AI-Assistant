"""Uploaded reports (PDF, Word): summarize them and pull out their data tables.

PDFs go to Claude as documents, so it reads the text, tables and charts on each
page (scanned pages too). Word files are read locally: their text is sent to
Claude for the summary, and their tables are taken directly from the file.
Every table found becomes a normal table in the chat that can be analyzed.
"""
import base64
import re
from pathlib import Path

import pandas as pd

from .datasets import DatasetError
from .i18n import claude_language_rule

DOC_SUFFIXES = (".pdf", ".docx")
MAX_PDF_MB = 32
MAX_PDF_PAGES = 100
MAX_TEXT_CHARS = 300_000

DOC_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "document_type": {"type": "string"},
        "period": {"type": "string"},
        "summary": {"type": "string"},
        "key_figures": {"type": "array", "items": {
            "type": "object",
            "properties": {"label": {"type": "string"}, "value": {"type": "string"}, "context": {"type": "string"}},
            "required": ["label", "value", "context"], "additionalProperties": False}},
        "methodology": {"type": "string"},
        "caveats": {"type": "array", "items": {"type": "string"}},
        "tables": {"type": "array", "items": {
            "type": "object",
            "properties": {"title": {"type": "string"},
                           "columns": {"type": "array", "items": {"type": "string"}},
                           "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}}},
            "required": ["title", "columns", "rows"], "additionalProperties": False}},
    },
    "required": ["title", "document_type", "period", "summary", "key_figures", "methodology", "caveats", "tables"],
    "additionalProperties": False,
}

INSTRUCTIONS = """You are a data analyst reading a report a colleague uploaded. Summarize it so they can work with it and with related data.
- `title`: the document's own title. `document_type`: e.g. "quarterly sales report", "market research survey". `period`: the time period covered, or "".
- `summary`: Markdown, 120-250 words: purpose, main findings, conclusions or recommendations.
- `key_figures`: the up to 12 most important numbers. `value` exactly as printed, with units (e.g. "$4.2M", "12.5%"); `context`: what it refers to (and the page, if known).
- `methodology`: how the data was collected or analyzed, in 1-3 sentences, or "".
- `caveats`: limitations the document mentions, or that a careful reader would note.
- Copy numbers exactly as printed. Never estimate or infer values that aren't written in the document."""

PDF_TABLES = """- `tables`: every data table in the document (up to 10, up to 200 rows each), with `columns` (header names) and `rows` (cell text exactly as printed). Include tables that are printed as images. Don't read values off charts unless the numbers are printed as labels. Skip layout-only tables."""
DOCX_TABLES = """- `tables`: return an empty list; the tables are extracted from the file separately."""


def _unique_columns(names: list[str]) -> list[str]:
    seen, out = {}, []
    for i, name in enumerate(names):
        name = re.sub(r"\s+", " ", str(name)).strip() or f"column_{i + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        out.append(name)
    return out


def table_frame(columns: list[str], rows: list[list[str]]) -> pd.DataFrame | None:
    """Build a DataFrame from header + rows of text, converting number-like columns
    ("$1,234", "12.5%", "(300)" for negatives)."""
    width = len(columns)
    rows = [list(r[:width]) + [""] * (width - len(r)) for r in rows if any(str(c).strip() for c in r)]
    if not rows or width == 0:
        return None
    df = pd.DataFrame(rows, columns=_unique_columns(columns))
    for col in df.columns:
        text = df[col].astype(str).str.strip()
        blank = text.isin(["", "-", "–", "—", "n/a", "N/A", "NA"])
        cleaned = (text.str.replace(r"^\((.*)\)$", r"-\1", regex=True)
                       .str.replace(r"[$€£¥,%\s]", "", regex=True))
        numbers = pd.to_numeric(cleaned.where(~blank), errors="coerce")
        if (~blank).any() and numbers[~blank].notna().all():
            df[col] = numbers
        else:
            df[col] = text.where(~blank, None)
    return df


def _read_docx(path: Path) -> tuple[str, list[tuple[str, pd.DataFrame]]]:
    """Text in reading order (headings marked with #, tables as Markdown) plus the tables."""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(str(path))
    parts, tables, last_heading = [], [], ""
    for child in doc.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            p = Paragraph(child, doc)
            text = p.text.strip()
            if not text:
                continue
            style = (p.style.name if p.style is not None else "") or ""
            if style.startswith("Heading") or style == "Title":
                level = re.findall(r"\d", style)
                parts.append("#" * (int(level[0]) if level else 1) + " " + text)
                last_heading = text
            else:
                parts.append(text)
        elif tag == "tbl":
            rows = [[cell.text.strip() for cell in row.cells] for row in Table(child, doc).rows]
            if len(rows) >= 2:
                frame = table_frame(rows[0], rows[1:])
                if frame is not None:
                    title = last_heading or f"Table {len(tables) + 1}"
                    tables.append((title, frame))
                    parts.append(f"[Table {len(tables)}: {title}]\n" + frame.head(50).to_markdown(index=False))
    return "\n\n".join(parts), tables


def prepare(path: Path, filename: str) -> dict:
    """Check and read a document. Returns the content block to give Claude
    plus anything read locally (Word text and tables)."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        size_mb = path.stat().st_size / 1_048_576
        if size_mb > MAX_PDF_MB:
            raise DatasetError(f"{filename} is {size_mb:.0f} MB; PDFs can be at most {MAX_PDF_MB} MB.")
        try:
            from pypdf import PdfReader
            pages = len(PdfReader(str(path)).pages)
        except Exception as e:
            raise DatasetError(f"Couldn't open {filename} as a PDF ({e}).")
        if pages > MAX_PDF_PAGES:
            raise DatasetError(f"{filename} has {pages} pages; PDFs can be at most {MAX_PDF_PAGES} pages. "
                               "Split it or upload the relevant section.")
        data = base64.standard_b64encode(path.read_bytes()).decode("ascii")
        block = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": data},
                 "title": filename}
        return {"kind": "pdf", "pages": pages, "block": block, "local_tables": []}
    if suffix == ".docx":
        try:
            text, tables = _read_docx(path)
        except Exception as e:
            raise DatasetError(f"Couldn't read {filename} as a Word document ({e}).")
        if not text.strip():
            raise DatasetError(f"{filename} has no readable text.")
        note = "" if len(text) <= MAX_TEXT_CHARS else "\n\n[Document truncated: it was too long to include in full.]"
        block = {"type": "text", "text": f"Contents of the uploaded document {filename}:\n\n{text[:MAX_TEXT_CHARS]}{note}"}
        return {"kind": "docx", "pages": None, "block": block, "local_tables": tables}
    raise DatasetError(f"{filename}: unsupported document type.")


def summarize(prepared: dict, filename: str, call_claude) -> tuple[dict, list[tuple[str, pd.DataFrame]]]:
    """Ask Claude for a structured summary. Returns (summary, tables)."""
    import json

    tables_rule = PDF_TABLES if prepared["kind"] == "pdf" else DOCX_TABLES
    response = call_claude(
        max_tokens=16000,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": DOC_SCHEMA}},
        system=INSTRUCTIONS + "\n" + tables_rule + ("\n" + claude_language_rule() if claude_language_rule() else ""),
        messages=[{"role": "user", "content": [prepared["block"],
                                               {"type": "text", "text": f"Summarize {filename}."}]}],
    )
    text = "\n".join(b.text for b in response.content if b.type == "text")
    try:
        summary = json.loads(text)
    except json.JSONDecodeError:
        raise DatasetError(f"The summary of {filename} came back in an unexpected format. Please try again.")

    if prepared["kind"] == "pdf":
        tables = []
        for t in summary.get("tables", [])[:10]:
            frame = table_frame(t["columns"], t["rows"][:200])
            if frame is not None and len(frame.columns) >= 2:
                tables.append((t["title"] or f"Table {len(tables) + 1}", frame))
    else:
        tables = prepared["local_tables"][:10]
    summary.pop("tables", None)
    return summary, tables
