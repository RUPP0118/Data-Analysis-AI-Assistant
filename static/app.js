// Front-end for the AI Data Scientist: file upload, chat, saved chat history, and rendering results.

const chat = document.getElementById("chat");
const welcome = document.getElementById("welcome");
const input = document.getElementById("input");
const sendBtn = document.getElementById("send-btn");
const composer = document.getElementById("composer");
const fileInput = document.getElementById("file-input");
const attachBtn = document.getElementById("attach-btn");
const badge = document.getElementById("dataset-badge");
const resetBtn = document.getElementById("reset-btn");
const pdfBtn = document.getElementById("pdf-btn");
const reportBtn = document.getElementById("report-btn");
const privacyToggle = document.getElementById("privacy-toggle");
const teamList = document.getElementById("team-list");
const settingsBtn = document.getElementById("settings-btn");
const autopilotBtn = document.getElementById("autopilot-btn");
const qualityBtn = document.getElementById("quality-btn");
const themeBtn = document.getElementById("theme-btn");
const dropOverlay = document.getElementById("drop-overlay");
const dropText = document.getElementById("drop-text");
const lightbox = document.getElementById("lightbox");
const sidebar = document.getElementById("sidebar");
const historyList = document.getElementById("history");
const searchBox = document.getElementById("search");
const newChatBtn = document.getElementById("new-chat-btn");
const collapseBtn = document.getElementById("collapse-btn");
const menuBtn = document.getElementById("menu-btn");
const scrim = document.getElementById("scrim");

const DATA_EXTENSIONS = ["csv", "tsv", "txt", "xlsx", "xls", "json", "jsonl", "ndjson", "xml"];
const DOC_EXTENSIONS = ["pdf", "docx"];
const ALLOWED_EXTENSIONS = [...DATA_EXTENSIONS, ...DOC_EXTENSIONS];
const extension = (name) => name.split(".").pop().toLowerCase();

const state = {
  sessionId: null,
  dataset: null,     // the chat's tables, overview and join hints, for the dataset card
  busy: false,
  pendingChat: null, // chat id of the request in flight, if any
  sessions: [],      // saved chat summaries for the sidebar
  private: false,    // privacy mode of the open chat
  team: null,        // share info when the open chat is a teammate's (read-only) chat
  teamChats: [],     // chats shared in the team folder
  folders: [],       // sidebar folder names, in order
  currentFolder: "", // folder new chats are saved in (the one last opened)
  teamStatus: null,  // {configured, error} from the last team folder check
};

// ---------- Helpers ----------

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function renderMarkdown(text) {
  const div = el("div", "md");
  if (window.marked && window.DOMPurify) {
    div.innerHTML = DOMPurify.sanitize(marked.parse(text || ""));
  } else {
    div.textContent = text || ""; // CDN libraries didn't load (offline?)
  }
  return div;
}

function scrollToBottom() {
  chat.scrollTop = chat.scrollHeight;
}

function addMessage(role, content) {
  const msg = el("div", `msg ${role}`);
  const bubble = el("div", "bubble");
  if (typeof content === "string") bubble.textContent = content;
  else bubble.appendChild(content);
  msg.appendChild(bubble);
  chat.appendChild(msg);
  scrollToBottom();
  return msg;
}

function addError(message) {
  return addMessage("assistant", el("div", "error-box", message));
}

function clearChat() {
  chat.querySelectorAll(".msg").forEach((m) => m.remove());
}

function setBusy(busy) {
  state.busy = busy;
  const ready = Boolean(state.sessionId) && !busy && !state.team;
  input.disabled = !state.sessionId || Boolean(state.team);
  sendBtn.disabled = !ready || !input.value.trim();
  // Resetting while an analysis is still writing to the data would race with it.
  resetBtn.disabled = busy;
  reportBtn.disabled = busy;
  autopilotBtn.disabled = busy;
  qualityBtn.disabled = busy;
  resetBtn.title = busy
    ? t("Wait for the current analysis to finish")
    : t("Restore the original data and clear this chat");
  input.placeholder = state.team
    ? t("Read-only team chat: use \"Make my own copy\" to continue the analysis")
    : busy
      ? t("Still working on the previous request…")
      : state.sessionId ? t("Ask a question about your data…") : t("Upload a dataset to get started…");
}

// In-page replacement for window.confirm(), which some browsers block.
// Resolves from the button clicks directly: the dialog's own "close" event is
// dispatched asynchronously and can arrive after the next prompt has opened.
const confirmDialog = document.getElementById("confirm-dialog");
let confirmResolve = null;

function finishConfirm(answer) {
  if (!confirmResolve) return;
  const resolve = confirmResolve;
  confirmResolve = null;
  confirmDialog.close();
  resolve(answer);
}

function askConfirm(message, okLabel = "OK") {
  finishConfirm(false); // settle any prompt that's somehow still pending
  document.getElementById("confirm-text").textContent = message;
  document.getElementById("confirm-ok").textContent = okLabel;
  confirmDialog.showModal();
  return new Promise((resolve) => { confirmResolve = resolve; });
}

document.getElementById("confirm-ok").addEventListener("click", () => finishConfirm(true));
document.getElementById("confirm-cancel").addEventListener("click", () => finishConfirm(false));
confirmDialog.addEventListener("cancel", (e) => { e.preventDefault(); finishConfirm(false); }); // Esc key

function showThinking(label) {
  const wrap = el("div", "thinking");
  const dots = el("span", "dots");
  dots.innerHTML = "<span></span><span></span><span></span>";
  const text = el("span", null, label);
  wrap.append(dots, text);
  const msg = addMessage("assistant", wrap);
  const start = Date.now();
  const timer = setInterval(() => {
    const secs = Math.round((Date.now() - start) / 1000);
    text.textContent = `${label} ${secs}s`;
  }, 1000);
  return () => { clearInterval(timer); msg.remove(); };
}

async function api(url, options = {}) {
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || data.detail || t("Request failed ({status})", { status: res.status }));
  return data;
}

