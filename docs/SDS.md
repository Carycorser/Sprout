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
- **All personal data lives in `my-data/`** (git-ignored); everything else in the folder is code. The
  data is plain files (Markdown, CSV and JSON) plus one SQLite database, and the AI edits the same files.
  Path constants: `DATA` in server.py, `DATA` in collector.py (`my-data/search`), `DATA`/`RESUME` in match.py.
- `AGENTS.md` and `README.md` must stay at the root (Codex/Claude Code and GitHub look for them there).

```
 Browser / PWA (ui/index.html)
        │ fetch /api/*            (reloads everything on window focus)
        ▼
 server.py ──────────────┬─────────────────────────┬─────────────────────────┐
   │ read/write files    │ import collector        │ subprocess              │ subprocess
   ▼                     ▼                         ▼                         ▼
 my-data/            collector.py ─► search/jobs.db  claude -p / codex exec   scripts/update.ps1
  inbox.md            │  TheirStack API          (Begin with AI,           (GitHub zip, restart,
  applications.csv    │  Techmap (RapidAPI)       cwd = repo root,          never touches my-data/)
  │  your Pi (jobhub, via Tailscale Funnel)
  master-resume.md    │  geo.api.gouv.fr          follows AGENTS.md)
  canva-layout.md     ▼
  settings.json     match.py ◄─ skills.json or my-data/search/skills.local.json
  jobs/<folder>/                + my-data/master-resume.md
  search/
```

