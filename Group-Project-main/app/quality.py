"""Data quality check: find common problems and apply only the fixes the user approves.

find_issues() inspects the tables and returns a list of issues, each with the
possible fixes and what each fix would do ("drops 85 rows (4.3%)"). Nothing is
changed until apply_fixes() is called with the user's choices, and every
applied fix is described in plain language for the cleaning log.
No AI involved: these are deterministic pandas checks. Text is in the
interface language (see i18n.py).
"""
import re

import numpy as np
import pandas as pd

from .i18n import tr

# Column names where negative values are almost certainly errors.
NON_NEGATIVE = re.compile(r"age|price|amount|qty|quantity|count|tenure|charge|salary|revenue|sales|cost|"
                          r"income|spend|units|weight|height|duration|score", re.I)
# Text columns that look numeric but must stay text (leading zeros, codes).
KEEP_AS_TEXT = re.compile(r"zip|postal|phone|tel|_id$|^id$|code|sku|account", re.I)
NUMBER_JUNK = re.compile(r"[$€£¥,%\s]")
# Text that stands for "no value" in many exported files. ("unknown" is left out on
# purpose: in many datasets it's a real category worth keeping.)
PLACEHOLDERS = {"?", "na", "n/a", "nan", "null", "none", "-", "--", "#n/a", "missing", ""}
# Columns where the outlier rule makes no sense: identifiers and coordinates.
NOT_A_MEASURE = re.compile(r"(^|_)id$|id$|^id|latitude|longitude|^lat$|^lon$|^lng$|zip|postal|code", re.I)


def _placeholder_mask(s: pd.Series) -> pd.Series:
    return s.astype("string").str.strip().str.lower().isin(PLACEHOLDERS) & s.notna()


def _leave(recommended: bool = False) -> dict:
    option = {"id": "leave", "label": tr("Leave as is"), "effect": tr("No change.")}
    if recommended:
        option["recommended"] = True
    return option


def _pct(n: int, total: int) -> str:
    return f"{n:,} ({n / total * 100:.1f}%)" if total else f"{n:,}"


def _examples(values, k: int = 4) -> list[str]:
    return [str(v)[:40] for v in list(dict.fromkeys(values))[:k]]


def _fmt(value) -> str:
    if isinstance(value, (float, np.floating)):
        return f"{value:,.4g}"
    return str(value)


def _is_text(s: pd.Series) -> bool:
    return pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)


def _norm_category(value: str) -> str:
    return re.sub(r"[\s.,\-_]+", " ", str(value).strip().lower()).strip()


def _canonical_spellings(text: pd.Series) -> dict[str, str]:
    """For each group of variants, the spelling to keep: the most common one that
    is already tidy (no stray spaces/punctuation, not all lower case), else the
    most common overall."""
    groups = {}
    for value, count in text.value_counts().items():
        groups.setdefault(_norm_category(value), []).append((str(value), count))
    canonical = {}
    for norm, variants in groups.items():
        tidy = [(v, c) for v, c in variants if v == v.strip() and not v.endswith(".") and not v.islower()]
        canonical[norm] = max(tidy or variants, key=lambda vc: vc[1])[0]
    return canonical


# ---------------------------------------------------------------------------
# Finding issues
# ---------------------------------------------------------------------------

def find_issues(frames: dict[str, pd.DataFrame]) -> list[dict]:
    issues = []
    for table, df in frames.items():
        n = len(df)
        if n == 0:
            continue

        dupes = int(df.duplicated().sum())
        if dupes:
            issues.append({
                "table": table, "column": None, "kind": "duplicates",
                "title": tr("{count} fully duplicated rows", count=_pct(dupes, n)),
                "detail": tr("Rows where every column is identical to an earlier row."),
                "options": [_leave(), {"id": "drop", "label": tr("Remove duplicate rows (keep the first)"),
                                       "effect": tr("Removes {count} rows.", count=_pct(dupes, n)), "recommended": True}],
            })

        for col in df.columns:
            issues += _column_issues(table, col, df[col], n)
    for issue in issues:
        issue["id"] = f"{issue['table']}|{issue['column']}|{issue['kind']}"
        issue.setdefault("examples", [])
    return issues