function sendJSON(url, body, method = "POST") {
  return api(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function remember(key, value) {
  try {
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
  } catch (_) { /* storage unavailable */ }
}

function recall(key) {
  try { return localStorage.getItem(key); } catch (_) { return null; }
}

// ---------- Saved chats (sidebar) ----------

function timeAgo(seconds) {
  const diff = Date.now() / 1000 - seconds;
  if (diff < 60) return t("just now");
  if (diff < 3600) return t("{n} min ago", { n: Math.floor(diff / 60) });
  if (diff < 86400) return t("{n} h ago", { n: Math.floor(diff / 3600) });
  return new Date(seconds * 1000).toLocaleDateString(LOCALE);
}

async function refreshHistory() {
  try {
    [state.sessions, state.folders] = await Promise.all([api("/sessions"), api("/folders")]);
  } catch (_) { return; }
  renderHistory();
  refreshTeam();
}

async function refreshTeam() {
  try {
    const data = await api("/team/chats");
    state.teamChats = data.chats;
    state.teamStatus = data;
  } catch (_) { return; }
  renderHistory();
}

function renderHistory() {
  const query = searchBox.value.trim().toLowerCase();
  const matches = (text) => !query || text.toLowerCase().includes(query);

  const mine = state.sessions.filter((s) => matches([s.title, s.filenames.join(" "), s.search_text, s.folder].join(" ")));
  closeMoveMenu();
  historyList.innerHTML = "";
  if (!mine.length && !state.folders.length) {
    historyList.appendChild(el("div", "history-empty",
      state.sessions.length ? t("No chats match your search.") : t("No saved chats yet.")));
  }
  // One collapsible group per folder, then the unfiled chats.
  for (const folder of state.folders) {
    const chats = mine.filter((s) => s.folder === folder);
    if (query && !chats.length) continue; // while searching, show only folders with matches
    historyList.appendChild(folderGroup(folder, chats, Boolean(query)));
  }
  const unfiled = mine.filter((s) => !s.folder || !state.folders.includes(s.folder));
  if (state.folders.length && unfiled.length) {
    historyList.appendChild(folderGroup("", unfiled, Boolean(query)));
  } else {
    unfiled.forEach((s) => historyList.appendChild(historyItem(s)));
  }
  if (query && !mine.length) historyList.appendChild(el("div", "history-empty", t("No chats match your search.")));
  updateSelectionBar();
  updateFolderTarget();

  teamList.innerHTML = "";
  const status = state.teamStatus;
  if (!status || !status.configured) {
    teamList.appendChild(el("div", "history-empty", t("Set up a shared team folder in ⚙ Team settings to share chats.")));
    return;
  }
  if (status.error) {
    teamList.appendChild(el("div", "history-empty", status.error));
    return;
  }
  const team = state.teamChats.filter((t) => matches([t.title, t.shared_by, t.filenames.join(" ")].join(" ")));
  if (!team.length) {
    teamList.appendChild(el("div", "history-empty",
      state.teamChats.length ? t("No team chats match your search.") : t("Nothing shared yet.")));
  }
  for (const chatInfo of team) teamList.appendChild(teamItem(chatInfo));
}

function teamItem(c) {
  const active = state.team && state.sessionId === c.id;
  const item = el("div", "history-item" + (active ? " active" : ""));
  const who = c.mine ? t("you") : c.shared_by;
  const extras = [c.includes_data ? null : t("view only"), c.ready ? null : t("syncing…")].filter(Boolean);
  item.title = `${c.title}\n${t("Shared by {who}", { who })}${extras.length ? ` (${extras.join(", ")})` : ""}`;
  const text = el("div", "history-text");
  text.append(el("div", "history-title", (c.private ? "🔒 " : "") + c.title),
    el("div", "history-sub", [`${who} · ${timeAgo(c.shared_at)}`, ...extras].join(" · ")));
  item.appendChild(text);

  if (c.mine) {
    const actions = el("div", "history-actions");
    const stop = el("button", "history-btn delete", "✕");
    stop.title = t("Stop sharing this chat with the team");
    stop.setAttribute("aria-label", t("Stop sharing {title}", { title: c.title }));
    stop.addEventListener("click", (e) => { e.stopPropagation(); stopSharing(c.id, c.title); });
    actions.appendChild(stop);
    item.appendChild(actions);
  }
  // Your own shared chats open as your normal (editable) chat when you still have it.
  item.addEventListener("click", () => {
    if (c.mine && state.sessions.some((s) => s.id === c.id)) openChat(c.id);
    else openTeamChat(c.id);
  });
  return item;
}

function historyItem(s) {
  const selected = selection.ids.has(s.id);
  const item = el("div", "history-item" + (s.id === state.sessionId ? " active" : "") + (selected ? " selected" : ""));
  item.dataset.id = s.id;
  item.title = `${s.title}\n${s.filenames.join(", ")}`;

  // Select mode: a checkbox per chat, like an email inbox (shift-click selects a range).
  if (selection.active) {
    const box = el("input", "select-box");
    box.type = "checkbox";
    box.checked = selected;
    box.setAttribute("aria-label", t("Select chat {title}", { title: s.title }));
    box.addEventListener("click", (e) => { e.stopPropagation(); toggleSelected(s.id, e.shiftKey); });
    item.appendChild(box);
  }

  const text = el("div", "history-text");
  const title = el("div", "history-title", (s.private ? "🔒 " : "") + s.title);
  title.addEventListener("dblclick", (e) => { e.stopPropagation(); if (!selection.active) startRename(s, title); });
  text.append(title, el("div", "history-sub", `${s.filenames.join(", ")} · ${timeAgo(s.updated)}`));
  item.appendChild(text);

  if (!selection.active) {
    // Drag a chat onto a folder header to file it.
    item.draggable = true;
    item.addEventListener("dragstart", (e) => {
      e.dataTransfer.setData(CHAT_DRAG_TYPE, s.id);
      e.dataTransfer.effectAllowed = "move";
      item.classList.add("dragging");
    });
    item.addEventListener("dragend", () => item.classList.remove("dragging"));

    const actions = el("div", "history-actions");
    const move = el("button", "history-btn", "📁");
    move.title = t("Move to a folder");
    move.setAttribute("aria-label", t("Move chat {title} to a folder", { title: s.title }));
    move.addEventListener("click", (e) => { e.stopPropagation(); openMoveMenu(move, [s.id], s.folder); });
    actions.appendChild(move);
    const share = el("button", "history-btn" + (s.shared ? " shared" : ""), "👥");
    share.title = s.shared ? t("Shared with the team: update or stop sharing") : t("Share this chat with the team");
    share.setAttribute("aria-label", t("Share chat {title}", { title: s.title }));
    share.addEventListener("click", (e) => { e.stopPropagation(); openShareDialog(s); });
    actions.appendChild(share);
    const rename = el("button", "history-btn", "✎");
    rename.title = t("Rename this chat");
    rename.setAttribute("aria-label", t("Rename chat {title}", { title: s.title }));
    rename.addEventListener("click", (e) => { e.stopPropagation(); startRename(s, title); });
    const del = el("button", "history-btn delete", "🗑");
    del.title = t("Delete this chat");
    del.setAttribute("aria-label", t("Delete chat {title}", { title: s.title }));
    del.addEventListener("click", (e) => { e.stopPropagation(); deleteChat(s.id, s.title); });
    actions.append(rename, del);
    item.appendChild(actions);
  }

  item.addEventListener("click", (e) => {
    if (selection.active) toggleSelected(s.id, e.shiftKey);
    else openChat(s.id);
  });
  return item;
}

// ---------- Folders ----------

const CHAT_DRAG_TYPE = "application/x-ai-chat-id";

function openFolders() {
  try { return new Set(JSON.parse(localStorage.getItem("openFolders") || "[]")); } catch (_) { return new Set(); }
}

function setFolderOpen(folder, open) {
  const folders = openFolders();
  if (open) folders.add(folder); else folders.delete(folder);
  try { localStorage.setItem("openFolders", JSON.stringify([...folders])); } catch (_) { /* ignore */ }
}

// A collapsible folder section; folder "" is the "Unfiled" group.
function folderGroup(folder, chats, searching) {
  const key = folder || "\u0000unfiled";
  const isOpen = searching || openFolders().has(key) || (!folder && !openFolders().has("\u0000unfiled-closed"));
  const group = el("div", "folder-group");
  const header = el("div", "folder-header" + (folder && folder === state.currentFolder ? " current" : ""));
  header.append(el("span", "folder-caret", isOpen ? "▾" : "▸"),
    el("span", "folder-name", folder ? `📁 ${folder}` : t("Unfiled")),
    el("span", "folder-count", `(${chats.length})`));
  header.title = folder ? t("Click to open or close · drop a chat here to file it") : t("Chats not in a folder");

  if (folder) {
    const actions = el("div", "history-actions");
    const rename = el("button", "history-btn", "✎");
    rename.title = t("Rename folder");
    rename.setAttribute("aria-label", t("Rename folder {name}", { name: folder }));
    rename.addEventListener("click", (e) => { e.stopPropagation(); renameFolder(folder); });
    const del = el("button", "history-btn delete", "🗑");
    del.title = t("Delete folder (its chats move to Unfiled)");
    del.setAttribute("aria-label", t("Delete folder {name}", { name: folder }));
    del.addEventListener("click", (e) => { e.stopPropagation(); deleteFolder(folder, chats.length); });
    actions.append(rename, del);
    header.appendChild(actions);
  }

  header.addEventListener("click", () => {
    if (folder) {
      setFolderOpen(key, !isOpen);
      // Opening a folder makes it where new chats are saved.
      if (!isOpen) state.currentFolder = folder;
    } else {
      setFolderOpen("\u0000unfiled-closed", isOpen);
    }
    renderHistory();
  });

  // Drop target for dragged chats
  header.addEventListener("dragover", (e) => {
    if (!e.dataTransfer.types.includes(CHAT_DRAG_TYPE)) return;
    e.preventDefault();
    header.classList.add("drop-target");
  });
  header.addEventListener("dragleave", () => header.classList.remove("drop-target"));
  header.addEventListener("drop", (e) => {
    const id = e.dataTransfer.getData(CHAT_DRAG_TYPE);
    if (!id) return;
    e.preventDefault();
    e.stopPropagation(); // not a file upload
    header.classList.remove("drop-target");
    moveChats([id], folder);
  });

  group.appendChild(header);
  if (isOpen) {
    const body = el("div", "folder-body");
    if (!chats.length) body.appendChild(el("div", "folder-empty", t("Empty: drag chats here or use 📁")));
    chats.forEach((s) => body.appendChild(historyItem(s)));
    group.appendChild(body);
  }
  return group;
}

async function moveChats(ids, folder) {
  try {
    const result = await sendJSON("/sessions/move", { ids, folder });
    if (result.folder) setFolderOpen(result.folder, true); // show where the chats went
  } catch (err) {
    addError(err.message);
  }
  if (selection.active) setSelectMode(false);
  refreshHistory();
}

// "Move to…" menu: pick a folder, Unfiled, or create a new folder.
const moveMenu = document.getElementById("move-menu");
function closeMoveMenu() { moveMenu.classList.add("hidden"); moveMenu.replaceChildren(); }

function openMoveMenu(anchor, ids, currentFolder) {
  closeMoveMenu();
  moveMenu.appendChild(el("div", "menu-title", t("Move to")));
  const option = (label, folder) => {
    const b = el("button", folder === (currentFolder || "") ? "current" : null, label);
    b.type = "button";
    b.addEventListener("click", (e) => { e.stopPropagation(); closeMoveMenu(); moveChats(ids, folder); });
    moveMenu.appendChild(b);
  };
  state.folders.forEach((f) => option(`📁 ${f}`, f));
  option(t("Unfiled"), "");
  moveMenu.appendChild(el("hr"));
  const create = el("button", null, t("＋ New folder…"));
  create.type = "button";
  create.addEventListener("click", async (e) => {
    e.stopPropagation();
    closeMoveMenu();
    const name = await askText(t("Name of the new folder:"));
    if (name) moveChats(ids, name);
  });
  moveMenu.appendChild(create);
  moveMenu.classList.remove("hidden");
  // Place under the button, kept on screen.
  const r = anchor.getBoundingClientRect();
  const width = moveMenu.offsetWidth, height = moveMenu.offsetHeight;
  moveMenu.style.left = `${Math.max(8, Math.min(r.left, innerWidth - width - 8))}px`;
  moveMenu.style.top = `${r.bottom + height + 8 > innerHeight ? Math.max(8, r.top - height - 4) : r.bottom + 4}px`;
}
document.addEventListener("click", (e) => { if (!moveMenu.contains(e.target)) closeMoveMenu(); });

// Small dialog asking for a line of text (folder names).
const textDialog = document.getElementById("text-dialog");
const textValue = document.getElementById("text-value");
let textResolve = null;
function finishText(value) {
  if (!textResolve) return;
  const resolve = textResolve;
  textResolve = null;
  textDialog.close();
  resolve(value);
}
function askText(prompt, initial = "") {
  finishText(null);
  document.getElementById("text-prompt").textContent = prompt;
  textValue.value = initial;
  textDialog.showModal();
  textValue.focus();
  textValue.select();
  return new Promise((resolve) => { textResolve = resolve; });
}
document.getElementById("text-form").addEventListener("submit", (e) => { e.preventDefault(); finishText(textValue.value.trim() || null); });
document.getElementById("text-cancel").addEventListener("click", () => finishText(null));
textDialog.addEventListener("cancel", (e) => { e.preventDefault(); finishText(null); });

document.getElementById("new-folder-btn").addEventListener("click", async () => {
  const name = await askText(t("Name of the new folder:"));
  if (!name) return;
  try {
    const result = await sendJSON("/folders", { name });
    setFolderOpen(result.name, true);
    state.currentFolder = result.name;
  } catch (err) {
    addError(err.message);
  }
  refreshHistory();
});

async function renameFolder(folder) {
  const name = await askText(t("New name for the folder:"), folder);
  if (!name || name === folder) return;
  try {
    await sendJSON("/folders/rename", { old: folder, new: name });
    if (openFolders().has(folder)) { setFolderOpen(folder, false); setFolderOpen(name, true); }
    if (state.currentFolder === folder) state.currentFolder = name;
  } catch (err) {
    addError(err.message);
  }
  refreshHistory();
}

async function deleteFolder(folder, count) {
  const message = count
    ? t("Delete the folder \"{name}\"? Its {chats} will move to Unfiled; no chats are deleted.", { name: folder, chats: plural(count, "chat") })
    : t("Delete the empty folder \"{name}\"?", { name: folder });
  if (!(await askConfirm(message, t("Delete folder")))) return;
  try {
    await sendJSON("/folders/delete", { name: folder });
    if (state.currentFolder === folder) state.currentFolder = "";
  } catch (err) {
    addError(err.message);
  }
  refreshHistory();
}

// On the start page: which folder the next new chat will be saved in.
function updateFolderTarget() {
  const box = document.getElementById("folder-target");
  const folder = state.folders.includes(state.currentFolder) ? state.currentFolder : "";
  box.classList.toggle("hidden", !folder);
  if (!folder) return;
  box.replaceChildren(t("New chat will be saved in 📁 {name}", { name: folder }) + " ");
  const clear = el("button", null, t("(save unfiled instead)"));
  clear.type = "button";
  clear.addEventListener("click", () => { state.currentFolder = ""; updateFolderTarget(); renderHistory(); });
  box.appendChild(clear);
}

// ---------- Selecting several chats to delete at once ----------

const selection = { active: false, ids: new Set(), anchor: null };
const selectBtn = document.getElementById("select-btn");
const selectionBar = document.getElementById("selection-bar");
const selectAllBox = document.getElementById("select-all");
const deleteSelectedBtn = document.getElementById("delete-selected");
const moveSelectedBtn = document.getElementById("move-selected");

function visibleChatIds() {
  return [...historyList.querySelectorAll(".history-item")].map((item) => item.dataset.id).filter(Boolean);
}

function setSelectMode(active) {
  selection.active = active;
  selection.ids.clear();
  selection.anchor = null;
  selectBtn.textContent = active ? t("Done") : t("Select");
  selectionBar.classList.toggle("hidden", !active);
  renderHistory();
}

function toggleSelected(id, range) {
  const ids = visibleChatIds();
  if (range && selection.anchor && ids.includes(selection.anchor)) {
    // Shift-click: select everything between the last clicked chat and this one.
    const [a, b] = [ids.indexOf(selection.anchor), ids.indexOf(id)].sort((x, y) => x - y);
    ids.slice(a, b + 1).forEach((i) => selection.ids.add(i));
  } else if (selection.ids.has(id)) {
    selection.ids.delete(id);
  } else {
    selection.ids.add(id);
  }
  selection.anchor = id;
  renderHistory();
}

function updateSelectionBar() {
  if (!selection.active) return;
  const visible = visibleChatIds();
  const count = selection.ids.size;
  deleteSelectedBtn.textContent = count ? t("Delete ({n})", { n: count }) : t("Delete");
  deleteSelectedBtn.disabled = !count;
  moveSelectedBtn.disabled = !count;
  selectAllBox.checked = visible.length > 0 && visible.every((id) => selection.ids.has(id));
  selectAllBox.indeterminate = !selectAllBox.checked && visible.some((id) => selection.ids.has(id));
}

selectBtn.addEventListener("click", () => setSelectMode(!selection.active));
moveSelectedBtn.addEventListener("click", (e) => {
  e.stopPropagation();
  if (selection.ids.size) openMoveMenu(moveSelectedBtn, [...selection.ids], null);
});
selectAllBox.addEventListener("change", () => {
  const visible = visibleChatIds();
  if (selectAllBox.checked) visible.forEach((id) => selection.ids.add(id));
  else visible.forEach((id) => selection.ids.delete(id));
  renderHistory();
});
deleteSelectedBtn.addEventListener("click", async () => {
  const ids = [...selection.ids];
  if (!ids.length) return;
  if (state.busy && ids.includes(state.pendingChat)) {
    addError(t("Wait for the current analysis to finish before deleting that chat."));
    return;
  }
  const titles = state.sessions.filter((s) => ids.includes(s.id)).map((s) => `• ${s.title}`);
  const shown = titles.slice(0, 8).join("\n") + (titles.length > 8 ? `\n${t("…and {n} more", { n: titles.length - 8 })}` : "");
  if (!(await askConfirm(t("Delete {chats}? This removes them with their uploaded data and charts, and can't be undone.",
    { chats: plural(ids.length, "chat") }) + `\n\n${shown}`, t("Delete")))) return;
  try {
    const result = await sendJSON("/sessions/delete", { ids });
    if (result.skipped.length) addError(result.skipped.map((s) => s.reason).join(" "));
  } catch (err) {
    addError(err.message);
  }
  if (ids.includes(state.sessionId)) newChat();
  setSelectMode(false);
  refreshHistory();
});

function startRename(s, titleEl) {
  const field = el("input", "rename-input");
  field.value = s.title;
  field.maxLength = 100;
  titleEl.replaceWith(field);
  field.focus();
  field.select();

  let done = false;
  const finish = async (save) => {
    if (done) return;
    done = true;
    const name = field.value.trim();
    if (save && name !== s.title) {
      try {
        await sendJSON(`/sessions/${s.id}`, { title: name }, "PATCH");
      } catch (err) {
        addError(err.message);
      }
    }
    refreshHistory();
  };
  field.addEventListener("click", (e) => e.stopPropagation());
  field.addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (e.key === "Enter") { e.preventDefault(); finish(true); }
    if (e.key === "Escape") { e.preventDefault(); finish(false); }
  });
  field.addEventListener("blur", () => finish(true));
}

