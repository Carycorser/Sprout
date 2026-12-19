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
  A box whose description starts with `Fixed` (e.g. Education) is already in the Canva template and the same
  for every job: leave it out of `resume.md` / `cover-letter.md`, don't tailor it, and don't suggest changes
  to it in reviews unless there's a real typo. Its agreed text is written under it.
- `my-data/profile-guide.md`: how the user wants the résumé **Profile** box written (length, structure, tone,
  what to stress per role type, and Good / Not like this examples). Read it whenever you write, review or change
  a Profile, and follow it; it wins over `docs/resume-standard.md` for the Profile, but the box limit in
  `my-data/canva-layout.md` and the "never invent" rule always win over it. Use its examples for tone, rhythm and
  structure only, never as facts. The user edits it in Sprout's My CV tab; Sprout creates it from
  `docs/profile-guide.example.md` on first run, so re-read it before changing it. Keep its `## ` sections.
- `docs/resume-standard.md`: the checklist every tailored resume and cover letter is reviewed against
  (step 5), including the exported-PDF/ATS checks (step 6). `my-data/learnings.md` wins where they disagree.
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
  output from `<folder>/.ai-log.txt`. Do the review (step 5) in this mode too; the PDF check needs the
  user's export, so it waits for them.
- `my-data/contacts.json`: people the user plans to contact or has contacted about jobs (Sprout's People popup:
  name, role, LinkedIn link, company, status, the drafted note). Sprout writes it; re-read it before changing it.
  If you write networking messages for the user, follow the same rules: only facts from the master, one concrete
  detail from the ad, no generic praise, 300 characters for a LinkedIn connection note. Never send anything yourself.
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
   - reset `my-data/profile-guide.md` to a copy of `docs/profile-guide.example.md`
2. Ask the user to paste their current resume text (or a screenshot, LinkedIn profile, old
   cover letters). Sort everything into `my-data/master-resume.md`. Then interview them, a few
   questions at a time, to fill the gaps: extra achievements with numbers, tools, languages,
   stories for cover letters, and preferences (length, tone, languages they apply in). Ask for 2-3 profiles
   (summaries) they like and the kinds of role they apply for, and put them in `my-data/profile-guide.md`.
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
- **One language: the posting's.** Write every word of `resume.md` and `cover-letter.md` in the language of the
  job ad, whatever language the master is in: profile, skills, labels, dates, bullets, Alternatives, and the past
  job titles in Experience. Translate a title to the natural equivalent with the same role and seniority (that is
  rewording, not inventing). Keep proper names (employers, schools, products, tools) and a degree's official name.
  The `## <Box name>` headings are Sprout's box names, not CV text: never translate them. If the Canva template's
  own section headings are in another language, flag it in the review and translate them when building in Canva.
  `Fixed` boxes (e.g. Education) are the exception: they stay word for word in every language.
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
     resume box in `my-data/canva-layout.md` (same names, same order; skip `Fixed` boxes) with only the text that goes in
     that box under it, then a last `## Alternatives` section: 2-3 spare Experience bullets per role
     (the role's title line, then its spare bullets; roles separated by a blank line), true to the
     master, for the user to swap in. No other headings or comments in this file: they would show up
     as boxes. Alternatives is not a Canva box: never paste it into Canva.
     Write the Profile box by `my-data/profile-guide.md`: pick the role type closest to the ad and follow its
     length, structure and tone.
   - `cover-letter.md`: the same shape, one `## <Box name>` per cover-letter box. The tailored
     letter follows the three-paragraph me / you / us format in `docs/resume-standard.md` (section 6),
     draws on the master's "Cover letter material" section, and is addressed to the hiring manager if named.
   - `notes.md`: fit score, matched keywords, gaps, and 2-3 talking points for an interview.
4. **Update `my-data/applications.csv`**: add a row (next ID, today's date, Status `To Apply`,
   Folder = the job folder path, e.g. `my-data/jobs/2026-12-02-acme-marketing-assistant`). Columns, in order: ID, Date Added, Company, Role, Location,
   Link, Source, Status, Date Applied, Last Update, Follow-up Date, Interview Date, Fit (1-5),
   Salary, Contact, Folder, Notes. Dates are YYYY-MM-DD. If the company + role already exists,
   update it instead of adding a duplicate. Quote any field that contains a comma.
5. **Review the draft.** Re-read `resume.md` and `cover-letter.md` as the recruiter for this ad would, and
   grade them against `docs/resume-standard.md` (and `my-data/learnings.md`), and the Profile against
   `my-data/profile-guide.md` and its examples. Count every box against
   `my-data/canva-layout.md`; don't estimate.
   - Fix mechanical problems in the files straight away: over or far under a box limit, wrong bullet
     count, markers or markdown, inconsistent dates, tense or punctuation, spelling.
   - Only suggest changes to what a claim says or which facts are used: the user decides those.
   - Write `review.md` in the job folder in the "review.md format" below, with `Round: 0 · <date> · draft text`.
   - Anything you had to fix goes into `my-data/learnings.md` (see Feedback loop) so the first draft
     gets it right next time.
6. **CV review of the exported PDF** (see "CV review" below): when the user has exported the PDF.
7. **Building in Canva: only when the user asks** (e.g. "build Acme in Canva"). By default the user reviews
   the text in Sprout's job popup and pastes it into Canva themselves, so do not touch Canva.
   When asked, and a Canva tool/connector is available: copy the template design (never edit the
   template itself), rename the copy `Resume - <Company> - <Role>`, swap in the text from
   `resume.md` box by box (re-read it first: the user may have edited it in Sprout), show the
   user a preview, and save only after they approve. Do the same for the cover letter. Write the
   Canva links into `notes.md` and the tracker's Notes.
   Sprout's **Build in Canva** button (CV tab) does this in the background for the resume: there the click is
   the approval, so the copy is saved without a preview, and the link goes into `<folder>/canva.json` too.
8. **Report back** briefly: fit score, review verdict and top suggestions, top gaps, folder path, and that the text is ready to
   review in Sprout (Tracker, click the job). Add Canva links if you made any.

## CV review (Sprout's CV Review tab)
The cycle: Begin with AI (tailor + draft review) -> the user edits in the CV tab if needed -> pastes the boxes
into Canva and exports the PDF -> drops it in the job popup's **CV Review** tab (saved as `resume.pdf`, and
optionally `cover-letter.pdf`, in the job folder) -> **Review** -> ticks the suggestions to keep ->
**Make these changes** (with an optional note) -> pastes the changed boxes into Canva, exports again -> Review again.
Both buttons start you in the background (nobody can answer: never ask questions). Outside Sprout, "check Acme"
means the same as Review.