def _column_issues(table: str, col: str, s: pd.Series, n: int) -> list[dict]:
    issues = []
    real_missing = int(s.isna().sum())  # true blanks, before counting placeholders

    # Placeholders like "?" or "N/A" that really mean "no value". Checked first so
    # the other checks see the column as it would be once they're blanked.
    if _is_text(s):
        placeholders = _placeholder_mask(s)
        count = int(placeholders.sum())
        if count:
            found = sorted(set(s[placeholders].astype(str).str.strip()))
            issues.append({
                "table": table, "column": col, "kind": "placeholder",
                "title": tr("{col}: {count} placeholder values meaning \"no value\"", col=col, count=_pct(count, n)),
                "detail": tr("Values like {found} are used instead of leaving a cell empty. Treating them as blank "
                             "keeps them out of averages, counts and categories. Run the check again afterwards "
                             "to choose how to fill the blanks.", found=", ".join(repr(f) for f in found)),
                "examples": [repr(f) for f in found],
                "options": [_leave(), {"id": "blank", "label": tr("Treat them as blank"),
                                       "effect": tr("Blanks {n} values.", n=f"{count:,}"), "recommended": True}],
            })
            s = s.mask(placeholders)

    non_null = s.dropna()

    # Constant column
    if n > 1 and s.nunique(dropna=True) <= 1:
        value = _examples(non_null, 1)
        issues.append({
            "table": table, "column": col, "kind": "constant",
            "title": tr("{col}: same value in every row", col=col) + (f" ({value[0]})" if value else tr(" (all blank)")),
            "detail": tr("A column with a single value carries no information for analysis."),
            "options": [_leave(), {"id": "drop_column", "label": tr("Remove the column"),
                                   "effect": tr("Removes column {col}.", col=col), "recommended": True}],
        })
        return issues

    # Missing values (true blanks only: placeholders are handled by their own issue above)
    missing = real_missing
    if missing:
        numeric = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
        options = [_leave(), {"id": "drop_rows", "label": tr("Remove rows with a blank here"),
                              "effect": tr("Removes {count} rows.", count=_pct(missing, n))}]
        if numeric and len(non_null):
            median, mean = _fmt(non_null.median()), _fmt(non_null.mean())
            options += [
                {"id": "fill_median", "label": tr("Fill with the median ({v})", v=median),
                 "effect": tr("Fills {n} blanks with {v}.", n=f"{missing:,}", v=median)},
                {"id": "fill_mean", "label": tr("Fill with the average ({v})", v=mean),
                 "effect": tr("Fills {n} blanks with {v}.", n=f"{missing:,}", v=mean)},
            ]
        if len(non_null):
            mode = _fmt(non_null.mode().iloc[0])
            options.append({"id": "fill_mode", "label": tr("Fill with the most common value ({v})", v=mode),
                            "effect": tr("Fills {n} blanks with {v}.", n=f"{missing:,}", v=mode)})
        options += [
            {"id": "fill_value", "label": tr("Fill with a value I type…"), "needs_value": True,
             "effect": tr("Fills {n} blanks with your value.", n=f"{missing:,}")},
            {"id": "flag", "label": tr("Add a \"was missing\" indicator column (keep blanks)"),
             "effect": tr("Adds column {col}_was_missing (1 for the {n} blank rows). Useful for models.",
                          col=col, n=f"{missing:,}")},
        ]
        if missing / n >= 0.4:
            options.append({"id": "drop_column", "label": tr("Remove the column"),
                            "effect": tr("Removes column {col} ({pct} blank).", col=col, pct=f"{missing / n:.0%}")})
        issues.append({
            "table": table, "column": col, "kind": "missing",
            "title": tr("{col}: {count} blank values", col=col, count=_pct(missing, n)),
            "detail": tr("Choose how to handle them. Leaving them is often fine: the analysis handles blanks case by case."),
            "options": options,
        })

    if _is_text(s) and len(non_null):
        issues += _text_issues(table, col, non_null.astype(str), n)
    elif pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s) and len(non_null):
        issues += _numeric_issues(table, col, non_null, n)
    elif pd.api.types.is_datetime64_any_dtype(s) and len(non_null):
        future = non_null[non_null > pd.Timestamp.now() + pd.Timedelta(days=1)]
        if len(future):
            issues.append(_impossible(table, col, len(future), n, _examples(future.astype(str)),
                                      tr("{col}: {count} dates in the future", col=col, count=_pct(len(future), n))))
    return issues


