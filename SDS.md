# Sprout: software design summary

A technical map of the code, so you don't have to scan it. For the AI's job-tailoring rules, see
`AGENTS.md`. For the user's guide, see `README.md`. Keep this file up to date when you change the code.

## Overview
- Local, single-user job-search app for Windows. Python 3 standard library only, no build step, no npm.
- `server.py`: `ThreadingHTTPServer` on `127.0.0.1:8765` (`SPROUT_PORT` overrides it, for testing only).
  Serves `ui/` and a JSON API.
- `ui/index.html`: the whole front end in one file (HTML, CSS and vanilla JS). It's an installable PWA
  (`manifest.webmanifest`, and `sw.js`, which caches the app shell network-first and never caches `/api/`).
  External dependencies: Google Fonts (Nunito) and Phosphor icons from unpkg.
- `collector/`: the job-search engine (`collector.py`) and the CV match (`match.py`). The server imports it.
  If the import fails, Sprout still runs without the Search tab.
- The data lives in plain files (Markdown, CSV and JSON) plus one SQLite database. There's no other
  database. The AI edits the same files.

```
 Browser / PWA (ui/index.html)
        │ fetch /api/*            (reloads everything on window focus)
        ▼
 server.py ──────────────┬─────────────────────────┬─────────────────────────┐
   │ read/write files    │ import collector        │ subprocess              │ subprocess
   ▼                     ▼                         ▼                         ▼
 inbox.md            collector.py ─► jobs.db    claude -p / codex exec    scripts/update.ps1
 applications.csv      │  TheirStack API          (Begin with AI,           (GitHub zip, restart)
 master-resume.md      │  Techmap (RapidAPI)       cwd = repo root,
 canva-layout.md       │  geo.api.gouv.fr          follows AGENTS.md)
 settings.json         ▼
 jobs/<folder>/      match.py ◄─ skills(.local).json + master-resume.md
```

## Files and who owns them
| File | Owner | Format / notes |
|---|---|---|
| `applications.csv` | user data | 17 columns (see `COLUMNS` in server.py); extra columns are kept. UTF-8, LF. Rewritten on every start to migrate the columns. |
| `inbox.md` | user data | Header, then entries split on `^---$`. Entry: `<!-- id:<hex8> added:<date> -->`, optional `## title`, `Link:`, `Company link:`, blank line, text. |
| `master-resume.md` | user data | Split on `## ` (level 2) headings. `split_master`/`join_master` round-trip the text exactly. |
| `canva-layout.md` | user data | `## Resume` / `## Cover letter` sections, one `### Box` each, with the limit text under it. Parsed by `read_layout` + `parse_limit`. |
| `learnings.md` | user data | Only the AI reads it. It can be missing. |
| `jobs/<date>-<company>-<role>/` | user data | `posting.md`, `resume.md`, `cover-letter.md` (one `## Box` per Canva box), `notes.md`, `.ai-log.txt`. |
| `settings.json` | user data | `backup_*`, `linkedin_url`, `ai_tool` (`claude`/`codex`), `ai_path`, `ai_canva`. Unknown keys are dropped. |
| `linkedin.pdf` | user data | Uploaded through the My CV tab (PUT, max 25 MB, must start with `%PDF`). |
| `collector/config.json` | user data | Copied from `config.default.json` on the first run. Search criteria, sources, profile. |
| `collector/secrets.json` | user data | `THEIRSTACK_API_KEY`, `TECHMAP_RAPIDAPI_KEY`. Environment variables override it. |
| `collector/skills.local.json` | user data | The user's own skill list. It wins over the shared `skills.json`. |
| `collector/jobs.db` | user data | SQLite, see below. |
| `version.json`, `.update-status.json` | runtime | Written by `update.ps1`. |
| Everything else allowed in `.gitignore` | code | The repo is **public**. `.gitignore` ignores everything except the code files it lists. Add new code files to that list. |

## HTTP API (server.py `Handler`)
Every GET first runs `backup_today()` (once a day). The JSON bodies are UTF-8.

