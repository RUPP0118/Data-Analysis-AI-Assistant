"""Loading, profiling, and relating uploaded data files (no LLM involved)."""
import builtins
import csv
import json
import keyword
import re
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from .i18n import tr

CSV_SEPARATORS = {",": "comma", ";": "semicolon", "\t": "tab", "|": "pipe"}
# Names the analysis code already uses; tables can't take them.
RESERVED_NAMES = {"df", "pd", "np", "plt", "sns", "tables"}
# A number written with comma decimals and optional dot thousands, e.g. 3,14 or 1.234,5
DECIMAL_COMMA = re.compile(r"[-+]?(\d{1,3}(\.\d{3})+|\d+)(,\d+)?")


class DatasetError(Exception):
    """A problem with an uploaded file, with a message safe to show the user."""


# ---------------------------------------------------------------------------
# Reading files
# ---------------------------------------------------------------------------

def _read_sample(path: Path, nbytes: int = 256_000) -> tuple[str, str]:
    """Return (text sample, encoding) from the start of a text file."""
    with path.open("rb") as f:
        raw = f.read(nbytes)
    if len(raw) == nbytes and b"\n" in raw:
        raw = raw[: raw.rfind(b"\n")]  # don't split a multi-byte character at the cut
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1"), "latin-1"


def detect_separator(sample: str) -> str:
    """Pick the delimiter that splits the header and rows into the same number
    of columns most consistently."""
    lines = [line for line in sample.splitlines() if line.strip()][:50]
    best_sep, best_score = ",", None
    for sep in CSV_SEPARATORS:
        counts = [len(row) for row in csv.reader(lines, delimiter=sep)]
        if not counts:
            continue
        mode = Counter(counts).most_common(1)[0][0]
        if mode < 2:
            continue
        consistency = sum(c == mode for c in counts) / len(counts)
        score = (counts[0] == mode, consistency >= 0.9, consistency, mode)
        if best_score is None or score > best_score:
            best_sep, best_score = sep, score
    return best_sep


def _fix_decimal_commas(df: pd.DataFrame) -> list[str]:
    """Convert text columns like '3,14' / '1.234,5' to numbers. Only converts a
    column when every non-empty value fits the pattern, so nothing is lost."""
    fixed = []
    for col in df.columns:
        if pd.api.types.is_numeric_dtype(df[col]):
            continue
        values = df[col].dropna().astype(str).str.strip()
        values = values[values != ""]
        if values.empty or not values.str.contains(",", regex=False).any():
            continue
        if not values.str.fullmatch(DECIMAL_COMMA).all():
            continue
        cleaned = (df[col].astype(str).str.strip()
                   .str.replace(".", "", regex=False)
                   .str.replace(",", ".", regex=False))
        df[col] = pd.to_numeric(cleaned, errors="coerce").where(df[col].notna())
        fixed.append(col)
    return fixed


def read_csv(path: Path) -> tuple[pd.DataFrame, str]:
    sample, encoding = _read_sample(path)
    sep = detect_separator(sample)
    df = pd.read_csv(path, sep=sep, encoding=encoding, low_memory=False)
    note = tr("Detected: {sep}-separated", sep=tr(CSV_SEPARATORS[sep]))
    if sep != ",":
        fixed = _fix_decimal_commas(df)
        if fixed:
            note += tr(", comma decimals in {n} column{s} ({cols})", n=len(fixed), s="s" if len(fixed) != 1 else "",
                       cols=", ".join(fixed[:5]) + ("…" if len(fixed) > 5 else ""))
    return df, note + "."


# ---------------------------------------------------------------------------
# JSON and XML: find the repeating records and turn them into tables
# ---------------------------------------------------------------------------

MAX_COLLECTIONS = 5  # tables taken from one JSON/XML file


def _stringify_nested(df: pd.DataFrame) -> pd.DataFrame:
    """Lists/dicts still left in cells become JSON text so the table is usable."""
    return df.map(lambda v: json.dumps(v, default=str) if isinstance(v, (list, dict)) else v)


def _numeric_columns(df: pd.DataFrame) -> pd.DataFrame:
    """XML gives everything as text; convert columns where every value is a number."""
    for col in df.columns:
        if _is_textlike(df[col]):
            converted = pd.to_numeric(df[col], errors="coerce")
            if converted.notna().sum() == df[col].notna().sum() and df[col].notna().any():
                df[col] = converted
    return df


