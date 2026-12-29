# AI Data Scientist

A local chat app: upload one or more CSV/Excel files, ask questions in plain English, and an AI agent (Claude) writes and runs Python to explore and join the data, make charts, and build predictive models, then explains the results.

## Working with the assistant

- **Live progress:** while an answer is being worked out you see each step as it happens (Claude's notes, the code, its output and charts). **■ Stop** ends it immediately, including code that's running; what finished so far is kept.
- **🧹 Data check** (top bar): finds blanks, numbers/dates stored as text, duplicate rows, inconsistent spellings, extra spaces, impossible values (e.g. negative ages), extreme outliers and constant columns. Each issue shows its options and their effect (e.g. "Removes 85 rows (4.3%)"), with the recommended one marked; everything defaults to "Leave as is". **Nothing changes until you click Apply** and confirm. Applied fixes are logged in the chat, passed to Claude, and included in reports; "Start over" restores the original data.
- **🚀 Autopilot** (top bar): describe a goal, and Claude drafts a step-by-step plan (max 14 steps + a wrap-up) that you can edit, reorder, remove from or add to. It then runs each step with live progress and a running cost estimate, writes conclusions, and generates the report & slides. Autopilot never changes your data; Stop works throughout.
- **Reports (PDF / Word):** upload an existing report to get a summary (purpose, key figures, methodology, caveats). Its tables become data tables you can analyze or compare with your own data, and you can ask questions about it. PDFs are read by Claude directly (including charts and scanned pages; max 100 pages / 32 MB); tables read from PDFs should be spot-checked. In privacy mode you're asked to confirm first, since the document's content is sent to Claude.

## Data files

- **JSON / XML:** `.json`, `.jsonl`, `.xml`. The repeating records become rows; nested objects become columns (e.g. `address.city`); nested lists (e.g. each customer's orders) become a separate table linked by an ID column, ready to join. XML is read with protections against malicious files.
- **Formats:** `.csv`, `.tsv`, `.txt`, `.xlsx`, `.xls`. The separator (comma, semicolon, tab, pipe) is detected automatically, as are comma decimals like `1.234,50`. The dataset card shows what was detected.
- **Several files:** drop several files at once to start a chat, or drop/attach files while a chat is open to add them to it. Every file, and every sheet of an Excel workbook, becomes its own table. The first one is `df`; the others are named after the file (e.g. `orders`). Same-named columns with overlapping values are flagged as likely join keys.

## Charts and downloads

- **Charts:** click a chart's title or axis label to edit it (Enter saves, Esc cancels), or use **✎ Edit labels** for all of them at once. The chart is redrawn on the server with the same styling. **⬇ PNG** downloads a high-resolution copy with your edits.
- **Data:** every table on the dataset card has a **⬇ CSV** link with its *current* version (including joins and cleaning done in the chat). Ask the assistant for a specific export ("give me a CSV of churned customers sorted by revenue") and a download link appears under its answer.
- **Whole chat:** **⬇ Chat PDF** in the top bar downloads a transcript of the chat: data summary, questions, answers and charts (no code).

## Management report and slide deck

**📑 Report & slides** (top bar) has Claude review the whole chat, pick the analyses that best answer the business question, and write them up in the standard structure: executive summary and recommendation, business question, data, approach, key findings (each with its chart), predictive model, recommendations, limitations, next steps, and an appendix with technical notes and a data dictionary. Only numbers from analyses already run are used; gaps become "next steps". Download it as a **PDF** or editable **Word** report, or a 16:9 **PowerPoint** deck (action-title headlines, chart + bullets per finding, speaker notes). It's one extra Claude call per report; generate it again after more analysis.

## Predictive models and private data

- Modeling follows the standard workflow: one held-out test set, model comparison and tuning by cross-validation on the training data only, a baseline, training vs. CV scores to spot overfitting, and a single honest test-set evaluation.
- Ask the assistant to **export the model** and a **⬇ model.zip** link appears: the trained pipeline, `predict.py` (scores a CSV on your own computer, nothing is uploaded), `train_model.py` (rebuilds the model from scratch on your own data), and a README. See the README inside the zip for the exact commands.
- **🔒 Privacy mode** (checkbox on the start screen, applies to the next chat): Claude gets only column names, types and aggregate statistics, no example values or sample rows, and is instructed to print only aggregates. Note that whatever the analysis code prints is still sent to Claude, so this reduces exposure rather than eliminating it; for data that must never leave your computer, use the exported model or training script.

## Sharing chats with the team (shared Google Drive)

**One-time setup, each teammate:**
1. Create a shared Google Drive folder for the team (one person creates it and shares it with edit access).
2. Install **Google Drive for desktop** and sign in; check the team folder appears in File Explorer (e.g. `G:\My Drive\AI Analyst Team`, or `G:\Shared drives\...`). If it was shared with you, add a shortcut to it in "My Drive" first.
3. In the app: **⚙ Team settings** (bottom of the sidebar) → paste the folder path and enter your name.

**Using it:**
- Click **👥** on one of your chats → **Share**. Tick *Include the data* so teammates can download tables and continue the analysis; leave it unticked to share the conversation, charts and results only (the default for 🔒 privacy-mode chats). Share again to update the team's copy; **Stop sharing** removes it for everyone.
- Shared chats appear under **Team chats** in everyone's sidebar within about a minute (once Drive has synced). They open **read-only**; **Make my own copy** turns one into a normal chat you can keep analyzing (needs the data to have been shared).
- Nothing secret is shared: API keys and `.env` stay on each laptop. A copy continues on your own API key; Claude's saved reasoning from the original is dropped (it's tied to the sharer's account), but every question, answer and result is kept.
- Everyone should run the same app version (pull from GitHub before working); a chat shared from a newer version asks you to update.
- How it works: sharing writes `<chat id>.zip` and `<chat id>.json` into `<team folder>/AI Data Scientist/shared_chats/`; each app lists those files. Settings live in `data/settings.json` (per laptop, not in Git).

## Language (English / Español)

The dropdown in the top bar switches the whole interface to Spanish (remembered in your browser). Claude then answers in Spanish (including chart titles and labels), and the data check, upload notes, reports, slides and chat PDF are generated in Spanish. Text already saved in a chat keeps the language it was created in; generate a report again after switching to get it in the new language. A few rare server error messages are English only. Translations live in `static/i18n.js` (interface) and `app/i18n.py` (server); the English text is the lookup key, so anything missing simply stays in English.

## Saved chats

**Select** (next to "Saved chats") turns on checkboxes to delete several chats at once, like an email inbox: click chats to select them, shift-click to select a range, or use *Select all*; **Delete (n)** asks for confirmation first.

The sidebar lists past chats. Use ✎ (or double-click a title) to rename, 🗑 to delete, the search box to filter by title, file name, or questions asked, and « / ☰ to hide or show the sidebar.

**Folders** keep chats separated by project. **＋ Folder** creates one. To file a chat, drag it onto a folder, use its 📁 button, or select several chats and click **Move to…**. Click a folder header to collapse it, and use ✎ / 🗑 on the header to rename or delete it. Deleting a folder moves its chats to *Unfiled* and never deletes them. A new chat goes into the folder of the chat you had open; the start screen shows which folder that is and lets you save unfiled instead. Folders are personal: they are stored in `data/folders.json` on your laptop and are not shared with teammates.

## How it works

```
Browser (static/)  ──upload / question──▶  FastAPI server (app/main.py)
                                               │
                                               ▼
                                  analyzer.py: agent loop with Claude
                                    1. Claude sees the dataset profile (not the raw file)
                                    2. Claude calls the run_python tool with code
                                    3. executor.py runs it in a separate process
                                    4. output / errors / charts go back to Claude
                                    5. repeat (fixing errors) until Claude writes the answer
                                               │
                         answer + charts + code ◀┘
```

| File | Purpose |
|---|---|
| `app/main.py` | Web server: upload, chat, saved-chat and reset APIs; serves the page and charts |
| `app/datasets.py` | Reading files (separator detection), profiling tables, finding join keys |
| `app/analyzer.py` | Claude prompts and the tool-use agent loop |
| `app/executor.py` | Runs generated code in a child process with a 120 s limit |
| `app/runner.py` | The child-process script (loads the tables, runs code, saves charts, `export_csv`) |
| `app/figures.py` | Saves charts in editable form; relabels and redraws them |
| `app/report.py` | Builds the PDF export of a chat |
| `app/presentation.py` | Builds the management report (PDF, Word) and slide deck (PowerPoint) |
| `app/model_bundle.py` | Packages an exported model with `predict.py`, `train_model.py` and a README |
| `app/team.py` | Team sharing through a synced folder: share, list, open read-only, copy |
| `app/quality.py` | Data quality check: finds issues, applies only approved fixes |
| `app/documents.py` | Reads uploaded PDF/Word reports: summary and table extraction |
| `static/` | Chat UI (HTML/CSS/vanilla JS); generated charts land in `static/charts/` |
| `sample_data/customer_churn.csv` | Synthetic demo dataset (2,000 customers) |

## Setup (one time)

1. **Open Anaconda Prompt** (Start menu → "Anaconda Prompt").
2. Create the environment and install packages:
   ```
   conda create -n ai-analyst python=3.12 pip -y
   conda activate ai-analyst
   cd "C:\path\to\Group Project"
   pip install -r requirements.txt
   ```
3. **API key**: copy `.env.example` to `.env` and paste your key from https://console.anthropic.com after `ANTHROPIC_API_KEY=`.

## Run it

```
conda activate ai-analyst
cd "C:\path\to\Group Project"
uvicorn app.main:app --reload
```

Open **http://localhost:8000** in your browser. Stop the server with `Ctrl+C`.

## Settings (`.env`)

| Variable | Default | Notes |
|---|---|---|
| `ANTHROPIC_API_KEY` | (required) | Your key. Never commit `.env`. |
| `CLAUDE_MODEL` | `claude-sonnet-5-5` | `claude-haiku-4-5` is cheaper for testing |
| `CLAUDE_EFFORT` | `medium` | `low` / `medium` / `high`: how hard Claude thinks (cost vs. quality) |
| `CLAUDE_FALLBACKS` | `on` | If Claude's safety filter wrongly declines a request, retry on another model automatically |

## Known limitations

- Generated code runs with your user's permissions. It's isolated in a separate process with a time limit, but it is **not** a security sandbox. Use it locally with data you trust.
- Only the tables carry over between code runs; models and other variables are rebuilt each time.
- Chats are saved in `data/sessions/` (one folder per chat: the uploaded files, each table's working and original copy, and `session.json` with the conversation). They survive server restarts but stay on each person's laptop; `data/` is excluded from Git.
- Join-key hints only compare columns with the same name; Claude can still join on differently named columns when asked.
- Each chat keeps the instructions it started with, so app updates that change Claude's instructions apply to new chats (or after "Start over"). This keeps older chats working: newer Claude models reject a conversation whose earlier context was changed.
- Charts made before label editing was added can be downloaded but not edited.