function updateBadge() {
  const tables = state.dataset ? state.dataset.all_tables : [];
  badge.classList.toggle("hidden", !tables.length);
  if (!tables.length) return;
  const files = [...new Set(tables.map((t) => t.filename))];
  let label = files[0] + (files.length > 1 ? t(" + {n} more", { n: files.length - 1 }) : "");
  if (tables.length === 1) {
    const p = tables[0].profile;
    label += ` · ${num(p.rows)} × ${p.cols}`;
  } else {
    label += ` · ${plural(tables.length, "table")}`;
  }
  badge.textContent = (state.private ? "🔒 " : "") + label;
  badge.title = (state.private ? t("Privacy mode: Claude sees no example values or sample rows") + "\n" : "")
    + tables.map((t) => `${t.name}: ${t.filename}${t.sheet ? ` (${t.sheet})` : ""}`).join("\n");
}

function setCurrentChat(sessionId, dataset, isPrivate = false, teamInfo = null) {
  state.sessionId = sessionId;
  state.dataset = dataset;
  state.private = Boolean(isPrivate);
  state.team = teamInfo;
  // A teammate's chat is read-only: no new questions, files, reports or resets.
  const editable = sessionId && !teamInfo;
  reportBtn.classList.toggle("hidden", !editable);
  autopilotBtn.classList.toggle("hidden", !editable);
  qualityBtn.classList.toggle("hidden", !(editable && dataset && dataset.all_tables.length));
  attachBtn.classList.toggle("hidden", Boolean(teamInfo));
  remember("lastChat", sessionId && (teamInfo ? `team:${sessionId}` : sessionId));
  welcome.classList.toggle("hidden", Boolean(sessionId));
  resetBtn.classList.toggle("hidden", !editable);
  pdfBtn.classList.toggle("hidden", !sessionId);
  attachBtn.title = sessionId ? t("Add more files to this chat") : t("Upload data files");
  updateBadge();
  setBusy(state.busy);
}

async function openChat(id) {
  closeSidebar();
  let data;
  try {
    data = await api(`/sessions/${id}`);
  } catch (err) {
    remember("lastChat", null);
    addError(err.message);
    refreshHistory();
    return;
  }
  clearChat();
  state.currentFolder = data.folder || ""; // new chats go where you're working
  setCurrentChat(id, data.dataset, data.private);
  renderDatasetCard(data.dataset);
  renderTranscript(data.transcript);
  renderHistory();
  input.focus();
}

function renderTranscript(transcript) {
  for (const entry of transcript) {
    if (entry.role === "user") addMessage("user", entry.text).classList.toggle("autopilot", Boolean(entry.autopilot));
    else if (entry.role === "assistant") renderAnswer(entry.data);
    else if (entry.role === "files_added") renderFilesAdded(entry);
    else if (entry.role === "report") renderReport(entry);
    else if (entry.role === "document") renderDocument(entry.doc);
    else if (entry.role === "cleaning") renderCleaning(entry);
    else if (entry.role === "autopilot") renderAutopilotHeader(entry);
    else if (entry.role === "error") addError(entry.text);
  }
}

// ---------- Team sharing ----------

