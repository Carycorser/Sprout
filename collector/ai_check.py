"""Second opinion on the keyword match, from the AI picked in Sprout's Settings (Claude Code or Codex).

The keyword matcher (match.py) is reliable on explicit wording but blind to context: a word may come from the
company description, the benefits, a negation, or mean something else. Here the AI gets each ad with the
matcher's skills and, for each one, keeps it ("required" / "plus") or drops it, quoting the ad; it may also add
skills from the list that the keywords missed. Sprout checks every quote is really in the ad and every skill is
on the list, stores the result per ad (table ai_checks in jobs.db), and merges it into the match.
Years, degree and languages stay as the matcher reads them.

This file only builds prompts, reads answers and merges them: server.py runs the AI in the background.
"""
import hashlib
import json
import re
from datetime import datetime

import match

PROMPT_VERSION = "1"
BATCH = 15             # ads per AI call
DAILY_CAP = 150        # ads checked per day at most, to spare the AI subscription's allowance
MAX_TRIES = 2          # an ad the AI keeps leaving out is given up on (it stays a keyword match)

SCHEMA = """CREATE TABLE IF NOT EXISTS ai_checks (
    id TEXT PRIMARY KEY, stamp TEXT, result TEXT, tries INTEGER NOT NULL DEFAULT 0, at TEXT)"""


def ensure_table(db):
    db.execute(SCHEMA)


def skills_text():
    return match.skills_path().read_text(encoding="utf-8")


def stamp(title, description, skills=None):
    """Changes when the ad, the skill list or the prompt changes: then the stored check is redone."""
    h = hashlib.sha1()
    for part in (PROMPT_VERSION, skills if skills is not None else skills_text(), title or "", description or ""):
        h.update(part.encode("utf-8") + b"\0")
    return h.hexdigest()[:16]


def norm(text):
    return re.sub(r"\s+", " ", match.fold(text or "")).strip()


def candidates(m, names):
    """The matcher's skills for one ad: {name: 'required' | 'plus'}. Years, degree and languages are left out."""
    out = {x: "required" for x in m["met"] + m["missing"] if x in names}
    for x in m["check"]:
        if x.endswith(" (a plus)") and x[:-9] in names:
            out.setdefault(x[:-9], "plus")
    return out


def build_prompt(jobs, skills):
    """jobs: [{"id", "title", "description", "candidates": {name: level}}]. skills: the skills file's list."""
    skill_list = "\n".join(f"- {s['name']}  [{s['group']}]" for s in skills)
    ads = "\n".join(
        f"=== AD id={j['id']}\nTITLE: {j['title']}\nCANDIDATES:\n"
        + ("\n".join(f"- {n} | {lvl}" for n, lvl in j["candidates"].items()) or "(none)")
        + f"\nAD TEXT:\n{match.unescape_breaks(j['description'])}\n" for j in jobs)
    return f"""You check job ads for a job-search app. Nobody can answer questions: don't ask any, don't use tools.
Reply with one JSON array only (one object per ad, in the order given), no other text.

A fast keyword matcher has already scanned each ad. Its CANDIDATES list shows the skills it found, each marked
"required" or "plus". Keywords are reliable for explicit wording but blind to context: a word may come from the
company description, the benefits, the recruitment process, a negation, or mean something else.

For each ad, return:
{{"id": "<ad id>",
  "candidates": [{{"skill": "<candidate name, unchanged>", "verdict": "required" | "plus" | "drop",
                   "quote": "<exact words from the ad that justify required/plus, 4-25 words; for drop, the misleading words>",
                   "why": "<only for drop or a changed level: max 12 words>"}}],
  "added": [{{"skill": "<exact name from the skill list>", "level": "required" | "plus", "quote": "<exact words from the ad>"}}]}}

Verdicts:
- Give a verdict for EVERY candidate. Keep it ("required"/"plus") when the ad really asks for it or the job really
  involves it, even if worded differently. A skill named in the job title is required.
- "drop" only when the ad does not ask it of the candidate: it comes from the company/clients description, benefits,
  salary, recruitment process, a negation ("vous ne gérez pas de portefeuille"), or a different meaning of the word
  ("renouvellement de chambres" is not contract renewals, "salaire à négocier" is not negotiation). When unsure, keep it.
- "plus" = the ad says it is a plus / ideally / appreciated / an asset / souhaité / idéalement / un atout, or it sits
  under a "nice to have" style heading. "Idéalement X" only makes X a plus, not the rest of the sentence.
  Change a candidate's level only when the ad's wording says so.
- "added": skills from the list that the ad clearly asks of the candidate or the job clearly involves, and that
  are not among the candidates. Only clear cases, each with a quote. Never for the company's own description.
- Quotes must be copied exactly from the ad text (same words, same accents), so the app can find them.

Skill list:
{skill_list}

{ads}"""


