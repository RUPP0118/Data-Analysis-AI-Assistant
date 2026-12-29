"""FastAPI server: serves the chat page and the upload / chat / history APIs.

Run from the project folder with:
    uvicorn app.main:app --reload
then open http://localhost:8000
"""
import io
import json
import os
import re
import shutil
import threading
import time
import traceback
import unicodedata
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import analyzer, datasets, documents, figures, presentation, quality, report, team
from .analyzer import AnalysisError
from .datasets import DatasetError
from .executor import CHARTS_DIR, FIGURES_DIR
from .i18n import LANG, set_language, tr
from .team import TeamError

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "static"
SESSIONS_DIR = Path(os.getenv("SESSIONS_DIR", ROOT / "data" / "sessions"))
# Per-laptop settings (team folder, your name) and unpacked copies of teammates' chats.
SETTINGS = team.Settings(SESSIONS_DIR.parent / "settings.json")
TEAM_CACHE = SESSIONS_DIR.parent / "team_cache"
FIGURES_DIR.mkdir(parents=True, exist_ok=True)
# matplotlib isn't thread-safe and FastAPI runs requests on a thread pool.
FIGURE_LOCK = threading.Lock()
MAX_UPLOAD_MB = 200
MAX_FILES_PER_UPLOAD = 10
DATA_SUFFIXES = (".csv", ".tsv", ".txt", ".xlsx", ".xls", ".json", ".jsonl", ".ndjson", ".xml")