**Review** (the prompt names the folder):
- Before starting you, Sprout runs `scripts/ats_check.py` and saves its report as `ats-report.md`, and the text an
  ATS reads as `resume.ats.txt`. Outside Sprout, run `python scripts/ats_check.py <folder>` yourself (and
  `--doc cover-letter` if that PDF exists). If it says it can't read PDFs, say so (`pip install pypdf`).
- Open the PDF and look at the page: text overflowing or overlapping, empty space, leftover template text, alignment.
- Grade it against `docs/resume-standard.md` (all sections, including 7, the PDF/ATS checks), the posting, the
  master and the box limits. Every ATS or page problem the user must act on becomes a suggestion, in plain words
  with its fix (in the text, or in the Canva template, which the user changes).
- **Keep it short: the user reads every review.** Report only what needs action. Leave out what passes, script
  false alarms (a keyword that is there in other words, spacing like "Produit / Tech") and anything already covered
  by a suggestion. The full script report stays in `ats-report.md`; don't copy it into `review.md`.
- Write `review.md` in the format below. Keep the earlier History lines and add this round; don't repeat
  suggestions that are now done. Change no other file: the user decides what to apply. If the PDF's text differs
  from `resume.md` (edited in Canva), make that a suggestion and say which is which.

**Make these changes** (the prompt lists the suggestion numbers, and maybe a note):
- Re-read `resume.md` / `cover-letter.md` (the user may have edited them), apply only the listed suggestions,
  following the note (it can change or skip a suggestion, never add facts that aren't in the master), keep every
  box within its limit, and keep every `## ` heading.
- In `review.md`, set each listed suggestion's Status to `applied` or `skipped (<reason>)`, set the Verdict to
  `Changes applied`, add a History line. Lasting rules go into `my-data/learnings.md` (Feedback loop).

**review.md format** (Sprout reads it; keep these exact labels):
```
# Review - <Company> - <Role>
Verdict: Ready | Ready after suggestions | Needs work | Changes applied
Round: <n> · <YYYY-MM-DD> · <draft text | resume.pdf | resume.pdf + cover-letter.pdf>

<2-3 sentences: overall impression and the most important thing to change.>

## Suggestions
### 1. <Box name>: <short title>
Why: <one or two short sentences: the problem, and what to do if it isn't a text change>
Now: <the current text, exactly as in resume.md / cover-letter.md; can span lines>
Proposed: <the new text, ready to paste; can span lines>
Status: open

## Checks
| Check | Result | Why |
|---|---|---|
| Truth | pass | |
(one row per section of docs/resume-standard.md; Result is pass, fix, suggest or fail. Why stays empty for a pass;
otherwise a few words, e.g. "see suggestion 2")

## PDF / ATS check
- <only problems the user must act on that have no suggestion, one short line each; else "Nothing else to fix".
  Leave this section out for the draft review.>

## Fixed by the AI
- <what you corrected yourself, or "Nothing">

## History
- <YYYY-MM-DD> · Round <n> · <what was reviewed> · <verdict> · <n> suggestions (<n> applied)
```
Number suggestions from 1 in each round, most important first. A suggestion without a text change (e.g. a Canva
template fix) has no Now/Proposed lines and says what to do in Why.

## Batch mode ("process the inbox")
- Split `my-data/inbox.md` on `---` and run the steps above for each posting.
- At the end, show one summary table (company, role, fit, top gap, folder), sorted best fit first.
- Include the review (step 5) for each job; add its verdict to the summary table.
- Then clear the processed postings from `my-data/inbox.md`, leaving its header text.
- Do not build anything in Canva. If the user then asks for some jobs in Canva, do those one at a time.

## Feedback loop (self-improving)
Whenever the user asks for a change to any output (wording, layout, tone, language, what to
include, process), the change is **permanent by default**. It is one-off only if the user says
so ("just this once", "only for this job", "one-off").

For a permanent change:
1. Apply it to the current job.
2. Record it as a rule in `my-data/learnings.md` (right section + a Change log row). If it replaces an
   older rule, edit that rule instead of adding a contradicting one. A rule about how the Profile is written
   goes into `my-data/profile-guide.md` instead (right section + a Change log row); a Profile the user
   rewrote and liked can go under its Good examples, one they rejected under Not like this, each with a line on why.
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