def _is_textlike(s: pd.Series) -> bool:
    return pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)


def records_to_tables(records: list[dict], base: str) -> list[tuple[str, pd.DataFrame, str]]:
    """Main table from a list of records (nested objects become dotted columns,
    e.g. address.city). Lists of objects inside records become child tables
    linked by an ID column, ready to join."""
    first = records[0]
    key = next((k for k in first if re.fullmatch(r"(?i)id|.*_id|.*Id", k) and not isinstance(first[k], (list, dict))
                and len({str(r.get(k)) for r in records}) == len(records)), None)
    link = key or "row_number"
    rows, children = [], {}
    for i, record in enumerate(records, start=1):
        row = {} if key else {"row_number": i}
        parent = record.get(key) if key else i
        for field, value in record.items():
            if isinstance(value, list) and value and all(isinstance(x, dict) for x in value):
                children.setdefault(field, []).extend({link: parent, **item} for item in value)
            elif isinstance(value, list):
                row[field] = "; ".join(str(x) for x in value)
            else:
                row[field] = value
        rows.append(row)
    tables = [(base, _stringify_nested(pd.json_normalize(rows, sep=".")), "")]
    for field, items in children.items():
        child = _stringify_nested(pd.json_normalize(items, sep="."))
        tables.append((f"{base}_{field}", child, tr("Nested \"{field}\" lists, linked to {base} by {link}.",
                                                    field=field, base=base, link=link)))
    return tables