def _text_issues(table, col, text: pd.Series, n: int) -> list[dict]:
    issues = []
    stripped = text.str.strip()

    # Numbers stored as text ("$1,200", "35%")
    if not KEEP_AS_TEXT.search(col) and not stripped.str.match(r"^0\d").any():
        cleaned = stripped.str.replace(NUMBER_JUNK, "", regex=True)
        parsed = pd.to_numeric(cleaned, errors="coerce")
        if parsed.notna().mean() >= 0.9 and cleaned.str.len().gt(0).all():
            bad = int(parsed.isna().sum())
            percent = tr(" (percent signs are removed, so 35% becomes 35).") if text.str.contains("%").any() else "."
            issues.append({
                "table": table, "column": col, "kind": "numeric_text",
                "title": tr("{col}: numbers stored as text", col=col),
                "detail": tr("Values like these can't be summed, averaged or modeled until converted") + percent,
                "examples": _examples(text),
                "options": [_leave(), {"id": "convert", "label": tr("Convert to numbers"),
                                       "effect": tr("Converts the column to numbers")
                                                 + (tr("; {n} values that can't be read become blank.", n=f"{bad:,}") if bad else "."),
                                       "recommended": True}],
            })
            return issues

    # Dates stored as text
    looks_like_date = stripped.str.contains(r"\d", regex=True) & stripped.str.contains(r"[-/.:]", regex=True)
    if looks_like_date.mean() >= 0.9 and stripped.str.len().between(6, 30).all():
        parsed = pd.to_datetime(stripped, errors="coerce", format="mixed")
        if parsed.notna().mean() >= 0.9:
            bad = int(parsed.isna().sum())
            issues.append({
                "table": table, "column": col, "kind": "date_text",
                "title": tr("{col}: dates stored as text", col=col),
                "detail": tr("Converting enables time trends and date math. Range: {start} to {end}.",
                             start=f"{parsed.min():%Y-%m-%d}", end=f"{parsed.max():%Y-%m-%d}"),
                "examples": _examples(text),
                "options": [_leave(), {"id": "convert", "label": tr("Convert to dates"),
                                       "effect": tr("Converts the column to dates")
                                                 + (tr("; {n} values that can't be read become blank.", n=f"{bad:,}") if bad else "."),
                                       "recommended": True}],
            })
            return issues

    # Inconsistent spellings of the same category ("NY", " ny", "N.Y.")
    unique = stripped.unique()
    if 2 <= len(unique) <= 200:
        groups = {}
        for value, count in text.value_counts().items():
            groups.setdefault(_norm_category(value), []).append((value, count))
        merges = {norm: variants for norm, variants in groups.items() if len(variants) > 1}
        if merges:
            keep = _canonical_spellings(text)
            affected = sum(c for norm, variants in merges.items() for v, c in variants if v != keep[norm])
            described = "; ".join(" / ".join(repr(v) for v, _ in variants[:4]) + f" → {keep[norm]!r}"
                                  for norm, variants in list(merges.items())[:4])
            title = ("{col}: {n} category has inconsistent spellings" if len(merges) == 1
                     else "{col}: {n} categories have inconsistent spellings")
            issues.append({
                "table": table, "column": col, "kind": "categories",
                "title": tr(title, col=col, n=len(merges)),
                "detail": tr("Variants that differ only in case, spaces or punctuation: {described}.", described=described),
                "options": [_leave(), {"id": "merge", "label": tr("Merge each group into one spelling (as shown)"),
                                       "effect": tr("Changes {n} values.", n=f"{affected:,}"), "recommended": True}],
            })
            return issues

    # Stray spaces around values
    padded = int((text != stripped).sum())
    if padded:
        issues.append({
            "table": table, "column": col, "kind": "whitespace",
            "title": tr("{col}: {count} values with extra spaces", col=col, count=_pct(padded, n)),
            "detail": tr("Leading or trailing spaces make identical values look different (e.g. in joins and groups)."),
            "examples": [repr(v) for v in _examples(text[text != stripped])],
            "options": [_leave(), {"id": "trim", "label": tr("Trim the spaces"),
                                   "effect": tr("Trims {n} values.", n=f"{padded:,}"), "recommended": True}],
        })
    return issues


