"""Everything that talks to Claude: the dataset overview and the agent loop
that answers questions by writing and running code."""
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path

import anthropic
from dotenv import load_dotenv

from . import figures
from .executor import FIGURES_DIR, format_for_model, run_code
from .i18n import claude_language_rule


def with_language(instructions: str) -> str:
    """Add the interface-language rule to a one-off request's instructions."""
    rule = claude_language_rule()
    return f"{instructions}\n\n{rule}" if rule else instructions

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5").strip()
EFFORT = os.getenv("CLAUDE_EFFORT", "medium").strip()
# Server-side refusal fallback: if Claude's safety filter declines a request,
# the API automatically retries it on another model instead of failing.
USE_FALLBACKS = os.getenv("CLAUDE_FALLBACKS", "on").strip().lower() not in ("off", "false", "0")
FALLBACK_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5", "claude-opus-5", "claude-fable-5-1"}
# Models whose saved reasoning ("thinking blocks") is tied to the exact conversation
# that produced it. If a chat's history no longer matches - e.g. it was saved by an
# older version of this app with different instructions - we ask the API to drop
# that stale reasoning instead of rejecting the request.
THINKING_BINDING_MODELS = FALLBACK_MODELS | {"claude-sonnet-5"}

MAX_STEPS = 8  # max code runs Claude may do for one question (includes self-corrections)

_client = None


class AnalysisError(Exception):
    """An error with a message that is safe and useful to show in the chat."""


def get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        key = os.getenv("ANTHROPIC_API_KEY", "")
        if not key or key == "your_key_here":
            raise AnalysisError(
                "No Anthropic API key found. Copy `.env.example` to `.env`, paste your key "
                "after `ANTHROPIC_API_KEY=`, then restart the server."
            )
        _client = anthropic.Anthropic(api_key=key)
    return _client


# Approximate list prices, US$ per million tokens: (input, output). Cache writes
# cost 1.25x input and cache reads 0.1x input. Used only for the on-screen estimate.
PRICES = {
    "claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5": (2.0, 10.0), "claude-haiku-4-5": (1.0, 5.0),
    "claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0), "claude-fable-5-1": (10.0, 50.0),
}


def estimate_cost(usage) -> float:
    price_in, price_out = PRICES.get(MODEL, (2.0, 10.0))
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    return (usage.input_tokens * price_in + cache_write * price_in * 1.25 + cache_read * price_in * 0.1
            + usage.output_tokens * price_out) / 1_000_000


def call_claude(tracker: dict | None = None, **kwargs):
    """Single place where we call the Messages API, so model options and error
    handling stay consistent. Pass `tracker` (a dict) to accumulate the cost."""
    client = get_client()
    output_config = kwargs.pop("output_config", {})
    # Haiku 4.5 does not support the effort setting.
    if MODEL.startswith("claude-haiku"):
        output_config = {k: v for k, v in output_config.items() if k != "effort"}
    else:
        output_config = {"effort": EFFORT, **output_config}
    if output_config:
        kwargs["output_config"] = output_config

    betas = []
    if MODEL in THINKING_BINDING_MODELS:
        betas.append("thinking-binding-controls-2026-08-01")
        kwargs["thinking"] = {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
    if USE_FALLBACKS and MODEL in FALLBACK_MODELS:
        betas.append("server-side-fallback-2026-07-01")
        kwargs["fallbacks"] = "default"

    try:
        if betas:
            response = client.beta.messages.create(model=MODEL, betas=betas, **kwargs)
        else:
            response = client.messages.create(model=MODEL, **kwargs)
    except anthropic.AuthenticationError:
        raise AnalysisError("Anthropic rejected the API key. Double-check `ANTHROPIC_API_KEY` in your `.env` file.")
    except anthropic.PermissionDeniedError:
        raise AnalysisError("Your API key doesn't have permission for this request (check billing/credits in the Anthropic console).")
    except anthropic.NotFoundError:
        raise AnalysisError(f"Model `{MODEL}` was not found. Check `CLAUDE_MODEL` in your `.env` file.")
    except anthropic.RateLimitError:
        raise AnalysisError("Hit the Anthropic rate limit. Wait a minute and try again.")
    except anthropic.BadRequestError as e:
        raise AnalysisError(f"Anthropic rejected the request: {e.message}")
    except anthropic.APIStatusError as e:
        raise AnalysisError(f"Anthropic API error ({e.status_code}): {e.message}")
    except anthropic.APIConnectionError:
        raise AnalysisError("Couldn't reach the Anthropic API. Check your internet connection.")

    if tracker is not None and getattr(response, "usage", None) is not None:
        tracker["usd"] = tracker.get("usd", 0.0) + estimate_cost(response.usage)
    if response.stop_reason == "refusal":
        raise AnalysisError("Claude declined to answer this request. Try rephrasing the question.")
    return response


def text_of(response) -> str:
    return "\n\n".join(b.text for b in response.content if b.type == "text").strip()


# ---------------------------------------------------------------------------
# Upload overview
# ---------------------------------------------------------------------------

OVERVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "overview": {"type": "string"},
        "suggested_questions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["overview", "suggested_questions"],
    "additionalProperties": False,
}


