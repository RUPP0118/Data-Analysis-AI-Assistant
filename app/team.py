"""Sharing chats with teammates through a synced folder (e.g. a shared Google Drive).

Each person points the app at the same team folder (synced to their laptop by
Google Drive for desktop, OneDrive, Dropbox...). Sharing a chat writes two files:
    <team folder>/AI Data Scientist/shared_chats/<chat id>.zip    the chat bundle
    <team folder>/AI Data Scientist/shared_chats/<chat id>.json   a small index entry
The sync service copies them to everyone; each app lists the .json files as
"Team chats". Shared chats are read-only snapshots: teammates can view and
download everything, or make their own copy to continue the analysis.
"""
import json
import os
import shutil
import time
import uuid
import zipfile
from pathlib import Path

from . import figures

FORMAT_VERSION = 1
TEAM_SUBFOLDER = Path("AI Data Scientist") / "shared_chats"


class TeamError(Exception):
    """A problem with team sharing, with a message safe to show the user."""


# ---------------------------------------------------------------------------
# Per-laptop settings (data/settings.json, not shared and not in Git)
# ---------------------------------------------------------------------------

class Settings:
    def __init__(self, path: Path):
        self.path = path
        self.data = {"team_folder": "", "user_name": "", "install_id": uuid.uuid4().hex}
        if path.exists():
            try:
                self.data.update(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                pass
        self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")

    @property
    def shared_dir(self) -> Path | None:
        folder = self.data.get("team_folder", "").strip().strip('"')
        return Path(folder) / TEAM_SUBFOLDER if folder else None

    def public(self) -> dict:
        return {"team_folder": self.data["team_folder"], "user_name": self.data["user_name"],
                "configured": bool(self.data["team_folder"])}

    def update(self, team_folder: str, user_name: str):
        team_folder = team_folder.strip().strip('"')
        if team_folder:
            root = Path(team_folder)
            if not root.is_dir():
                raise TeamError(f"Folder not found: {team_folder}. Check the path, and that Google Drive "
                                "for desktop is running and the shared folder is synced to this computer.")
            try:
                (root / TEAM_SUBFOLDER).mkdir(parents=True, exist_ok=True)
                probe = root / TEAM_SUBFOLDER / f".write_test_{uuid.uuid4().hex[:6]}"
                probe.write_text("ok")
                probe.unlink()
            except OSError as e:
                raise TeamError(f"Can't write to that folder ({e}). Make sure you have edit access.")
        self.data["team_folder"] = team_folder
        self.data["user_name"] = " ".join(user_name.split())[:60]
        self.save()


def require_shared_dir(settings: Settings) -> Path:
    shared = settings.shared_dir
    if shared is None:
        raise TeamError("Set up a team folder first (⚙ Team settings at the bottom of the sidebar).")
    if not shared.parent.parent.is_dir():
        raise TeamError(f"The team folder {shared.parent.parent} isn't available. Is Google Drive for desktop running?")
    shared.mkdir(parents=True, exist_ok=True)
    return shared


# ---------------------------------------------------------------------------
# Sharing
# ---------------------------------------------------------------------------

def chart_names(transcript: list) -> list[str]:
    return [Path(url).stem for e in transcript if e.get("role") == "assistant"
            for url in (e.get("data") or {}).get("charts", [])]


def _view_only_copy(state: dict) -> dict:
    """Without data: drop Claude's working history and any sample values."""
    state = json.loads(json.dumps(state))
    state["messages"] = []
    state["pending_notes"] = []
    for table in state["tables"]:
        for column in table["profile"]["columns"]:
            column["examples"] = []
        table["text"] = ""
    state["profile_text"] = ""
    return state


def share(session, session_state: dict, include_data: bool, settings: Settings,
          charts_dir: Path, figures_dir: Path) -> dict:
    """Write (or replace) the chat's bundle in the team folder."""
    shared = require_shared_dir(settings)
    if not settings.data["user_name"]:
        raise TeamError("Enter your name in ⚙ Team settings so teammates know who shared this chat.")

    state = session_state if include_data else _view_only_copy(session_state)
    meta = {
        "format": FORMAT_VERSION,
        "id": session.id,
        "title": session.summary()["title"],
        "filenames": session.filenames(),
        "shared_by": settings.data["user_name"],
        "owner_install": settings.data["install_id"],
        "shared_at": time.time(),
        "includes_data": include_data,
        "private": session.private,
        "questions": sum(1 for e in session.transcript if e.get("role") == "user"),
    }

    try:
        return _write_bundle(session, state, meta, include_data, shared, charts_dir, figures_dir)
    except OSError as e:
        raise TeamError(f"Couldn't write to the team folder ({e.strerror or e}). Check that Google Drive "
                        "is running and you have edit access to the folder.")


def _write_bundle(session, state, meta, include_data, shared: Path, charts_dir: Path, figures_dir: Path) -> dict:
    tmp_zip = shared / f".{session.id[:8]}.partial"
    with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("share.json", json.dumps(meta))
        zf.writestr("session.json", json.dumps(state))
        if include_data:
            for path in session.folder.glob("*.pkl"):
                zf.write(path, f"data/{path.name}")
            for sub in ("exports", "models"):
                for path in (session.folder / sub).rglob("*"):
                    if path.is_file():
                        zf.write(path, f"data/{sub}/{path.relative_to(session.folder / sub).as_posix()}")
        for name in chart_names(session.transcript):
            for path in (charts_dir / f"{name}.png", charts_dir / f"{name}_hires.png",
                         figures_dir / f"{name}.pkl", figures_dir / f"{name}.json"):
                if path.exists():
                    zf.write(path, f"charts/{path.name}")
    meta["zip_bytes"] = tmp_zip.stat().st_size
    # Zip first, index last: a teammate only sees the chat once its index arrives,
    # and checks the zip size so a half-synced zip isn't opened.
    os.replace(tmp_zip, shared / f"{session.id}.zip")
    tmp_json = shared / f".{session.id[:8]}.jpartial"
    tmp_json.write_text(json.dumps(meta), encoding="utf-8")
    os.replace(tmp_json, shared / f"{session.id}.json")
    return meta


def unshare(chat_id: str, settings: Settings):
    shared = require_shared_dir(settings)
    meta_path = shared / f"{chat_id}.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("owner_install") != settings.data["install_id"]:
            raise TeamError("Only the person who shared this chat can stop sharing it.")
    for path in (meta_path, shared / f"{chat_id}.zip"):
        path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Browsing and copying teammates' chats
# ---------------------------------------------------------------------------

def list_shared(settings: Settings) -> list[dict]:
    shared = require_shared_dir(settings)
    chats = []
    for meta_path in shared.glob("*.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue  # still syncing or damaged
        zip_path = shared / f"{meta.get('id')}.zip"
        meta["ready"] = zip_path.exists() and zip_path.stat().st_size == meta.get("zip_bytes")
        meta["mine"] = meta.get("owner_install") == settings.data["install_id"]
        meta["supported"] = meta.get("format", 0) <= FORMAT_VERSION
        chats.append(meta)
    # Sync services sometimes create conflict copies ("abc (1).json"); keep the newest per chat.
    newest = {}
    for meta in chats:
        if meta.get("id") and meta.get("shared_at", 0) >= newest.get(meta["id"], {}).get("shared_at", 0):
            newest[meta["id"]] = meta
    return sorted(newest.values(), key=lambda m: m.get("shared_at", 0), reverse=True)


def extract(chat_id: str, settings: Settings, cache_root: Path, charts_dir: Path, figures_dir: Path) -> tuple[dict, dict, Path]:
    """Unpack a shared chat into the local cache (only when it changed).
    Returns (share meta, session state, folder holding its data)."""
    shared = require_shared_dir(settings)
    zip_path = shared / f"{chat_id}.zip"
    meta = next((m for m in list_shared(settings) if m["id"] == chat_id), None)
    if meta is None or not zip_path.exists():
        raise TeamError("That team chat is no longer shared.")
    if not meta["ready"]:
        raise TeamError("That chat is still syncing from Google Drive. Try again in a moment.")
    if not meta["supported"]:
        raise TeamError("That chat was shared from a newer version of the app. Pull the latest code from GitHub.")

    # Short folder name: Windows paths stop working past 260 characters, and the
    # project folder plus exported model files can already be long.
    cache = cache_root / chat_id[:12]
    stamp = f"{meta['shared_at']}:{meta['zip_bytes']}"
    try:
        if (cache / ".stamp").exists() and (cache / ".stamp").read_text() == stamp:
            state = json.loads((cache / "session.json").read_text(encoding="utf-8"))
        else:
            shutil.rmtree(cache, ignore_errors=True)
            cache.mkdir(parents=True)
            with zipfile.ZipFile(zip_path) as zf:
                for item in zf.infolist():
                    target = (cache / item.filename).resolve()
                    if not str(target).startswith(str(cache.resolve())):
                        continue  # never write outside the cache folder
                    if item.is_dir():
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(item) as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
            (cache / ".stamp").write_text(stamp)
            state = json.loads((cache / "session.json").read_text(encoding="utf-8"))
    except (OSError, zipfile.BadZipFile) as e:
        shutil.rmtree(cache, ignore_errors=True)
        raise TeamError(f"Couldn't open that shared chat ({getattr(e, 'strerror', None) or e}). "
                        "If Google Drive is still syncing it, try again in a moment.")

    # Make the chat's charts available to this app (overwrite: the owner may have relabeled them).
    figures_dir.mkdir(parents=True, exist_ok=True)
    for path in (cache / "charts").glob("*"):
        if figures.CHART_NAME.match(path.stem.replace("_hires", "")):
            dest_dir = charts_dir if path.suffix == ".png" else figures_dir
            shutil.copyfile(path, dest_dir / path.name)
    return meta, state, cache / "data"


def strip_thinking(messages: list) -> list:
    """Remove Claude's saved reasoning from a conversation. Those blocks are tied
    to the API account that produced them, so a teammate's copy (on their own key)
    can't send them back. Text, tool calls and tool results are kept."""
    cleaned = []
    for message in messages:
        content = message.get("content")
        if message.get("role") == "assistant" and isinstance(content, list):
            content = [b for b in content if b.get("type") in ("text", "tool_use")]
            if not content:
                content = [{"type": "text", "text": "(continued)"}]
            message = {**message, "content": content}
        cleaned.append(message)
    return cleaned
