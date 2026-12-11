# Job search (Sprout's Search tab)

This folder is the engine behind the **Search** tab in Sprout. It fetches job ads from TheirStack
(LinkedIn, Indeed, Welcome to the Jungle, HelloWork, company career sites…) and, if you add a key,
Techmap (LinkedIn, HelloWork, France Travail, company career sites; no Indeed), stores them in
`my-data/search/jobs.db`, and compares each one with `my-data/master-resume.md`. Python standard library only.

## Using it (in Sprout)

1. **Search** tab → **Criteria** → paste your TheirStack API key (sign up free at theirstack.com,
   then Settings → API key) and check the job titles, towns and languages. Save.
   Optional second source: Sprout **Settings** → **Job search (Techmap)** → paste your RapidAPI key.
2. Press **Search now**. You can search once a day (change it in Criteria).
3. For each job: **Keep** sends it to your **Inbox**, ready for "process the inbox"; **Skip** hides it.
   Both can be undone from the Kept and Skipped lists.
4. **Show on cards** picks which details each card shows (salary, languages, source…).

## Credits

TheirStack charges 1 credit per job returned; the free plan has 350 a month. Each search asks only
for jobs found in the last day, leaves out jobs already in `jobs.db`, and returns at most
"Jobs per search" (10), so one search a day is about 300 credits a month.

Techmap (RapidAPI, "Daily International Job Postings") bills per request of 10 jobs: the free Basic
plan has 100 a month, and extra requests are **charged, not refused**. So Sprout uses at most
`max_requests_per_run` (3) per search and stops at `monthly_request_cap` (90) a month, read from
Techmap's own quota headers. It searches all your titles in one query within the Criteria town's
radius, oldest first, and carries on from where it stopped next time. Same job found by both
sources (same company and title) is kept once.
## The match

Each card shows a fit % and lines for **Missing** (in the ad, not in your CV), **Check** (worth
knowing: a fluent language asked, frequent travel, on-call…) and **You have**.

- Skills are listed in `my-data/search/skills.local.json` (your own list), or without one in the shared
  starter `skills.json` (automation and customer success, in French and English).
  You "have" one when it appears in `my-data/master-resume.md`, so adding a skill to your CV updates every card.
- Languages, years of experience and degree level come from your CV: the `## Languages` section,
  the job dates in `## Experience` (overlaps counted once, internships left out) and the highest
  degree in `## Education` (a written "Bac+5" wins, else master's = 5, bachelor's = 3, BTS = 2).
- Fit = met ÷ (met + missing). It's a keyword check: it can't tell "required" from "nice to have",
  and an ad with few recognised skills gives a shakier %. Claude does the real analysis when tailoring.

## Files

Your own search files are in `my-data/search/`; this folder only holds the code.

| File | What |
| --- | --- |
| `my-data/search/config.json` | Your search criteria (made from `config.default.json` on first run; edited by Criteria) |
| `my-data/search/secrets.json` | Your TheirStack and Techmap keys (written by Settings). Never share it. |
| `my-data/search/jobs.db` | Every job fetched and whether you kept or skipped it |
| `my-data/search/skills.local.json` | Your own skill list (wins over `skills.json`) |
| `skills.json` | Starter list of the skills the match looks for (ships with Sprout) |
| `collector.py`, `match.py` | The code |

## Command line (optional)

```
python collector.py fetch                    # same as Search now, but not blocked by the daily limit
python collector.py fetch --source sample    # 6 fake test ads, free
python collector.py list --status kept
```
