"""Exporting a trained model as a self-contained folder the user can run locally.

Called from runner.py via export_model(). Each export becomes
<chat folder>/models/<name>/ containing:
  model.joblib      the fitted model/pipeline (including its data preparation)
  model_card.json   what it predicts, the input columns, test performance, versions
  predict.py        score a CSV on your own computer: python predict.py new_data.csv
  train_model.py    rebuild the model from scratch on your own data
  README.txt        plain-language instructions
The app zips the folder for download.
"""
import json
import platform
import re
import time
from pathlib import Path

PREDICT_SCRIPT = '''"""Score new data with the exported model - runs entirely on your computer.

Usage (in Anaconda Prompt, with the ai-analyst environment active):
    python predict.py new_data.csv              -> writes new_data_predictions.csv
    python predict.py new_data.csv output.csv
The input CSV needs the columns listed in model_card.json ("features");
extra columns are kept in the output and ignored by the model.
"""
import json
import sys
import warnings
from pathlib import Path

import joblib
import pandas as pd
import sklearn

HERE = Path(__file__).resolve().parent


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    card = json.loads((HERE / "model_card.json").read_text(encoding="utf-8"))
    if sklearn.__version__ != card["versions"]["scikit-learn"]:
        warnings.warn(f"This model was saved with scikit-learn {card['versions']['scikit-learn']} but you have "
                      f"{sklearn.__version__}. If loading fails or results look wrong, install the same version.")

    source = Path(sys.argv[1])
    output = Path(sys.argv[2]) if len(sys.argv) > 2 else source.with_name(source.stem + "_predictions.csv")
    data = pd.read_csv(source, sep=None, engine="python")  # detects comma / semicolon / tab
    missing = [c for c in card["features"] if c not in data.columns]
    if missing:
        print("The input file is missing columns the model needs:", ", ".join(missing))
        sys.exit(1)

    model = joblib.load(HERE / "model.joblib")
    features = data[card["features"]]
    result = data.copy()
    result["prediction"] = model.predict(features)
    if card["task"] == "classification" and hasattr(model, "predict_proba"):
        probabilities = model.predict_proba(features)
        classes = list(model.classes_)
        shown = classes[1:] if len(classes) == 2 else classes  # binary: probability of the positive class
        for cls in shown:
            result[f"probability_{cls}"] = probabilities[:, classes.index(cls)].round(4)
    result.to_csv(output, index=False, encoding="utf-8-sig")

    print(f"Scored {len(result):,} rows -> {output}")
    if card["task"] == "classification":
        print(result["prediction"].value_counts().to_string())
    else:
        print(result["prediction"].describe().round(3).to_string())


if __name__ == "__main__":
    main()
'''

TRAIN_HEADER = '''"""Rebuild the model from scratch on your own computer, e.g. on data you
can't upload to the app. This is the exact analysis code the assistant ran.

Usage (in Anaconda Prompt, with the ai-analyst environment active):
    python train_model.py {usage}

Each CSV must have the same columns as the matching table had in the app:
{columns}
The new model is saved as model.joblib next to this script (replacing the
exported one), so predict.py uses it afterwards. Files the code exports go
to an "outputs" folder.
"""
import sys
from pathlib import Path

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import seaborn as sns  # noqa: E402

HERE = Path(__file__).resolve().parent
REQUIRED = {required!r}

tables = {{}}
for arg in sys.argv[1:]:
    name, _, path = arg.partition("=")
    tables[name] = pd.read_csv(path, sep=None, engine="python")
missing = [n for n in REQUIRED if n not in tables]
if missing:
    print(__doc__)
    sys.exit("Missing data for: " + ", ".join(missing))
globals().update(tables)


def export_csv(data, filename="export.csv", index=False):
    (HERE / "outputs").mkdir(exist_ok=True)
    data.to_csv(HERE / "outputs" / Path(filename).name, index=index, encoding="utf-8-sig")
    print("Saved outputs/" + Path(filename).name)


def export_model(model, name="model", **details):
    joblib.dump(model, HERE / "model.joblib")
    print("Saved the re-trained model to model.joblib")


# ---------------- analysis code from the app ----------------
'''