async function openTeamChat(id) {
  closeSidebar();
  let data;
  try {
    data = await api(`/team/chats/${id}`);
  } catch (err) {
    remember("lastChat", null);
    addError(err.message);
    refreshTeam();
    return;
  }
  clearChat();
  setCurrentChat(id, data.dataset, data.private, data.team);
  renderTeamBanner(data.team);
  renderDatasetCard(data.dataset);
  renderTranscript(data.transcript);
  renderHistory();
}

function renderTeamBanner(c) {
  const card = el("div", "card team-banner");
  const info = el("div");
  info.append(el("b", null, "👥 " + t("Shared by {who}", { who: c.mine ? t("you") : c.shared_by })),
    el("div", "meta", `${new Date(c.shared_at * 1000).toLocaleString(LOCALE)} · ${t("read-only")}` +
      (c.includes_data ? "" : ` · ${t("shared without data (view only)")}`)));
  card.appendChild(info);
  if (c.includes_data) {
    const copy = el("button", "primary-btn", t("Make my own copy"));
    copy.type = "button";
    copy.title = t("Copy this chat (with its data) into your saved chats so you can keep analyzing");
    copy.addEventListener("click", async () => {
      copy.disabled = true;
      copy.textContent = t("Copying…");
      try {
        const res = await sendJSON(`/team/chats/${c.id}/copy`, {});
        await refreshHistory();
        openChat(res.session_id);
      } catch (err) {
        addError(err.message);
        copy.disabled = false;
        copy.textContent = t("Make my own copy");
      }
    });
    card.appendChild(copy);
  }
  addMessage("assistant", card);
}

async function stopSharing(id, title) {
  if (!(await askConfirm(t("Stop sharing \"{title}\"? It will disappear from your teammates' lists. " +
    "Copies they already made are not affected.", { title }), t("Stop sharing")))) return false;
  try {
    await api(`/team/chats/${id}`, { method: "DELETE" });
  } catch (err) {
    addError(err.message);
    return false;
  }
  if (state.team && state.sessionId === id) newChat();
  refreshHistory();
  return true;
}

const shareDialog = document.getElementById("share-dialog");
const shareError = document.getElementById("share-error");
const shareDataToggle = document.getElementById("share-data-toggle");
const shareOk = document.getElementById("share-ok");
const shareStop = document.getElementById("share-stop");
let shareTarget = null;

function openShareDialog(s) {
  shareTarget = s;
  document.getElementById("share-title").textContent = t("Share \"{title}\" with your team", { title: s.title });
  document.getElementById("share-status").textContent = s.shared
    ? t("This chat is already shared. Sharing again replaces the team's copy with the current version.")
    : t("Teammates will see it under \"Team chats\" once Google Drive has synced it (usually within a minute).");
  // Privacy-mode chats default to sharing without data.
  shareDataToggle.checked = !s.private;
  shareOk.textContent = s.shared ? t("Update shared copy") : t("Share");
  shareStop.classList.toggle("hidden", !s.shared);
  shareError.classList.add("hidden");
  shareDialog.showModal();
}

shareOk.addEventListener("click", async () => {
  shareOk.disabled = true;
  try {
    await sendJSON(`/sessions/${shareTarget.id}/share`, { include_data: shareDataToggle.checked });
    shareDialog.close();
    refreshHistory();
  } catch (err) {
    shareError.textContent = err.message;
    shareError.classList.remove("hidden");
  } finally {
    shareOk.disabled = false;
  }
});
shareStop.addEventListener("click", async () => {
  shareDialog.close();
  await stopSharing(shareTarget.id, shareTarget.title);
});
document.getElementById("share-cancel").addEventListener("click", () => shareDialog.close());

const settingsDialog = document.getElementById("settings-dialog");
const settingsError = document.getElementById("settings-error");

settingsBtn.addEventListener("click", async () => {
  settingsError.classList.add("hidden");
  try {
    const s = await api("/settings");
    document.getElementById("team-folder-input").value = s.team_folder;
    document.getElementById("user-name-input").value = s.user_name;
  } catch (_) { /* show empty form */ }
  settingsDialog.showModal();
});
document.getElementById("settings-cancel").addEventListener("click", () => settingsDialog.close());
document.getElementById("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await sendJSON("/settings", {
      team_folder: document.getElementById("team-folder-input").value,
      user_name: document.getElementById("user-name-input").value,
    });
    settingsDialog.close();
    refreshTeam();
  } catch (err) {
    settingsError.textContent = err.message;
    settingsError.classList.remove("hidden");
  }
});

function newChat() {
  closeSidebar();
  clearChat();
  setCurrentChat(null, null);
  renderHistory();
}

async function deleteChat(id, title) {
  if (state.busy && id === state.pendingChat) {
    addError(t("Wait for the current analysis to finish before deleting this chat."));
    return;
  }
  if (!(await askConfirm(t("Delete \"{title}\"? This removes the chat, its uploaded data, and its charts.", { title }),
    t("Delete")))) return;
  try {
    await api(`/sessions/${id}`, { method: "DELETE" });
  } catch (err) {
    addError(err.message);
  }
  if (id === state.sessionId) newChat();
  refreshHistory();
}

// Sidebar visibility: a collapsible column on wide screens, a drawer on narrow ones.
const narrowScreen = () => matchMedia("(max-width: 800px)").matches;
function openSidebar() { sidebar.classList.add("open"); scrim.classList.remove("hidden"); }
function closeSidebar() { sidebar.classList.remove("open"); scrim.classList.add("hidden"); }
function setCollapsed(collapsed) {
  document.body.classList.toggle("sidebar-collapsed", collapsed);
  remember("sidebarCollapsed", collapsed ? "1" : null);
}

menuBtn.addEventListener("click", () => (narrowScreen() ? openSidebar() : setCollapsed(false)));
collapseBtn.addEventListener("click", () => (narrowScreen() ? closeSidebar() : setCollapsed(true)));
scrim.addEventListener("click", closeSidebar);
newChatBtn.addEventListener("click", newChat);
searchBox.addEventListener("input", renderHistory);

// ---------- Upload ----------

async function uploadFiles(fileList) {
  const files = Array.from(fileList || []);
  fileInput.value = "";
  if (!files.length) return;
  if (state.team) {
    addError(t("This is a teammate's read-only chat. Click \"＋ New chat\" to start your own with these files."));
    return;
  }
  if (state.busy) {
    addError(t("Please wait for the current request to finish before uploading more files."));
    return;
  }
  const bad = files.filter((f) => !ALLOWED_EXTENSIONS.includes(extension(f.name)));
  if (bad.length) {
    addError(t("Unsupported file type: {files}. Data: .csv, .tsv, .txt, .xlsx, .xls, .json, .jsonl, .xml. Reports: .pdf, .docx.",
      { files: bad.map((f) => f.name).join(", ") }));
    return;
  }
  const docs = files.filter((f) => DOC_EXTENSIONS.includes(extension(f.name)));
  const isPrivate = state.sessionId ? state.private : privacyToggle.checked;
  if (docs.length && isPrivate && !(await askConfirm(
    t("Privacy mode is on, but reading a report means sending its full contents ({files}) to Claude. Continue?",
      { files: docs.map((f) => f.name).join(", ") }), t("Send to Claude")))) return;

  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  if (!state.sessionId) {
    form.append("private", privacyToggle.checked ? "true" : "false");
    if (state.folders.includes(state.currentFolder)) form.append("folder", state.currentFolder);
  }
  const label = files.length === 1 ? files[0].name : plural(files.length, "file");
  const verb = docs.length ? t("Reading") : (state.sessionId ? t("Adding") : t("Uploading and profiling"));

  // In an open chat, files are added to it; otherwise they start a new chat.
  const chatId = state.sessionId;
  if (!chatId) {
    clearChat();
    welcome.classList.add("hidden");
  }
  state.pendingChat = chatId;
  setBusy(true);
  const stop = showThinking(`${verb} ${label}…`);
  const stillHere = () => state.sessionId === chatId;

  try {
    if (chatId) {
      const data = await api(`/sessions/${chatId}/files`, { method: "POST", body: form });
      stop();
      if (stillHere()) {
        state.dataset = data.dataset;
        setCurrentChat(chatId, data.dataset, state.private);
        if (data.added) renderFilesAdded(data.added);
        (data.documents || []).forEach(renderDocument);
      }
    } else {
      const data = await api("/upload", { method: "POST", body: form });
      stop();
      if (stillHere()) {
        setCurrentChat(data.session_id, data.dataset, data.private);
        renderDatasetCard(data.dataset);
        (data.documents || []).forEach(renderDocument);
      }
    }
  } catch (err) {
    stop();
    if (stillHere()) {
      addError(err.message);
      if (!state.sessionId) welcome.classList.remove("hidden");
    }
  } finally {
    state.pendingChat = null;
    setBusy(false);
    refreshHistory();
    if (stillHere()) input.focus();
  }
}