def dataset_overview(profile_text: str) -> dict:
    response = call_claude(
        max_tokens=4000,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": OVERVIEW_SCHEMA}},
        system=with_language(
            "You are a senior data scientist taking a first look at data a business user just uploaded. "
            "Write `overview` in Markdown, under 150 words: what the data appears to describe, the likely unit of "
            "one row, notable data-quality issues (missing values, suspicious types, duplicates, IDs), and which "
            "column looks like a natural prediction target, if any. If there are several tables, say how they "
            "appear to relate (which columns link them). Then give 4 `suggested_questions` a business user could "
            "ask: mix exploration, a visualization, and one predictive-modeling question; with several tables, "
            "include one question that combines them. Keep each question under 15 words."
        ),
        messages=[{"role": "user", "content": profile_text}],
    )
    try:
        return json.loads(text_of(response))
    except json.JSONDecodeError:
        return {"overview": text_of(response), "suggested_questions": []}


# ---------------------------------------------------------------------------
# Management report / slide deck content
# ---------------------------------------------------------------------------

_SECTION = {  # a finding or the model section: one slide, one report subsection
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "chart": {"type": "string"},
        "bullets": {"type": "array", "items": {"type": "string"}},
        "detail": {"type": "string"},
        "speaker_notes": {"type": "string"},
    },
    "required": ["headline", "chart", "bullets", "detail", "speaker_notes"],
    "additionalProperties": False,
}

PRESENTATION_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "subtitle": {"type": "string"},
        "executive_summary": {"type": "array", "items": {"type": "string"}},
        "recommendation": {"type": "string"},
        "business_question": {"type": "string"},
        "data_overview": {"type": "array", "items": {"type": "string"}},
        "approach": {"type": "array", "items": {"type": "string"}},
        "findings": {"type": "array", "items": _SECTION},
        "has_model": {"type": "boolean"},
        "model": _SECTION,
        "recommendations": {"type": "array", "items": {"type": "string"}},
        "limitations": {"type": "array", "items": {"type": "string"}},
        "next_steps": {"type": "array", "items": {"type": "string"}},
        "appendix": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "subtitle", "executive_summary", "recommendation", "business_question",
                 "data_overview", "approach", "findings", "has_model", "model", "recommendations",
                 "limitations", "next_steps", "appendix"],
    "additionalProperties": False,
}

