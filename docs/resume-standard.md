# Resume standard

The checklist the AI uses to review every tailored resume and cover letter (step 5 of `AGENTS.md`),
and to check the exported PDF (step 6). It ships with Sprout, so it holds general best practice only.
The user's own rules live in `my-data/learnings.md` and win over this file when they disagree.

Each check is **pass**, **fix** (the AI corrected it) or **suggest** (needs the user's decision).
Mechanical problems are fixed straight away; anything that changes what a claim says is only suggested.

## 1. Truth (hard rule, never traded for a better score)
- Every claim can be traced back to `my-data/master-resume.md`. Rewording is fine; new facts are not.
- No figure marked `[verify]` in the master.
- Titles, employers and dates match the master exactly (a job title may only be reworded if the master
  gives that wording too).

## 2. Fit to the ad
- The ad's **job title** (or its closest true equivalent) appears in the headline under the name.
- **Keyword coverage:** at least 7 of the ad's top 10 keywords appear, in the ad's own wording where
  true (e.g. "onboarding" if the ad says onboarding, not "intégration"). Missing ones that are true go
  in as suggestions; missing ones that aren't true stay in Gaps.
- **Must-haves first:** each must-have skill the user has shows up in Profile, Key skills or the first
  bullet of a role, not only deep in Experience.
- **Most relevant first:** the bullets of each role are ordered by relevance to this ad.
- The Profile answers "why this person for this job" in its first sentence.

## 2b. Profile (`my-data/profile-guide.md`)
- Follows the guide's length, structure and tone, and stresses what it lists for the role type closest to the ad.
- Reads like its Good examples and not like its Not like this ones (tone, rhythm, structure; facts still come
  only from the master).
- None of its banned words or phrases.
- Without a guide, the defaults here apply: 3-4 sentences, first sentence = title + years + field, one achievement
  with a number, present tense, no "I", no statement of what you're looking for.

## 3. Bullets
- Start with a strong action verb, not a noun ("Pilotage de…", "Gestion de…") or "Responsable de",
  "Chargée de", "Helped with", "Worked on".
- **Tense follows the role:** the current role in the present (FR: "Pilote", "Accompagne", "Développe";
  EN: "Lead", "Manage"), past roles in the past (FR: "Piloté", "Accompagné", "Développé"; EN: "Led", "Managed").
  The Profile and Key skills describe you now, so they use the present too.
- Show a result or scale, with a number whenever the master has one (accounts, %, volume, time).
- One idea per bullet; no bullet repeats another one's point.
- No filler words: "dynamique", "passionnée", "motivated", "various", "etc.".

## 4. Consistency and language
- One language throughout, the ad's language. French ads: French conventions (space before `:` `;`
  `?` `!`, "oct. 2026", lower-case months), no English word where a common French one exists, except
  established job terms (Customer Success, onboarding, churn, SaaS).
- Past job titles are translated too, to the natural equivalent with the same role and seniority
  ("Chargée de clientèle senior" -> "Senior Account Manager" for an English ad, and back for a French one).
  Proper names stay as they are: employers, schools, products, tools.
- The exported PDF is in the same language, the template's section headings included. `Fixed` boxes
  (e.g. Education) are the exception: they stay as they are in every language.
- Same tense in every bullet of a role (see Bullets: present for the current role, past for past ones).
- Same date format, same separators and same capitalisation on every line of the same kind.
- No spelling or grammar mistakes; names of tools spelled the vendor's way (HubSpot, not Hubspot).

## 5. Fit the boxes (`my-data/canva-layout.md`)
- Count every box against its limit: nothing over it (Canva would hide or squash the text) and
  nothing far under it (empty space shows). Aim for 85-100% of each limit.
- Bullet counts exactly as the layout says.
- Plain text only: no `- `, `• ` or `**` in the box text.
- Boxes marked `Fixed` in the layout (e.g. Education) stay in the template, the same for every job. They are not
  in `resume.md` and are not reviewed, except for a real typo.

## 6. Cover letter
- Names the company and the role, and the hiring manager if the ad gives one.
- Three big paragraphs, **me / you / us**:
  1. **Me:** who I am and what I bring, tied to the ad's main needs.
  2. **You:** the company: what they do, their product, clients, values or challenges (from the ad or the
     company site), and why that draws me. Specific to them, not a generic line.
  3. **Us:** what we can do together: how my work would help their team and clients, and how we would
     work as a team.
- Fits the Body box, one page.

## 7. Exported PDF and ATS (checked with `scripts/ats_check.py`)
An ATS (applicant tracking system) reads the PDF's text layer, not the picture. What it gets is what
the recruiter's search sees.
- **Text layer exists:** the text can be extracted (not an image, not outlined text).
- **Nothing lost:** every line of `resume.md` is in the PDF. A line that is missing or cut off means a
  Canva box overflowed, was edited by hand, or was not pasted.
- **Clean characters:** no `�`, `(cid:…)`, private-use glyphs or broken ligatures (ﬁ, ﬂ). These come
  from fonts and make keywords unsearchable.
- **Reading order:** boxes come out whole, one after another. Two-column layouts can come out
  interleaved (a line of Skills in the middle of an Experience bullet); if they do, suggest moving or
  merging boxes in the template.
- **Contact readable:** email, phone and LinkedIn are found as text, near the top.
- **Section headings as text:** Profil / Expérience / Formation / Compétences (or the English ones)
  are real text, so the ATS can split the sections.
- **Keywords present in the extracted text,** not only in `resume.md`.
- **File:** 1 page (2 at most), under 2 MB, named like `Firstname-Lastname-CV-Company.pdf` when sent.

## Scoring
`review.md` gives one line per section above (pass / fix / suggest, with a short reason) and an
overall verdict: **Ready**, **Ready after suggestions**, or **Needs work**. A failed Truth check is
always **Needs work**.