def _impossible(table, col, count, n, examples, title) -> dict:
    return {
        "table": table, "column": col, "kind": "impossible", "title": title, "examples": examples,
        "detail": tr("These values can't be right for this kind of column (data-entry errors or placeholders like -1)."),
        "options": [_leave(),
                    {"id": "set_missing", "label": tr("Make them blank"), "effect": tr("Blanks {n} values.", n=f"{count:,}"),
                     "recommended": True},
                    {"id": "drop_rows", "label": tr("Remove those rows"),
                     "effect": tr("Removes {count} rows.", count=_pct(count, n))}],
    }


def _numeric_issues(table, col, values: pd.Series, n: int) -> list[dict]:
    issues = []
    if NON_NEGATIVE.search(col):
        negative = values[values < 0]
        if len(negative):
            issues.append(_impossible(table, col, len(negative), n, _examples(negative),
                                      tr("{col}: {count} negative values", col=col, count=_pct(len(negative), n))))
    # Extreme outliers: beyond 3 x IQR from the quartiles (a conservative rule).
    # Not for IDs or coordinates, where "unusual" values aren't errors.
    if values.nunique() > 10 and not NOT_A_MEASURE.search(col):
        q1, q3 = values.quantile([0.25, 0.75])
        iqr = q3 - q1
        if iqr > 0:
            low, high = q1 - 3 * iqr, q3 + 3 * iqr
            extreme = values[(values < low) | (values > high)]
            if len(extreme):
                p1, p99 = values.quantile([0.01, 0.99])
                issues.append({
                    "table": table, "column": col, "kind": "outliers",
                    "title": tr("{col}: {count} extreme values", col=col, count=_pct(len(extreme), n)),
                    "detail": tr("Far outside the typical range ({q1} to {q3} for the middle half). Extreme values are "
                                 "often real (e.g. a very large customer), so check before changing them.",
                                 q1=_fmt(q1), q3=_fmt(q3)),
                    "examples": _examples(extreme.sort_values(ascending=False).map(_fmt)),
                    "options": [_leave(recommended=True),
                                {"id": "cap", "label": tr("Cap at the 1st/99th percentiles ({p1} to {p99})",
                                                          p1=_fmt(p1), p99=_fmt(p99)),
                                 "effect": tr("Limits values to {p1}–{p99}.", p1=_fmt(p1), p99=_fmt(p99))},
                                {"id": "drop_rows", "label": tr("Remove those rows"),
                                 "effect": tr("Removes {count} rows.", count=_pct(len(extreme), n))}],
                })
    return issues


# ---------------------------------------------------------------------------
# Applying the approved fixes
# ---------------------------------------------------------------------------