function columnTable(profile) {
  const wrap = el("div", "col-table-wrap");
  const table = el("table", "col-table");
  table.appendChild(tableHead(["Column", "Type", "Missing", "Unique", "Range / examples"]));
  const tbody = el("tbody");
  for (const c of profile.columns) {
    const tr = el("tr");
    const range = c.mean !== undefined
      ? t("{min} – {max} (mean {mean})", { min: c.min, max: c.max, mean: c.mean })
      : c.examples.map(String).join(", ");
    const missing = el("td", c.missing_pct > 20 ? "warn" : null, `${c.missing_pct}%`);
    tr.append(el("td", null, c.name), el("td", null, c.dtype), missing,
      el("td", null, num(c.unique)), el("td", null, range));
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  wrap.appendChild(table);
  return wrap;
}

// A table header row with translated column titles.
function tableHead(titles) {
  const head = el("thead");
  const row = el("tr");
  titles.forEach((title) => row.appendChild(el("th", null, t(title))));
  head.appendChild(row);
  return head;
}

function tableSection(tbl, open) {
  const section = el("details", "table-section");
  section.open = open;
  const summary = el("summary");
  const p = tbl.profile;
  summary.append(el("span", "table-name", tbl.name), " ",
    `${tbl.filename}${tbl.sheet ? ` (${t("sheet")} "${tbl.sheet}")` : ""} `,
    el("span", "table-meta", `· ${t("{rows} rows × {cols} columns", { rows: num(p.rows), cols: p.cols })} · `),
    tableDownloadLink(tbl.name, "⬇ CSV"));
  section.appendChild(summary);

  const notes = [];
  if (tbl.note) notes.push(tbl.note);
  if (p.duplicate_rows) notes.push(`${plural(p.duplicate_rows, "duplicate row")}.`);
  if (notes.length) section.appendChild(el("div", "note", notes.join(" ")));
  section.appendChild(columnTable(p));
  return section;
}

// False for a teammate's chat shared without its data (nothing to download).
const hasData = () => !(state.team && !state.team.includes_data);

// Download link for a table's *current* version (includes changes made in the chat).
function tableDownloadLink(name, text) {
  if (!hasData()) return el("span", "table-meta", t("data not shared"));
  const link = el("a", "download-link", text);
  link.href = `/sessions/${state.sessionId}/tables/${encodeURIComponent(name)}/csv`;
  link.download = `${name}.csv`;
  link.title = t("Download the current version of {name} as CSV", { name });
  link.addEventListener("click", (e) => e.stopPropagation()); // don't toggle the <details>
  return link;
}

function joinHints(hints) {
  const box = el("div", "join-hints");
  box.appendChild(el("div", "label", t("Possible join keys")));
  const list = el("ul");
  for (const h of hints) {
    const cols = h.left_col === h.right_col ? h.left_col : `${h.left_col} / ${h.right_col}`;
    list.appendChild(el("li", null, t("{left} ↔ {right} on \"{cols}\": {pct}% of {right} values found in {left}",
      { left: h.left, right: h.right, cols, pct: h.right_in_left_pct })));
  }
  box.appendChild(list);
  return box;
}

function renderDatasetCard(dataset) {
  // Tables pulled out of uploaded reports are shown on each report's own card.
  const tables = dataset.tables.filter((t) => !t.from_document);
  if (!tables.length) return;
  const card = el("div", "card");
  if (tables.length === 1) {
    card.appendChild(el("h2", null, tables[0].filename));
  } else {
    const files = new Set(tables.map((t) => t.filename)).size;
    card.appendChild(el("h2", null, t("{tables} from {files}",
      { tables: plural(tables.length, "table"), files: plural(files, "file") })));
  }

  if (dataset.overview) card.appendChild(renderMarkdown(dataset.overview));
  else if (dataset.overview_error) {
    card.appendChild(el("div", "error-box", t("AI overview unavailable: {error}", { error: dataset.overview_error })));
  }

  tables.forEach((t) => card.appendChild(tableSection(t, tables.length === 1)));

  const initialNames = new Set(tables.map((t) => t.name));
  const hints = (dataset.join_hints || []).filter((h) => initialNames.has(h.left) && initialNames.has(h.right));
  if (hints.length) card.appendChild(joinHints(hints));

  if (dataset.suggested_questions && dataset.suggested_questions.length) {
    card.appendChild(el("div", "label", t("Try asking")));
    const chips = el("div", "chips");
    for (const q of dataset.suggested_questions) {
      const chip = el("button", "chip", q);
      chip.type = "button";
      chip.addEventListener("click", () => sendMessage(q));
      chips.appendChild(chip);
    }
    card.appendChild(chips);
  }

  addMessage("assistant", card);
}

function renderFilesAdded(entry) {
  const card = el("div", "card");
  const files = [...new Set(entry.tables.map((t) => t.filename))];
  card.appendChild(el("h2", null, t("Added {files}", { files: files.join(", ") })));
  const names = entry.tables.map((tbl) => tbl.name).join(", ");
  card.appendChild(el("div", "meta", entry.tables.length === 1
    ? t("Available to the assistant as: {names}. Ask a question that uses it, e.g. to combine with your other data.", { names })
    : t("Available to the assistant as: {names}. Ask a question that uses them, e.g. to combine with your other data.", { names })));
  entry.tables.forEach((tbl) => card.appendChild(tableSection(tbl, entry.tables.length === 1)));
  if (entry.join_hints && entry.join_hints.length) card.appendChild(joinHints(entry.join_hints));
  addMessage("assistant", card);
}

// ---------- Chat ----------

// POST and read a stream of newline-delimited JSON events, calling onEvent for each.
async function streamEvents(url, body, onEvent) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.error || data.detail || t("Request failed ({status})", { status: res.status }));
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let newline;
    while ((newline = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, newline);
      buffer = buffer.slice(newline + 1);
      if (line.trim()) onEvent(JSON.parse(line));
    }
  }
}

// A placeholder message that fills in as the analysis runs: Claude's notes,
// each code run with its output and charts, and a status line with a timer.
function liveRun(heading) {
  const wrap = el("div");
  if (heading) wrap.appendChild(el("div", "autopilot-step", heading));
  const log = el("div", "live-log");
  const status = el("div", "thinking");
  const dots = el("span", "dots");
  dots.innerHTML = "<span></span><span></span><span></span>";
  const statusText = el("span", null, t("Thinking…"));
  const cost = el("span", "live-cost");
  status.append(dots, statusText, cost);
  wrap.append(log, status);
  const msg = addMessage("assistant", wrap);
  const start = Date.now();
  let label = t("Thinking…");
  const tick = () => { statusText.textContent = `${label} ${Math.round((Date.now() - start) / 1000)}s`; };
  const timer = setInterval(tick, 1000);
  const steps = {};

  return {
    handle(ev) {
      if (ev.type === "status") { label = t(ev.text); tick(); }
      else if (ev.type === "note") log.appendChild(renderMarkdown(ev.text)).classList.add("live-note");
      else if (ev.type === "code") {
        const box = el("details", "live-step");
        const summary = el("summary", null, t("Run {n}: running…", { n: ev.index + 1 }));
        const body = el("div", "step");
        body.append(el("div", "label", t("Code")), el("pre", null, ev.code));
        box.append(summary, body);
        log.appendChild(box);
        steps[ev.index] = { box, summary, body };
      } else if (ev.type === "result") {
        const s = steps[ev.index];
        if (!s) return;
        const r = ev.step;
        s.summary.textContent = t("Run {n}: {outcome}", {
          n: ev.index + 1, outcome: r.error ? t("✗ error (Claude will try to fix it)") : t("✓ done"),
        }) + (r.charts.length ? ` · ${plural(r.charts.length, "chart")}` : "");
        if (r.stdout && r.stdout.trim()) {
          s.body.append(el("div", "label", t("Output")), el("pre", null, r.stdout.slice(0, 3000)));
        }
        if (r.error) s.body.append(el("div", "label", t("Error")), el("pre", "err", r.error));
        if (r.charts.length) {
          const charts = el("div", "live-charts");
          for (const url of r.charts) { const img = el("img"); img.src = url; charts.appendChild(img); }
          s.box.appendChild(charts);
        }
      } else if (ev.type === "cost") {
        cost.textContent = t("≈ ${usd} so far", { usd: ev.usd.toFixed(2) });
      }
      scrollToBottom();
    },
    finish() { clearInterval(timer); msg.remove(); },
  };
}

const stopBtn = document.getElementById("stop-btn");
function showStop(visible) {
  stopBtn.classList.toggle("hidden", !visible);
  sendBtn.classList.toggle("hidden", visible);
  stopBtn.disabled = false;
  stopBtn.textContent = t("■ Stop");
}
stopBtn.addEventListener("click", async () => {
  if (!state.pendingChat) return;
  stopBtn.disabled = true;
  stopBtn.textContent = t("Stopping…");
  try { await sendJSON(`/sessions/${state.pendingChat}/stop`, {}); } catch (_) { /* run already ended */ }
});

async function sendMessage(text) {
  text = (text || "").trim();
  if (!text || !state.sessionId || state.busy || state.team) return;

  const chatId = state.sessionId;
  addMessage("user", text);
  input.value = "";
  autosize();
  state.pendingChat = chatId;
  setBusy(true);
  showStop(true);
  const live = liveRun();

  // If the user switched to another chat meanwhile, don't draw the result there;
  // the server has saved it, so it shows up when they reopen this chat.
  const stillHere = () => state.sessionId === chatId;
  try {
    await streamEvents("/chat/stream", { session_id: chatId, message: text }, (ev) => {
      if (!stillHere()) return;
      if (ev.type === "done") { live.finish(); renderAnswer(ev.result); }
      else if (ev.type === "error") { live.finish(); addError(ev.error); }
      else live.handle(ev);
    });
  } catch (err) {
    if (stillHere()) addError(err.message);
  } finally {
    live.finish();
    state.pendingChat = null;
    showStop(false);
    setBusy(false);
    refreshHistory(); // title and "last used" time may have changed
    if (stillHere()) input.focus();
  }
}