(STATIC_DIR / "charts").mkdir(parents=True, exist_ok=True)
SESSIONS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="AI Data Scientist")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8000", "http://127.0.0.1:8000"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def no_stale_frontend(request, call_next):
    """Make the browser re-check the page's HTML/CSS/JS on every load, so code
    updates show up on a normal refresh instead of an old cached copy running.
    Also records the page's interface language for this request (see i18n.py)."""
    set_language(request.headers.get("x-language"))
    response = await call_next(request)
    path = request.url.path
    # Charts too: relabeling redraws a chart under the same file name.
    if path == "/" or path.endswith((".js", ".css", ".html")) or path.startswith("/static/charts/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def slugify(text: str, fallback: str) -> str:
    """Make a safe, readable ASCII file name from a title (download headers must be ASCII)."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"\s+", "_", re.sub(r"[^A-Za-z0-9\- ]+", "", ascii_text).strip())[:80]
    return slug or fallback


# ---------------------------------------------------------------------------
# Chat sessions, saved to data/sessions/<id>/session.json
# ---------------------------------------------------------------------------

@dataclass
class Session:
    id: str
    tables: list            # [{name, filename, sheet, note, profile, text, added_later}]
    profile_text: str       # dataset description in Claude's system prompt
    dataset: dict           # overview, suggested_questions, overview_error, join_hints
    title: str = ""
    title_locked: bool = False  # True once the user renames the chat
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    messages: list = field(default_factory=list)       # Claude's conversation memory
    transcript: list = field(default_factory=list)     # what the user saw, for replaying the chat
    pending_notes: list = field(default_factory=list)  # file additions to tell Claude about next turn
    system_snapshot: list | None = None  # instructions frozen when the chat started (see analyzer)
    tools_snapshot: list | None = None
    private: bool = False  # privacy mode: no sample values/rows shared with Claude; set at creation
    shared_at: float | None = None  # when this chat was last shared with the team (None = not shared)
    shared_with_data: bool = False
    pending_blocks: list = field(default_factory=list)  # uploaded documents to hand Claude next turn
    cleaning_log: list = field(default_factory=list)    # data quality fixes the user approved
    documents: list = field(default_factory=list)       # uploaded reports (Word/PDF) and their summaries
    group: str = ""  # sidebar folder this chat is filed in ("" = Unfiled); `folder` is its data directory

    # Teammates' chats are opened read-only from the team cache; these are set on
    # those Session objects only and never saved (save() skips "_" attributes).
    _data_dir: Path | None = None
    _team: dict | None = None

    @property
    def read_only(self) -> bool:
        return self._team is not None

    @property
    def folder(self) -> Path:
        return self._data_dir if self._data_dir is not None else SESSIONS_DIR / self.id

    @property
    def exports_dir(self) -> Path:
        return self.folder / "exports"

    def table_path(self, name: str) -> Path:
        return self.folder / f"{name}.pkl"

    def original_path(self, name: str) -> Path:
        return self.folder / f"{name}.original.pkl"

    def table_paths(self) -> dict[str, Path]:
        return {t["name"]: self.table_path(t["name"]) for t in self.tables}

    def filenames(self) -> list[str]:
        return list(dict.fromkeys([t["filename"] for t in self.tables] + [d["filename"] for d in self.documents]))

    def state(self) -> dict:
        """Everything that gets saved to session.json."""
        return {k: v for k, v in self.__dict__.items() if not k.startswith("_")}

    def save(self, touch: bool = True):
        """Write session.json. touch=False keeps the "last used" time (e.g. when just filing it in a folder)."""
        if self.read_only:
            raise HTTPException(status_code=403, detail="This is a teammate's shared chat, so it's read-only.")
        if touch:
            self.updated = time.time()
        tmp = self.folder / "session.json.tmp"
        tmp.write_text(json.dumps(self.state()), encoding="utf-8")
        tmp.replace(self.folder / "session.json")  # atomic: never leaves a half-written file

    def summary(self) -> dict:
        questions = " ".join(e["text"] for e in self.transcript if e.get("role") == "user")
        return {
            "id": self.id,
            "title": self.title or " + ".join(self.filenames()),
            "filenames": self.filenames(),
            "updated": self.updated,
            "search_text": questions[:4000],
            "private": self.private,
            "shared": self.shared_at is not None,
            "folder": self.group,
        }

    def dataset_view(self) -> dict:
        """What the page needs to draw the dataset card (no Claude-only text)."""
        return {
            **self.dataset,
            "tables": [table_view(t) for t in self.tables if not t.get("added_later")],
            "all_tables": [table_view(t) for t in self.tables],
        }


def table_view(t: dict) -> dict:
    return {k: t.get(k) for k in ("name", "filename", "sheet", "note", "profile", "from_document")}


def migrate_legacy(data: dict, folder: Path) -> dict:
    """Convert a chat saved by the single-file version of the app."""
    upload = data.pop("upload")
    data.pop("filename", None)
    data["tables"] = [{
        "name": "df", "filename": upload["filename"], "sheet": None, "note": upload.get("note"),
        "profile": upload["profile"], "text": data["profile_text"], "added_later": False,
    }]
    data["dataset"] = {
        "overview": upload.get("overview"),
        "suggested_questions": upload.get("suggested_questions", []),
        "overview_error": upload.get("overview_error"),
        "join_hints": [],
    }
    if (folder / "original.pkl").exists():
        (folder / "original.pkl").replace(folder / "df.original.pkl")
    return data


SESSION_FIELDS = set(Session.__dataclass_fields__) - {"_data_dir", "_team"}


def session_from_state(data: dict) -> Session:
    # Ignore keys this version doesn't know (e.g. a chat shared from a newer version).
    return Session(**{k: v for k, v in data.items() if k in SESSION_FIELDS})


def load_sessions() -> dict[str, Session]:
    sessions = {}
    for path in SESSIONS_DIR.glob("*/session.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if "tables" not in data:
                data = migrate_legacy(data, path.parent)
            session = session_from_state(data)
            sessions[session.id] = session
        except Exception as e:  # a corrupt file shouldn't stop the server from starting
            print(f"Skipping unreadable chat {path.parent.name}: {e}")
    return sessions


SESSIONS: dict[str, Session] = load_sessions()
TEAM_SESSIONS: dict[str, Session] = {}  # teammates' chats opened in this run (read-only)


def get_session(session_id: str, write: bool = False) -> Session:
    """Find a chat. `write=True` for anything that changes it, which a teammate's
    shared (read-only) chat refuses with a clear message."""
    session = SESSIONS.get(session_id) or TEAM_SESSIONS.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="That chat no longer exists. Start a new chat by uploading a file.")
    if write and session.read_only:
        raise HTTPException(status_code=403, detail="This is a teammate's shared chat, so it's read-only. "
                                                    "Use \"Make my own copy\" to continue the analysis.")
    return session


def short_title(question: str, limit: int = 60) -> str:
    question = " ".join(question.split())
    return question if len(question) <= limit else question[: limit - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# Turning uploaded files into tables
# ---------------------------------------------------------------------------

def ingest_files(files: list[UploadFile], folder: Path, existing: list[dict],
                 private: bool = False) -> tuple[list[dict], list[dict]]:
    """Save and load uploaded files into `folder`: data files become tables;
    reports (PDF/Word) are summarized and their tables extracted.

    The very first table of a chat is named `df`; the rest are named after
    their file (and sheet). Returns (new tables, new documents). Raises
    DatasetError, after removing anything it wrote, if any file can't be used -
    so a bad file never half-adds a batch.
    """
    if not files:
        raise DatasetError("No files were uploaded.")
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise DatasetError(f"Please upload at most {MAX_FILES_PER_UPLOAD} files at a time.")

    taken = {t["name"] for t in existing}
    written, new_tables, new_docs, doc_files = [], [], [], []

    def add_table(df, filename, base_name, sheet, note, from_document=False):
        name = "df" if not taken else datasets.make_table_name(base_name, taken)
        taken.add(name)
        for path in (folder / f"{name}.pkl", folder / f"{name}.original.pkl"):
            df.to_pickle(path)
            written.append(path)
        table = {"name": name, "filename": filename, "sheet": sheet, "note": note, "added_later": bool(existing),
                 "from_document": from_document}
        table["profile"] = datasets.profile_dataframe(df)
        table["text"] = datasets.profile_as_text(df, table["profile"], table, private)
        new_tables.append(table)
        return name

    try:
        for file in files:
            filename = file.filename or "upload"
            suffix = Path(filename).suffix.lower()
            if suffix not in DATA_SUFFIXES + documents.DOC_SUFFIXES:
                raise DatasetError(f"{filename}: unsupported file type. Upload data ({', '.join(DATA_SUFFIXES)}) "
                                   f"or reports ({', '.join(documents.DOC_SUFFIXES)}).")
            sub = "docs" if suffix in documents.DOC_SUFFIXES else "uploads"
            (folder / sub).mkdir(parents=True, exist_ok=True)
            raw_path = folder / sub / f"{uuid.uuid4().hex[:8]}{suffix}"
            with raw_path.open("wb") as out:
                shutil.copyfileobj(file.file, out)
            written.append(raw_path)
            if raw_path.stat().st_size > MAX_UPLOAD_MB * 1024 * 1024:
                raise DatasetError(f"{filename} is larger than {MAX_UPLOAD_MB} MB.")
            if sub == "docs":
                doc_files.append((raw_path, filename))  # after the data files, so a data file becomes `df`
                continue

            try:
                entries = datasets.load_file(raw_path, filename)
            except DatasetError:
                raise
            except Exception as e:
                raise DatasetError(f"Couldn't read {filename}: {e}")
            for entry in entries:
                add_table(entry["df"], filename, entry["base_name"], entry["sheet"], entry["note"])

        for raw_path, filename in doc_files:
            prepared = documents.prepare(raw_path, filename)
            try:
                summary, tables = documents.summarize(prepared, filename, analyzer.call_claude)
            except AnalysisError as e:
                raise DatasetError(f"Couldn't summarize {filename}: {e}")
            names = [add_table(frame, filename, f"{Path(filename).stem}_{title}", None,
                               tr("Table from {file}: {title}", file=filename, title=title), from_document=True)
                     for title, frame in tables]
            new_docs.append({"filename": filename, "kind": prepared["kind"], "pages": prepared["pages"],
                             **summary, "tables": names, "block": prepared["block"]})
    except Exception:
        for path in written:
            path.unlink(missing_ok=True)
        raise
    return new_tables, new_docs


def doc_view(doc: dict) -> dict:
    """A document's summary without the (possibly large) content sent to Claude."""
    return {k: v for k, v in doc.items() if k != "block"}


def compute_join_hints(session_folder: Path, tables: list[dict]) -> list[dict]:
    if len(tables) < 2:
        return []
    frames = {t["name"]: pd.read_pickle(session_folder / f"{t['name']}.pkl") for t in tables}
    return datasets.join_key_hints(frames)


def compose_profile(tables: list[dict], hints: list[dict], docs: list[dict] = ()) -> str:
    parts = []
    if docs:
        parts.append("Uploaded reports (their full content is given in the conversation): "
                     + "; ".join(f"{d['filename']} - {d.get('title', '')}" for d in docs))
    if not tables:
        parts.append("No data tables are loaded yet.")
    if len(tables) > 1:
        listing = ", ".join(f"`{t['name']}` ({datasets.describe_source(t)})" for t in tables)
        parts.append(f"{len(tables)} tables are loaded: {listing}. The main table is `df`.")
    parts += [t["text"] for t in tables]
    if hints:
        parts.append("Likely join keys (same-named columns with overlapping values):\n"
                     + "\n".join("- " + datasets.hint_as_text(h) for h in hints))
    return "\n\n".join(parts)


def run_overview(profile_text: str) -> dict:
    """The AI overview is a bonus: if it fails (e.g. no API key yet), still show the profile."""
    try:
        result = analyzer.dataset_overview(profile_text)
        return {"overview": result.get("overview"),
                "suggested_questions": result.get("suggested_questions", [])[:6],
                "overview_error": None}
    except AnalysisError as e:
        return {"overview": None, "suggested_questions": [], "overview_error": str(e)}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    key = os.getenv("ANTHROPIC_API_KEY", "")
    return {"model": analyzer.MODEL, "api_key_configured": bool(key) and key != "your_key_here"}


@app.post("/upload")
def upload(files: list[UploadFile] = File(...), private: bool = Form(False),
           group: str = Form("", alias="folder")):
    """Start a new chat with one or more files."""
    session_id = uuid.uuid4().hex
    folder = SESSIONS_DIR / session_id
    folder.mkdir(parents=True)
    try:
        tables, docs = ingest_files(files, folder, existing=[], private=private)
    except DatasetError as e:
        shutil.rmtree(folder, ignore_errors=True)
        return JSONResponse({"error": str(e)}, status_code=400)

    hints = compute_join_hints(folder, tables)
    profile_text = compose_profile(tables, hints, docs)
    if tables:
        dataset = {**run_overview(profile_text), "join_hints": hints}
    else:  # only reports were uploaded: their summaries take the place of the overview
        dataset = {"overview": None, "suggested_questions": [], "overview_error": None, "join_hints": []}
    session = Session(id=session_id, tables=tables, profile_text=profile_text, dataset=dataset, private=private,
                      documents=docs, pending_blocks=[d["block"] for d in docs],
                      transcript=[{"role": "document", "doc": doc_view(d)} for d in docs])
    if docs and not tables:
        session.title = docs[0].get("title", "")[:60]
    session.group = ensure_folder(group)  # file the new chat in the folder the user had open
    SESSIONS[session_id] = session
    session.save()
    return {"session_id": session_id, "dataset": session.dataset_view(), "private": private,
            "documents": [doc_view(d) for d in docs]}


@app.post("/sessions/{session_id}/files")
def add_files(session_id: str, files: list[UploadFile] = File(...)):
    """Add more files to an existing chat, e.g. to join them with what's there."""
    session = get_session(session_id, write=True)
    try:
        new_tables, new_docs = ingest_files(files, session.folder, existing=session.tables, private=session.private)
    except DatasetError as e:
        return JSONResponse({"error": str(e)}, status_code=400)

    session.documents += new_docs
    session.pending_blocks += [d["block"] for d in new_docs]
    doc_entries = [{"role": "document", "doc": doc_view(d)} for d in new_docs]
    if not new_tables:
        session.transcript += doc_entries
        if not session.messages:
            session.profile_text = compose_profile(session.tables, session.dataset.get("join_hints", []),
                                                   session.documents)
        session.save()
        return {"dataset": session.dataset_view(), "added": None, "documents": [e["doc"] for e in doc_entries]}

    session.tables += new_tables
    hints = compute_join_hints(session.folder, session.tables)
    new_names = {t["name"] for t in new_tables}
    new_hints = [h for h in hints if h["left"] in new_names or h["right"] in new_names]
    session.dataset["join_hints"] = hints

    if session.messages:
        # Mid-conversation: tell Claude in the next user turn (history stays append-only).
        added = ", ".join(f"`{t['name']}` ({datasets.describe_source(t)})" for t in new_tables)
        everything = ", ".join(f"`{t['name']}`" for t in session.tables)
        parts = [f"New tables: {added}. All tables now available: {everything}."]
        parts += [t["text"] for t in new_tables]
        if new_hints:
            parts.append("Likely join keys:\n" + "\n".join("- " + datasets.hint_as_text(h) for h in new_hints))
        session.pending_notes.append("\n\n".join(parts))
    else:
        session.profile_text = compose_profile(session.tables, hints, session.documents)

    # Tables pulled out of reports are listed on each report's own card.
    doc_tables = {name for d in new_docs for name in d["tables"]}
    data_tables = [t for t in new_tables if t["name"] not in doc_tables]
    entry = None
    if data_tables:
        entry = {"role": "files_added", "tables": [table_view(t) for t in data_tables], "join_hints": new_hints}
        session.transcript.append(entry)
    session.transcript += doc_entries
    session.save()
    return {"dataset": session.dataset_view(), "added": entry, "documents": [e["doc"] for e in doc_entries]}


class ChatRequest(BaseModel):
    session_id: str
    message: str


# One Stop switch per chat while an answer or autopilot run is in progress.
RUNNING: dict[str, threading.Event] = {}


def ndjson(event: dict) -> str:
    return json.dumps(event) + "\n"


def run_question(session, question: str, stop: threading.Event, tracker: dict | None = None,
                 transcript_text: str | None = None, autopilot: bool = False):
    """Answer one question, yielding progress events (newline-delimited JSON) and
    saving the question and answer to the chat."""
    entry = {"role": "user", "text": transcript_text or question}
    if autopilot:
        entry["autopilot"] = True
    session.transcript.append(entry)
    if not session.title and not session.title_locked:
        session.title = short_title(transcript_text or question)
    for event in analyzer.answer_stream(session, question, stop, tracker):
        if event["type"] == "done":
            session.transcript.append({"role": "assistant", "data": event["result"]})
            session.save()
        yield event


def streaming(session, events):
    """Wrap a chat's event generator: one run at a time, errors reported as events,
    and the Stop switch cleaned up however the run ends."""
    if session.id in RUNNING:
        return JSONResponse({"error": "This chat is already working on something. Wait for it or press Stop."},
                            status_code=409)
    stop = RUNNING[session.id] = threading.Event()
    language = LANG.get()  # the stream runs later, on another thread: carry the language along

    def body():
        set_language(language)
        try:
            for event in events(stop):
                yield ndjson(event)
        except AnalysisError as e:
            session.transcript.append({"role": "error", "text": str(e)})
            session.save()
            yield ndjson({"type": "error", "error": str(e)})
        except GeneratorExit:  # the browser went away mid-run
            stop.set()
            raise
        except Exception as e:  # a bug: show it instead of silently ending the stream
            traceback.print_exc()
            message = f"Something went wrong ({type(e).__name__}: {e}). Results so far are saved."
            session.transcript.append({"role": "error", "text": message})
            session.save()
            yield ndjson({"type": "error", "error": message})
        finally:
            RUNNING.pop(session.id, None)

    return StreamingResponse(body(), media_type="application/x-ndjson")


@app.post("/chat/stream")
def chat_stream(req: ChatRequest):
    """Answer a question, streaming each step (code, output, charts) as it happens."""
    session = get_session(req.session_id, write=True)
    question = req.message.strip()
    if not question:
        return JSONResponse({"error": "Please type a question."}, status_code=400)
    return streaming(session, lambda stop: run_question(session, question, stop))


class PlanRequest(BaseModel):
    goal: str


@app.post("/sessions/{session_id}/autopilot/plan")
def autopilot_plan(session_id: str, req: PlanRequest):
    """Draft an analysis plan for a goal. Nothing runs until the user approves it."""
    session = get_session(session_id, write=True)
    goal = req.goal.strip()
    if not goal:
        return JSONResponse({"error": "Describe the goal first."}, status_code=400)
    tracker = {"usd": 0.0}
    try:
        plan = analyzer.autopilot_plan(session, goal, tracker)
    except AnalysisError as e:
        return JSONResponse({"error": str(e)}, status_code=502)
    return {**plan, "usd": tracker["usd"], "max_steps": analyzer.MAX_AUTOPILOT_STEPS - 1}


class PlanStep(BaseModel):
    title: str
    description: str = ""


class RunRequest(BaseModel):
    goal: str
    steps: list[PlanStep]


def autopilot_events(session, goal: str, steps: list[dict], stop: threading.Event):
    """Run each approved step as a chat turn, then a wrap-up, then the report & slides."""
    tracker = {"usd": 0.0}
    total = len(steps) + 1  # + the wrap-up
    plan_text = "\n".join(f"{i + 1}. {s['title']}: {s['description']}" for i, s in enumerate(steps))
    session.transcript.append({"role": "autopilot", "goal": goal, "steps": steps})
    if not session.title and not session.title_locked:
        session.title = short_title(f"Autopilot: {goal}")
    session.save()
    yield {"type": "autopilot_start", "goal": goal, "steps": steps, "total": total}

    work = [(s["title"], s["description"]) for s in steps]
    work.append((tr("Wrap-up: conclusions and recommendations"),
                 tr("Pull together the findings from all previous steps into clear conclusions for the goal, "
                    "with the evidence for each, concrete recommendations, and the main caveats. "
                    "Run code only if a key number needs confirming.")))
    for i, (title, description) in enumerate(work):
        if stop.is_set():
            break
        heading = tr("Autopilot step {i} of {n}: {title}", i=i + 1, n=total, title=title)
        yield {"type": "step_start", "index": i, "total": total, "heading": heading, "description": description}
        question = (f"{analyzer.AUTOPILOT_STEP_RULES}\n\nGoal: {goal}\nApproved plan:\n{plan_text}\n\n"
                    f"Now do step {i + 1} of {total}: {title}. {description}")
        for event in run_question(session, question, stop, tracker, transcript_text=f"{heading}. {description}",
                                  autopilot=True):
            if event["type"] == "done":
                yield {"type": "step_done", "index": i, "result": event["result"]}
            else:
                yield event
            if event["type"] in ("result", "done"):
                yield {"type": "cost", "usd": tracker["usd"]}

    if not stop.is_set():
        yield {"type": "status", "text": "Writing the report & slides…"}
        content = analyzer.presentation_content(session, tracker)
        entry = {"role": "report", "id": uuid.uuid4().hex[:10], "created": time.time(), "content": content}
        session.transcript.append(entry)
        session.save()
        yield {"type": "report", "entry": entry}
    yield {"type": "autopilot_done", "usd": tracker["usd"], "stopped": stop.is_set()}


@app.post("/sessions/{session_id}/autopilot/run")
def autopilot_run(session_id: str, req: RunRequest):
    """Run an approved plan, streaming progress. Stop works throughout."""
    session = get_session(session_id, write=True)
    steps = [{"title": s.title.strip(), "description": s.description.strip()} for s in req.steps if s.title.strip()]
    if not steps:
        return JSONResponse({"error": "The plan has no steps."}, status_code=400)
    steps = steps[:analyzer.MAX_AUTOPILOT_STEPS - 1]
    return streaming(session, lambda stop: autopilot_events(session, req.goal.strip(), steps, stop))


@app.post("/sessions/{session_id}/stop")
def stop_run(session_id: str):
    """The Stop button: ends the current answer or autopilot run after the current moment."""
    stop = RUNNING.get(session_id)
    if stop is not None:
        stop.set()
    return {"stopping": stop is not None}


# ---------------------------------------------------------------------------
# Data quality check (see quality.py): review first, change only what's approved
# ---------------------------------------------------------------------------

def load_frames(session) -> dict[str, pd.DataFrame]:
    return {t["name"]: pd.read_pickle(session.table_path(t["name"])) for t in session.tables}


@app.get("/sessions/{session_id}/quality")
def check_quality(session_id: str):
    """List data quality issues in the chat's current tables, with possible fixes."""
    session = get_session(session_id, write=True)
    if not session.tables:
        return JSONResponse({"error": "This chat has no data tables to check."}, status_code=400)
    return {"issues": quality.find_issues(load_frames(session))}


class QualityChoices(BaseModel):
    choices: dict[str, dict]


@app.post("/sessions/{session_id}/quality/apply")
def apply_quality(session_id: str, req: QualityChoices):
    """Apply the fixes the user chose, log them, and tell Claude about them."""
    session = get_session(session_id, write=True)
    if session.id in RUNNING:
        return JSONResponse({"error": "Wait for the current analysis to finish first."}, status_code=409)
    frames = load_frames(session)
    try:
        changed, log = quality.apply_fixes(frames, quality.find_issues(frames), req.choices)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    if not log:
        return JSONResponse({"error": "No changes were selected."}, status_code=400)

    for name, df in changed.items():
        df.to_pickle(session.table_path(name))
        table = next(t for t in session.tables if t["name"] == name)
        table["profile"] = datasets.profile_dataframe(df)
        table["text"] = datasets.profile_as_text(df, table["profile"], table, session.private)
    shapes = {name: list(df.shape) for name, df in changed.items()}
    session.cleaning_log += log
    session.transcript.append({"role": "cleaning", "changes": log, "shapes": shapes})
    session.dataset["join_hints"] = compute_join_hints(session.folder, session.tables)
    if session.messages:
        # Mid-conversation: tell Claude in the next user turn (history stays append-only).
        dtypes = "\n".join(f"- {name}: " + ", ".join(f"{c} ({t})" for c, t in df.dtypes.astype(str).items())
                           for name, df in changed.items())
        session.pending_notes.append("The user reviewed data quality and applied these fixes (already saved "
                                     "in the tables):\n" + "\n".join(f"- {line}" for line in log)
                                     + f"\nCurrent columns and types:\n{dtypes}")
    else:
        session.profile_text = compose_profile(session.tables, session.dataset["join_hints"], session.documents)
    session.save()
    return {"changes": log, "shapes": shapes, "dataset": session.dataset_view()}


@app.get("/sessions")
def list_sessions():
    """Saved chats, most recently used first."""
    return sorted((s.summary() for s in SESSIONS.values()), key=lambda s: s["updated"], reverse=True)


@app.get("/sessions/{session_id}")
def open_session(session_id: str):
    session = get_session(session_id)
    return {**session.summary(), "dataset": session.dataset_view(), "transcript": session.transcript,
            "team": session._team}


class RenameRequest(BaseModel):
    title: str


@app.patch("/sessions/{session_id}")
def rename_session(session_id: str, req: RenameRequest):
    """Rename a chat. An empty name goes back to the automatic title."""
    session = get_session(session_id, write=True)
    title = " ".join(req.title.split())[:100]
    session.title = title
    session.title_locked = bool(title)
    if not title:
        first_question = next((e["text"] for e in session.transcript if e.get("role") == "user"), "")
        session.title = short_title(first_question) if first_question else ""
    session.save()
    return session.summary()


def remove_session(session):
    """Delete a chat with its data folder and charts."""
    for entry in session.transcript:
        for chart_url in (entry.get("data") or {}).get("charts", []):
            figures.delete_chart(CHARTS_DIR, FIGURES_DIR, Path(chart_url).stem)
    shutil.rmtree(session.folder, ignore_errors=True)
    del SESSIONS[session.id]


@app.delete("/sessions/{session_id}")
def delete_session(session_id: str):
    remove_session(get_session(session_id, write=True))
    return {"ok": True}


# ---------------------------------------------------------------------------
# Folders for organizing saved chats (one level; per laptop, in data/folders.json)
# ---------------------------------------------------------------------------

FOLDERS_FILE = SESSIONS_DIR.parent / "folders.json"


def load_folders() -> list[str]:
    try:
        names = json.loads(FOLDERS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        names = []
    # Include folders that chats refer to, in case the list was lost.
    for s in SESSIONS.values():
        if s.group and s.group not in names:
            names.append(s.group)
    return names


def save_folders(names: list[str]):
    FOLDERS_FILE.write_text(json.dumps(names, ensure_ascii=False), encoding="utf-8")


def clean_folder_name(name: str) -> str:
    return " ".join((name or "").split())[:60]


def ensure_folder(name: str) -> str:
    """Return the folder's canonical name, creating it if needed ("" = Unfiled)."""
    name = clean_folder_name(name)
    if not name:
        return ""
    folders = load_folders()
    existing = next((f for f in folders if f.lower() == name.lower()), None)
    if existing:
        return existing
    save_folders(folders + [name])
    return name


@app.get("/folders")
def list_folders():
    return load_folders()


class FolderRequest(BaseModel):
    name: str


@app.post("/folders")
def create_folder(req: FolderRequest):
    name = clean_folder_name(req.name)
    if not name:
        return JSONResponse({"error": "Type a folder name."}, status_code=400)
    return {"name": ensure_folder(name), "folders": load_folders()}


class RenameFolderRequest(BaseModel):
    old: str
    new: str


@app.post("/folders/rename")
def rename_folder(req: RenameFolderRequest):
    new = clean_folder_name(req.new)
    folders = load_folders()
    if req.old not in folders:
        return JSONResponse({"error": "That folder no longer exists."}, status_code=404)
    if not new:
        return JSONResponse({"error": "Type a folder name."}, status_code=400)
    if any(f.lower() == new.lower() and f != req.old for f in folders):
        return JSONResponse({"error": f"There's already a folder called \"{new}\"."}, status_code=400)
    save_folders([new if f == req.old else f for f in folders])
    for s in SESSIONS.values():
        if s.group == req.old:
            s.group = new
            s.save(touch=False)
    return {"folders": load_folders()}


@app.post("/folders/delete")
def delete_folder(req: FolderRequest):
    """Remove a folder; its chats move to Unfiled (nothing is deleted)."""
    moved = 0
    for s in SESSIONS.values():
        if s.group == req.name:
            s.group = ""
            s.save(touch=False)
            moved += 1
    save_folders([f for f in load_folders() if f != req.name])
    return {"moved": moved, "folders": load_folders()}


class MoveRequest(BaseModel):
    ids: list[str]
    folder: str = ""


@app.post("/sessions/move")
def move_sessions(req: MoveRequest):
    """File chats in a folder ("" = Unfiled). The folder is created if it's new."""
    folder = ensure_folder(req.folder)
    for session_id in req.ids:
        session = SESSIONS.get(session_id)
        if session is not None and session.group != folder:
            session.group = folder
            session.save(touch=False)
    return {"folder": folder, "folders": load_folders()}


class DeleteRequest(BaseModel):
    ids: list[str]


@app.post("/sessions/delete")
def delete_sessions(req: DeleteRequest):
    """Delete several chats at once. Chats with an analysis still running are skipped."""
    deleted, skipped = [], []
    for session_id in dict.fromkeys(req.ids):
        session = SESSIONS.get(session_id)
        if session is None:
            continue
        if session_id in RUNNING:
            skipped.append({"id": session_id, "reason": f"\"{session.summary()['title']}\" is still running and was not deleted."})
            continue
        remove_session(session)
        deleted.append(session_id)
    return {"deleted": deleted, "skipped": skipped}


class ResetRequest(BaseModel):
    session_id: str


@app.post("/reset")
def reset(req: ResetRequest):
    """Restore every table to its uploaded state and clear the conversation.
    Files added during the chat stay, but now count as part of the starting data."""
    session = get_session(req.session_id, write=True)
    for t in session.tables:
        shutil.copyfile(session.original_path(t["name"]), session.table_path(t["name"]))
        t["added_later"] = False
        if session.cleaning_log:  # profiles were updated by data quality fixes; restore them too
            df = pd.read_pickle(session.table_path(t["name"]))
            t["profile"] = datasets.profile_dataframe(df)
            t["text"] = datasets.profile_as_text(df, t["profile"], t, session.private)
    hints = compute_join_hints(session.folder, session.tables)
    session.dataset["join_hints"] = hints
    session.profile_text = compose_profile(session.tables, hints, session.documents)
    session.messages = []
    session.transcript = []
    session.pending_notes = []
    session.cleaning_log = []
    # Uploaded documents stay part of the chat: hand them to Claude again next question.
    session.pending_blocks = [d["block"] for d in session.documents if d.get("block")]
    session.system_snapshot = session.tools_snapshot = None  # next question uses current instructions
    if not session.title_locked:
        session.title = ""
    session.save()
    return {"ok": True, "dataset": session.dataset_view()}


# ---------------------------------------------------------------------------
# Downloads: tables, exported files, charts, whole chat as PDF
# ---------------------------------------------------------------------------

def download_headers(filename: str) -> dict:
    return {"Content-Disposition": f'attachment; filename="{filename}"'}


@app.get("/sessions/{session_id}/tables/{name}/csv")
def download_table(session_id: str, name: str):
    """The current version of a table, including any changes made in the chat."""
    session = get_session(session_id)
    if name not in {t["name"] for t in session.tables}:
        raise HTTPException(status_code=404, detail="No such table in this chat.")
    if not session.table_path(name).exists():
        raise HTTPException(status_code=404, detail="This chat was shared without its data.")
    df = pd.read_pickle(session.table_path(name))
    data = df.to_csv(index=False).encode("utf-8-sig")  # BOM so Excel reads accents correctly
    return Response(data, media_type="text/csv", headers=download_headers(f"{name}.csv"))


@app.get("/sessions/{session_id}/exports/{filename}")
def download_export(session_id: str, filename: str):
    """A file Claude saved with export_csv()."""
    session = get_session(session_id)
    path = session.exports_dir / filename
    if Path(filename).name != filename or not path.is_file():
        raise HTTPException(status_code=404, detail="That file no longer exists.")
    return FileResponse(path, media_type="text/csv", filename=filename)


def check_chart_name(name: str):
    if not figures.CHART_NAME.match(name):
        raise HTTPException(status_code=404, detail="No such chart.")


@app.get("/charts/{name}/meta")
def chart_meta(name: str):
    check_chart_name(name)
    return figures.load_meta(FIGURES_DIR, name)


class RelabelRequest(BaseModel):
    labels: dict[str, str]


@app.post("/charts/{name}/labels")
def relabel_chart(name: str, req: RelabelRequest):
    """Change a chart's titles/axis labels and redraw it."""
    check_chart_name(name)
    if not (FIGURES_DIR / f"{name}.pkl").exists():
        return JSONResponse({"error": "This chart was made before label editing existed, so it can't be edited. "
                                      "Ask the assistant to redraw it."}, status_code=400)
    labels = {k: v[:200] for k, v in req.labels.items()}
    try:
        with FIGURE_LOCK:
            return figures.relabel(CHARTS_DIR, FIGURES_DIR, name, labels)
    except Exception as e:
        return JSONResponse({"error": f"Couldn't redraw the chart: {e}"}, status_code=500)


@app.get("/charts/{name}/download")
def download_chart(name: str):
    """High-resolution PNG, named after the chart's title."""
    check_chart_name(name)
    hires = CHARTS_DIR / f"{name}_hires.png"
    path = hires if hires.exists() else CHARTS_DIR / f"{name}.png"
    if not path.exists():
        raise HTTPException(status_code=404, detail="No such chart.")
    title = figures.chart_title(figures.load_meta(FIGURES_DIR, name))
    return FileResponse(path, media_type="image/png", filename=f"{slugify(title, 'chart')}.png")


@app.get("/sessions/{session_id}/models/{name}/zip")
def download_model(session_id: str, name: str):
    """A model exported with export_model(): the model plus predict.py, train_model.py, README."""
    session = get_session(session_id)
    folder = session.folder / "models" / name
    if Path(name).name != name or not (folder / "model.joblib").exists():
        raise HTTPException(status_code=404, detail="That model no longer exists.")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(folder.iterdir()):
            if path.is_file():
                zf.write(path, f"{name}/{path.name}")
    return Response(buffer.getvalue(), media_type="application/zip",
                    headers=download_headers(f"{slugify(name, 'model')}.zip"))


# ---------------------------------------------------------------------------
# Management report and slide deck
# ---------------------------------------------------------------------------

@app.post("/sessions/{session_id}/report")
def create_report(session_id: str):
    """Have Claude select the strongest analyses and write report + slide content.
    Saved in the chat so the downloads (PDF / Word / PowerPoint) can be rebuilt any time."""
    session = get_session(session_id, write=True)
    try:
        content = analyzer.presentation_content(session)
    except AnalysisError as e:
        return JSONResponse({"error": str(e)}, status_code=502)
    entry = {"role": "report", "id": uuid.uuid4().hex[:10], "created": time.time(), "content": content}
    session.transcript.append(entry)
    session.save()
    return entry


REPORT_FORMATS = {
    "pdf": ("application/pdf", presentation.build_report_pdf, "report"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             presentation.build_report_docx, "report"),
    "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation",
             presentation.build_deck_pptx, "slides"),
}


@app.get("/sessions/{session_id}/reports/{report_id}/{fmt}")
def download_report(session_id: str, report_id: str, fmt: str):
    session = get_session(session_id)
    entry = next((e for e in session.transcript if e.get("role") == "report" and e.get("id") == report_id), None)
    if entry is None or fmt not in REPORT_FORMATS:
        raise HTTPException(status_code=404, detail="That report no longer exists.")
    media_type, build, kind = REPORT_FORMATS[fmt]
    try:
        with FIGURE_LOCK:
            data = build(session, entry["content"], CHARTS_DIR)
    except Exception as e:
        return JSONResponse({"error": f"Couldn't build the {fmt.upper()} file: {e}"}, status_code=500)
    filename = f"{slugify(entry['content']['title'], 'report')}_{kind}.{fmt}"
    return Response(data, media_type=media_type, headers=download_headers(filename))


@app.get("/sessions/{session_id}/pdf")
def download_pdf(session_id: str):
    """The whole chat as a PDF report."""
    session = get_session(session_id)
    try:
        with FIGURE_LOCK:  # the PDF library and matplotlib share some global state
            pdf = report.build_pdf(session, CHARTS_DIR)
    except Exception as e:
        return JSONResponse({"error": f"Couldn't build the PDF: {e}"}, status_code=500)
    filename = slugify(session.summary()["title"], "chat") + ".pdf"
    return Response(pdf, media_type="application/pdf", headers=download_headers(filename))


# ---------------------------------------------------------------------------
# Team sharing (through a synced folder such as a shared Google Drive; see team.py)
# ---------------------------------------------------------------------------

def team_error(e: TeamError) -> JSONResponse:
    return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/settings")
def get_settings():
    return SETTINGS.public()


class SettingsRequest(BaseModel):
    team_folder: str
    user_name: str


@app.post("/settings")
def save_settings(req: SettingsRequest):
    try:
        SETTINGS.update(req.team_folder, req.user_name)
    except TeamError as e:
        return team_error(e)
    return SETTINGS.public()


class ShareRequest(BaseModel):
    include_data: bool = True


@app.post("/sessions/{session_id}/share")
def share_session(session_id: str, req: ShareRequest):
    """Share (or update the shared copy of) one of your chats with the team."""
    session = get_session(session_id, write=True)
    try:
        meta = team.share(session, session.state(), req.include_data, SETTINGS, CHARTS_DIR, FIGURES_DIR)
    except TeamError as e:
        return team_error(e)
    session.shared_at = meta["shared_at"]
    session.shared_with_data = req.include_data
    session.save()
    return meta


@app.delete("/team/chats/{chat_id}")
def unshare_chat(chat_id: str):
    """Stop sharing: removes the chat from the team folder (and so from everyone's list)."""
    try:
        team.unshare(chat_id, SETTINGS)
    except TeamError as e:
        return team_error(e)
    if chat_id in SESSIONS:
        SESSIONS[chat_id].shared_at = None
        SESSIONS[chat_id].save()
    return {"ok": True}


@app.get("/team/chats")
def team_chats():
    """Chats teammates (and you) have shared, newest first."""
    if not SETTINGS.data["team_folder"]:
        return {"configured": False, "chats": []}
    try:
        chats = team.list_shared(SETTINGS)
    except TeamError as e:
        return {"configured": True, "error": str(e), "chats": []}
    return {"configured": True, "chats": chats}


@app.get("/team/chats/{chat_id}")
def open_team_chat(chat_id: str):
    """Open a teammate's shared chat (read-only)."""
    try:
        meta, state, data_dir = team.extract(chat_id, SETTINGS, TEAM_CACHE, CHARTS_DIR, FIGURES_DIR)
    except TeamError as e:
        return team_error(e)
    session = session_from_state(state)
    session._data_dir = data_dir
    session._team = meta
    TEAM_SESSIONS[chat_id] = session
    return {**session.summary(), "dataset": session.dataset_view(), "transcript": session.transcript, "team": meta}


@app.post("/team/chats/{chat_id}/copy")
def copy_team_chat(chat_id: str):
    """Make your own editable copy of a shared chat to continue the analysis."""
    try:
        meta, state, data_dir = team.extract(chat_id, SETTINGS, TEAM_CACHE, CHARTS_DIR, FIGURES_DIR)
    except TeamError as e:
        return team_error(e)
    if not meta.get("includes_data"):
        return JSONResponse({"error": "This chat was shared without its data, so it can be viewed but not "
                                      "continued. Ask the person who shared it to share it with data."}, status_code=400)
    new_id = uuid.uuid4().hex
    folder = SESSIONS_DIR / new_id
    shutil.copytree(data_dir, folder)
    state = {**state, "id": new_id, "shared_at": None, "shared_with_data": False, "group": "",
             "title": f"{state.get('title') or meta['title']} (copy from {meta['shared_by']})",
             "title_locked": True,
             # Claude's saved reasoning is tied to the sharer's API account; drop it for this copy.
             "messages": team.strip_thinking(state.get("messages", []))}
    session = session_from_state(state)
    SESSIONS[new_id] = session
    session.save()
    return {"session_id": new_id}