def parse_answer(text):
    """The JSON array in the AI's reply (it may wrap it in a code fence or a sentence), or None."""
    text = text or ""
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return [a for a in data if isinstance(a, dict) and a.get("id")] if isinstance(data, list) else None


def _quoted(quote, ad):
    q = norm(str(quote or "").strip(" .…\"'«»"))
    return len(q) >= 3 and q in ad


def validate(answer, title, description, cands, names):
    """Keep only what can be checked: verdicts on real candidates and added skills from the list, each with a
    quote that is really in the ad. Anything else is dropped, so that skill stays as the keywords found it."""
    ad = norm(f"{title or ''}\n{match.unescape_breaks(description)}")
    verdicts, added = {}, {}
    for c in answer.get("candidates") or []:
        if not isinstance(c, dict):
            continue
        name, v = c.get("skill"), c.get("verdict")
        if name in cands and v in ("required", "plus", "drop") and _quoted(c.get("quote"), ad):
            verdicts[name] = {"v": v, "q": str(c["quote"]).strip(), "why": str(c.get("why") or "").strip()[:120]}
    for c in answer.get("added") or []:
        if not isinstance(c, dict):
            continue
        name, lvl = c.get("skill"), c.get("level")
        if name in names and name not in cands and lvl in ("required", "plus") and _quoted(c.get("quote"), ad):
            added[name] = {"level": lvl, "q": str(c["quote"]).strip()}
    return {"verdicts": verdicts, "added": added, "at": datetime.now().isoformat(timespec="seconds")}


def apply(m, result, have):
    """Merge a stored check into a keyword match result (a fresh copy from Matcher.match). have: {skill: bool}.
    Adds 'ai': True, 'evidence' ({skill: quote}) and 'dropped' ([{skill, why, quote}])."""
    names = set(have)
    verdicts, added = result.get("verdicts", {}), result.get("added", {})
    evidence, dropped = {}, []
    met, missing, check = [], [], []

    def place(name, level):
        if have[name]:
            met.append(name)
        elif level == "plus":
            check.append(f"{name} (a plus)")
        else:
            missing.append(name)

    cands = candidates(m, names)
    for name, level in cands.items():
        v = verdicts.get(name)
        if v and v["v"] == "drop":
            dropped.append({"skill": name, "why": v["why"], "quote": v["q"]})
            continue
        if v:
            level = v["v"]
            evidence[name] = v["q"]
        place(name, level)
    for name, a in added.items():
        if name in have and name not in cands:
            place(name, a["level"])
            evidence[name] = a["q"]
    # years, degree, languages and the "worth knowing" checks stay as the matcher found them
    met += [x for x in m["met"] if x not in names]
    missing += [x for x in m["missing"] if x not in names]
    check += [x for x in m["check"] if not (x.endswith(" (a plus)") and x[:-9] in names)]
    total = len(met) + len(missing)
    m.update(met=met, missing=missing, check=check, evidence=evidence, dropped=dropped, ai=True,
             fit=round(100 * len(met) / total) if total >= match.MIN_ITEMS else None)
    return m
