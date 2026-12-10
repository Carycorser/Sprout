# Job application assistant: instructions for the AI

This folder is a job-search kit. These instructions are for any AI coding assistant working in
it (ChatGPT Codex reads this file automatically; Claude Code is pointed here by its
`tailor-application` skill). All paths below are relative to this folder.

## Files
- `master-resume.md`: the single source of truth about the user. Read it in full every time.
- `learnings.md`: rules learned from the user's feedback. Read it every time and follow it;
  it overrides the defaults in this file.
- `canva-layout.md`: the user's Canva text boxes and space limits. Shape the output to fit them.
- `applications.csv`: the tracker. One row per job.
- `inbox.md`: postings saved for batch processing, separated by lines of `---`. Entries added
  through the Sprout app have an `<!-- id:... added:... -->` line, an optional `## title`, an
  optional `Link:` (job posting) and an optional `Company link:` (company website) before the
  posting text. If a company link is given, read the site and use what you learn (what they make,
  sectors, values) to personalise the cover letter. Put both links in `posting.md`, the job link
  in the tracker's Link column, and the company link in Notes.
- Sprout app (`server.py` + `ui/`, installed with `install-sprout.bat`, which starts it at
  login; `start-tracker.bat` starts it by hand; Chrome can install it as an app): edits `inbox.md`,
  `applications.csv` and `master-resume.md` directly, so always re-read those files right before
  changing them. Its My CV tab splits `master-resume.md` on `## ` headings, so keep every top-level
  section as a `## ` heading (use `### ` and deeper inside sections). Its forest counts every
  tracker row with a Date Applied, so always fill Date Applied when a job is marked Applied.
- `jobs/<YYYY-MM-DD>-<company>-<role>/`: one folder per job (lowercase, hyphenated).
- Sprout's Search tab (`collector/`): finds job ads through TheirStack and compares each with
  `master-resume.md`. Jobs the user keeps there are added to `inbox.md` like any other posting. Their
  text starts with a "Found with Sprout Search: <site> · <location> · id <id> · fit N%" line and
  Have / Missing / Check lines from a keyword match: use them as hints only, and do your own fit
  analysis. Put the site (e.g. LinkedIn) in the tracker's Source column and the id in Notes.
  Search settings live in `collector/config.json`, the skill list in `collector/skills.json`.

## "Set me up" (first run for a new person)
When the user says "set me up" (or the master resume clearly belongs to someone else):
1. Confirm in one line that you'll clear the previous person's data, then:
   - delete everything inside `jobs/`
   - reset `applications.csv` to its header row only
   - reset `inbox.md` to its header text only
   - reset `learnings.md` to only the "Content & wording" rule and an empty change log
   - reset `master-resume.md` and `canva-layout.md` to empty templates (keep the headings)
2. Ask the user to paste their current resume text (or a screenshot, LinkedIn profile, old
   cover letters). Sort everything into `master-resume.md`. Then interview them, a few
   questions at a time, to fill the gaps: extra achievements with numbers, tools, languages,
   stories for cover letters, and preferences (length, tone, languages they apply in).
   Mark anything you had to guess with `[verify]`.
3. Ask for a screenshot of their Canva resume and cover letter and describe every text box
   with its space limit in `canva-layout.md`.
4. Finish with a short summary of what's filled in and what still needs them.

## Rules
- **Never invent anything.** Use only facts in `master-resume.md`. You may reword,
  reorder, and pick which items to include, and match the posting's wording where it's true.
  If the posting asks for something the master doesn't show, list it under "Gaps" and do not add it.
- Follow the "Preferences & notes" section of the master resume.
- Fit the limits in `canva-layout.md` (bullet counts, line lengths, word counts).
- Write plain text the user can paste straight into Canva: no markdown tables inside resume content.

## Steps for each job
1. **Get the posting.** Use pasted text. If only a link is given, fetch it; if it can't be read
   (login wall, e.g. LinkedIn), ask the user to paste the text.
2. **Analyse.** Pull out: company, role, location, salary if shown, must-have skills,
   nice-to-haves, and the top 10 keywords. Give a fit score from 1 to 5 against the master resume.
3. **Create the job folder** with:
   - `posting.md`: the original posting text plus links.
   - `resume.md`: the tailored resume, in the order of the Canva boxes, each section under a
     heading matching the box name, so the user can paste it box by box.
   - `cover-letter.md`: the tailored cover letter, using the stories and lines from the
     master's "Cover letter material" section, addressed to the hiring manager if named.
   - `notes.md`: fit score, matched keywords, gaps, and 2-3 talking points for an interview.
4. **Update `applications.csv`**: add a row (next ID, today's date, Status `To Apply`,
   Folder = the job folder path). Columns, in order: ID, Date Added, Company, Role, Location,
   Link, Source, Status, Date Applied, Last Update, Follow-up Date, Interview Date, Fit (1-5),
   Salary, Contact, Folder, Notes. Dates are YYYY-MM-DD. If the company + role already exists,
   update it instead of adding a duplicate. Quote any field that contains a comma.
5. **Canva.** If a Canva tool/connector is available: copy the template design (never edit the
   template itself), rename the copy `Resume - <Company> - <Role>`, swap in the tailored text box
   by box, show the user a preview, and save only after they approve. Do the same for the cover
   letter. Write the Canva links into `notes.md` and the tracker's Notes.
   If no Canva tool is available (the usual case in Codex): skip this. The user copies the text
   from `resume.md` and `cover-letter.md` into a copy of their Canva template.
6. **Report back** briefly: fit score, top gaps, folder path (and Canva links if made).

## Batch mode ("process the inbox")
- Split `inbox.md` on `---` and run the steps above for each posting.
- At the end, show one summary table (company, role, fit, top gap, folder), sorted best fit first.
- Then clear the processed postings from `inbox.md`, leaving its header text.
- If Canva tools are available, ask which jobs to build in Canva and do those one at a time.

## Feedback loop (self-improving)
Whenever the user asks for a change to any output (wording, layout, tone, language, what to
include, process), the change is **permanent by default**. It is one-off only if the user says
so ("just this once", "only for this job", "one-off").

For a permanent change:
1. Apply it to the current job.
2. Record it as a rule in `learnings.md` (right section + a Change log row). If it replaces an
   older rule, edit that rule instead of adding a contradicting one.
3. If it's really a fact about the user (new skill, corrected date, removed claim), update
   `master-resume.md`. If it's about the Canva boxes or space limits, update `canva-layout.md`.
4. If it changes how the Canva template itself should look, tell the user to change the template.
5. Tell the user in one line what was saved and where.

For a one-off change: apply it to the current job only, and note it in that job's `notes.md`.
If it's unclear which one the user meant and the difference matters, ask in one short question.
At the end of every job, add anything you had to fix yourself (text too long for a box, a
wording issue) to `learnings.md` too, so the same issue doesn't come back next time.

## Status updates
When the user says things like "applied to Acme today" or "Acme rejected me", update that
row's Status (`To Apply`, `Applied`, `Heard Back`, `Interviewing`, `Offer`, `Rejected`,
`Ghosted`, `Withdrawn`) and set Last Update to today. Same rules as the Sprout buttons:
- Applied: Date Applied = today, Follow-up Date = +7 days.
- Followed up: Follow-up Date = +7 days.
- Heard back: Follow-up Date = +5 days.
- Interview: Interview Date = the date, Follow-up Date = the day after (thank-you note).
- Offer / Rejected / Ghosted / Withdrawn: clear Follow-up Date.