function renderAnswer(data) {
  const wrap = el("div");

  if (data.charts && data.charts.length) {
    const charts = el("div", "charts");
    data.charts.forEach((url) => charts.appendChild(chartFigure(url)));
    wrap.appendChild(charts);
  }

  wrap.appendChild(renderMarkdown(data.answer));

  // Files Claude saved with export_csv()
  if (data.files && data.files.length && hasData()) {
    const files = el("div", "files");
    for (const f of data.files) {
      const chip = el("a", "file-chip");
      chip.href = `/sessions/${state.sessionId}/exports/${encodeURIComponent(f.filename)}`;
      chip.download = f.filename;
      chip.append("⬇ ", f.filename, el("span", "file-meta",
        t("{rows} rows × {cols} columns", { rows: num(f.rows), cols: f.cols })));
      files.appendChild(chip);
    }
    wrap.appendChild(files);
  }

  // Models Claude saved with export_model(): zip with the model, predict.py, train_model.py
  if (data.models && data.models.length && hasData()) {
    const models = el("div", "files");
    for (const m of data.models) {
      const chip = el("a", "file-chip");
      chip.href = `/sessions/${state.sessionId}/models/${encodeURIComponent(m.name)}/zip`;
      chip.download = `${m.name}.zip`;
      chip.title = t("Model + predict.py + train_model.py + README. Run it on your own computer; see README.txt inside.");
      const what = m.target ? t("{task}, predicts {target}", { task: t(m.task), target: m.target }) : t(m.task);
      chip.append("⬇ ", `${m.name}.zip`, el("span", "file-meta", `${t("model")} · ${what}`));
      models.appendChild(chip);
    }
    wrap.appendChild(models);
  }

  if (data.steps && data.steps.length) wrap.appendChild(renderSteps(data.steps, data.stopped));

  addMessage("assistant", wrap);

  // Chats saved before multi-file support stored a single df shape instead.
  const changed = data.changed_tables
    || (data.dataset_changed && data.shape ? { df: data.shape } : {});
  const names = Object.keys(changed);
  if (names.length) {
    const note = el("span");
    note.append(t("Data updated: "));
    names.forEach((name, i) => {
      const shape = changed[name];
      note.append(`${i ? "; " : ""}${t("{name} now {rows} rows × {cols} columns", { name, rows: num(shape[0]), cols: shape[1] })} (`,
        tableDownloadLink(name, t("download CSV")), ")");
    });
    note.append(t(". Use \"Start over\" to restore the original data."));
    addMessage("system", note);
  }
}

// ---------- Charts: download + click-to-edit titles and axis labels ----------

function chartFigure(url) {
  const name = url.split("/").pop().replace(/\.png.*$/, "");
  const figure = el("div", "chart");
  const frame = el("div", "chart-frame");
  const img = el("img");
  img.src = url;
  img.alt = t("Generated chart");
  img.loading = "lazy";
  img.addEventListener("click", () => openLightbox(img.src, name));
  img.addEventListener("load", scrollToBottom, { once: true });
  frame.appendChild(img);

  const tools = el("div", "chart-tools");
  const editBtn = el("button", "chart-btn hidden", t("✎ Edit labels"));
  editBtn.type = "button";
  editBtn.title = t("Edit the chart's title and axis labels (or click the text on the chart)");
  const download = el("a", "chart-btn", "⬇ PNG");
  download.href = `/charts/${name}/download`;
  download.download = "";
  download.title = t("Download a high-resolution PNG");
  tools.append(editBtn, download);
  figure.append(frame, tools);

  const chart = { name, url, frame, img, editBtn, figure, meta: null, form: null };
  editBtn.addEventListener("click", () => toggleLabelForm(chart));
  api(`/charts/${name}/meta`).then((meta) => {
    chart.meta = meta;
    if (meta.editable) {
      editBtn.classList.remove("hidden");
      drawHotspots(chart);
    }
  }).catch(() => { /* chart made before editing existed: download only */ });
  return figure;
}

function drawHotspots(chart) {
  chart.frame.querySelectorAll(".hotspot").forEach((h) => h.remove());
  for (const field of chart.meta.fields) {
    if (!field.box) continue;
    const spot = el("button", "hotspot");
    spot.type = "button";
    spot.title = t("Click to edit: {label}", { label: fieldLabel(field.label) });
    spot.setAttribute("aria-label", `${fieldLabel(field.label)}: ${field.text}`);
    Object.assign(spot.style, {
      left: `${field.box.left * 100}%`,
      top: `${field.box.top * 100}%`,
      width: `${field.box.width * 100}%`,
      height: `${field.box.height * 100}%`,
    });
    spot.addEventListener("click", (e) => { e.stopPropagation(); editInPlace(chart, field); });
    chart.frame.appendChild(spot);
  }
}

function editInPlace(chart, field) {
  chart.frame.querySelectorAll(".label-input").forEach((i) => i.remove());
  const box = field.box;
  const labelInput = el("input", "label-input");
  labelInput.value = field.text;
  labelInput.setAttribute("aria-label", fieldLabel(field.label));
  // Rotated y-axis labels are tall and thin; put the editor next to them, horizontally.
  const vertical = box.height > box.width;
  Object.assign(labelInput.style, {
    left: `${box.left * 100}%`,
    top: vertical ? `${(box.top + box.height / 2) * 100}%` : `${box.top * 100}%`,
    width: vertical ? "260px" : `${Math.max(box.width * 100, 30)}%`,
    transform: vertical ? "translateY(-50%)" : "translateY(-15%)",
  });
  chart.frame.appendChild(labelInput);
  labelInput.focus();
  labelInput.select();

  let done = false;
  const finish = (save) => {
    if (done) return;
    done = true;
    labelInput.remove();
    if (save && labelInput.value !== field.text) saveLabels(chart, { [field.id]: labelInput.value });
  };
  labelInput.addEventListener("click", (e) => e.stopPropagation());
  labelInput.addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (e.key === "Enter") { e.preventDefault(); finish(true); }
    if (e.key === "Escape") { e.preventDefault(); finish(false); }
  });
  labelInput.addEventListener("blur", () => finish(true));
}

function toggleLabelForm(chart) {
  if (chart.form) { chart.form.remove(); chart.form = null; return; }
  const form = el("form", "label-form");
  const inputs = {};
  for (const field of chart.meta.fields) {
    const id = `lbl-${chart.name}-${field.id.replace(/\W/g, "-")}`;
    const label = el("label", null, fieldLabel(field.label));
    label.htmlFor = id;
    const input = el("input");
    input.id = id;
    input.value = field.text;
    input.placeholder = t("(none)");
    inputs[field.id] = input;
    form.append(label, input);
  }
  const actions = el("div", "form-actions");
  const cancel = el("button", "ghost-btn", t("Cancel"));
  cancel.type = "button";
  cancel.addEventListener("click", () => toggleLabelForm(chart));
  const save = el("button", "primary-btn", t("Save labels"));
  save.type = "submit";
  actions.append(cancel, save);
  form.appendChild(actions);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const changes = {};
    for (const field of chart.meta.fields) {
      if (inputs[field.id].value !== field.text) changes[field.id] = inputs[field.id].value;
    }
    if (Object.keys(changes).length) await saveLabels(chart, changes);
    toggleLabelForm(chart);
  });
  chart.figure.appendChild(form);
  chart.form = form;
  form.querySelector("input")?.focus();
}

async function saveLabels(chart, changes) {
  chart.frame.classList.add("saving");
  try {
    const meta = await sendJSON(`/charts/${chart.name}/labels`, { labels: changes });
    chart.meta = meta;
    // Same file name, new picture: bust the browser cache, then redraw click targets.
    chart.img.addEventListener("load", () => drawHotspots(chart), { once: true });
    chart.img.src = `${chart.url}?v=${Date.now()}`;
  } catch (err) {
    addError(err.message);
  } finally {
    chart.frame.classList.remove("saving");
  }
}

function renderSteps(steps, stopped = false) {
  const details = el("details", "steps");
  const failed = steps.filter((s) => s.error).length;
  const extra = stopped ? `, ${t("stopped")}` : failed ? `, ${plural(failed, "self-corrected error")}` : "";
  const summary = t("Show analysis code ({runs})", { runs: plural(steps.length, "run") + extra });
  details.appendChild(el("summary", null, summary));

  steps.forEach((s, i) => {
    const step = el("div", "step");
    const title = el("div", "step-title");
    title.append(t("Run {n}", { n: i + 1 }) + " ");
    title.appendChild(el("span", s.error ? "fail" : "ok", s.error ? t("✗ error") : t("✓ ok")));
    if (s.charts.length) title.append(` · ${plural(s.charts.length, "chart")}`);
    step.appendChild(title);

    if (s.note) step.appendChild(renderMarkdown(s.note)).classList.add("step-note");

    step.appendChild(el("div", "label", t("Code")));
    step.appendChild(el("pre", null, s.code));
    if (s.stdout && s.stdout.trim()) {
      step.appendChild(el("div", "label", t("Output")));
      step.appendChild(el("pre", null, s.stdout));
    }
    if (s.error) {
      step.appendChild(el("div", "label", t("Error")));
      step.appendChild(el("pre", "err", s.error));
    }
    details.appendChild(step);
  });
  return details;
}

// ---------- Uploaded reports (PDF / Word) ----------

function renderDocument(doc) {
  const card = el("div", "card doc-card");
  card.appendChild(el("div", "label", t("Uploaded report")));
  card.appendChild(el("h2", null, doc.title || doc.filename));
  const meta = [doc.filename, doc.document_type, doc.period, doc.pages ? plural(doc.pages, "page") : null].filter(Boolean);
  card.appendChild(el("div", "meta", meta.join(" · ")));
  card.appendChild(renderMarkdown(doc.summary));

  if (doc.key_figures && doc.key_figures.length) {
    card.appendChild(el("div", "label", t("Key figures")));
    const wrap = el("div", "col-table-wrap figures");
    const table = el("table", "col-table");
    table.appendChild(tableHead(["Figure", "Value", "Context"]));
    const body = el("tbody");
    for (const f of doc.key_figures) {
      const tr = el("tr");
      tr.append(el("td", null, f.label), el("td", null, f.value), el("td", null, f.context));
      body.appendChild(tr);
    }
    table.appendChild(body);
    wrap.appendChild(table);
    card.appendChild(wrap);
  }
  if (doc.methodology) card.appendChild(el("p", "note", t("Method: {m}", { m: doc.methodology })));
  if (doc.caveats && doc.caveats.length) {
    card.appendChild(el("div", "label", t("Caveats")));
    const list = el("ul");
    doc.caveats.forEach((c) => list.appendChild(el("li", null, c)));
    card.appendChild(list);
  }

  const tables = (state.dataset ? state.dataset.all_tables : []).filter((tbl) => doc.tables.includes(tbl.name));
  if (tables.length) {
    card.appendChild(el("div", "label", t("Tables extracted ({n}), now available for analysis", { n: tables.length })));
    tables.forEach((tbl) => card.appendChild(tableSection(tbl, false)));
    if (doc.kind === "pdf") {
      card.appendChild(el("div", "note", t("Tables were read from the PDF by the AI; spot-check important numbers.")));
    }
  }
  card.appendChild(el("div", "note", t("Ask questions about this report, or compare it with your data.")));
  addMessage("assistant", card);
}