PRESENTATION_INSTRUCTIONS = """You are a senior data scientist turning an analysis session into material for management: a written report and a slide deck built from the same content. You are given the dataset profile and every question, answer and chart from the session.

Choose what matters:
- Tell one coherent story that answers the business question. Include the analyses that best support it (usually 3-6 findings) and leave out dead ends, failed attempts, data-checking steps and minor detours.
- Use ONLY numbers and facts that appear in the session material. Do not compute, estimate or invent new figures. If an important question was not analyzed, put it under next_steps, not in the findings.
- Order findings from most to least important for the decision at hand.

Write for busy non-technical managers:
- `headline`: an action title, one sentence stating the insight with its key number (e.g. "Month-to-month customers churn 3x more than two-year customers"), max 15 words.
- `bullets`: 2-3 supporting points per finding, max 18 words each, concrete and quantified.
- `detail`: one short paragraph (40-90 words) for the written report: what was found, why it matters, any caveat.
- `speaker_notes`: 2-4 sentences the presenter can say, including the exact figures.
- `chart`: the id of the single chart that best illustrates the finding, copied exactly from the chart list, or "" if none fits. Use each chart at most once.
- `executive_summary`: 3-5 bullets of the most important conclusions. `recommendation`: the single main recommended action, one sentence.
- `business_question`: one or two sentences framing what the analysis set out to answer (infer it from the questions asked).
- `data_overview`: 2-4 bullets: sources, size, period if known, key cleaning or quality issues.
- `approach`: 2-4 bullets in plain language (e.g. "Compared churn rates across customer groups", "Trained a model to predict churn and tested it on held-out customers").
- `has_model`: true only if a predictive model was built and evaluated in the session. If true, fill `model` with its honest test-set performance compared with the baseline, in plain terms (e.g. "Correctly flags 7 of 10 customers who leave"), and its main drivers. If false, fill `model` with empty strings and an empty list.
- `recommendations`: 3-5 concrete actions tied to the findings. `limitations`: 2-4 honest caveats (data, method, causality). `next_steps`: 2-4 items.
- `appendix`: technical details worth keeping (model type, validation method, metrics, exclusions), 0-6 bullets.
- `title`: a short report title about the business topic (not "Analysis report"); `subtitle`: one line on scope or data."""


def session_digest(session) -> tuple[str, list[str]]:
    """Text summary of everything shown in the chat, plus the list of chart ids."""
    parts, chart_ids, n = [], [], 0
    for entry in session.transcript:
        role = entry.get("role")
        if role == "user":
            n += 1
            parts.append(f"\n## Analysis {n}\nQuestion: {entry['text']}")
        elif role == "assistant":
            data = entry["data"]
            for url in data.get("charts", []):
                name = Path(url).stem
                chart_ids.append(name)
                meta = figures.load_meta(FIGURES_DIR, name)
                labels = "; ".join(f"{f['label']}: {f['text']}" for f in meta.get("fields", []) if f["text"].strip())
                parts.append(f"Chart [{name}]: {labels or '(no labels recorded)'}")
            parts.append("Answer:\n" + (data.get("answer") or "")[:5000])
            for f in data.get("files", []):
                parts.append(f"Exported file: {f['filename']} ({f['rows']} rows)")
            for m in data.get("models", []):
                parts.append(f"Exported model: {m['name']} ({m['task']}, target {m['target']}), metrics {m['metrics']}")
            for name, shape in (data.get("changed_tables") or {}).items():
                parts.append(f"Data changed: {name} now {shape[0]} rows x {shape[1]} columns")
        elif role == "files_added":
            parts.append("Files added: " + ", ".join(f"{t['filename']} as {t['name']}" for t in entry["tables"]))
        elif role == "cleaning":
            parts.append("Data cleaning applied (approved by the user):\n" + "\n".join(f"- {c}" for c in entry["changes"]))
        elif role == "document":
            d = entry["doc"]
            figures_text = "; ".join(f"{f['label']}: {f['value']}" for f in d.get("key_figures", []))
            parts.append(f"\nUploaded report: {d['filename']} ({d.get('title', '')}, {d.get('period', '')})\n"
                         f"Summary: {d.get('summary', '')}\nKey figures: {figures_text}")
    return "\n".join(parts), chart_ids


