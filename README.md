# Your job application helper

This folder helps you apply for jobs faster, with a CV and cover letter tailored to every job.

It has three parts:

1. **Your master resume** (`my-data/master-resume.md`). One long document with *everything* you've
   ever done. You only write it once. The AI picks the best bits for each job.
2. **The AI (ChatGPT Codex).** You give it job postings. It writes a tailored CV and cover
   letter for each one, tells you how good a match you are, and tracks everything.
3. **Sprout**, a little app on your computer. You save job postings there, see what's coming
   up next, click buttons when you apply, hear back or get an interview, and read or edit your
   master resume. Every application you send helps a little flower grow. When it's in full bloom,
   a new seed is planted next to it, until you have a whole garden.

---

## Part 1: Setting up (once, about 30 minutes)

### Step 1. Put the folder somewhere safe
Copy this whole `job-search` folder somewhere easy to find, for example `Documents`.

### Step 2. Install Python (Sprout needs it)
Sprout runs on your own computer, so your CV and job files never leave it. A small helper
program does the reading and writing of your files, and that helper needs Python.
1. Go to **python.org/downloads** and click the big yellow download button.
2. Run the installer. **On the first screen, tick "Add python.exe to PATH"** before clicking
   Install. This part matters.
3. That's it. You never need to open Python yourself.

### Step 3. Install Sprout as an app
1. In the `job-search` folder, double-click **`install-sprout.bat`**. A window shows a few
   green "[ok]" lines, then Chrome opens Sprout. (If Windows asks whether to run it, click
   **More info** then **Run anyway**.) You can close that window afterwards.
2. In Chrome, click the small **Install** icon at the right end of the address bar (a screen
   with a down-arrow). If you can't see it: three-dot menu, then **Cast, save and share**,
   then **Install page as app**.
3. Sprout now has its own icon in your Start menu, and you can pin it to the taskbar
   (right-click the icon, **Pin to taskbar**).

From now on Sprout's helper starts by itself, silently, whenever you log in. You just click
the icon.

### Step 4. Open the folder in Codex
1. Open Codex and sign in with your ChatGPT account. You can use the Codex app, the Codex
   extension in VS Code, or Codex in a terminal. They all work the same way here.
2. Open (or point it at) your `job-search` folder. Codex automatically reads the `AGENTS.md`
   file in it, which teaches it the whole system. You don't need to read that file.

### Step 5. Say "set me up"
Type **set me up** to Codex. It will:
- clear out Cary's information (his resume, his jobs, his tracker)
- ask you to paste your current CV (or a screenshot of it), your LinkedIn, or old cover letters
- ask you some questions to fill the gaps: achievements, numbers, tools, languages, and
  little stories you could tell in a cover letter

Answer in your own words, even messy notes are fine. The more you tell it, the better your
applications will be. Anything it guessed is marked `[verify]`, so check those.

### Step 6. Show it your Canva designs
In Canva, have one CV design and one cover letter design that you like. These are your
**templates**. Take a screenshot of each and give them to Codex. It writes down which text
boxes there are and how much text fits in each, so everything it writes later will fit.

### Step 7. Connect the job search (free keys)
Sprout's **Search** tab finds new jobs for you from two services. Each needs its own free
key. Use **your own** keys, not Cary's: each free plan has a monthly allowance, and sharing
one would use up yours.

**TheirStack** (LinkedIn, Indeed, Welcome to the Jungle, HelloWork…): 350 free jobs a month.
1. Sign up free at **theirstack.com**, then go to **Settings → API key** and copy it.
2. In Sprout: **Settings → Job search (TheirStack)**, paste the key, click **Save key**.

**Techmap** (France Travail, LinkedIn, HelloWork, company websites): optional, adds about
half as many jobs again, many you won't find elsewhere.
1. Sign up free at **rapidapi.com**. Search for **Daily International Job Postings**, open
   **Pricing** and subscribe to the free **Basic** plan. You may see a $0.50 card check on
   your bank account; it's a temporary hold that disappears after a few days, not a charge.
2. On that page, open **Endpoints** and copy your **X-RapidAPI-Key**.
3. In Sprout: **Settings → Job search (Techmap)**, paste the key, click **Save key**.

The free plan has 100 searches a month and charges for extra ones, so Sprout stops itself at
90. The bar on the Search tab shows how many you have left. The first few searches catch up
on the last week of jobs, then each search brings only new ones. A job found by both
services shows only once.

**Optional: remote jobs (UK and Europe).** If your Pi collects remote jobs, open **Search → Criteria**,
add a group of job titles (in English, e.g. "customer success", "account manager") and set it to
**Remote**. A **Remote** tab then appears next to **French** on the Search page, with remote jobs
open to someone living in France. They come free from your Pi; no credits are used.

