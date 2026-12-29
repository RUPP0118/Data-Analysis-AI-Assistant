"""Runs AI-generated Python code against the chat's tables.

Each run happens in a fresh child process (see runner.py) with a time limit.
Only the tables (DataFrames) carry over between runs; each is stored as a
pickle file in the chat's folder.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHARTS_DIR = ROOT / "static" / "charts"
# Editable copies of charts (see figures.py); not served directly.
FIGURES_DIR = Path(os.getenv("FIGURES_DIR", ROOT / "data" / "figures"))
RUNNER = Path(__file__).resolve().parent / "runner.py"

TIMEOUT_SECONDS = 120
MAX_OUTPUT_CHARS = 10_000  # how much printed output we send back to Claude


def truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n\n... [output truncated, {len(text) - limit:,} characters omitted] ...\n\n{text[-half:]}"


def _failure(message: str, stdout: str = "") -> dict:
    return {"stdout": stdout, "error": message, "charts": [], "changed_tables": [], "shapes": {},
            "exports": [], "models": []}


def run_code(code: str, tables: dict[str, Path], session_folder: Path, stop=None) -> dict:
    """Execute `code` with each table preloaded as a variable of the same name.

    Returns a dict with keys: stdout, error (traceback string or None),
    charts (list of URLs under /static/charts), changed_tables, shapes,
    exports (files saved with export_csv), models (saved with export_model).
    """
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        spec = {
            "tables": {name: str(path) for name, path in tables.items()},
            "code_path": str(tmp / "analysis.py"),
            "charts_dir": str(CHARTS_DIR),
            "figures_dir": str(FIGURES_DIR),
            "exports_dir": str(session_folder / "exports"),
            "models_dir": str(session_folder / "models"),
            "chart_prefix": uuid.uuid4().hex[:12],
            "result_path": str(tmp / "result.json"),
        }
        (tmp / "analysis.py").write_text(code, encoding="utf-8")
        (tmp / "spec.json").write_text(json.dumps(spec), encoding="utf-8")

        proc = subprocess.Popen(
            [sys.executable, str(RUNNER), str(tmp / "spec.json")],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=tmp,
        )
        # Wait in short slices so the Stop button and the time limit take effect promptly.
        deadline = time.monotonic() + TIMEOUT_SECONDS
        while True:
            try:
                stdout, stderr = proc.communicate(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                if stop is not None and stop.is_set():
                    proc.kill()
                    proc.communicate()
                    return _failure("Stopped by the user while this code was running.")
                if time.monotonic() > deadline:
                    proc.kill()
                    proc.communicate()
                    return _failure(f"TimeoutError: code took longer than {TIMEOUT_SECONDS} seconds and was stopped. "
                                    "Try a faster approach (sample the data, fewer model fits, simpler model).")

        result_path = tmp / "result.json"
        if not result_path.exists():
            # The runner itself crashed (e.g. out of memory, bad pickle).
            return _failure("The analysis process crashed before finishing.\n" + truncate(stderr, 4000), stdout)

        result = json.loads(result_path.read_text(encoding="utf-8"))

    result["charts"] = [f"/static/charts/{name}" for name in result["charts"]]
    return result


def format_for_model(result: dict) -> str:
    """Turn an execution result into the text Claude sees as the tool result."""
    parts = []
    if result["stdout"].strip():
        parts.append("Printed output:\n" + truncate(result["stdout"]))
    else:
        parts.append("Printed output: (nothing was printed)")
    if result["charts"]:
        parts.append(f"{len(result['charts'])} chart(s) were captured and will be shown to the user.")
    for export in result["exports"]:
        parts.append(f"File `{export['filename']}` ({export['rows']:,} rows) is ready for the user to download; "
                     "a download link will appear under your answer.")
    for model in result["models"]:
        parts.append(f"Model `{model['name']}` was exported; the user can download it (with predict.py and "
                     "train_model.py) from a link under your answer.")
    for name in result["changed_tables"]:
        shape = tuple(result["shapes"][name])
        parts.append(f"Table `{name}` was updated and saved; it now has shape {shape}.")
    if result["error"]:
        parts.append("ERROR - the code failed:\n" + truncate(result["error"], 4000))
    return "\n\n".join(parts)