def _safe_name(name: str) -> str:
    return re.sub(r"[^\w\-]+", "_", str(name)).strip("_")[:60] or "model"


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except TypeError:
        try:
            return float(value)
        except (TypeError, ValueError):
            return str(value)


def write_bundle(models_dir: Path, model, name, features, target, task, metrics, description,
                 code: str, table_columns: dict[str, list[str]]) -> dict:
    """Save `model` and its helper files. Returns a short summary for the chat."""
    import joblib
    import numpy
    import pandas
    import sklearn
    from sklearn.base import is_classifier

    if not hasattr(model, "predict"):
        raise TypeError("export_model() expects a fitted model or Pipeline (something with .predict()).")
    features = list(features) if features is not None else [str(c) for c in getattr(model, "feature_names_in_", [])]
    if not features:
        raise ValueError("export_model() needs the input columns: pass features=[...], or fit the model "
                         "on a pandas DataFrame so they can be read from it.")
    task = task or ("classification" if is_classifier(model) else "regression")

    stem = _safe_name(name)
    folder, n = models_dir / stem, 2
    while folder.exists():  # never overwrite a bundle an earlier answer linked to
        folder, n = models_dir / f"{stem}_{n}", n + 1
    folder.mkdir(parents=True)

    joblib.dump(model, folder / "model.joblib")
    card = {
        "name": folder.name,
        "description": description,
        "task": task,
        "target": target,
        "features": features,
        "classes": [_jsonable(c) for c in getattr(model, "classes_", [])],
        "metrics": {str(k): _jsonable(v) for k, v in (metrics or {}).items()},
        "model_type": type(model).__name__ if not hasattr(model, "steps") else
                      " -> ".join(type(step).__name__ for _, step in model.steps),
        "created": time.strftime("%Y-%m-%d %H:%M"),
        "versions": {"python": platform.python_version(), "scikit-learn": sklearn.__version__,
                     "pandas": pandas.__version__, "numpy": numpy.__version__, "joblib": joblib.__version__},
    }
    (folder / "model_card.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    (folder / "predict.py").write_text(PREDICT_SCRIPT, encoding="utf-8")

    # Tables the analysis code refers to by name are the data the training script needs.
    required = [t for t in table_columns if re.search(rf"\b{re.escape(t)}\b", code)] or ["df"]
    usage = " ".join(f"{t}=path/to/{t}.csv" for t in required)
    columns = "\n".join(f"  {t}: {', '.join(table_columns.get(t, []))}" for t in required)
    header = TRAIN_HEADER.format(usage=usage, columns=columns, required=required)
    (folder / "train_model.py").write_text(header + code.strip() + "\n", encoding="utf-8")

    metrics_text = "\n".join(f"  {k}: {v}" for k, v in card["metrics"].items()) or "  (not recorded)"
    readme = f"""MODEL: {folder.name}
{description}

Predicts:      {target or '(see description)'} ({task})
Model:         {card['model_type']}
Input columns: {', '.join(features)}
Test-set performance (measured in the app on data the model had not seen):
{metrics_text}
Created {card['created']} with scikit-learn {sklearn.__version__}.

FILES
  model.joblib     the trained model, including its data preparation steps
  model_card.json  the details above, in machine-readable form
  predict.py       scores new data on your computer
  train_model.py   rebuilds the model from scratch on your own data

HOW TO USE IT ON PRIVATE DATA (nothing is sent anywhere)
  1. Unzip this folder.
  2. Open Anaconda Prompt and run:
       conda activate ai-analyst
       cd "path\\to\\this\\folder"
       python predict.py your_data.csv
  3. Predictions are written to your_data_predictions.csv.
  Your file needs the input columns listed above, with the same kinds of values
  (e.g. the same category names) as the data the model was trained on.

TO RE-TRAIN ON YOUR OWN DATA
  python train_model.py {usage}

CAVEATS
  - A model only works as well as its training data resembles the new data.
    If customers, prices or definitions have changed, re-check its accuracy.
  - Open model.joblib only from sources you trust: loading it runs Python code.
"""
    (folder / "README.txt").write_text(readme, encoding="utf-8")
    return {"name": folder.name, "task": task, "target": target, "features": len(features),
            "metrics": card["metrics"]}
