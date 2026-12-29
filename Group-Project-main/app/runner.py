"""Child-process script that runs one block of AI-generated analysis code.

executor.py launches this file in a separate Python process so a crash,
infinite loop, or memory blow-up in generated code can't take down the web
server. It is not a security sandbox - the code runs with your user's
permissions - so only use this app locally with data and questions you trust.

Usage: python runner.py <spec.json>
The spec lists the tables to load ({name: pickle path}), the code file, where
to save charts, and where to write the result.
"""
import contextlib
import io
import json
import re
import sys
import traceback
import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # render charts to files, never open a window

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import seaborn as sns  # noqa: E402

import figures  # noqa: E402  (app/figures.py; this script's folder is on sys.path)
import model_bundle  # noqa: E402

warnings.simplefilter("ignore", FutureWarning)
warnings.simplefilter("ignore", DeprecationWarning)
sns.set_theme(style="whitegrid")
plt.rcParams["figure.figsize"] = (9, 5.5)
pd.set_option("display.width", 160)
pd.set_option("display.max_columns", 40)


def make_exporter(exports_dir: Path, exports: list):
    """Build the export_csv() helper the generated code can call to hand the user a file."""

    def export_csv(data, filename="export.csv", index=False):
        if isinstance(data, pd.Series):
            data = data.to_frame()
        if not isinstance(data, pd.DataFrame):
            raise TypeError("export_csv() expects a pandas DataFrame or Series")
        stem = re.sub(r"[^\w\- ]+", "_", Path(str(filename)).stem).strip(" _") or "export"
        exports_dir.mkdir(parents=True, exist_ok=True)
        path, n = exports_dir / f"{stem}.csv", 2
        while path.exists():  # never overwrite a file an earlier answer linked to
            path, n = exports_dir / f"{stem}_{n}.csv", n + 1
        data.to_csv(path, index=index, encoding="utf-8-sig")  # BOM so Excel reads accents correctly
        exports.append({"filename": path.name, "rows": int(len(data)), "cols": int(data.shape[1])})
        print(f"Saved {path.name} ({len(data):,} rows x {data.shape[1]} columns) for the user to download.")
        return path.name

    return export_csv


def make_model_exporter(models_dir: Path, models: list, code: str, table_columns: dict):
    """Build the export_model() helper: saves a fitted model plus scripts to run it locally."""

    def export_model(model, name="model", features=None, target=None, task=None, metrics=None, description=""):
        summary = model_bundle.write_bundle(models_dir, model, name, features, target, task, metrics,
                                            description, code, table_columns)
        models.append(summary)
        print(f"Saved model '{summary['name']}' ({summary['task']}, {summary['features']} input columns) "
              "for the user to download.")
        return summary["name"]

    return export_model


def main(spec_path):
    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f)

    tables = {name: pd.read_pickle(path) for name, path in spec["tables"].items()}
    before = {name: (t.shape, list(t.columns)) for name, t in tables.items()}

    with open(spec["code_path"], encoding="utf-8") as f:
        code = f.read()

    exports, models = [], []
    table_columns = {name: [str(c) for c in t.columns] for name, t in tables.items()}
    namespace = {"pd": pd, "np": np, "plt": plt, "sns": sns, "tables": tables, **tables,
                 "export_csv": make_exporter(Path(spec["exports_dir"]), exports),
                 "export_model": make_model_exporter(Path(spec["models_dir"]), models, code, table_columns)}
    buffer = io.StringIO()
    error = None
    try:
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            exec(compile(code, "<analysis>", "exec"), namespace)
    except Exception as exc:
        # Drop the runner's own frame so the traceback only shows the generated code.
        tb = exc.__traceback__.tb_next if exc.__traceback__ else None
        error = "".join(traceback.format_exception(type(exc), exc, tb))

    charts = []
    charts_dir, figures_dir = Path(spec["charts_dir"]), Path(spec["figures_dir"])
    figures_dir.mkdir(parents=True, exist_ok=True)
    for i, num in enumerate(plt.get_fignums()):
        fig = plt.figure(num)
        # Skip figures that were created but never drawn on.
        if not fig.get_axes():
            continue
        name = f"{spec['chart_prefix']}_{i}"
        try:
            figures.save_figure(fig, charts_dir, figures_dir, name)
        except Exception:
            # Fall back to a plain image if the editable save fails for this figure.
            fig.savefig(charts_dir / f"{name}.png", dpi=figures.DISPLAY_DPI, bbox_inches="tight")
        charts.append(f"{name}.png")
    plt.close("all")

    # Persist every table so later questions see any cleaning, joins, or transforms.
    shapes, changed = {}, []
    for name, path in spec["tables"].items():
        new = namespace.get(name)
        if error is None and isinstance(new, pd.DataFrame):
            new.to_pickle(path)
            shapes[name] = list(new.shape)
            if (new.shape, list(new.columns)) != before[name]:
                changed.append(name)
        else:
            shapes[name] = list(before[name][0])

    result = {
        "stdout": buffer.getvalue(),
        "error": error,
        "charts": charts,
        "changed_tables": changed,
        "shapes": shapes,
        "exports": exports,
        "models": models,
    }
    with open(spec["result_path"], "w", encoding="utf-8") as f:
        json.dump(result, f)


if __name__ == "__main__":
    main(sys.argv[1])