| Method | Path | What it does |
|---|---|---|
| GET | `/`, `/<file>` | Static files from `ui/` (path-traversal checked). |
| GET | `/api/inbox` | List the inbox entries. |
| POST | `/api/inbox` | Add an entry `{title, link, company_link, text}`. |
| PATCH/DELETE | `/api/inbox/<id>` | Edit or remove an entry. |
| POST | `/api/inbox/<id>/begin` | `{row:{...}}`: makes (or reuses: same link, or same company + role) a tracker row with Status `To Apply`, creates the job folder and removes the entry from the inbox. |
| GET/POST | `/api/applications` | List rows / add a row (next ID, defaults for Date Added and Status). |
| PATCH/DELETE | `/api/applications/<id>` | Update fields / delete a row. |
| GET | `/api/applications/<id>/docs` | The folder's boxes (with limits), posting and notes. |
| PUT | `/api/applications/<id>/docs` | `{file: resume\|cover\|notes, heading, body}`: saves one box. |
| POST | `/api/applications/<id>/folder` | Creates the job folder if it's missing. |
| POST | `/api/applications/<id>/ai` | Queues an AI tailoring run (202). |
| GET | `/api/ai` | The runs' states, the chosen tool, and whether its CLI was found. |
| POST | `/api/ai/test` | Runs `<cli> --version`. |
| GET | `/api/master` | `{preamble, sections:[{heading, body}]}` |
| PUT | `/api/master/section` | `{original_heading?, heading, body, delete?}`: 409 if the section was renamed in the meantime. |
| GET/PUT | `/api/linkedin`, `/api/linkedin/pdf` | The LinkedIn URL (saved in settings.json) / the raw PDF. |
| GET/PUT | `/api/settings` | Backup, AI and API key settings. The keys are written to `secrets.json` and never returned. |
| POST | `/api/backup/now`, `/api/backup/open` | Back up now / open the backup folder in Explorer. |
| GET | `/api/version[?refresh]` | The local commit (`version.json` or `git log`) against the GitHub `main` commit (cached for 1 h). |
| POST | `/api/update` | Starts `scripts/update.ps1 -NoOpen` as a detached process. Refused in a git checkout or while an AI run is going. |
| GET | `/api/search/jobs?status=all\|new\|kept\|skipped\|applied` | Jobs with `match`, `site`, `groups`, `tracked`, `applied`, `in_inbox`, `in_tracker`. |
| GET | `/api/search/meta` | Counts, credits, Techmap quota, last fetch. |
| GET/PUT | `/api/search/settings` | The parts of config.json the UI can edit. A PUT with an area looks up the towns at geo.api.gouv.fr. |
| POST | `/api/search/fetch` | `{source?}`: runs the sources. |
| POST | `/api/search/seen` | `{ids}` or `{all:true}` |
| POST | `/api/search/jobs/<id>/status` | `{status}`: `kept` adds an inbox entry (with a "Found with Sprout Search" header); leaving `kept` removes it again. |

## Concurrency and consistency
- **No locks on the files.** Every write re-reads the file, changes it in memory and rewrites the
  whole file. This is how changes made by the AI (or by hand) survive. Last writer wins, so if you
  add code, re-read right before you write.
- The UI calls `load()` on window `focus` to pick up outside edits. It polls `/api/ai` every 3 s
  while a run is busy.
- Only one AI run at a time: a queue with one worker thread (`_ai_loop`). The runs' state is kept
  **in memory** (`AI_RUNS`) and lost on restart.
- Job folder paths come from the CSV `Folder` column and are only used if they resolve inside `jobs/`
  (`job_folder`).

## AI tailoring (Begin with AI)
- `ai_command`: `claude -p --permission-mode acceptEdits --allowedTools Read,Edit,Write,Glob,Grep,WebFetch[,mcp__claude_ai_Canva] --no-session-persistence`,
  or `codex exec --full-auto --skip-git-repo-check -`. The prompt goes in on stdin, cwd = the repo root, timeout 15 min.
- `ai_prompt` names the row and folder and says: follow AGENTS.md, don't ask questions, don't
  change the Status or dates, don't touch inbox.md or master-resume.md.
- `_ai_env` strips the `CLAUDECODE*` variables so a nested `claude` call still runs.
- `find_cli` checks the configured path, then PATH, then the usual install folders (npm,
  `~/.local/bin`, `%LOCALAPPDATA%\Programs`), because Sprout runs under `pythonw` at login with a minimal PATH.
- Success = exit code 0 **and** at least one resume box filled in. The output goes to `<folder>/.ai-log.txt`.

## Job search (collector/)
- `load_config()` merges `config.json` + secrets + environment, builds `_matcher` (shared, cached)
  and the keyword groups (`criteria.keyword_groups` → `criteria.keywords`).
- Sources (`SOURCES`): `theirstack` (paid per job returned; credits left saved in `kv`),
  `techmap` (RapidAPI, paid per request, capped at `monthly_request_cap` = 90), `sample` (test ads).
  A source raises `SkipSource` when it can't run (no key, cap reached). One failing source doesn't stop the others.