You're set up.

---

## Part 2: Applying for jobs (every time)

### 1. Open Sprout
Click the **Sprout** icon (Start menu or taskbar). That's it.

*On a Mac:* the installer is Windows-only. Open Terminal in this folder, type
`python3 server.py`, and keep that window open. Then go to http://127.0.0.1:8765 in Chrome
(you can still install it from the address bar).

### 2. Save jobs you like in the Inbox
In the **Inbox** tab, paste each job you're interested in:
- **Company and role** (optional)
- **Job posting link** (optional)
- **Company website** (optional, but it helps the AI write a more personal cover letter)
- **Posting text**: copy the whole job description from the website and paste it here.
  This is the important part. Many job sites block the AI from reading links, so always paste
  the text.

Add as many as you like. You can do this over a few days.

### 3. Ask Codex to do the work
Tell Codex: **process the inbox**

For every job it will:
- write a tailored CV and cover letter
- give the job a **fit score from 1 to 5**
- list the **gaps** (things the job asks for that you don't have, so you're not caught out
  in an interview)
- write 2 or 3 **talking points** for an interview
- add the job to your tracker as "To Apply"

At the end you get a table with the best matches first.

Only want to do one job? Paste it straight into Codex and say "tailor my CV for this".

Prefer to start one job yourself? Click **Begin** on its inbox card. Sprout moves it to your
Tracker, makes its folder and opens the job popup with empty boxes. Fill them yourself, or ask
Codex to tailor it: it writes straight into those boxes.

Or click **Begin with AI**: the same, but Sprout asks the AI to tailor it in the background. A
"Tailoring" pill shows in the Tracker, and after a few minutes the boxes fill in by themselves.
Pick Claude Code or Codex in **Settings > AI assistant** (click **Test** to check it works). The AI's
command-line tool must be installed and signed in once on this computer.

### 4. Check the text, then put it into Canva
In the **Tracker**, click the job. A big popup shows your tailored CV and cover letter, one card
per Canva box, with a counter that turns red when the text is too long for that box. Change
anything you like (it saves by itself), then click **Copy** on a card and paste it into the same
box in Canva. The AI only touches Canva if you ask it to ("build Acme in Canva").

Each job gets its own folder in `my-data/jobs/`, for example
`my-data/jobs/2026-12-02-acme-marketing-assistant/`. Inside:
- `resume.md`: your CV text, laid out box by box in the same order as your Canva template
- `cover-letter.md`: your cover letter
- `notes.md`: fit score, gaps and interview talking points
- `posting.md`: the original job ad, so you still have it after the advert is taken down

In Canva, **make a copy** of your CV template (never edit the original), name it after the
job, and paste each section into its box. Same for the cover letter. Download as PDF and send.

### 5. Click "Applied" in Sprout
In the job popup (or the **Tracker** tab), click **Applied**. Sprout writes down today's date and
reminds you to follow up in a week. A flower grows in this week's garden.

---

## The Sprout buttons

| Button | Use it when | What Sprout does |
|---|---|---|
| **Applied** | You've sent the application | Records the date, follow-up reminder in 7 days |
| **Followed up** | You've sent a polite "just checking in" email | Next reminder in 7 more days |
| **Heard back** | They replied | Reminder to check in after 5 days |
| **Interview** | You got an interview | Asks the date, reminds you to send a thank-you the day after |
| **Thank-you sent** | You sent the thank-you note | Next reminder in 7 days |
| **Offer** | They offered you the job! | Celebrates with you |
| **Rejected** | They said no | Closes it with a kind word |
| **No reply** | About 3 weeks of silence | Marks it as ghosted so you can let it go |
| **Reopen** | A closed job comes back to life | Puts it back in play |
| ✏️ pencil | Anything else | Edit every detail (contact person, salary, notes...) |

The **Home** tab shows:
- **Your garden**: every application you send (anything with an "applied" date) helps your
  flower grow: seed, sprout, bud, bloom. After 10 applications it's in full bloom (with a
  little face), and a new seed is planted nearby. Seven kinds take turns, 80 flowers in all.
- what needs doing today (follow-ups, thank-you notes, interviews, people to write back to)
- your weekly goal (change it with the − and + buttons), this week's flower garden, and a tip
  of the day.

## People: who to contact about a job
A short, specific note to the right person often does more than the application itself. Click
**People** on a Search card (or open the **People** tab in a tracker job):
- **Hiring team**: for many LinkedIn ads, the people who posted the job (the number on the button).
- **Find more**: ready-made LinkedIn searches (recruiters, the team, possible managers, alumni of
  your schools) that open in your browser. Add anyone you'd like to write to.