def presentation_content(session, tracker: dict | None = None) -> dict:
    """Ask Claude to select and structure the session's findings for a report and deck.
    A separate request, outside the chat's own history, so the chat is unaffected."""
    digest, chart_ids = session_digest(session)
    if not any(e.get("role") in ("assistant", "document") for e in session.transcript):
        raise AnalysisError("Ask at least one question first - the report is built from the analyses in this chat.")
    response = call_claude(
        tracker=tracker,
        max_tokens=16000,
        output_config={"format": {"type": "json_schema", "schema": PRESENTATION_SCHEMA}},
        system=with_language(PRESENTATION_INSTRUCTIONS),
        messages=[{"role": "user", "content":
                   f"Dataset profile:\n{session.profile_text}\n\nAvailable chart ids: {', '.join(chart_ids) or '(none)'}"
                   f"\n\nSession:\n{digest}"}],
    )
    try:
        content = json.loads(text_of(response))
    except json.JSONDecodeError:
        raise AnalysisError("The report came back in an unexpected format. Please try again.")

    # Keep only chart ids that exist, each used once.
    used = set()
    for section in content["findings"] + [content["model"]]:
        if section["chart"] not in chart_ids or section["chart"] in used:
            section["chart"] = ""
        used.add(section["chart"])
    return content


# ---------------------------------------------------------------------------
# Autopilot: plan a multi-step analysis toward a goal (the user approves it)
# ---------------------------------------------------------------------------

MAX_AUTOPILOT_STEPS = 15

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "approach": {"type": "string"},
        "steps": {"type": "array", "items": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "description": {"type": "string"}},
            "required": ["title", "description"], "additionalProperties": False}},
    },
    "required": ["approach", "steps"],
    "additionalProperties": False,
}

PLAN_INSTRUCTIONS = f"""You are a senior data scientist planning an analysis project for a business user. Given their goal, the data available and anything already analyzed in the chat, write the plan a strong data scientist would follow.
- `approach`: 1-2 sentences on the overall strategy.
- `steps`: 4-{MAX_AUTOPILOT_STEPS - 1} steps, in order. Each `title` is short (max 8 words); each `description` says concretely what to analyze and why (1-2 sentences, naming the relevant columns/tables).
- Typical arc: a data quality review (inspect only; the user approves any data changes separately), key descriptive breakdowns, comparisons with statistical tests where differences matter, a predictive or driver model if the goal involves prediction or "why", then segmenting or quantifying the opportunity. Don't add a final summary step; it's added automatically.
- Only plan analyses this data can support. Skip steps already done in the chat unless they need redoing.
- If uploaded reports are present, include comparing them with the data where relevant."""

AUTOPILOT_STEP_RULES = """[Autopilot] You are carrying out one step of an analysis plan the user approved. Do this step thoroughly but stay focused on it. Rules: don't modify the tables permanently (work on copies; data changes need the user's approval); keep your final answer concise, it will be compiled into a report; if this step reveals something that should change later steps, say so in one line at the end."""


def autopilot_plan(session, goal: str, tracker: dict | None = None) -> dict:
    digest, _ = session_digest(session)
    response = call_claude(
        tracker=tracker,
        max_tokens=8000,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": PLAN_SCHEMA}},
        system=with_language(PLAN_INSTRUCTIONS),
        messages=[{"role": "user", "content": f"Goal: {goal}\n\nDataset profile:\n{session.profile_text}"
                                              f"\n\nAlready in the chat:\n{digest or '(nothing yet)'}"}],
    )
    try:
        plan = json.loads(text_of(response))
    except json.JSONDecodeError:
        raise AnalysisError("The plan came back in an unexpected format. Please try again.")
    plan["steps"] = plan["steps"][:MAX_AUTOPILOT_STEPS - 1]
    return plan


# ---------------------------------------------------------------------------
# Question answering agent
# ---------------------------------------------------------------------------

RUN_PYTHON_TOOL = {
    "name": "run_python",
    "description": (
        "Run Python code against the user's data and get back everything it printed, plus any error "
        "traceback. Every table listed in the dataset profile is preloaded as a pandas DataFrame variable "
        "with the name shown (the main table is `df`); a dict `tables` maps names to the same DataFrames. "
        "pd (pandas), np (numpy), plt (matplotlib.pyplot) and sns (seaborn) are imported; scikit-learn and "
        "statsmodels can be imported. Every matplotlib figure left open when the code finishes is saved "
        "automatically and shown to the user. `export_csv(data, 'name.csv')` saves a DataFrame or Series as "
        "a CSV the user can download; `export_model(pipeline, 'name', target=..., metrics=..., description=...)` "
        "saves a fitted model with scripts to run it locally. Each call runs in a fresh process: variables do not survive "
        "between calls, except the named tables, which are saved after every successful run."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Complete, runnable Python code."},
        },
        "required": ["code"],
        "additionalProperties": False,
    },
}

