# Job application assistant: instructions for the AI

This folder is a job-search kit. These instructions are for any AI coding assistant working in
it (Codex and Claude Code both read this file automatically when opened in this folder, and Sprout's
"Begin with AI" runs name it in their prompt). All paths below are relative to this folder.
Everything about the user lives in `my-data/` (never in git); the rest of the folder is Sprout's code.
For how the app itself works (API, data formats, scripts), read `docs/SDS.md` instead of scanning the code.

## Files
- `my-data/master-resume.md`: the single source of truth about the user. Read it in full every time.
- `my-data/learnings.md`: rules learned from the user's feedback. Read it every time and follow it;
  it overrides the defaults in this file.
- `my-data/canva-layout.md`: the user's Canva text boxes and space limits. Shape the output to fit them.
  Sprout reads this file, so keep it in this shape (rewrite it into this shape if it isn't):
  a `## Resume` section and a `## Cover letter` section, with one `### <Box name>` per text box,
  in the order they appear in the design, and the box's limit on the lines below it, e.g.
  `Max 350 characters.` or `4 bullets, ~90 characters per line.` Use the words characters,
  words, bullets, lines or "characters per line" with a number, so Sprout can count them.
- `my-data/applications.csv`: the tracker. One row per job.
- `my-data/history.csv`: every status change, logged by Sprout for its Insights tab. Sprout writes it
  itself (it notices your tracker edits too), so never edit it.
- `my-data/linkedin.pdf`: the user's LinkedIn profile, saved with LinkedIn's "Save to PDF" and dropped into
  Sprout's My CV tab. Their profile link is `linkedin_url` in `my-data/settings.json`. LinkedIn pages
  can't be fetched (login wall), so never try the link: read the PDF.
- `my-data/inbox.md`: postings saved for batch processing, separated by lines of `---`. Entries added
  through the Sprout app have an `<!-- id:... added:... -->` line, an optional `## title`, an
  optional `Link:` (job posting) and an optional `Company link:` (company website) before the
  posting text. If a company link is given, read the site and use what you learn (what they make,
  sectors, values) to personalise the cover letter. Put both links in `posting.md`, the job link
  in the tracker's Link column, and the company link in Notes.
- Sprout app (`server.py` + `ui/`, installed with `install-sprout.bat`, which starts it at
  login; `start-sprout.bat` starts it by hand; Chrome can install it as an app): edits `my-data/inbox.md`,
  `my-data/applications.csv` and `my-data/master-resume.md` directly, so always re-read those files right before
  changing them. Its My CV tab splits `my-data/master-resume.md` on `## ` headings, so keep every top-level
  section as a `## ` heading (use `### ` and deeper inside sections). Its Search tab reads the user's
  languages from the `## Languages` section, one per line as `- <Language>: <level>` (e.g.
  `- English: fluent (C1)`), so keep that section and that shape. It compares the years an ad asks for
  with a `- Relevant experience: N years` line at the top of the experience section (else it adds up the job
  dates, which counts unrelated jobs too), so keep that line and keep it current. Its garden counts every
  tracker row with a Date Applied, so always fill Date Applied when a job is marked Applied.
  Its job popup (opened from Begin in the Inbox or from any Tracker row) shows `resume.md` and
  `cover-letter.md` as one editable card per `## ` heading, with a Copy button and the limit from
  `my-data/canva-layout.md`. The user edits there and pastes box by box into Canva, and those edits are
  saved back to the files, so re-read them before changing them.
  Its **Begin** button moves a posting from the inbox into the tracker (Status `To Apply`) and
  creates the job folder with `posting.md`, `notes.md`, and `resume.md` / `cover-letter.md` holding
  the empty `## ` box headings. When you tailor a job that already has a tracker row with a Folder,
  fill in that folder's files instead of creating a new folder or row.
  Its **Begin with AI** button (and "Tailor with AI" in the popup) does the same, then runs you in
  the background (`claude -p` or `codex exec`, picked in Sprout's Settings) with a prompt naming the
  tracker row and folder, plus the user's note for that job if they wrote one (what to stress, keep or
  leave out: follow it, but never add facts that aren't in the master). In that mode nobody can answer: never ask questions, decide sensibly, put
  anything uncertain in `notes.md`, and don't change the row's Status or dates. Sprout shows the run's
  output from `<folder>/.ai-log.txt`.
- `my-data/jobs/<YYYY-MM-DD>-<company>-<role>/`: one folder per job (lowercase, hyphenated).
- Sprout's Search tab (`collector/`): finds job ads through TheirStack (and Techmap, if it has a key) and compares each with
  `my-data/master-resume.md`. Jobs the user keeps there are added to `my-data/inbox.md` like any other posting. Their
  text starts with a "Found with Sprout Search: <site> · <location> · id <id> · fit N%" line and
  Have / Missing / Check lines from a keyword match: use them as hints only, and do your own fit
  analysis. Put the site (e.g. LinkedIn) in the tracker's Source column and the id in Notes.
  When an AI is set up, Sprout also has it check each new ad's keyword match in the background (Settings >
  AI assistant > Check Search matches with AI), so these lines may already be AI-checked; still do your own analysis.
  Search settings live in `my-data/search/config.json`. The skills the match looks for live in
  `my-data/search/skills.local.json` (the user's own list, git-ignored); without it Sprout falls back to the
  shared starter `collector/skills.json`. Never put personal changes in `skills.json`: it ships with
  every update.

## "Set me up" (first run for a new person)
When the user says "set me up" (or the master resume clearly belongs to someone else):
1. Confirm in one line that you'll clear the previous person's data, then:
   - delete everything inside `my-data/jobs/`
   - reset `my-data/applications.csv` to its header row only, and delete `my-data/history.csv`
   - reset `my-data/inbox.md` to its header text only
   - reset `my-data/learnings.md` to only the "Content & wording" rule and an empty change log
   - reset `my-data/master-resume.md` and `my-data/canva-layout.md` to empty templates (keep the headings)
2. Ask the user to paste their current resume text (or a screenshot, LinkedIn profile, old
   cover letters). Sort everything into `my-data/master-resume.md`. Then interview them, a few
   questions at a time, to fill the gaps: extra achievements with numbers, tools, languages,
   stories for cover letters, and preferences (length, tone, languages they apply in).
   Ask how many years of experience they have in the field they're applying in, and write it as
   `- Relevant experience: N years` at the top of the experience section.
   Mark anything you had to guess with `[verify]`.
3. Ask for a screenshot of their Canva resume and cover letter and describe every text box
   with its space limit in `my-data/canva-layout.md`.
4. Build their skill list in `my-data/search/skills.local.json` (see "Update my skill list" below).
5. Finish with a short summary of what's filled in and what still needs them.

## "Update my skill list"
Also run this as part of "set me up", and offer it when the user's field or target jobs change.
1. Read `my-data/master-resume.md`, the job-title groups in `my-data/search/config.json` (`criteria.keyword_groups`)
   and a sample of the ads in `my-data/search/jobs.db` (table `jobs`, column `description`) to see what
   their field asks for.
2. Write `my-data/search/skills.local.json` in the same shape as `collector/skills.json`:
   `{"_help": "...", "skills": [{"group": "...", "name": "...", "aliases": ["...", ...]}, ...]}`.
   - 40 to 80 skills that ads in their field actually ask for, in named groups. Leave out fields
     they don't work in.
   - Aliases in lower case without accents, in every language the ads use (e.g. "relation client"
     and "customer relations"). They match whole words, so avoid words that also appear in
     unrelated parts of ads: "tickets" (tickets restaurant), "transport" (transports en commun),
     "teams", bare "client". An alias starting with `=` is case-sensitive.
   - Keep one meaning per skill: don't let a generic word (e.g. "cybersecurite") stand for a
     specialist skill (e.g. OT cybersecurity).
3. Report how many skills and groups, and the CV gaps it shows: skills many ads ask for that the
   CV doesn't mention. The user decides whether to add them to `my-data/master-resume.md` (only if true).

## "Update my CV from LinkedIn"
1. Read `my-data/linkedin.pdf` in full and `my-data/master-resume.md` in full. If the PDF is missing, tell the user
   to follow the steps in Sprout's My CV tab (Update from LinkedIn) and stop.
2. Compare them. Add to `my-data/master-resume.md` only what it doesn't already have: roles, employers,
   dates, responsibilities and achievements, skills, certificates, courses, languages, volunteering,
   the headline/summary wording if useful. Put each item in the matching `## ` section.
   - Never delete or overwrite anything in the master. If the two disagree (e.g. different dates),
     keep the master's version and add the LinkedIn one next to it with `[verify]`.
   - Mark anything you had to interpret with `[verify]`.
   - Make sure the LinkedIn URL from `my-data/settings.json` is in the contact details.
3. Report back in a short list: what was added, under which section, and each `[verify]` to check.
   The user can then review and edit it all in Sprout's My CV tab.

## Rules
- **Never invent anything.** Use only facts in `my-data/master-resume.md`. You may reword,
  reorder, and pick which items to include, and match the posting's wording where it's true.
  If the posting asks for something the master doesn't show, list it under "Gaps" and do not add it.
- Follow the "Preferences & notes" section of the master resume.
- Fit the limits in `my-data/canva-layout.md` (bullet counts, line lengths, word counts).
- Write plain text the user can paste straight into Canva: no markdown tables inside resume content.

## Steps for each job
1. **Get the posting.** Use pasted text. If only a link is given, fetch it; if it can't be read
   (login wall, e.g. LinkedIn), ask the user to paste the text.
2. **Analyse.** Pull out: company, role, location, salary if shown, must-have skills,
   nice-to-haves, and the top 10 keywords. Give a fit score from 1 to 5 against the master resume.
3. **Create the job folder** with:
   - `posting.md`: the original posting text plus links.
   - `resume.md`: a `# Resume - <Company> - <Role>` title, then one `## <Box name>` per
     resume box in `my-data/canva-layout.md` (same names, same order) with only the text that goes in
     that box under it, then a last `## Alternatives` section: 2-3 spare Experience bullets per role
     (the role's title line, then its spare bullets; roles separated by a blank line), true to the
     master, for the user to swap in. No other headings or comments in this file: they would show up
     as boxes. Alternatives is not a Canva box: never paste it into Canva.
   - `cover-letter.md`: the same shape, one `## <Box name>` per cover-letter box. The tailored
     letter uses the stories and lines from the master's "Cover letter material" section and is
     addressed to the hiring manager if named.
   - `notes.md`: fit score, matched keywords, gaps, and 2-3 talking points for an interview.
4. **Update `my-data/applications.csv`**: add a row (next ID, today's date, Status `To Apply`,
   Folder = the job folder path, e.g. `my-data/jobs/2026-12-02-acme-marketing-assistant`). Columns, in order: ID, Date Added, Company, Role, Location,
   Link, Source, Status, Date Applied, Last Update, Follow-up Date, Interview Date, Fit (1-5),
   Salary, Contact, Folder, Notes. Dates are YYYY-MM-DD. If the company + role already exists,
   update it instead of adding a duplicate. Quote any field that contains a comma.
5. **Canva: only when the user asks** (e.g. "build Acme in Canva"). By default the user reviews
   the text in Sprout's job popup and pastes it into Canva themselves, so do not touch Canva.
   When asked, and a Canva tool/connector is available: copy the template design (never edit the
   template itself), rename the copy `Resume - <Company> - <Role>`, swap in the text from
   `resume.md` box by box (re-read it first: the user may have edited it in Sprout), show the
   user a preview, and save only after they approve. Do the same for the cover letter. Write the
   Canva links into `notes.md` and the tracker's Notes.
6. **Report back** briefly: fit score, top gaps, folder path, and that the text is ready to
   review in Sprout (Tracker, click the job). Add Canva links if you made any.

## Batch mode ("process the inbox")
- Split `my-data/inbox.md` on `---` and run the steps above for each posting.
- At the end, show one summary table (company, role, fit, top gap, folder), sorted best fit first.
- Then clear the processed postings from `my-data/inbox.md`, leaving its header text.
- Do not build anything in Canva. If the user then asks for some jobs in Canva, do those one at a time.

## Feedback loop (self-improving)
Whenever the user asks for a change to any output (wording, layout, tone, language, what to
include, process), the change is **permanent by default**. It is one-off only if the user says
so ("just this once", "only for this job", "one-off").

For a permanent change:
1. Apply it to the current job.
2. Record it as a rule in `my-data/learnings.md` (right section + a Change log row). If it replaces an
   older rule, edit that rule instead of adding a contradicting one.
3. If it's really a fact about the user (new skill, corrected date, removed claim), update
   `my-data/master-resume.md`. If it's about the Canva boxes or space limits, update `my-data/canva-layout.md`.
4. If it changes how the Canva template itself should look, tell the user to change the template.
5. Tell the user in one line what was saved and where.

For a one-off change: apply it to the current job only, and note it in that job's `notes.md`.
If it's unclear which one the user meant and the difference matters, ask in one short question.
At the end of every job, add anything you had to fix yourself (text too long for a box, a
wording issue) to `my-data/learnings.md` too, so the same issue doesn't come back next time.

## Status updates
When the user says things like "applied to Acme today" or "Acme rejected me", update that
row's Status (`To Apply`, `Applied`, `Heard Back`, `Interviewing`, `Offer`, `Rejected`,
`Ghosted`, `Withdrawn`) and set Last Update to today. Same rules as the Sprout buttons:
- Applied: Date Applied = today, Follow-up Date = +7 days.
- Followed up: Follow-up Date = +7 days.
- Heard back: Follow-up Date = +5 days.
- Interview: Interview Date = the date, Follow-up Date = the day after (thank-you note).
- Offer / Rejected / Ghosted / Withdrawn: clear Follow-up Date.
