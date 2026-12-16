# Plan: sharing Sprout with friends (and maybe selling it later)

Status: **Draft spec, waiting for OK** · Started 2026-12-16
Process step: Ideate done → **Define** (this doc) → Design → Build → Test

People who have seen Sprout want to use it too. This doc records the options we looked at, what we
decided, and the spec for the first version: **"Sprout for friends"**, an easy install with all of
today's features.

---

## 1. Options we looked at

| Option | Features | Setup for the user | Who pays the AI | Verdict |
|---|---|---|---|---|
| **A. Hosted web app, AI included** (Claude API / Managed Agents) | all | easiest (a link + a login) | us, about €5–10/user/month, billed on to them | Later, only if there is clear demand |
| **B. Hosted web app + their own API key (BYOK)** | all | hard: job seekers don't have API keys | them | Only as an option for power users |
| **C. Hosted web app + their Claude/ChatGPT subscription** | - | - | - | **Not allowed**: Anthropic doesn't let third-party products use claude.ai login or subscription limits without approval |
| **D. Claude artifact app** (runs inside Claude, uses their plan) | loses most of them: no file agent, background runs, Canva build, ATS script, TheirStack search | easy | them | Too limited for now |
| **E. Local app (today) + easy installer + setup wizard** | all | one installer + a wizard | them (their own Claude Code or Codex sign-in) | **Chosen** |

Trade-off: no option has all three of full features, easy setup and the user's own AI plan.
```
                   Full features   Easy setup   User's own AI plan
Local app (today)       ✓              ✗              ✓
Hosted (API)            ✓              ✓              ✗
Artifact                ✗              ✓              ✓
```
Option E fixes the "easy setup" gap of the local app. Nothing built for E is wasted if we go hosted (A) later.

### Cost reference for option A (hosted, AI included)
Rough estimates (Dec 2026 API prices), to be measured on real runs before any pricing decision.

| | Opus 5.5 | Sonnet 5.5 | Haiku 5.5 |
|---|---|---|---|
| API price per 1M tokens (in / out) | $4 / $20 | $2 / $10 | $0.10 / $0.50 |
| Tailor + review run (~200k in, mostly cached; ~15k out) | ~$0.50 | ~$0.25 | ~$0.02 (quality risk) |
| PDF review / interview prep | ~$0.30 | ~$0.15 | |

- An active user does about 20 jobs, 5 reviews and 2 preps a month: **~$6 on Sonnet, ~$12 on Opus**.
- Fixed costs: an EU server, a database, login and email come to €30–60/month at small scale.
- Break-even at about €12/user/month is around 10 paying users. Unknowns: TheirStack's resale terms,
  heavy users (cap runs per plan), support time, GDPR work.

---

## 2. What a friend has to do today

1. Download the zip from GitHub
2. Install Python and tick "Add to PATH" ⚠
3. Run `install-sprout.bat` and click past SmartScreen ⚠
4. Install the Chrome app
5. Install Codex or Claude Code and sign in ⚠
6. Say "set me up" in a separate AI chat
7. Screenshot the Canva designs for the AI
8. Get a TheirStack key, plus an optional Techmap key with a card check ⚠
9. The Pi source needs a key and a search set up by hand on the Pi

That's about 30 minutes, with four places a non-technical person gets stuck.

---

## 3. Spec card: "Sprout for friends" (phase 1)

**Goal:** a non-technical friend goes from download to their first tailored CV in about 10 minutes, on
their own AI plan, with every Sprout feature.

**What it does**
- **One installer** (`SproutSetup.exe`): installs Sprout with its own Python (no PATH step), adds the
  startup shortcut and a Start menu/desktop icon, and opens Sprout. Updates keep using the existing
  Update button.
- **Welcome wizard** in Sprout on first run (and from Settings later):
  1. **Connect your AI.** Detects Codex or Claude Code, with an install link and a sign-in button for
     each and a test run. Recommended: ChatGPT (Codex) first, Claude Code second *(open question Q2)*.
  2. **Your CV.** Paste text or drop the LinkedIn PDF. A background AI run drafts
     `master-resume.md`, then shows its gap questions as a form in Sprout; answers go into a second
     run *(open question Q3)*.
  3. **Your Canva.** Drop two screenshots (CV, cover letter). An AI run writes `canva-layout.md`. Can
     be skipped and done later.
  4. **Job search.** Job titles, towns and radius, plus the Sprout feed key (from Cary). TheirStack
     and Techmap stay optional under "Add more sources".
  5. Done. The garden starts.