def _find_record_lists(obj, path: str, found: list):
    if isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
        found.append((path, obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _find_record_lists(v, f"{path}.{k}" if path else k, found)


def read_json(path: Path, stem: str) -> list[tuple[str, pd.DataFrame, str]]:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() in (".jsonl", ".ndjson"):
        data = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            # Maybe JSON Lines saved with a .json extension
            try:
                data = [json.loads(line) for line in text.splitlines() if line.strip()]
            except json.JSONDecodeError:
                raise DatasetError(f"{stem}{path.suffix} isn't valid JSON ({e.msg} at line {e.lineno}).")
    if isinstance(data, list) and data and all(isinstance(x, dict) for x in data):
        return records_to_tables(data, stem)
    if isinstance(data, list):
        return [(stem, pd.DataFrame({"value": data}), "")]
    found = []
    _find_record_lists(data, "", found)
    if not found:  # a single object: one row
        return [(stem, _stringify_nested(pd.json_normalize(data, sep=".")), tr("One JSON object, loaded as a single row."))]
    found = sorted(found, key=lambda f: len(f[1]), reverse=True)[:MAX_COLLECTIONS]
    tables = []
    for json_path, records in found:
        base = stem if len(found) == 1 else f"{stem}_{json_path.split('.')[-1]}"
        made = records_to_tables(records, base)
        if made[0][2] == "":
            made[0] = (made[0][0], made[0][1], tr("Records from \"{path}\".", path=json_path))
        tables += made
    return tables


def _local(tag) -> str:
    return tag.split("}")[-1] if isinstance(tag, str) else str(tag)


def _xml_record(element) -> dict:
    record = {_local(k): v for k, v in element.attrib.items()}
    children = list(element)
    if not children:
        if (element.text or "").strip():
            record["value"] = element.text.strip()
        return record
    counts = Counter(_local(c.tag) for c in children)
    for child in children:
        tag = _local(child.tag)
        grandchildren = list(child)
        if counts[tag] > 1:  # repeated child elements: join their text
            text = (child.text or "").strip()
            record[tag] = f"{record[tag]}; {text}" if tag in record else text
        elif grandchildren:
            for g in grandchildren:
                record[f"{tag}.{_local(g.tag)}"] = (g.text or "").strip()
            for k, v in child.attrib.items():
                record[f"{tag}.{_local(k)}"] = v
        else:
            record[tag] = (child.text or "").strip()
            for k, v in child.attrib.items():
                record[f"{tag}.{_local(k)}"] = v
    return record


def read_xml(path: Path, stem: str) -> list[tuple[str, pd.DataFrame, str]]:
    from defusedxml import ElementTree as SafeET  # blocks entity-expansion and external-entity attacks
    from defusedxml.common import DefusedXmlException

    try:
        root = SafeET.parse(path).getroot()
    except DefusedXmlException:
        raise DatasetError(f"{path.name} uses XML features that are blocked for safety (entities/DTDs).")
    except Exception as e:
        raise DatasetError(f"{path.name} isn't valid XML ({e}).")

    # Candidate record collections: an element with 2+ children sharing a tag.
    parent_of = {child: parent for parent in root.iter() for child in parent}
    candidates = []
    for element in root.iter():
        counts = Counter(_local(c.tag) for c in element)
        for tag, count in counts.items():
            if count >= 2:
                candidates.append((count, element, tag))
    candidates.sort(key=lambda c: c[0], reverse=True)

    chosen, record_elements = [], set()
    for count, element, tag in candidates:
        # Skip collections nested inside records we already take (they're part of those rows).
        node, inside = element, False
        while node is not None:
            if node in record_elements:
                inside = True
                break
            node = parent_of.get(node)
        if inside:
            continue
        records = [c for c in element if _local(c.tag) == tag]
        chosen.append((tag, records))
        record_elements.update(records)
        if len(chosen) == MAX_COLLECTIONS:
            break
    if not chosen:
        raise DatasetError(f"{path.name}: couldn't find repeating records (like many <customer> elements) to make a table from.")

    tables = []
    for tag, records in chosen:
        df = _numeric_columns(pd.DataFrame([_xml_record(r) for r in records]))
        base = stem if len(chosen) == 1 else f"{stem}_{tag}"
        tables.append((base, df, tr("{n} <{tag}> records.", n=f"{len(records):,}", tag=tag)))
    return tables


def load_file(path: Path, filename: str) -> list[dict]:
    """Read one uploaded file into one or more tables.

    Returns a list of {"base_name", "df", "sheet", "note"}; Excel workbooks
    give one entry per non-empty sheet, JSON/XML one per record collection.
    """
    suffix = path.suffix.lower()
    stem = Path(filename).stem
    if suffix in (".json", ".jsonl", ".ndjson", ".xml"):
        made = read_json(path, stem) if suffix != ".xml" else read_xml(path, stem)
        entries = [{"base_name": base, "df": df, "sheet": None, "note": note or None}
                   for base, df, note in made if not df.empty]
        if not entries:
            raise DatasetError(f"{filename} contains no records.")
        for e in entries:
            e["df"].columns = [str(c).strip() for c in e["df"].columns]
        return entries
    if suffix in (".csv", ".txt", ".tsv"):
        try:
            df, note = read_csv(path)
        except pd.errors.EmptyDataError:
            raise DatasetError(f"{filename} is empty.")
        entries = [{"base_name": stem, "df": df, "sheet": None, "note": note}]
    elif suffix in (".xlsx", ".xls"):
        book = pd.ExcelFile(path)
        entries = []
        for sheet in book.sheet_names:
            df = pd.read_excel(book, sheet_name=sheet)
            if df.empty:
                continue
            base = stem if len(book.sheet_names) == 1 else f"{stem}_{sheet}"
            entries.append({"base_name": base, "df": df, "sheet": sheet, "note": None})
        if not entries:
            raise DatasetError(f"{filename} has no sheets with data.")
    else:
        raise DatasetError(f"{filename}: unsupported file type.")

    for e in entries:
        e["df"].columns = [str(c).strip() for c in e["df"].columns]
        if e["df"].empty:
            raise DatasetError(f"{filename} loaded but contains no rows.")
    return entries


def make_table_name(base: str, taken: set[str]) -> str:
    """Turn a file/sheet name into a valid, unused Python variable name."""
    name = re.sub(r"\W+", "_", base.lower()).strip("_") or "table"
    if name[0].isdigit():
        name = "t_" + name
    if name in RESERVED_NAMES or keyword.iskeyword(name) or hasattr(builtins, name):
        name += "_data"
    candidate, i = name, 2
    while candidate in taken:
        candidate, i = f"{name}_{i}", i + 1
    return candidate


# ---------------------------------------------------------------------------
# Profiling
# ---------------------------------------------------------------------------

def _clean(value):
    """Make numpy/pandas scalars JSON-friendly."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return round(float(value), 4)
    if isinstance(value, pd.Timestamp):
        return str(value)
    return value if isinstance(value, (int, float, str, bool)) else str(value)


def profile_dataframe(df: pd.DataFrame) -> dict:
    columns = []
    for name in df.columns:
        s = df[name]
        col = {
            "name": name,
            "dtype": str(s.dtype),
            "missing": int(s.isna().sum()),
            "missing_pct": round(float(s.isna().mean() * 100), 1),
            "unique": int(s.nunique(dropna=True)),
            "examples": [_clean(v) for v in s.dropna().unique()[:3]],
        }
        if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
            desc = s.describe()
            col.update(min=_clean(desc.get("min")), mean=_clean(desc.get("mean")),
                       median=_clean(s.median()), max=_clean(desc.get("max")))
        columns.append(col)
    return {
        "rows": int(df.shape[0]),
        "cols": int(df.shape[1]),
        "duplicate_rows": int(df.duplicated().sum()),
        "columns": columns,
    }


def describe_source(table: dict) -> str:
    source = table["filename"]
    if table.get("sheet"):
        source += f', sheet "{table["sheet"]}"'
    return source


def profile_as_text(df: pd.DataFrame, profile: dict, table: dict, private: bool = False) -> str:
    """Compact description of one table that Claude sees instead of the raw file.
    In privacy mode, example values and sample rows are left out; only
    column names, types and aggregate statistics are shared."""
    lines = [
        f"Table `{table['name']}` (from {describe_source(table)})",
        f"Shape: {profile['rows']:,} rows x {profile['cols']} columns; {profile['duplicate_rows']:,} fully duplicated rows.",
    ]
    if table.get("note"):
        lines.append(table["note"])
    header = "name | dtype | missing | unique | numeric summary" if private else \
             "name | dtype | missing | unique | examples | numeric summary"
    lines += ["", f"Columns ({header}):"]
    for c in profile["columns"][:150]:
        stats = ""
        if "mean" in c:
            stats = f" | min={c['min']}, mean={c['mean']}, median={c['median']}, max={c['max']}"
        examples = "" if private else " | " + ", ".join(repr(e)[:40] for e in c["examples"])
        lines.append(f"- {c['name']} | {c['dtype']} | {c['missing']} ({c['missing_pct']}%) | {c['unique']}{examples}{stats}")
    if len(profile["columns"]) > 150:
        lines.append(f"... plus {len(profile['columns']) - 150} more columns (inspect with code).")
    if private:
        lines += ["", "(Privacy mode: example values and sample rows are not shared.)"]
    else:
        lines += ["", "First 5 rows:", df.head(5).to_markdown(index=False)]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Relationships between tables
# ---------------------------------------------------------------------------

def join_key_hints(frames: dict[str, pd.DataFrame]) -> list[dict]:
    """Find same-named columns across tables whose values overlap, as likely join keys."""
    hints = []
    names = list(frames)
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            right_cols = {str(c).lower(): c for c in frames[right].columns}
            for lcol in frames[left].columns:
                rcol = right_cols.get(str(lcol).lower())
                if rcol is None:
                    continue
                lvals = frames[left][lcol].dropna()
                rvals = frames[right][rcol].dropna()
                lset, rset = set(lvals.astype(str).unique()), set(rvals.astype(str).unique())
                if not lset or not rset:
                    continue
                shared = len(lset & rset)
                right_in_left = shared / len(rset)
                left_in_right = shared / len(lset)
                if max(right_in_left, left_in_right) < 0.5:
                    continue
                hints.append({
                    "left": left, "left_col": str(lcol), "right": right, "right_col": str(rcol),
                    "right_in_left_pct": round(right_in_left * 100, 1),
                    "left_in_right_pct": round(left_in_right * 100, 1),
                    "left_unique": bool(lvals.is_unique), "right_unique": bool(rvals.is_unique),
                })
    return hints


def hint_as_text(h: dict) -> str:
    kind = {(True, True): "one-to-one", (True, False): "one-to-many",
            (False, True): "many-to-one", (False, False): "many-to-many"}[(h["left_unique"], h["right_unique"])]
    cols = h["left_col"] if h["left_col"] == h["right_col"] else f"{h['left_col']} / {h['right_col']}"
    return (f"{h['left']} ↔ {h['right']} on `{cols}`: {h['right_in_left_pct']}% of {h['right']} values "
            f"found in {h['left']}, {h['left_in_right_pct']}% the other way ({kind}).")