- `fetch()` pipeline for each ad: skip if the id is already known → skip if the `dedupe_key`
  (company key + title) is known → read the salary from the text if missing → `passes_filters`
  (title include/exclude, contract, min salary, remote) → TheirStack `outside_area` check (stored as
  `removed` so it isn't bought again) → insert as `new` with `score`.
- Incremental: `source_since` / `restart_if_changed` only ask for the days since the last full search;
  changing the criteria restarts the window (at most 14 days back).
- `tidy_old` moves unread `new` jobs older than `tidy_after_days` to `skipped`.
- DB tables: `jobs` (id, title, company, location, remote, contract, salary_min/max, source, url,
  posted, fetched, description, status, score, dedupe_key, status_changed, inbox_id, auto_skipped, seen),
  `runs`, `fetches`, `kv`. Columns are added in `connect()`; bump `DEDUPE_VERSION` to re-key old jobs.
- Job statuses: `new`, `kept`, `skipped`, `applied`, `removed` (hidden, but kept so it isn't fetched again).
- server.py adds the tracker state for each request (`tracked_job_ids`, `tracker_status`, `_same_job`:
  company keys contain each other + title words overlap ≥ 50%). This isn't stored.
- `match.py` `Matcher.match(title, description)` → `{fit 0-100|None, met, missing, check, languages,
  language_levels, licence}`. It's offline keyword matching: a skill counts as "met" when one of its
  aliases is in the CV (whole word; a `=` prefix makes it case-sensitive). The languages come from the CV's
  `## Languages` section. Results are cached and reloaded when the CV or the skills file changes.
- The CLI (`python collector.py fetch|list|status`) is for testing.

## UI (ui/index.html)
- Tabs: Home (forest, weekly goal, follow-ups, new search jobs), Search, Inbox, Tracker, My CV, Settings.
  A job popup (`openJob`) shows the folder's boxes with character/word counters (`countBox`) and autosave (`queueSave`).
- The status buttons (`nextActions` / `ACTIONS`) set the dates on the client side, as in AGENTS.md
  "Status updates" (e.g. Applied → Date Applied today, Follow-up +7 days).
- `localStorage`: `sproutGoal`, `sproutTab`, `sproutSearchShow`, `sproutSearchSort`, `sproutLastVisit`.
- `render()` redraws every view from the `apps` / `posts` / `master` state.

## Lifecycle scripts (Windows)
| Script | What it does |
|---|---|
| `install-sprout.bat` | Puts a `Sprout.lnk` in the Startup folder (runs `pythonw server.py`), starts Sprout and opens it in Chrome. |
| `start-sprout.bat` | Starts Sprout hidden by hand and opens it. |
| `restart-sprout.bat` | Kills the python process whose command line contains this `server.py`, waits for the port to be free, starts it again. |
| `update-sprout.bat` | Downloads the GitHub zip of `Carycorser/Sprout` `main`, copies only the changed code files (the `$personal` list and `jobs\` are never copied), writes `version.json`, restarts. Refuses to run in a git checkout. |
| `uninstall-sprout.bat` | Removes the Startup shortcut and stops the server. |

Each `.bat` at the root runs the `.ps1` of the same job in `scripts/` (`restart.ps1`, `update.ps1`, `install-sprout.ps1`, `uninstall-sprout.ps1`); the scripts work on their parent folder. `server.py` deletes any old copies left next to it from before the move (`remove_old_scripts`). `.bat` and `.ps1` files must stay CRLF (`.gitattributes`).

## Backups
`backup_today()`: once a day on the first GET (and before an update), copies the user files in
`BACKUP_FILES` + `jobs/` + `jobs.db` (with SQLite's backup API) to `<backup_dir>/<YYYY-MM-DD>/`. The
default folder is `%OneDrive%\Sprout backups` (or `./backups` if the repo itself is in OneDrive).
It keeps the newest `backup_keep` days.

## Conventions
- Standard library only. Keep it that way (it runs on a fresh Python install, and the collector also runs on a Raspberry Pi).
- Text is UTF-8 with LF line endings; the CSV is read with `utf-8-sig`.
- Matching folds text with `fold()`: lowercase and no accents.
- Text the user sees, in comments and messages, is plain, friendly English.
- The user's data never goes in the repo; new user files go in `BACKUP_FILES` and in `$personal` in `scripts/update.ps1`.
- No tests. Check a change by running the server (`python server.py`, or `SPROUT_PORT=8766` for a second copy) and using the UI.
