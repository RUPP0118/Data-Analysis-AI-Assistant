"""Saving charts so they can be downloaded in high resolution and relabeled later.

For every chart we keep, next to the PNG shown in the chat:
  - <name>_hires.png   a sharper copy for downloading
  - <name>.pkl         the matplotlib Figure itself, so it can be redrawn
  - <name>.json        its editable text (titles, axis labels) and where each
                       one sits in the image, as fractions of the image size

Used by runner.py (in the analysis process) and main.py (to relabel).
"""
import json
import pickle
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402

DISPLAY_DPI = 110
HIRES_DPI = 220
PAD_INCHES = 0.1
CHART_NAME = re.compile(r"^[0-9a-f]{12}_\d+$")


def editable_texts(fig) -> list[tuple[str, str, object]]:
    """(id, human label, matplotlib Text) for each title/axis label in the figure.
    Ids use the axes' position in fig.axes, which survives pickling."""
    items = []
    suptitle = getattr(fig, "_suptitle", None)
    if suptitle is not None:
        items.append(("suptitle", "Figure title", suptitle))
    visible = [(i, ax) for i, ax in enumerate(fig.axes) if ax.get_visible()]
    for n, (i, ax) in enumerate(visible, start=1):
        prefix = f"Panel {n} " if len(visible) > 1 else ""
        items += [
            (f"ax{i}.title", prefix + "title", ax.title),
            (f"ax{i}.xlabel", prefix + "x-axis label", ax.xaxis.label),
            (f"ax{i}.ylabel", prefix + "y-axis label", ax.yaxis.label),
        ]
    return items


def save_figure(fig, charts_dir: Path, figures_dir: Path, name: str) -> dict:
    """Write the display PNG, the high-res PNG, and (if possible) the editable
    copy of `fig`. Returns the chart's metadata."""
    if not isinstance(fig.canvas, FigureCanvasAgg):
        FigureCanvasAgg(fig)  # unpickled figures need a canvas that can render
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    # Crop exactly like bbox_inches="tight", but keep the box so we know where text lands.
    tight = fig.get_tightbbox(renderer).padded(PAD_INCHES)

    fields = []
    for text_id, label, text in editable_texts(fig):
        field = {"id": text_id, "label": label, "text": text.get_text()}
        if field["text"].strip() and text.get_visible():
            bb = text.get_window_extent(renderer)
            x0, y0, x1, y1 = (v / fig.dpi for v in (bb.x0, bb.y0, bb.x1, bb.y1))
            field["box"] = {
                "left": (x0 - tight.x0) / tight.width,
                "top": (tight.y1 - y1) / tight.height,
                "width": (x1 - x0) / tight.width,
                "height": (y1 - y0) / tight.height,
            }
        fields.append(field)

    fig.savefig(charts_dir / f"{name}.png", dpi=DISPLAY_DPI, bbox_inches=tight)
    fig.savefig(charts_dir / f"{name}_hires.png", dpi=HIRES_DPI, bbox_inches=tight)

    editable = True
    try:
        with (figures_dir / f"{name}.pkl").open("wb") as f:
            pickle.dump(fig, f)
    except Exception:
        editable = False  # some custom artists can't be pickled; the chart still works

    meta = {"name": name, "editable": editable, "fields": fields if editable else []}
    (figures_dir / f"{name}.json").write_text(json.dumps(meta), encoding="utf-8")
    return meta


def load_meta(figures_dir: Path, name: str) -> dict:
    path = figures_dir / f"{name}.json"
    if not path.exists():
        return {"name": name, "editable": False, "fields": []}  # chart made before editing existed
    return json.loads(path.read_text(encoding="utf-8"))


def relabel(charts_dir: Path, figures_dir: Path, name: str, changes: dict[str, str]) -> dict:
    """Apply new text to a saved chart and redraw it in place."""
    with (figures_dir / f"{name}.pkl").open("rb") as f:
        fig = pickle.load(f)
    texts = {text_id: text for text_id, _, text in editable_texts(fig)}
    for text_id, value in changes.items():
        if text_id in texts:
            # set_text keeps the font size/weight Claude chose
            texts[text_id].set_text(value)
    return save_figure(fig, charts_dir, figures_dir, name)


def chart_title(meta: dict) -> str:
    """Best title for a download file name."""
    for field in meta.get("fields", []):
        if field["id"] in ("suptitle", "ax0.title") and field["text"].strip():
            return field["text"]
    return ""


def delete_chart(charts_dir: Path, figures_dir: Path, name: str):
    for path in (charts_dir / f"{name}.png", charts_dir / f"{name}_hires.png",
                 figures_dir / f"{name}.pkl", figures_dir / f"{name}.json"):
        path.unlink(missing_ok=True)