- **Your note**: a starting point in the ad's language. Replace the [brackets], or click **Write with
  Claude Code** for a note built from the ad and your CV (only true facts, 300 characters max for a
  connection note). Copy it, send it on LinkedIn yourself, then click **Sent**.
- Sprout reminds you on Home after 5 days, and again when someone accepts (time to send your message).

Sprout never logs into LinkedIn or sends anything for you: LinkedIn bans accounts that automate it.

## The My CV tab

This shows your master resume, section by section (Contact, Experience, Skills...). Use the
list on the left to jump to a section.

- Click **Edit** on a section to change it, then **Save**. Use "- " at the start of a line
  for a bullet point, "### " for a sub-heading, and put **double stars** around words to make
  them bold. A reminder is shown under the box.
- **Add a section** at the bottom for anything new (volunteering, awards, publications...).
- Anything marked **verify** is something the AI wasn't sure about. Check it and fix it.

Whatever you save here is used for every future application. You can also just tell Codex
things like "add to my master resume: I speak Spanish", whichever is easier.

---

## Talking to Codex

Just talk normally. Some useful things to say:

- **process the inbox**: tailor every job you saved
- **tailor my CV for this** + paste a job: do just one job
- **I applied to Acme today** / **Acme rejected me** / **I have an interview with Acme on Friday**:
  updates the tracker (same as the Sprout buttons)
- **add to my master resume: I also speak Spanish** / **I led a team of 4 at my last job**:
  adds new facts about you
- **make the cover letters shorter** / **never mention my hobbies**: changes how it writes

### It learns from you
When you ask for a change, Codex **remembers it for every future application** (it saves it
in `my-data/learnings.md`). If you only want it for one job, say so: **just this once**.

### It never makes things up
It only uses what's in your master resume. If a job wants something you don't have, it puts
it under "Gaps" instead of pretending. If you *do* have that skill and just forgot to mention
it, tell Codex and it will add it to your master resume.

---

## What's in this folder

| File | What it is | Do you touch it? |
|---|---|---|
| `README.md` | This guide | Read it |
| `install-sprout.bat` | Sets Sprout up as an app that starts by itself | Double-click once |
| `start-sprout.bat` | Starts Sprout by hand, if it ever isn't running | Only if needed |
| `uninstall-sprout.bat` | Stops Sprout starting by itself (keeps all your files) | Only if you want to |
| `my-data/master-resume.md` | Everything about you | Through the My CV tab or Codex |
| `my-data/inbox.md` | Jobs waiting to be done | Through Sprout |
| `my-data/applications.csv` | Your tracker (opens in Excel too) | Through Sprout |
| `my-data/jobs/` | One folder per job with the CV, letter and notes | Copy text from here |
| `my-data/learnings.md` | Rules Codex learned from your feedback | No, Codex updates it |
| `my-data/canva-layout.md` | Description of your Canva boxes | No, Codex updates it |
| `my-data/` | **All your own files** (the ones above, plus your settings, LinkedIn PDF and saved searches). Copy this folder to keep everything | Back it up if you like |

To move to a new computer (or try someone else's data), use **Settings > Move your data**:
**Export my data** saves everything as one zip (without your API keys), and **Import data…** on the
other computer loads it. Import replaces what's there, but backs it up first.
| `AGENTS.md` | Instructions for the AI | No |
| `server.py`, `ui/`, `collector/`, `scripts/`, `docs/` | Sprout's code | No |

---

## If something goes wrong

- **Sprout says "Sprout's helper isn't running"**: double-click `start-sprout.bat`, then
  reopen Sprout. If it keeps happening after restarts, run `install-sprout.bat` again.
- **The installer says Python is not installed**: Python isn't installed, or "Add to PATH"
  wasn't ticked. Run the Python installer again, tick it, then run `install-sprout.bat` again.
- **No Install icon in Chrome**: make sure the address is exactly http://127.0.0.1:8765, or use
  the three-dot menu, then **Cast, save and share**, then **Install page as app**.
- **You moved the job-search folder**: run `install-sprout.bat` again so it knows the new place.
- **Sprout looks plain with no icons**: you're offline. Everything still works.
- **Codex couldn't read a job link**: paste the job description text instead.
- **The text is too long for a Canva box**: tell Codex "the skills section was too long for
  the box". It'll shorten it and remember for next time.

Your CV and job files are personal. Don't upload this folder anywhere public.

Good luck! 🌷
