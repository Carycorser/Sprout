# Plan: Europe and UK remote jobs in Sprout

Status: **steps 1 to 3 built and tried (Pi, Sprout data, Search tabs), not deployed; step 4 (live test) to do** (17 Dec 2026). This plan covers both repositories: Sprout
(`job-search`) and the Pi collector (`job-scraper`, called jobhub).

## Goal

Add remote jobs that are open to someone living in France (Europe, EMEA, EU or worldwide), at no cost,
shown separately from the Lyon search. The French search stays exactly as it is.

## Decisions

| Question | Decision |
|---|---|
| Where to collect | A new plugin on the Pi that reads remote job boards' free public feeds. No TheirStack credits are used. |
| How it looks in Sprout | **French \| Remote** tabs at the top of Search. Each tab filters the same job list; the two aren't separate apps. |
| Which roles | Customer success for now, but nothing is hard-coded: roles come from title groups in Criteria. |
| UK-only, US-only and single-country jobs | Dropped |
| Design | Scalable but simple: adding a board is one small reader plus one config line. Adding a tab (for example "Switzerland") is a new feed label, not new code. |

## How it works

```
Remote boards (Jobicy, Himalayas, Remotive, ...)
        |  free public feeds, read by the Pi each day
        v
Pi: jobhub/sites/remote.py  -- location rule -- feed = "remote" on each ad
        |  GET /jobs (same API as now; old ads have no feed = French)
        v
Sprout: jobs.db (new `feed` column) -> Search page, French | Remote tabs
```

- **Feed label:** set by the search that found the ad, not by what the ad says. A French ad that says
  "100% télétravail" stays in French. An ad marked "Remote – Europe" goes to Remote, even when it comes
  from a company career page.
- **Search now:** one button that fetches both feeds.
- **Criteria:** one screen. Each title group (Customer Success, Account Management and so on) is set to
  French, Remote or both.

## The screen

- Tabs: **French** and **Remote**, each with its own count of new ads. Sprout remembers the last tab used.
- Header:
  - French shows "Lyon + 10 km" and the TheirStack credits bar.
  - Remote shows "Remote · open to France / Europe / EMEA" with the time the Pi last collected, plus a line
    listing the free sources and what gets dropped. It has no credits bar.
- Lists: New, Skipped and Applied counts, and the "All groups" menu, show only the current tab's ads.
- Remote cards: an "Open to: EU, UK" tag (or "region not stated"). Salary is shown in its own currency.
  The contract shows the ad's own wording next to the mapped value ("Full-time → CDI").
- Both tabs always show. With no Remote title group, the Remote tab says how to add one (Open Criteria button).

## The location rule (in `remote.py`)

| Keep | Drop |
|---|---|
| Worldwide or anywhere | UK only |
| Europe, EU, EMEA | US, North America or Americas only |
| France | A single other country ("Remote – Germany only") |
| Time zones such as "CET ±2h" | US time zones required |
| No region given (tagged "region not stated") | |

## Gaps the build must cover

### Would break it if left out

1. **Every title group goes to every source.** `collector.py` merges all groups into one list that every
   source searches. Fix: each source uses only its own feed's groups. Adding the feed setting must not make
   TheirStack start its search again from scratch (`restart_if_changed`).
2. **The Pi's title filter would drop good remote ads.** `[filters.partner]` in `config.toml` applies to
   every ad. English titles like "Renewals Manager" or "Client Partner" don't match it. Fix: don't apply it
   to remote ads; Sprout's Remote title groups do the filtering instead, so remote titles are edited only in
   Sprout.
3. **The once-a-day limit blocks the free source.** `fetch_limit_per_day` counts every Search now. Fix:
   count only searches that use TheirStack credits.
4. **The same job could end up in both tabs.** Sprout's duplicate check (`dedupe_key`) hides the one found
   second. Fix: if the job is remote it goes in Remote; otherwise the tab that found it first keeps it.
5. **Old and new versions mixed.** Sprout treats an ad with no feed label as French, which also covers every
   ad already saved. Update the Pi first.

Found while building: Sprout's Search now already ignores `fetch_limit_per_day` (only the command line
`fetch` checks it), so gap 3 needed no change.

### Should be included

6. **The daily AI check cap** (150 ads in `ai_check.py`) is shared. Split it between the feeds, or check
   French ads first, so a busy day of remote ads can't use it all.