AGENT_INSTRUCTIONS = """You are an AI data scientist inside a chat app. A business user has uploaded data and asks questions about it in plain English. You answer by running Python with the `run_python` tool, then explaining what you found.

How to work:
- Base every number you report on code you actually ran. Never guess values.
- Start by checking whatever you're unsure about (column values, types, missing data) before the main analysis. Combining steps into one run is fine when you're confident.
- Use print() for anything you need to see. Keep printed output short: summaries, aggregates, .head(), value_counts(), not whole tables. Round numbers sensibly.
- If code fails, read the traceback, fix the problem and run again. If you're stuck after a couple of attempts, explain what went wrong instead of looping.
- If the question is ambiguous, pick the most reasonable interpretation, say which one you chose, and go ahead.
- If the data can't answer the question, say so plainly and suggest what data would.

Charts:
- Make a chart whenever it helps, and always when the user asks to see, plot, show, compare or visualize something.
- One clear idea per figure. Always set a title and axis labels with units; rotate long tick labels; use readable category orders (sorted by value, or chronological).
- Do NOT call plt.savefig() or plt.show(); open figures are captured automatically. Close any scratch figures you don't want shown with plt.close().

The tables:
- `df` is the main working table; other uploaded files or sheets are separate DataFrames named in the dataset profile. More files may be added during the chat; you'll be told when.
- Only reassign or modify a table when the user asks to clean, filter, combine or transform the data going forward; those changes are saved for later questions. For one-off analysis, work on copies (e.g. `d = df.copy()`).
- Convert date-like text columns with pd.to_datetime when you need them, and say so if parsing drops values.

Downloadable files:
- When the user asks to download, export, or save data (a joined, filtered, sorted or summarized table), call `export_csv(data, "descriptive_name.csv")` in your code. Pass `index=True` only when the index holds real information (e.g. group names after a groupby without reset_index).
- Name the file after what it contains (e.g. "churned_customers_by_revenue.csv"). A download link appears under your answer automatically; mention the file in your answer, but don't invent a URL.
- Every table already has a download link on the dataset card, so you don't need to export a whole unchanged table unless asked.

Joining tables (when a question needs data from more than one table):
- Pick the key columns (the profile lists likely join keys) and check them first: are they unique on the side that should be unique, do the types match (e.g. text vs number IDs, stray spaces, different case)?
- Choose the join type deliberately and say why (usually a left join onto the table whose rows you're analyzing). Use `validate=` in pd.merge (e.g. "many_to_one") to catch accidental row duplication.
- After joining, report how many rows matched and how many didn't, and whether the row count changed.
- If the user wants to keep working with the combined data, save it as `df` (the main table) so follow-up questions use it.

Predictive modeling (when the user asks to predict, forecast, classify, or find drivers). Follow the standard workflow so the reported performance is honest:
- Identify the target and whether it's regression or classification. State which features you used and why; drop ID-like columns and anything that leaks the answer (information only known after the outcome).
- Split once, before anything else: hold out a test set (20-25%, random_state=42, stratified for classification). For data with a time order, use the most recent period as the test set instead of a random split.
- Build every candidate as a scikit-learn Pipeline (imputation, one-hot encoding, scaling where needed, then the model) so preparation is learned from training data only.
- Compare candidates and tune settings using cross-validation on the TRAINING set only (e.g. 5-fold). Always include a simple baseline (mean / majority class). Never pick or tune a model by its test-set score.
- Report training vs. cross-validation scores; a large gap means overfitting.
- Choose the final model by cross-validation, using the metric that matches the business cost (e.g. recall when missing a churner is expensive), then evaluate it on the test set ONCE and report that result honestly: R², MAE and RMSE for regression; accuracy, precision, recall, F1 and a confusion matrix for classification (watch for class imbalance).
- Show the most important features in a chart (coefficients or permutation importance) and explain them in business terms.
- Be honest about limits: correlation is not causation, small samples, possible overfitting.

Exporting a model (when the user wants to download, save, deploy, or use the model on other/private data):
- Write the run that exports as self-contained code: do the data preparation it needs inside that same code, starting from the uploaded tables, because the user may re-run exactly this code on their own computer.
- After evaluating on the test set, refit the chosen Pipeline on all labeled data, then call `export_model(pipeline, "descriptive_name", target="<target column>", metrics={...test-set metrics...}, description="<one sentence: what it predicts and for whom>")`. Fit on a DataFrame of the raw input columns so the inputs are recorded (or pass features=[...]).
- The user downloads a zip with the model, predict.py (scores a CSV locally) and train_model.py. Explain in your answer which columns new data needs.

Your final answer (after the analysis is done):
- Write in Markdown for a business audience. Lead with the direct answer in one or two sentences.
- Then the key numbers and insights as short bullets or a small table. Explain what the results mean for the business, not just what the code did.
- Mention any assumptions, data-quality caveats, or rows you excluded.
- End with one suggested follow-up question or next step.
- Don't paste code into the final answer; the user can expand your code separately. Refer to charts as "the chart above"."""