// ---------- Data quality check ----------

function renderCleaning(entry) {
  const card = el("div", "card");
  card.appendChild(el("b", null, t("🧹 Data cleaning applied")));
  const list = el("ul");
  entry.changes.forEach((c) => list.appendChild(el("li", null, c)));
  card.appendChild(list);
  const links = el("div", "note");
  Object.entries(entry.shapes || {}).forEach(([name, shape], i) => {
    links.append(i ? " · " : "", `${name}: ${t("{rows} rows × {cols} columns", { rows: num(shape[0]), cols: shape[1] })} `,
      tableDownloadLink(name, `(${t("download CSV")})`));
  });
  card.appendChild(links);
  addMessage("assistant", card);
}

qualityBtn.addEventListener("click", async () => {
  if (!state.sessionId || state.busy) return;
  const chatId = state.sessionId;
  setBusy(true);
  const stop = showThinking(t("Checking data quality…"));
  let data;
  try {
    data = await api(`/sessions/${chatId}/quality`);
  } catch (err) {
    stop();
    addError(err.message);
    setBusy(false);
    return;
  }
  stop();
  setBusy(false);
  if (state.sessionId !== chatId) return;
  if (!data.issues.length) {
    addMessage("system", t("🧹 No data quality issues found."));
    return;
  }
  renderQualityReview(chatId, data.issues);
});

function renderQualityReview(chatId, issues) {
  const card = el("div", "card");
  card.appendChild(el("h2", null, t("🧹 Data quality review")));
  card.appendChild(el("div", "meta",
    t("{issues} found. Choose what to do with each; nothing changes until you click Apply.",
      { issues: plural(issues.length, "issue") })));

  const controls = [];
  for (const issue of issues) {
    const row = el("div", "quality-issue");
    const title = el("div", "issue-title");
    title.append(el("span", "table-tag", issue.table), issue.title);
    row.append(title, el("div", "issue-detail", issue.detail));
    if (issue.examples.length) row.appendChild(el("div", "issue-examples", t("e.g. ") + issue.examples.join(", ")));

    const select = el("select");
    select.setAttribute("aria-label", t("Fix for {title}", { title: issue.title }));
    issue.options.forEach((o, i) => {
      const option = el("option", null, o.label + (o.recommended && o.id !== "leave" ? t(" (recommended)") : ""));
      option.value = String(i);
      select.appendChild(option);
    });
    const value = el("input", "hidden");
    value.placeholder = t("Value to fill in");
    const effect = el("div", "issue-effect");
    const update = () => {
      const o = issue.options[Number(select.value)];
      value.classList.toggle("hidden", !o.needs_value);
      effect.textContent = o.id === "leave" ? "" : o.effect;
    };
    select.addEventListener("change", update);
    update();
    row.append(select, value, effect);
    card.appendChild(row);
    controls.push({ issue, select, value });
  }

  const actions = el("div", "quality-actions");
  const close = el("button", "ghost-btn", t("Close"));
  close.type = "button";
  close.addEventListener("click", () => card.closest(".msg").remove());
  const apply = el("button", "primary-btn", t("Apply selected changes"));
  apply.type = "button";
  apply.addEventListener("click", async () => {
    const chosen = controls
      .map(({ issue, select, value }) => ({ issue, option: issue.options[Number(select.value)], value: value.value }))
      .filter((c) => c.option.id !== "leave");
    if (!chosen.length) { addError(t("No changes selected: every issue is set to \"Leave as is\".")); return; }
    const missingValue = chosen.find((c) => c.option.needs_value && !c.value.trim());
    if (missingValue) { addError(t("Type a value to fill in for: {title}", { title: missingValue.issue.title })); return; }
    const summary = chosen.map((c) => `• ${c.issue.table}: ${c.option.label} — ${c.option.effect}`).join("\n");
    if (!(await askConfirm(t("Apply these {changes}? (\"Start over\" can restore the original data.)",
      { changes: plural(chosen.length, "change") }) + `\n\n${summary}`, t("Apply changes")))) return;

    apply.disabled = true;
    const choices = {};
    chosen.forEach((c) => { choices[c.issue.id] = { option: c.option.id, value: c.value }; });
    try {
      const result = await sendJSON(`/sessions/${chatId}/quality/apply`, { choices });
      actions.replaceChildren(el("div", "note", t("Applied. See the summary below.")));
      card.querySelectorAll("select, input").forEach((c) => { c.disabled = true; });
      state.dataset = result.dataset;
      updateBadge();
      renderCleaning(result);
    } catch (err) {
      addError(err.message);
      apply.disabled = false;
    }
  });
  actions.append(close, apply);
  card.appendChild(actions);
  addMessage("assistant", card);
}

// ---------- Autopilot ----------

const autopilotDialog = document.getElementById("autopilot-dialog");
const autopilotGoal = document.getElementById("autopilot-goal");
const autopilotSteps = document.getElementById("autopilot-steps");
const autopilotError = document.getElementById("autopilot-error");
const autopilotDraft = document.getElementById("autopilot-draft");
const autopilotRun = document.getElementById("autopilot-run");
let autopilotMax = 14;

function autopilotShowError(message) {
  autopilotError.textContent = message;
  autopilotError.classList.toggle("hidden", !message);
}

function planStepItem(step) {
  const li = el("li", "plan-step");
  const fields = el("div", "plan-step-fields");
  const title = el("input");
  title.value = step.title;
  title.placeholder = t("Step title");
  const description = el("textarea");
  description.value = step.description;
  description.rows = 2;
  description.placeholder = t("What to analyze and why");
  description.addEventListener("input", () => fitHeight(description));
  fields.append(title, description);
  const tools = el("div", "plan-step-tools");
  for (const [symbol, label, action] of [["↑", "Move up", () => li.previousElementSibling?.before(li)],
                                         ["↓", "Move down", () => li.nextElementSibling?.after(li)],
                                         ["✕", "Remove step", () => { li.remove(); updateRunLabel(); }]]) {
    const b = el("button", null, symbol);
    b.type = "button";
    b.title = t(label);
    b.dataset.action = label; // stable hook, independent of the interface language
    b.setAttribute("aria-label", t(label));
    b.addEventListener("click", action);
    tools.appendChild(b);
  }
  li.append(fields, tools);
  return li;
}

// Grow a text box to show all its text (up to a limit), so plan steps aren't cut off.
function fitHeight(box) {
  box.style.height = "auto";
  box.style.height = Math.min(box.scrollHeight + 2, 220) + "px";
}

function planSteps() {
  return [...autopilotSteps.children].map((li) => ({
    title: li.querySelector("input").value.trim(),
    description: li.querySelector("textarea").value.trim(),
  })).filter((s) => s.title);
}

function updateRunLabel() {
  const n = autopilotSteps.children.length;
  autopilotRun.textContent = t("Run plan ({steps} + wrap-up)", { steps: plural(n, "step") });
  document.getElementById("autopilot-add").disabled = n >= autopilotMax;
}

autopilotBtn.addEventListener("click", () => {
  if (!state.sessionId || state.busy) return;
  autopilotShowError("");
  document.getElementById("autopilot-plan").classList.add("hidden");
  autopilotRun.classList.add("hidden");
  autopilotDraft.textContent = t("Draft plan");
  autopilotDialog.showModal();
  autopilotGoal.focus();
});
document.getElementById("autopilot-cancel").addEventListener("click", () => autopilotDialog.close());
document.getElementById("autopilot-add").addEventListener("click", () => {
  autopilotSteps.appendChild(planStepItem({ title: "", description: "" }));
  updateRunLabel();
  autopilotSteps.lastElementChild.querySelector("input").focus();
});

autopilotDraft.addEventListener("click", async () => {
  const goal = autopilotGoal.value.trim();
  if (!goal) { autopilotShowError(t("Describe the goal first.")); return; }
  autopilotShowError("");
  autopilotDraft.disabled = true;
  autopilotDraft.textContent = t("Drafting…");
  try {
    const plan = await sendJSON(`/sessions/${state.sessionId}/autopilot/plan`, { goal });
    autopilotMax = plan.max_steps;
    document.getElementById("autopilot-approach").textContent = plan.approach;
    autopilotSteps.replaceChildren(...plan.steps.map(planStepItem));
    document.getElementById("autopilot-note").textContent = t(
      "Planning cost ≈ ${usd}. A full run usually takes several minutes and roughly $0.50–$2; " +
      "the cost so far is shown while it runs, and you can press Stop at any time.", { usd: plan.usd.toFixed(2) });
    document.getElementById("autopilot-plan").classList.remove("hidden");
    autopilotSteps.querySelectorAll("textarea").forEach(fitHeight); // now visible, so heights can be measured
    autopilotRun.classList.remove("hidden");
    autopilotDraft.textContent = t("Re-draft plan");
    updateRunLabel();
  } catch (err) {
    autopilotShowError(err.message);
    autopilotDraft.textContent = t("Draft plan");
  } finally {
    autopilotDraft.disabled = false;
  }
});