def apply_fixes(frames: dict[str, pd.DataFrame], issues: list[dict], choices: dict[str, dict]) -> tuple[dict, list[str]]:
    """Apply the chosen option for each issue id. `choices` maps issue id ->
    {"option": "...", "value": "..."}. Returns (changed frames, log lines)."""
    log, changed = [], {}
    by_id = {i["id"]: i for i in issues}
    for issue_id, choice in choices.items():
        issue = by_id.get(issue_id)
        option = choice.get("option", "leave")
        if issue is None or option == "leave":
            continue
        table, col, kind = issue["table"], issue["column"], issue["kind"]
        df = changed.get(table, frames[table])
        before = len(df)
        where = f"{table}.{col}" if col else table

        if option == "blank" and kind == "placeholder":
            mask = _placeholder_mask(df[col])
            df = df.assign(**{col: df[col].mask(mask)})
            log.append(tr("{where}: treated {n} placeholder values (like \"?\") as blank.", where=where,
                          n=f"{int(mask.sum()):,}"))
        elif option == "drop" and kind == "duplicates":
            df = df.drop_duplicates()
            log.append(tr("{table}: removed {n} duplicate rows.", table=table, n=f"{before - len(df):,}"))
        elif option == "drop_column":
            df = df.drop(columns=[col])
            log.append(tr("{table}: removed column {col}.", table=table, col=col))
        elif option == "drop_rows" and kind == "missing":
            df = df[df[col].notna()]
            log.append(tr("{where}: removed {n} rows with a blank value.", where=where, n=f"{before - len(df):,}"))
        elif option in ("fill_median", "fill_mean", "fill_mode", "fill_value"):
            values = df[col].dropna()
            if option == "fill_median":
                fill, how = values.median(), tr("the median")
            elif option == "fill_mean":
                fill, how = values.mean(), tr("the average")
            elif option == "fill_mode":
                fill, how = values.mode().iloc[0], tr("the most common value")
            else:
                fill, how = choice.get("value", ""), tr("a chosen value")
                if pd.api.types.is_numeric_dtype(df[col]):
                    try:
                        fill = float(fill)
                    except ValueError:
                        raise ValueError(tr("{where}: \"{fill}\" isn't a number, but this column is numeric.",
                                            where=where, fill=fill))
            count = int(df[col].isna().sum())
            df = df.assign(**{col: df[col].fillna(fill)})
            log.append(tr("{where}: filled {n} blank values with {how} ({v}).", where=where, n=f"{count:,}", how=how,
                          v=_fmt(fill)))
        elif option == "flag":
            df = df.assign(**{f"{col}_was_missing": df[col].isna().astype(int)})
            log.append(tr("{where}: added indicator column {col}_was_missing.", where=where, col=col))
        elif option == "convert" and kind == "numeric_text":
            converted = pd.to_numeric(df[col].astype("string").str.strip().str.replace(NUMBER_JUNK, "", regex=True),
                                      errors="coerce").astype("float64")
            lost = int(converted.isna().sum() - df[col].isna().sum())
            df = df.assign(**{col: converted})
            log.append(tr("{where}: converted text to numbers", where=where)
                       + (tr(" ({n} unreadable values became blank).", n=f"{lost:,}") if lost else "."))
        elif option == "convert" and kind == "date_text":
            converted = pd.to_datetime(df[col].astype("string").str.strip(), errors="coerce", format="mixed")
            lost = int(converted.isna().sum() - df[col].isna().sum())
            df = df.assign(**{col: converted})
            log.append(tr("{where}: converted text to dates", where=where)
                       + (tr(" ({n} unreadable values became blank).", n=f"{lost:,}") if lost else "."))
        elif option == "merge":
            text = df[col].astype("string")
            canonical = _canonical_spellings(text.dropna())
            mapped = text.map(lambda v: canonical.get(_norm_category(v), v) if pd.notna(v) else v)
            n_changed = int(((mapped != text) & text.notna()).sum())
            df = df.assign(**{col: mapped.astype(object).where(text.notna(), np.nan)})
            log.append(tr("{where}: merged inconsistent spellings ({n} values changed).", where=where, n=f"{n_changed:,}"))
        elif option == "trim":
            text = df[col]
            trimmed = text.where(text.isna(), text.astype(str).str.strip())
            df = df.assign(**{col: trimmed})
            log.append(tr("{where}: trimmed extra spaces.", where=where))
        elif option == "set_missing" and kind == "impossible":
            bad = _impossible_mask(df[col])
            df = df.assign(**{col: df[col].mask(bad)})
            log.append(tr("{where}: blanked {n} impossible values.", where=where, n=f"{int(bad.sum()):,}"))
        elif option == "drop_rows" and kind in ("impossible", "outliers"):
            bad = _impossible_mask(df[col]) if kind == "impossible" else _outlier_mask(df[col])
            df = df[~bad]
            message = ("{where}: removed {n} rows with impossible values." if kind == "impossible"
                       else "{where}: removed {n} rows with extreme values.")
            log.append(tr(message, where=where, n=f"{before - len(df):,}"))
        elif option == "cap":
            p1, p99 = df[col].quantile([0.01, 0.99])
            df = df.assign(**{col: df[col].clip(p1, p99)})
            log.append(tr("{where}: capped values to the 1st–99th percentile range ({p1}–{p99}).",
                          where=where, p1=_fmt(p1), p99=_fmt(p99)))
        else:
            continue
        changed[table] = df
    return changed, log


def _impossible_mask(s: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(s):
        return s > pd.Timestamp.now() + pd.Timedelta(days=1)
    return s < 0


def _outlier_mask(s: pd.Series) -> pd.Series:
    q1, q3 = s.quantile([0.25, 0.75])
    iqr = q3 - q1
    return (s < q1 - 3 * iqr) | (s > q3 + 3 * iqr)