- **The Pi learns each friend's search by itself** (decided 2026-12-16):
  ```
  Sprout (friend's PC)                       Pi (jobhub)
  Criteria saved ──POST /searches──────────► stores their titles/towns/radius
    (their key)                              merges overlapping searches
                                             limits: e.g. 3 searches per person
  Search now ─────GET /jobs?since=…────────► returns ads matching their searches
  ```
  - New jobhub endpoint to register, update or delete a person's searches. Keyed by their
    `PI_JOBS_KEY`, validated, with per-person limits.
  - The scraper runs the union of all searches once a day. Overlapping searches are scraped once.
  - `GET /jobs` returns only ads that match that person's searches.
  - Sprout sends the Criteria to the Pi whenever they're saved, if the Pi source is on.
- **Fresh installs start empty.** No "clear the previous person's data" step. The README and
  AGENTS.md "set me up" are rewritten around the wizard.

**What it looks like:** a full-screen card flow in Sprout's style, with one step per screen, a
progress row and "Skip for now" on optional steps. A mock-up comes first (Design step).

**Out of scope for phase 1**
- Mac/Linux *(open question Q1)*
- Code signing. SmartScreen will show "More info → Run anyway"; that's fine for friends
  (a certificate costs about €100–400 a year)
- Hosted version, payments, accounts
- Replacing Pi scraping with the official France Travail API (needed before selling, see section 4)

**Done when**
- [ ] On a clean Windows PC (no Python), `SproutSetup.exe` installs and opens Sprout with no terminal step
- [ ] The wizard detects a signed-in Codex and a signed-in Claude Code, and says clearly what to do
      when neither is installed or signed in
- [ ] Pasted CV text / LinkedIn PDF → `master-resume.md` with the required sections (`## Languages`,
      `- Relevant experience: N years`), and gap questions answered in the form are merged
- [ ] Canva screenshots → `canva-layout.md` in the shape Sprout reads
- [ ] Saving Criteria registers the search on the Pi. The next Pi run fetches it, and
      Search now returns those ads for that person only
- [ ] Pi limits work: too many searches or a bad key get a clear error in Sprout, not a crash
- [ ] Two people with different fields each get only their own ads from the Pi
- [ ] Update button still works on an installed copy; `my-data/` is never touched
- [ ] A friend (not us) gets from download to a first "Begin with AI" result unaided

---

## 4. Before selling (not phase 1)

- **Job data:** replace scraping (France Travail, Meteojob) with France Travail's official job-offers
  API, and check TheirStack's terms for resale. Move jobhub from the Pi to a small cloud server
  (€5–10/month) for reliability.
- **Windows trust:** get a code-signing certificate.
- **Payments:** a licence or subscription (e.g. via Stripe or Lemon Squeezy), and a privacy policy.
- **Hosted option (A):** only if demand is clear. Claude Managed Agents can run the AGENTS.md workflow
  with a file workspace per job. Measure the real cost per run first (`claude -p --output-format json`
  reports it).
- **"Bring your ChatGPT":** most people already pay for ChatGPT Plus, so lead with Codex in
  marketing.

---

## 5. Open questions

| # | Question | Recommendation |
|---|---|---|
| Q1 | Are all users on Windows, or are there Macs? | Windows only for phase 1 |
| Q2 | Which AI does the wizard lead with? | ChatGPT (Codex) first, Claude Code second |
| Q3 | CV interview: a form in Sprout, or a chat in Codex/Claude? | Form in Sprout, so nobody leaves the app |
| Q4 | Access to jobhub's code for the build (SSH to the Pi, or a clone on this PC)? | Clone it next to Sprout |

---

## 6. Decisions log

- 2026-12-16 · Go with a local app + installer + wizard (option E), not hosted or an artifact. Why: it
  keeps every feature and the user's own AI plan, and it's the cheapest to run.
- 2026-12-16 · Hosted products can't use people's Claude subscriptions (Anthropic's terms). Why: it
  rules out option C.
- 2026-12-16 · The Pi registers each friend's search automatically (no hand edits to `config.toml`).
- 2026-12-16 · Official France Travail API and code signing wait until before selling.