autopilotRun.addEventListener("click", () => {
  const steps = planSteps();
  if (!steps.length) { autopilotShowError(t("Add at least one step.")); return; }
  autopilotDialog.close();
  runAutopilot(autopilotGoal.value.trim(), steps);
});

function renderAutopilotHeader(entry) {
  const card = el("div", "card");
  card.appendChild(el("div", "label", "🚀 " + t("Autopilot")));
  card.appendChild(el("h2", null, entry.goal));
  const list = el("ol");
  entry.steps.forEach((s) => list.appendChild(el("li", null, s.title)));
  list.appendChild(el("li", null, t("Wrap-up: conclusions and recommendations")));
  card.appendChild(list);
  addMessage("assistant", card);
}

async function runAutopilot(goal, steps) {
  if (!state.sessionId || state.busy) return;
  const chatId = state.sessionId;
  const stillHere = () => state.sessionId === chatId;
  state.pendingChat = chatId;
  setBusy(true);
  showStop(true);
  let live = null;
  let cost = 0;
  const endLive = () => { if (live) { live.finish(); live = null; } };
  try {
    await streamEvents(`/sessions/${chatId}/autopilot/run`, { goal, steps }, (ev) => {
      if (!stillHere()) return;
      if (ev.type === "autopilot_start") renderAutopilotHeader(ev);
      else if (ev.type === "step_start") {
        addMessage("user", `${ev.heading}. ${ev.description}`).classList.add("autopilot");
        live = liveRun(ev.heading);
        live.handle({ type: "cost", usd: cost });
      } else if (ev.type === "step_done") { endLive(); renderAnswer(ev.result); }
      else if (ev.type === "cost") { cost = ev.usd; if (live) live.handle(ev); }
      else if (ev.type === "report") { endLive(); renderReport(ev.entry); }
      else if (ev.type === "autopilot_done") {
        endLive();
        addMessage("system", (ev.stopped ? t("🚀 Autopilot stopped") : t("🚀 Autopilot finished")) +
          " · " + t("estimated cost ≈ ${usd}", { usd: ev.usd.toFixed(2) }));
      } else if (ev.type === "error") { endLive(); addError(ev.error); }
      else {
        if (!live) { live = liveRun(); live.handle({ type: "cost", usd: cost }); }
        live.handle(ev);
      }
    });
  } catch (err) {
    if (stillHere()) addError(err.message);
  } finally {
    endLive();
    state.pendingChat = null;
    showStop(false);
    setBusy(false);
    refreshHistory();
  }
}

// ---------- Reset ----------

resetBtn.addEventListener("click", async () => {
  if (!state.sessionId || state.busy) return;
  if (!(await askConfirm(t("Restore the original data and clear this conversation?"), t("Start over")))) return;
  try {
    const data = await sendJSON("/reset", { session_id: state.sessionId });
    state.dataset = data.dataset;
    clearChat();
    renderDatasetCard(state.dataset);
    refreshHistory();
  } catch (err) {
    addError(err.message);
  }
});

// ---------- Input handling ----------

function autosize() {
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 200) + "px";
}

input.addEventListener("input", () => { autosize(); setBusy(state.busy); });
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendMessage(input.value);
  }
});
composer.addEventListener("submit", (e) => { e.preventDefault(); sendMessage(input.value); });
fileInput.addEventListener("change", () => uploadFiles(fileInput.files));

// Drag and drop anywhere on the page
let dragDepth = 0;
window.addEventListener("dragenter", (e) => {
  if (!e.dataTransfer || !Array.from(e.dataTransfer.types).includes("Files")) return;
  e.preventDefault();
  dragDepth++;
  dropText.textContent = state.sessionId ? t("Drop files to add them to this chat") : t("Drop files to start a new chat");
  dropOverlay.classList.remove("hidden");
});
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("dragleave", () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0) dropOverlay.classList.add("hidden");
});
window.addEventListener("drop", (e) => {
  e.preventDefault();
  dragDepth = 0;
  dropOverlay.classList.add("hidden");
  if (e.dataTransfer && e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files);
});

// Chart lightbox
const lightboxDownload = document.getElementById("lightbox-download");
function openLightbox(url, name) {
  lightbox.querySelector("img").src = url;
  lightboxDownload.href = `/charts/${name}/download`;
  lightbox.classList.remove("hidden");
}
lightbox.addEventListener("click", () => lightbox.classList.add("hidden"));
lightboxDownload.addEventListener("click", (e) => e.stopPropagation());

// Downloads of generated documents are fetched rather than linked, so a
// failure shows as a message in the chat instead of downloading an error page.
async function downloadGenerated(url, button, busyText) {
  if (button.disabled) return;
  const label = button.textContent;
  button.textContent = busyText;
  button.disabled = true;
  try {
    const res = await fetch(url);
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.error || data.detail || t("Download failed ({status})", { status: res.status }));
    }
    const blob = await res.blob();
    const match = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "");
    const link = el("a");
    link.href = URL.createObjectURL(blob);
    link.download = match ? match[1] : "download";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  } catch (err) {
    addError(err.message);
  } finally {
    button.textContent = label;
    button.disabled = false;
  }
}

pdfBtn.addEventListener("click", () => {
  if (state.sessionId) downloadGenerated(`/sessions/${state.sessionId}/pdf`, pdfBtn, t("Preparing PDF…"));
});

// ---------- Management report & slide deck ----------

reportBtn.addEventListener("click", async () => {
  if (!state.sessionId || state.busy) return;
  const chatId = state.sessionId;
  state.pendingChat = chatId;
  setBusy(true);
  reportBtn.disabled = true;
  const stop = showThinking(t("Selecting the key analyses and writing the report & slides…"));
  try {
    const entry = await sendJSON(`/sessions/${chatId}/report`, {});
    stop();
    if (state.sessionId === chatId) renderReport(entry);
  } catch (err) {
    stop();
    if (state.sessionId === chatId) addError(err.message);
  } finally {
    state.pendingChat = null;
    reportBtn.disabled = false;
    setBusy(false);
  }
});

function renderReport(entry) {
  const c = entry.content;
  const card = el("div", "card report-card");
  card.appendChild(el("div", "label", t("Management report & slides")));
  card.appendChild(el("h2", null, c.title));
  if (c.subtitle) card.appendChild(el("div", "subtitle", c.subtitle));

  card.appendChild(el("div", "label", t("Executive summary")));
  const summary = el("ul");
  c.executive_summary.forEach((b) => summary.appendChild(el("li", null, b)));
  card.appendChild(summary);
  const rec = el("div", "callout");
  rec.append(el("b", null, t("Recommendation: ")), c.recommendation);
  card.appendChild(rec);

  const sections = c.findings.map((f) => f.headline);
  if (c.has_model && c.model.headline) sections.push(c.model.headline);
  card.appendChild(el("div", "label", t("Key findings ({n})", { n: sections.length })));
  const list = el("ol");
  sections.forEach((h) => list.appendChild(el("li", null, h)));
  card.appendChild(list);

  const downloads = el("div", "report-downloads");
  for (const [fmt, text, busy] of [["pdf", "⬇ Report (PDF)", "Building PDF…"],
                                   ["docx", "⬇ Report (Word)", "Building Word file…"],
                                   ["pptx", "⬇ Slides (PowerPoint)", "Building slides…"]]) {
    const button = el("button", fmt === "pptx" ? "primary-btn" : "ghost-btn", t(text));
    button.type = "button";
    button.addEventListener("click", () =>
      downloadGenerated(`/sessions/${state.sessionId}/reports/${entry.id}/${fmt}`, button, t(busy)));
    downloads.appendChild(button);
  }
  card.appendChild(downloads);
  card.appendChild(el("div", "note", t("Built only from analyses already in this chat. Word and PowerPoint files are editable; " +
    "re-generate after more analysis to include it.")));
  addMessage("assistant", card);
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { lightbox.classList.add("hidden"); closeSidebar(); }
});

// Theme toggle (remembered in this browser only)
function applyTheme(theme) {
  if (theme) document.documentElement.setAttribute("data-theme", theme);
  else document.documentElement.removeAttribute("data-theme");
}
applyTheme(recall("theme"));
themeBtn.addEventListener("click", () => {
  const current = document.documentElement.getAttribute("data-theme")
    || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const next = current === "dark" ? "light" : "dark";
  applyTheme(next);
  remember("theme", next);
});

// ---------- Startup ----------

// Language: switching reloads the page so every label is drawn in the new language.
const langSelect = document.getElementById("lang-select");
langSelect.value = LANG;
langSelect.addEventListener("change", () => { remember("lang", langSelect.value); location.reload(); });
applyStaticTranslations();

setCollapsed(recall("sidebarCollapsed") === "1");
privacyToggle.checked = recall("privacyMode") === "1";
privacyToggle.addEventListener("change", () => remember("privacyMode", privacyToggle.checked ? "1" : null));
setBusy(false);
refreshHistory();
setInterval(refreshTeam, 60000); // pick up chats teammates share while the page is open
const lastChat = recall("lastChat");
if (lastChat && lastChat.startsWith("team:")) openTeamChat(lastChat.slice(5));
else if (lastChat) openChat(lastChat);

// Warn early if the API key isn't set up
fetch("/health").then((r) => r.json()).then((h) => {
  if (!h.api_key_configured) {
    addMessage("system", t("Heads up: no Anthropic API key is configured yet. Add it to the .env file and restart the server, or the assistant can't answer questions."));
  }
}).catch(() => {});