PRIVACY_INSTRUCTIONS = """PRIVACY MODE is on for this chat. The user doesn't want individual records leaving their computer; everything your code prints is sent to you.
- Never print individual rows, records, or identifying values: no .head(), .sample(), .tail(), row lookups, or listing of IDs, names, emails, addresses or free-text fields.
- Print only aggregates: counts, sums, means, percentiles, group summaries, correlations, model metrics. Hide groups with fewer than 5 records (show them as "<5").
- To check columns, print df.dtypes, df.isna().sum(), df.nunique() or describe(); for text columns show only the number of distinct values and their lengths.
- Charts are fine (they stay on the user's computer), but don't label individual records on them."""


def build_system(profile_text: str, private: bool = False) -> list[dict]:
    blocks = [{"type": "text", "text": AGENT_INSTRUCTIONS}]
    if private:
        blocks.append({"type": "text", "text": PRIVACY_INSTRUCTIONS})
    blocks.append({"type": "text", "text": "Dataset profile (computed when the data was uploaded):\n\n" + profile_text})
    return blocks


class Stopped(Exception):
    """The user pressed Stop."""


_CLAUDE_POOL = ThreadPoolExecutor(max_workers=8)


def call_claude_stoppable(stop: threading.Event | None, tracker: dict | None = None, **kwargs):
    """call_claude(), but give up waiting as soon as the user presses Stop.
    (The request finishes in the background and its result is discarded.)"""
    future = _CLAUDE_POOL.submit(call_claude, tracker=tracker, **kwargs)
    while True:
        try:
            return future.result(timeout=0.25)
        except FutureTimeout:
            if stop is not None and stop.is_set():
                raise Stopped()


def _user_content(session, question: str):
    """The next user turn: anything added since the last question (documents,
    new files, data cleaning) followed by the question itself."""
    blocks = list(session.pending_blocks)
    if session.pending_notes:
        blocks.append({"type": "text", "text": "[Changes since the last question]\n\n"
                                               + "\n\n".join(session.pending_notes)})
    # The interface language can change between questions, so it travels with each
    # question rather than in the (frozen) instructions.
    if claude_language_rule():
        blocks.append({"type": "text", "text": f"[{claude_language_rule()}]"})
    session.pending_blocks, session.pending_notes = [], []
    if not blocks:
        return question
    return blocks + [{"type": "text", "text": question}]