## Files and who owns them
| File | Owner | Format / notes |
|---|---|---|
| `my-data/applications.csv` | user data | 17 columns (see `COLUMNS` in server.py); extra columns are kept. UTF-8, LF. Rewritten on every start to migrate the columns. |
| `my-data/history.csv` | user data, Sprout only | Stage history for Insights: `When, ID, Company, Role, Status, Via`. One line per status change. `sync_history` runs on every `write_apps` (Via `app`, When = now) and `read_apps` (Via `file`: a change made outside Sprout, When = its Last Update or now). Going back to the previous status the same day is an undo and removes the last line. Missing file: rebuilt from the tracker's dates (Via `backfill`, approximate). Company/Role are copied so history outlives a deleted row. |
| `my-data/inbox.md` | user data | Header, then entries split on `^---$`. Entry: `<!-- id:<hex8> added:<date> -->`, optional `## title`, `Link:`, `Company link:`, blank line, text. |
| `my-data/master-resume.md` | user data | Split on `## ` (level 2) headings. `split_master`/`join_master` round-trip the text exactly. |
| `my-data/canva-layout.md` | user data | `## Resume` / `## Cover letter` sections, one `### Box` each, with the limit text under it. Parsed by `read_layout` + `parse_limit`. A box whose text starts with `Fixed` (already in the template, same for every job) is skipped: no card, no heading in new job files. |
| `my-data/learnings.md` | user data | Only the AI reads it. It can be missing. |
| `my-data/profile-guide.md` | user data | How the AI writes the résumé Profile box (rules + examples). `ensure_profile_guide` copies it from `docs/profile-guide.example.md` at startup and on `GET /api/profile-guide` when missing (never overwrites). Edited in the My CV tab ("How the AI writes your Profile", `PUT /api/profile-guide` `{body}`). Named in `ai_prompt`, `review_prompt` and `apply_prompt`. |
| `my-data/jobs/<date>-<company>-<role>/` | user data | `posting.md`, `resume.md`, `cover-letter.md` (one `## Box` per Canva box), `notes.md`, `.ai-log.txt`, and from CV Review `review.md`, the user's exported `resume.pdf` / `cover-letter.pdf`, `ats-report.md` and `<name>.ats.txt` (the PDF's extracted text). The CSV Folder column holds `my-data/jobs/<name>` (relative to the root; an old `jobs/<name>` still resolves). |
| `my-data/settings.json` | user data | `backup_*`, `linkedin_url`, `ai_tool` (`claude`/`codex`), `ai_path`, `ai_canva`. Unknown keys are dropped. |
| `my-data/contacts.json` | user data | People popup: `{"_help", "people": [{id, name, role, linkedin, company, status (To contact/Sent/Accepted/Replied), kind (note/message/referral), draft, sent_on, follow_up, search_id, app_id, job_title, source, added, updated}]}`. Created on the first save. |
| `my-data/linkedin.pdf` | user data | Uploaded through the My CV tab (PUT, max 25 MB, must start with `%PDF`). |
| `my-data/search/config.json` | user data | Copied from `collector/config.default.json` on the first run. Search criteria, sources, profile (`profile.resume` is ignored: the CV is always `my-data/master-resume.md`). |
| `my-data/search/secrets.json` | user data | `THEIRSTACK_API_KEY`, `TECHMAP_RAPIDAPI_KEY`, `PI_JOBS_URL` (e.g. `https://your-pi.your-tailnet.ts.net:10000`), `PI_JOBS_KEY`. Environment variables override it. |
| `my-data/search/skills.local.json` | user data | The user's own skill list. It wins over the shared `skills.json`. |
| `collector/title-suggestions.json` | code | Shared job-title families, offered as one-click suggestions under each title group in Criteria. Never personal: added titles go to `config.json`. |
| `my-data/search/jobs.db` | user data | SQLite, see below. |
| `version.json`, `.update-status.json` | runtime | At the root, written by `scripts/update.ps1`. |
| `backups/` | runtime | Fallback backup folder at the root (only when OneDrive isn't available). Not inside `my-data/`, or each backup would copy the previous ones. |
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
| GET | `/api/insights` | `{today, jobs:[...]}`: one record per applied job (not `To Apply`): `source`, `fit`, `place` (city / Remote / Hybrid), `lang` (of the posting), `role_type` (first Search title group the title matches, else Other), `applied`, `replied` / `interview` / `offer` (ever reached, from history.csv + current row), `reply_days` (+ `reply_approx` when from backfill or Last Update), `gaps` (the Search matcher's Missing for posting.md, against today's CV). |
| GET/POST | `/api/applications` | List rows / add a row (next ID, defaults for Date Added and Status). |
| PATCH/DELETE | `/api/applications/<id>` | Update fields / delete a row. |
| GET | `/api/applications/<id>/docs` | The folder's boxes (with limits), posting and notes. |
| PUT | `/api/applications/<id>/docs` | `{file: resume\|cover\|notes, heading, body}`: saves one box. |
| POST | `/api/applications/<id>/folder` | Creates the job folder if it's missing. |
| POST | `/api/applications/<id>/ai` | Queues an AI run (202). Body `{note, mode: tailor\|review\|apply\|canva\|archive, pick}` (all optional). |
| GET/PUT | `/api/applications/<id>/pdf/resume\|cover` | The exported PDF for CV Review (raw bytes). |
| GET | `/api/ai` | The runs' states, the chosen tool, and whether its CLI was found. |
| POST | `/api/ai/test` | Runs `<cli> --version`. |
| GET | `/api/master` | `{preamble, sections:[{heading, body}]}` |
| PUT | `/api/master/section` | `{original_heading?, heading, body, delete?}`: 409 if the section was renamed in the meantime. |
| GET | `/api/profile-guide` | `{body, updated}`: `my-data/profile-guide.md` (created from the starter if missing). |
| PUT | `/api/profile-guide` | `{body}`: replaces the guide, returns the same as GET. |
| GET/PUT | `/api/linkedin`, `/api/linkedin/pdf` | The LinkedIn URL (saved in settings.json) / the raw PDF. |
| GET/PUT | `/api/settings` | Backup, AI and API key settings. The keys are written to `secrets.json` and never returned. Source switches: `theirstack_enabled`, `techmap_enabled`, `pi_enabled` (write `sources.<name>.enabled` in config.json; the UI saves them as soon as they're flipped). Pi: `pi_url`, `pi_key`, `remove_pi`. GET returns `on` for `theirstack` and `techmap`, and `pi: {url, has_key, on, ready}`. |
| POST | `/api/pi/test` | Asks the Pi for `/health`: `{ok, message, health}`. |
| POST | `/api/backup/now`, `/api/backup/open` | Back up now / open the backup folder in Explorer. |
| GET | `/api/data/export` | `sprout-data-<date>.zip`: all of `my-data/` (plus a `sprout-export.json` marker), without `secrets.json`. |
| PUT | `/api/data/import` | Raw zip bytes (1 GB max): replaces `my-data/` (see Export / import). 400 not an export, 409 while an AI run is going. Returns `{ok, backup}`. |
| GET | `/api/version[?refresh]` | The local commit (`version.json` or `git log`) against the GitHub `main` commit (cached for 1 h). |
| POST | `/api/update` | Starts `scripts/update.ps1 -NoOpen` as a detached process. Refused in a git checkout or while an AI run is going. |
| GET | `/api/search/jobs?status=all\|new\|kept\|skipped\|applied&feed=french\|remote` | Jobs (of one tab with `feed`; all without) with `feed`, `match` (AI-checked when stored: `ai`, `evidence`, `dropped`), `site`, `groups`, `tracked`, `applied`, `in_inbox`, `in_tracker`. |
| GET | `/api/search/meta?feed=` | Counts (of one tab with `feed`), `feeds` (each tab's counts), `remote_groups` (a switched-on Remote title group exists), credits, `theirstack_on`, Techmap quota (with `on`), `pi` (as in settings), last fetch. |
| GET/PUT | `/api/search/settings` | The parts of config.json the UI can edit, plus `title_suggestions` (GET only, from `collector/title-suggestions.json`). A PUT with an area looks up the towns at geo.api.gouv.fr. |
| POST | `/api/search/fetch` | `{source?}`: runs the sources, then starts the AI check. |
| GET | `/api/search/ai` | AI check state: `on`, `tool`, `found`, `running`, `done`, `pending`, `capped`, `error`. |
| POST | `/api/search/ai` | Start the AI check now (also right after an error). Returns the state. |
| POST | `/api/search/seen` | `{ids}` or `{all:true}` |
| GET | `/api/people` | `{people, statuses}`: every saved person (Home's reminders, "Your people" list). |
| GET | `/api/people/context?search=<id>&app=<id>` | One job's People popup: `company`, `title`, `title_plain`, `lang` (of the ad), `people` (saved people at that company or linked to the job, then the ad's hiring team not saved yet, with `suggested: true`), `links` (search URLs), `statuses`, `ai: {found, name}`. A tracker row finds its Search job by the `id <id>` in its Notes. |
| POST | `/api/people` | Add a person (or update the same one: same LinkedIn link, or same name at the same company). |
| PATCH/DELETE | `/api/people/<id>` | Update fields / remove. |
| POST | `/api/people/draft` | `{search_id, app_id, name, role, kind, instructions}`: the AI writes the note and returns `{text, kind, limit}`. Waits for the AI (up to 4 min). 502 with a message when it fails. |
| POST | `/api/search/jobs/<id>/status` | `{status}`: `kept` adds an inbox entry (with a "Found with Sprout Search" header); leaving `kept` removes it again. |

## Concurrency and consistency
- **No locks on the files.** Every write re-reads the file, changes it in memory and rewrites the
  whole file. This is how changes made by the AI (or by hand) survive. Last writer wins, so if you
  add code, re-read right before you write. Exception: `history.csv` has a thread lock
  (`_hist_lock`), since every tracker read can append to it.
- The UI calls `load()` on window `focus` to pick up outside edits. It polls `/api/ai` every 3 s
  while a run is busy.
- Only one AI run at a time: a queue with one worker thread (`_ai_loop`). The runs' state is kept
  **in memory** (`AI_RUNS`) and lost on restart.
- Job folder paths come from the CSV `Folder` column and are only used if they resolve inside `my-data/jobs/`
  (`job_folder`).

## AI tailoring (Begin with AI)
- `ai_command`: `claude -p --permission-mode acceptEdits --allowedTools Read,Edit,Write,Glob,Grep,WebFetch[,ToolSearch,mcp__claude_ai_Canva] --no-session-persistence`
  (Canva's connector tools are deferred in `-p` runs, so ToolSearch must be allowed for them to load),
  or `codex exec --sandbox workspace-write --skip-git-repo-check -` (newer Codex versions refuse the old `--full-auto`). The prompt goes in on stdin, cwd = the repo root, timeout 15 min.
- `ai_prompt` names the row and folder and says: follow AGENTS.md, don't ask questions, don't
  change the Status or dates, don't touch inbox.md or master-resume.md.
- `language_rule(row)` (used by `ai_prompt`, `review_prompt` and `apply_prompt`) names the output language:
  `job_language` runs `_ad_language` on posting.md's ad text (`_posting_body` drops Sprout's own lines). Everything
  goes in that language, past job titles included; proper names and the `## ` box names stay. `canva_prompt`
  translates the template's own section headings when they're in another language than resume.md; Fixed boxes
  (e.g. Education) are never changed.
- `_ai_env` strips the `CLAUDECODE*` variables so a nested `claude` call still runs.
- `find_cli` checks the configured path, then PATH, then the usual install folders (npm,
  `~/.local/bin`, `%LOCALAPPDATA%\Programs`), because Sprout runs under `pythonw` at login with a minimal PATH.
- Success = exit code 0 **and** at least one resume box filled in. The output goes to `<folder>/.ai-log.txt`.

## Job search (collector/)
- `load_config()` merges `config.json` + secrets + environment, builds `_matcher` (shared, cached)
  and the keyword groups (`criteria.keyword_groups` → `criteria.keywords` for the French sources,
  `criteria.remote_keywords` for the Remote tab).
- Feeds (Search tabs): `FEEDS = ("french", "remote")`. A job's tab is its `feed` column (NULL = French, every
  job saved before feeds existed; `feed_of()`). Each title group has `feed`: `french` (default), `remote` or
  `both`. TheirStack and Techmap search only the French titles, so a Remote group costs no credits and doesn't
  restart their search. Remote ads come only from the Pi (`feed = "remote"`, from its `remote` site and the
  career pages' remote ads), unfiltered by the Pi: `fetch()` keeps those whose title has every word of one
  Remote title (`remote_title_ok`; no Remote group = no remote ads). They also carry `open_to` (where the
  employer hires from), `salary_text` (salary in its own currency; `salary_min/max` only for yearly euros) and
  `contract_text` (the ad's wording; `contract` is mapped: full-time → CDI, contract → freelance).
- Sources (`SOURCES`): `theirstack` (paid per job returned; credits left saved in `kv`),
  `techmap` (RapidAPI, paid per request, capped at `monthly_request_cap` = 90), `pi` (free, see below),
  `sample` (test ads).
- Each source can be switched off in Settings without removing its key (`sources.<name>.enabled = false`;
  `fetch()` skips it, its meter is hidden). TheirStack and Techmap are on unless switched off; the Pi is off
  until switched on. With keys saved but every source off, the Search tab says so.
- `pi`: the person's Raspberry Pi runs **jobhub** (separate repo/folder `job-scraper/`, FastAPI + SQLite, systemd
  user units), which scrapes public job sites once a day (France Travail: the results HTML + the JSON the ad page itself loads; Meteojob:
  the JSON state in its results page; >= 2 s between requests, stops and pauses on 429/403) for broad searches set in the Pi's
  `config.toml`, and keeps ads 30 days. `source_pi` calls `GET <PI_JOBS_URL>/jobs?since=<source_since(db, "pi")>`
  with header `X-API-Key: <PI_JOBS_KEY>` (one key per person; a search on the Pi can be limited to some users).
  The answer is a list of job dicts in the usual shape; each keeps its site as `source` (`francetravail` with ids `ft-...`,
  `meteojob` with `mj-...`), `remote` is guessed here. Then the normal pipeline (dedupe, filters, score). Missing URL/key, 401,
  429 (the Pi's wrong-key block / rate limit) or no answer -> `SkipSource`. Off by default: `sources.pi.enabled`
  is `false` until switched on in Settings. jobhub listens on the Pi's 127.0.0.1 and is published on the internet
  by Tailscale Funnel (HTTPS, port 10000), so the PCs need nothing installed; the per-user key is the only
  protection, plus a per-address block after repeated wrong keys and a request rate limit. `/health` reports
  the last run, ad count and last error per site.
  A source raises `SkipSource` when it can't run (no key, cap reached). One failing source doesn't stop the others.
- `fetch()` pipeline for each ad: skip if the id is already known → skip if the `dedupe_key`
  (company key + title) is known (when the new ad is remote and the known one is an unread French `new` job,
  the known one moves to the Remote tab: a job is never in both) → read the salary from the text if missing → `passes_filters`
  (title include/exclude, contract, min salary, remote), and for remote ads `remote_title_ok` → TheirStack `outside_area` check (stored as
  `removed` so it isn't bought again) → insert as `new` with `score`.
- Incremental: `source_since` / `restart_if_changed` only ask for the days since the last full search;
  changing the criteria restarts the window (at most 14 days back).
- `tidy_old` moves unread `new` jobs older than `tidy_after_days` to `skipped`.
- DB tables: `jobs` (id, title, company, location, remote, contract, salary_min/max, source, url,
  posted, fetched, description, status, score, dedupe_key, status_changed, inbox_id, auto_skipped, seen, board,
  hiring_team (JSON `[{name, role, linkedin}]` from TheirStack's `hiring_team`, LinkedIn ads only, no extra credits),
  company_linkedin, company_domain (ads fetched before these columns have none), feed, open_to, salary_text,
  contract_text),
  `runs`, `fetches`, `kv`. Columns are added in `connect()`; bump `DEDUPE_VERSION` to re-key old jobs.
- Job statuses: `new`, `kept`, `skipped`, `applied`, `removed` (hidden, but kept so it isn't fetched again).
- server.py adds the tracker state for each request (`tracked_job_ids`, `tracker_status`, `_same_job`:
  company keys contain each other + title words overlap ≥ 50%). This isn't stored.
- `match.py` `Matcher.match(title, description)` → `{fit 0-100|None, met, missing, check, languages,
  language_levels, licence}`. It's offline keyword matching: a skill counts as "met" when one of its
  aliases is in the CV (whole word; a `=` prefix makes it case-sensitive) and in the part of the ad about the job:
  `without_company()` blanks what the ad says about the company (text under headings like "L'entreprise" / "Pourquoi nous
  rejoindre" / "About us" until a job heading, France Travail's "Entreprise :" field, and sentences in the company's own
  voice), keeping any sentence that addresses the candidate or line that starts with a task ("- Négocier…"), leaving out notes sections
  (`## Preferences…`, `## Sources`) and "learning interests" lines (`cv_claims`). The languages come from the CV's
  `## Languages` section; years of experience (`cv_years`: a `Relevant experience: N years` line if the CV has one,
  else each `### ` job's first year range, from its heading or the lines under it, overlaps once, internships/alternance
  out, "early-stage"/"apprentissage automatique" not taken for them) and degree level (`cv_degree`: highest Bac+N in
  `## Education`) from the CV too (`Matcher.facts_from_cv()`). Years asked come from `years_asked()`: the highest
  number in France Travail's "Expérience : N An(s)" field or the text (the field often says 1 while the text asks 5),
  leaving out the company's or its people's years (`about_someone_else`); "souhaitée"/"idéalement" make it a Check,
  "Débutant accepté" asks none. A skill is "a plus" (`is_optional`) only when not in the job title and the sentence
  says so, or it sits under a heading such as "Les plus…" / "Atouts" (not "Vos atouts"); France Travail's "Salaire",
  "Secteur", "Contrat" and "Qualification" fields are never searched for skills; years can be written as words ("deux ans"); "idéalement"/"ideally" only cover what follows them.
  A language asked at a fluent level that the CV shows lower is Missing (Check if "a plus"). No `fit` under
  `MIN_ITEMS` (5) met + missing. Ads with line breaks stored as the text `\n` are fixed on save and once in
  the database (`kv.breaks_fixed`). Criteria only shows a language list when the CV has no `## Languages`. Results are cached and reloaded when the CV or the skills file changes.
- AI check (`collector/ai_check.py`, run by server.py): a second opinion on the keyword match from the AI picked in
  Settings, on by default (`settings.json` `ai_match`). It gets 15 ads per call, each with the matcher's skills
  ("candidates", `required`/`plus`), and answers JSON: a verdict per candidate (`required` / `plus` / `drop`, with a
  quote from the ad) and `added` skills from the list (with quotes). `validate` keeps only verdicts on real
  candidates and skills on the list whose quote is in the ad (folded, spaces squeezed); the rest stays as the
  keywords found it. Stored in `jobs.db` table `ai_checks (id, stamp, result, tries, at)`; `stamp` hashes the
  prompt version, the skills file and the ad, so changing any of them redoes the check. `apply` merges a stored
  check into `Matcher.match`'s result (skills only: years, degree and languages stay the matcher's) and recomputes
  `fit`. Only New and Kept jobs are checked, French ones first then remote, newest first, at most `DAILY_CAP` (150) a day (`kv.ai_check_day`); an ad
  the AI leaves out twice is given up on. Started by `/api/search/jobs` and `/fetch` when there's work
  (`ai_check_start`, one worker running up to `AI_CHECK_PARALLEL` (3) calls at once, each with its own answer file, saving under `_check_db_lock`; 30 min pause after a failed call). Commands: `claude -p --model sonnet` with
  every tool disallowed, or `codex exec --sandbox read-only --output-last-message <file>`; cwd is an empty temp
  folder so no AGENTS.md is picked up, timeout 10 min per call. Cards show "AI-checked" (dropped skills in its
  tooltip, each skill's quote in the chip tooltip) or "Keywords".
- The CLI (`python collector.py fetch|list|status`) is for testing.

## UI (ui/index.html)
- Tabs: Home (flower garden, weekly goal, follow-ups, new search jobs), Search, Inbox, Tracker, Insights, My CV, Settings.
- Search has two tabs, French and Remote (`#feedTabs`, state `searchFeed`, kept in localStorage `sproutSearchFeed`),
  always shown (an empty Remote tab without `remote_groups` says to add a Remote title group, with an Open Criteria
  button); each sends `&feed=` to `/api/search/jobs` and `/meta` (`feedQ()`), so the
  lists, counts and group menu (`critGroupInfo`, groups whose `feed` is the tab or `both`) are that tab's. One
  Search now fetches both. On Remote the TheirStack and Techmap meters are hidden and `#remoteLine` explains the
  source; cards show "Open to <open_to>" instead of a map link, `salary_text` when there's no euro salary, and
  "<contract_text> → <contract>". Criteria: each title group has a French / Remote / Both menu (`.grp-feed`).
  Each tab shows its unread count (`showUnread`, updated as jobs are read; the Search menu button has no count);
  Mark all read only marks the open tab's jobs (`POST /api/search/seen {all, feed}`).- Insights (hidden for now: `INSIGHTS_ON` and the tab button's `hidden`) (`loadInsights` / `renderInsights`): loads `/api/insights` when the tab opens (and on window focus while it's open) and counts
  everything in the browser. State `IN` (period, month, stage, dimension filters, gap); each chart calls `inPick(<its own key>)`, which
  skips its own filter, so its other options stay visible. Hints need 5+ jobs on each side. Rows open the job popup.
  A job popup (`openJob`) shows the folder's boxes with character/word counters (`countBox`) and autosave (`queueSave`).
  Boxes are collapsible (`toggleBox`); which are open is kept per heading in localStorage `sproutBoxOpen` (default: only Profile and Experience open on the CV tab). `boxOrder` shows Experience right under Profile without changing the file order, and `stripBullets` hides leading "- " markers and `**bold**` so a box copies cleanly into Canva (Experience bullets are counted per role). For a box whose canva-layout.md limit text mentions a "label" (e.g. Tools, "Label: tool, tool"), Copy also writes `text/html` with one `<p>` per line and the part up to the first colon in `<b>`, so Canva pastes the label bold. `resume.md` ends with an `## Alternatives` section (`ALT_HEADING`, not in canva-layout.md): spare Experience bullets per role, shown right under Experience as a dashed "Not a Canva box" card with no counter or Copy button, closed by default; `_ensure_alternatives` adds the heading to older folders before an AI run. Tailor / Redo with AI first opens `aiNotePanel`: an optional note sent as `{note}` to `POST /api/applications/<id>/ai`, put into the prompt (`ai_prompt`) and kept in `<folder>/.ai-note.txt` (returned as `ai_note` by the docs endpoint) to prefill the next run. Its Details tab (`renderJobDetails`) edits the tracker row in place, saved as you type (`queueDetailSave`); the dialog `#dlg` only creates rows (Add a job, Mark as applied from the Inbox).
- The status buttons (`nextActions` / `ACTIONS`) set the dates on the client side, as in AGENTS.md
  "Status updates" (e.g. Applied → Date Applied today, Follow-up +7 days). Every step is undoable: `undos` keeps the
  fields it changed per job (in `localStorage` `sproutUndos`), shown in the ⋯ menu until the next step on that job.
- `localStorage`: `sproutGoal`, `sproutTab`, `sproutSearchShow`, `sproutSearchSort`, `sproutSearchFeed`, `sproutLastVisit`, `sproutUndos`,
  `sproutTheme` (`system`/`light`/`dark`, applied as `data-theme` on `<html>` by a script in `<head>`; dark CSS keys off
  `:root[data-theme="dark"]`, never the media query).
- `render()` redraws every view from the `apps` / `posts` / `master` state.

## People (who to contact about a job)
- Opened from a Search card's **People** button (`#pplDlg`, shows the hiring-team count), the tracker popup's **People** tab,
  and Home ("Follow up with…", "N people to reach out to" -> `openPeopleAll`). One component: `openPeople(q, host)` /
  `renderPeople()`, state in `PPL`; `people` holds every saved person for Home.
- Sprout never opens LinkedIn itself or sends anything (LinkedIn bans automation, and pages need a login). It suggests
  the ad's hiring team, builds search links (`people_links`: recruiters, the team, possible managers, the CV's schools from
  `### ... | School` lines under Education/Formation, the company's People page, a Google `site:linkedin.com/in` search),
  drafts the text, and keeps the log. The user copies and sends each message.
- Drafts: with no saved draft the UI shows a starter (`pplTemplate`, in the ad's language, with [brackets] to replace).
  "Write with <AI>" calls `people_draft`: `people_prompt` (ad + master resume + learnings.md, rules: facts only from the
  CV, one detail from the ad, no clichés, 300 characters for a connection note) through `ai_check_cmd` (no tools) in an
  empty temp folder. Edits autosave (`pplSave`; a suggested person is added on first save).
- Status buttons: Sent sets `sent_on` and `follow_up` +5 days; Accepted sets `follow_up` today and switches to Message;
  Replied clears it; Followed up adds 7 days. A due `follow_up` (Sent / Accepted) shows on Home.

## CV Review (job popup tab)
- The tab after CV. Drop zones `PUT /api/applications/<id>/pdf/resume|cover` (raw PDF, 25 MB max, must start with
  `%PDF`; saved as `resume.pdf` / `cover-letter.pdf` in the job folder, returns the docs); `GET` the same path serves it.
- `GET .../docs` also returns `review` (review.md text), `review_updated`, `resume_updated`, `cover_updated` and
  `pdfs: {resume, cover}` (local ISO mtimes or null). The tab warns when resume.md is newer than resume.pdf.
- AI runs have a `mode` (`AI_MODES`): `tailor` (Begin / Tailor with AI), `review` and `apply`. `POST .../ai` takes
  `{note, mode, pick:[suggestion numbers]}`. `review` first runs `ats_report(folder)` (`scripts/ats_check.py` with
  `sys.executable` for each PDF present, saved as `ats-report.md`), then `review_prompt`; `apply` uses `apply_prompt`.
  Both succeed only if exit 0 **and** review.md changed. The tracker pill and banner name the mode.
- `canva` ("Build / Update in Canva" in the CV tab; Claude Code or Codex, whichever has a Canva connector): `canva_prompt` has Claude copy the template
  (`canva_template()`: the `design DA…` ID in canva-layout.md) or update the job's existing copy, put resume.md's
  boxes in with `find_and_replace_text` line by line (Canva styles whole elements only, so this keeps bold labels and
  per-line styles), commit, and write `canva.json` (`design_id`, `edit_url`) plus a `Canva:` line in notes.md. It
  succeeds only if exit 0 and canva.json changed; Sprout then stamps `updated`. `GET .../docs` returns it as `canva`,
  shown as an "Open in Canva" link. If the AI has no Canva tools it ends with "NO CANVA TOOLS" and the error says how
  to connect them (Codex: an MCP server in `~/.codex/config.toml`; Claude: the claude.ai Canva connector).
- Canva template: setting `canva_template` (a design link or ID, Settings > AI assistant; `canva_design_id()`
  checks it on save). Empty: the `design DA…` ID in canva-layout.md. `canva_template()` returns the ID.
- Canva folders: settings `canva_folder` / `canva_archive` (Settings > AI assistant; `canva_folders()`).
  A `canva` run files the copy in the folder (new copies, and existing ones not yet archived; prompt line from
  `_file_line()`); "FOLDER NOT FOUND" in the output becomes the error hint. `archive` mode (`archive_prompt`) moves a
  job's copy into the archive folder and sets `archived` in canva.json (Sprout stamps the date; success needs it set).
  `POST /api/canva/archive` (Tracker's "Archive finished CVs") queues an `archive` run for every Rejected / Ghosted /
  Withdrawn row (`FINISHED`) with a canva.json not yet archived, and returns `{queued}`.
- Codex and Canva approvals: in Codex, Canva is a ChatGPT app (connector), not an MCP server, and its edit tools ask
  for approval, which `codex exec` can't show (the call is cancelled). For `canva` / `archive` runs `ai_command` adds
  `-c apps._default.default_tools_approval_mode=approve -c apps._default.destructive_enabled=true` (this run only;
  sandbox unchanged). If her Codex version ignores that, the same keys can go in `~/.codex/config.toml` under
  `[apps.<canva id>]` (`default_tools_approval_mode = "approve"`), and as a last resort Canva runs could use
  `--dangerously-bypass-approvals-and-sandbox` (not done: it lifts the sandbox too). A cancelled-approval output
  becomes the error hint pointing here. The button's click is the user's approval to save the copy (never the template).
- Copy on a box whose canva-layout limit mentions labels puts HTML on the clipboard: label in a `font-weight:700`
  span, the rest in an explicit `font-weight:400` span, so a bold Canva box doesn't turn the whole line bold.
- `review.md`'s shape is fixed in AGENTS.md ("review.md format"); `parseReview` in the UI reads `Verdict:`, `Round:`,
  the summary, `### N. title` + `Why:/Now:/Proposed:/Status:` under `## Suggestions`, and shows the other `## `
  sections with `mdLite` (paragraphs, lists, tables, bold, code).
- `docs/resume-standard.md`: the review checklist (not read by the code).
- `scripts/ats_check.py <job folder> [--doc resume|cover-letter] [--pdf f] [--keywords "a, b"]`: extracts the PDF's
  text layer (pypdf if installed, else pdftotext, also found in Git for Windows' folders), saves it as `<pdf>.ats.txt`,
  and prints a Markdown report: text layer, pages, size, bad characters, contact, section headings, each `## Box`
  line of the .md found / cut / changed / missing (normalized: case, accents, dashes, whitespace), box reading order
  and interleaving, and the `Matched keywords` line of `notes.md` found literally ("a / b" = either).

## Lifecycle scripts (Windows)
| Script | What it does |
|---|---|
| `install-sprout.bat` | Puts a `Sprout.lnk` in the Startup folder (runs `pythonw server.py`), starts Sprout and opens it in Chrome. |
| `start-sprout.bat` | Starts Sprout hidden by hand and opens it. |
| `restart-sprout.bat` | Kills the python process whose command line contains this `server.py`, waits for the port to be free, starts it again. |
| `update-sprout.bat` | Downloads the GitHub zip of `Carycorser/Sprout` `main`, copies only the changed code files (`my-data\` and the pre-`my-data` file names in `$personal` are never copied), writes `version.json`, restarts. Refuses to run in a git checkout. |
| `uninstall-sprout.bat` | Removes the Startup shortcut and stops the server. |

Each `.bat` at the root runs the `.ps1` of the same job in `scripts/` (`restart.ps1`, `update.ps1`, `install-sprout.ps1`, `uninstall-sprout.ps1`); the scripts work on their parent folder. `server.py` deletes any old copies left next to it from before the move (`remove_old_scripts`). `.bat` and `.ps1` files must stay CRLF (`.gitattributes`).

## One-time move into my-data/
Before `my-data/` existed, the user files were at the root and in `collector/`. `migrate_to_my_data()` runs
first at server start (after the port is bound, before anything writes):
- It moves each old file or folder to its `my-data/` place (`OLD_DATA`, `OLD_SEARCH_DATA`, including the
  `jobs.db-wal/-shm/-journal` files). It never overwrites: if both exist, it keeps both and logs it.
  For `jobs/`, it moves the job folders that `my-data/jobs/` doesn't have yet.
- It rewrites the CSV Folder values `jobs/...` to `my-data/jobs/...`.
- It's safe to run again. It does nothing once everything is moved.
- `remove_old_scripts()` (30 s after start) deletes the old root `.ps1` copies the same way.

## Backups
`backup_today()`: once a day on the first GET (and before an update), copies all of `my-data/` to
`<backup_dir>/<YYYY-MM-DD>/my-data/` (`jobs.db` with SQLite's backup API, safe while in use). To restore,
copy that `my-data/` back. The default folder is `%OneDrive%\Sprout backups` (or `./backups` if the repo itself is in OneDrive).
It keeps the newest `backup_keep` days.

## Export / import
Settings > Move your data. `export_zip()` copies `my-data/` (via `copy_data()`, like the backup) without
`secrets.json` into a zip with `my-data/...` paths. `import_zip()` checks every path stays inside `my-data/`
and that a CV or tracker is there, unpacks to `.import-tmp/`, keeps this computer's `secrets.json` and
settings `backup_*`, `ai_tool`, `ai_path`, backs the current data up to `<backup_dir>/before-import-<date-time>/`
(not the dated daily folder: a second import the same day would overwrite it, and pruning leaves these alone),
then swaps the folders by renaming (`my-data` -> `.my-data-old`, new -> `my-data`). Refused while an AI run is going.

## Conventions
- Standard library only. Keep it that way (it runs on a fresh Python install, and the collector also runs on a Raspberry Pi).
- Text is UTF-8 with LF line endings; the CSV is read with `utf-8-sig`.
- Matching folds text with `fold()`: lowercase and no accents.
- Text the user sees, in comments and messages, is plain, friendly English.
- The user's data never goes in the repo. Put any new user file in `my-data/`: it's then backed up, skipped by the updater and git-ignored with no other change.
- No tests. Check a change by running the server (`python server.py`, or `SPROUT_PORT=8766` for a second copy) and using the UI.