7. **Remote ads arrive on a schedule.** The Pi collects at 06:30, so Search now only brings what the Pi
   already has. The header says when the Pi last collected.

   **Midday run (agreed 17 Dec 2026).** A second, lighter run at 13:00 so ads posted in the morning reach
   Sprout the same afternoon:

   | | 06:30 run (as now) | 13:00 run (new) |
   |---|---|---|
   | France Travail, Meteojob | yes | yes |
   | Remote boards | yes | yes |
   | Company career feeds | yes | no |
   | Requests, roughly | a few hundred | a few dozen |

   - **Why the search sites run twice:** each search costs about one results page per run, plus one request
     per new ad, because paging stops at the first page the Pi already has. A second run only pays for
     what's new since 06:30. Remote boards' feeds are free and made to be read by programs.
   - **Why career feeds stay once a day:** `careers.py` reads every watched company's whole feed, one
     request per company (200 companies at 2 s apart is about 7 minutes). Companies rarely post twice in a
     day, so a second read finds almost nothing.
   - **Build:**
     - `python -m jobhub run --site` accepts a comma-separated list (`__main__.py`, `run()` in
       `runner.py`). Unlike today's single `--site`, a listed site that is switched off in `config.toml` is
       still skipped, so a disabled site such as Welcome to the Jungle never runs by accident.
     - New `deploy/jobhub-run-midday.service`: the same as `jobhub-run.service`, with
       `run --site francetravail,meteojob,remote`.
     - New `deploy/jobhub-run-midday.timer`: `OnCalendar=*-*-* 13:00:00`, with `RandomizedDelaySec=20m`
       and `Persistent=true` like the morning timer.
     - `install.sh` installs and enables the second timer; `docs/OPERATIONS.md` describes it.
   - **Unchanged safeguards:** the run lock stops an overlap with a slow morning run, a site paused after a
     429/403 stays paused, and the health check ("no finished run in 26 h") still works because it is per
     site.
   - **Depends on gap 3:** Sprout must count only credit-spending searches toward its daily limit, or the
     13:00 ads still can't be fetched until the next day.
8. **Currency.** Show salaries in their own currency. The minimum-salary filter skips ads that aren't in
   euros, and the card says so. No currency conversion.
9. **Contract words.** "Full-time" maps to CDI and "Contract" or "Contractor" to freelance. Also show the
   ad's own wording: a contractor job with a foreign company usually means working as an auto-entrepreneur.
10. **Other languages.** Many EU remote ads ask for German, Dutch or Nordic languages. The match already
    finds these. Add an option to drop ads that ask for a language not on the CV.
11. **The boards' terms.** Check each board's rate limits and credit rules before writing its reader. For
    example, Remotive asks to be read only a few times a day and linked back to.

### Risks and loose ends

12. **Applying in English.** Kept remote ads lead to English CVs and cover letters. Test the tailoring on
    the first one.
13. **How many ads come in** isn't known until the plugin runs. Do a dry run on the Pi before turning it on:
    `.venv/bin/python -m jobhub jobs --since <date> --user partner`.
14. **Docs to update:**
    - `job-scraper/docs/SEARCHES.md`
    - `job-scraper/docs/OPERATIONS.md`
    - `job-scraper/config.example.toml`
    - `job-scraper/install.sh` (it sets up the second timer)
    - `job-search/collector/README.md`
    - `job-search/docs/SDS.md`
15. **Your own feed.** Remote automation jobs are rare. Your Remote tab stays hidden until you add a remote
    title group.

## Board candidates

These haven't been checked yet: the first build step tests each feed and reads each board's terms.

| Board | Why |
|---|---|
| Jobicy | Free feed that can be limited to UK, Europe or EMEA and filtered by field |
| Himalayas | Free feed listing the countries each job accepts |
| Remotive | Free feed with a "where you can apply from" field |
| Arbeitnow | European jobs with a remote flag (later) |
| We Work Remotely, RemoteOK | Feeds per category; they ask to be credited (later) |

Also: in `careers.py`, accept remote jobs whose location says UK, EU or a European country, not only
France, Europe or EMEA.

Proposed in a forked session, not agreed yet: add Ashby as a hiring tool the Pi can read, and check
company names from the remote boards for an Ashby, Greenhouse or Lever feed, which would then be read daily.

## Build order

1. **Pi**
   - Check the boards' terms.
   - Write `remote.py` with the location rule.
   - Add the `feed` label to each ad.
   - Skip the title filter for remote ads.
   - Add the midday run.
   - Do a dry run.
2. **Sprout data**
   - Add the `feed` column (missing means French).
   - Add the feed setting to each title group.
   - Count only searches that use TheirStack credits toward the daily limit.
   - Add the which-tab-wins rule for duplicates.
   - Handle currency and contract words.
   - Split the AI check cap.
3. **Sprout screen**
   - The two tabs.
   - The header for each tab.
   - The region tags.
   - Hide the Remote tab when a person has no remote groups.
4. **Test and docs**
   - A full run for your partner.
   - A test of English tailoring.
   - The docs updates listed in gap 14.