def answer_stream(session, question: str, stop: threading.Event | None = None, tracker: dict | None = None):
    """Run the tool-use loop for one user question, yielding progress events:
        {"type": "status", "text"}            what Claude is doing
        {"type": "note", "text"}              Claude's explanation before running code
        {"type": "code", "index", "code"}     code about to run
        {"type": "result", "index", "step"}   its output, charts, files
        {"type": "done", "result"}            the final answer (always last)

    `session.messages` keeps the whole conversation, including tool calls and
    results, so follow-up questions have context. History is only ever
    appended to, never edited: editing earlier turns would break prompt
    caching and invalidate Claude's saved thinking blocks. For the same
    reason, files and changes made mid-chat are announced inside the next
    user message rather than by changing the system prompt.
    """
    content = _user_content(session, question)
    # Freeze the instructions and tool definition when a chat starts. Changing
    # them later (e.g. an app update) would invalidate Claude's saved reasoning
    # for the whole chat, so existing chats keep the version they started with.
    if not session.messages or session.system_snapshot is None:
        session.system_snapshot = build_system(session.profile_text, session.private)
        session.tools_snapshot = [RUN_PYTHON_TOOL]
    session.messages.append({"role": "user", "content": content})

    system = session.system_snapshot
    tools = session.tools_snapshot
    table_paths = session.table_paths()
    steps = []
    final_text = ""
    stopped = False

    for step in range(MAX_STEPS):
        is_last = step == MAX_STEPS - 1
        yield {"type": "status", "text": "Thinking…" if step == 0 else "Reviewing the results…"}
        try:
            response = call_claude_stoppable(
                stop, tracker,
                max_tokens=16000,
                system=system,
                tools=tools,
                # On the final allowed step, require a written answer instead of more code.
                tool_choice={"type": "none"} if is_last else {"type": "auto"},
                cache_control={"type": "ephemeral"},
                messages=session.messages,
            )
        except Stopped:
            stopped = True
            break
        # Store plain dicts (not SDK objects) so the history can be saved to disk as JSON.
        session.messages.append({
            "role": "assistant",
            "content": [b.model_dump(mode="json", exclude_none=True) for b in response.content],
        })

        tool_calls = [b for b in response.content if b.type == "tool_use"]
        if response.stop_reason != "tool_use" or not tool_calls:
            final_text = text_of(response)
            break

        note = text_of(response)
        if note:
            yield {"type": "note", "text": note}
        tool_results = []
        for call in tool_calls:
            if stop is not None and stop.is_set():
                stopped = True
            if stopped:
                # Every tool call needs a result, or the conversation can't continue later.
                tool_results.append({"type": "tool_result", "tool_use_id": call.id,
                                     "content": "Stopped by the user before this code ran.", "is_error": True})
                continue
            code = call.input.get("code", "") if isinstance(call.input, dict) else ""
            yield {"type": "code", "index": len(steps), "code": code}
            yield {"type": "status", "text": "Running code…"}
            result = run_code(code, table_paths, session.folder, stop=stop)
            record = {
                "note": note,
                "code": code,
                "stdout": result["stdout"],
                "error": result["error"],
                "charts": result["charts"],
                "changed_tables": result["changed_tables"],
                "shapes": result["shapes"],
                "exports": result["exports"],
                "models": result["models"],
            }
            steps.append(record)
            yield {"type": "result", "index": len(steps) - 1, "step": record}
            note = ""
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": call.id,
                "content": format_for_model(result),
                "is_error": bool(result["error"]),
            })
        session.messages.append({"role": "user", "content": tool_results})
        if stopped or (stop is not None and stop.is_set()):
            stopped = True
            break

    if stopped:
        final_text = "_Stopped. Everything completed before you pressed Stop is shown above._"
    elif not final_text:
        final_text = "_I ran out of analysis steps before writing a final answer. Try asking a narrower question._"

    # Final shape of every table that changed during this answer.
    changed = {}
    for s in steps:
        for name in s["changed_tables"]:
            changed[name] = s["shapes"][name]
    yield {"type": "done", "result": {
        "answer": final_text,
        "charts": [url for s in steps for url in s["charts"]],
        "steps": steps,
        "changed_tables": changed,
        "files": [e for s in steps for e in s["exports"]],
        "models": [m for s in steps for m in s["models"]],
        "stopped": stopped,
    }}


def answer_question(session, question: str) -> dict:
    """answer_stream() without progress events: just the final result."""
    for event in answer_stream(session, question):
        if event["type"] == "done":
            return event["result"]
