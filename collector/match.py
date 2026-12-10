"""Compare a job ad with the master resume: which skills and requirements you meet, which you miss.

Free and offline (no AI): skills come from skills.json, and you "have" a skill when one of its
aliases appears in master-resume.md. Re-read automatically when either file changes.
"""
import json
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS_PATH = HERE / "skills.json"


def fold(text):
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return text.replace("’", "'")


def _pattern(alias):
    cs = alias.startswith("=")  # case-sensitive, e.g. =MES
    a = alias[1:] if cs else fold(alias)
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(a) + r"(?![A-Za-z0-9])"), cs


class Matcher:
    def __init__(self, profile):
        self.profile = profile or {}
        self.resume_path = (HERE / self.profile.get("resume", "../master-resume.md")).resolve()
        self._stamp = None

    def _load(self):
        stamp = (SKILLS_PATH.stat().st_mtime,
                 self.resume_path.stat().st_mtime if self.resume_path.exists() else 0)
        if stamp == self._stamp:
            return
        self._stamp = stamp
        skills = json.loads(SKILLS_PATH.read_text(encoding="utf-8"))["skills"]
        resume = self.resume_path.read_text(encoding="utf-8") if self.resume_path.exists() else ""
        self.has_resume = bool(resume)
        self.cv_languages = cv_languages(resume)
        folded = fold(resume)
        self.skills = []
        for s in skills:
            pats = [_pattern(a) for a in s["aliases"]]
            have = any(rx.search(resume if cs else folded) for rx, cs in pats)
            self.skills.append({"name": s["name"], "group": s["group"], "pats": pats, "have": have})

    def languages_from_cv(self):
        """{'english': 'fluent (C1)', ...} as read from the CV's Languages section."""
        self._load()
        return {k: v["shown"] for k, v in self.cv_languages.items()}

    def match(self, title, description):
        """Return {'fit': 0-100 or None, 'met': [...], 'missing': [...], 'check': [...]}."""
        self._load()
        raw = f"{title or ''}\n{description or ''}"
        text = fold(raw)
        met, missing, check = [], [], []
        for s in self.skills:
            if any(rx.search(raw if cs else text) for rx, cs in s["pats"]):
                (met if s["have"] else missing).append(s["name"])

        # Years of experience
        years_have = self.profile.get("years_experience")
        m = re.search(r"(\d{1,2})\s*(?:a\s*\d{1,2}\s*)?\+?\s*ans?\s+(?:minimum\s+|au moins\s+)?(?:d'|d\s|de\s)?experiences?", text) \
            or re.search(r"(?:minimum|au moins)\s+(\d{1,2})\s*ans", text) \
            or re.search(r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?years?(?:'| of)?\s+(?:of\s+)?(?:relevant\s+|professional\s+)?experience", text)
        if m and years_have is not None:
            need = int(m.group(1))
            if 0 < need <= 30:
                (met if years_have >= need else missing).append(f"{need}+ yrs experience (you: {years_have})")

        # Degree level
        level_have = self.profile.get("degree_level")  # 2 = Bac+2 / associate degree
        need = None
        bac = re.findall(r"bac\s*\+\s*(\d)", text)
        if bac:
            need = min(int(b) for b in bac)
        elif re.search(r"(diplome|ecole|formation)\s+d'ingenieur|engineering degree|master'?s degree|\bbac\s*\+\s*5", text):
            need = 5
        if need and level_have is not None:
            label = f"Bac+{need} degree (you: Bac+{level_have})"
            (met if level_have >= need else missing).append(label)

        # Languages asked in the ad, compared with profile.languages ({"english": "fluent", ...})
        # her languages: the CV's Languages section, else the list in Criteria (older setups)
        if self.cv_languages:
            langs = {k: v["level"] for k, v in self.cv_languages.items()}
            shown = {k: v["shown"] for k, v in self.cv_languages.items()}
        else:
            langs = {fold(k): fold(v) for k, v in self.profile.get("languages", {}).items()}
            shown = dict(langs)
        asked, levels = [], []
        for lang, words in LANGUAGES.items():
            rx = r"(?<![a-z])(" + "|".join(words) + r")(?![a-z])"
            hits = list(re.finditer(rx, text))
            if not hits:
                continue
            name = lang.capitalize()
            asked.append(name)
            level, optional = language_level(text, hits)
            levels.append({"lang": name, "level": level, "optional": optional, "you": shown.get(lang),
                           "you_fluent": langs.get(lang) in FLUENT_LEVELS})
            if lang not in langs:
                if optional:  # "a plus": worth knowing, not held against her
                    check.append(f"{name} (a plus)")
                else:
                    missing.append(name)
                continue
            met.append(f"{name} (you: {shown[lang]})")
            if level in HIGH_LEVELS and langs[lang] not in FLUENT_LEVELS:
                check.append(f"{level} {name} asked (you: {shown[lang]})")

        # Worth knowing, not scored
        if re.search(r"deplacements?\s+(frequents?|reguliers?|nationaux|internationaux|a l'etranger)|grands? deplacements|\d{2}\s*%\s*(de\s+)?deplacements?", text):
            check.append("Frequent travel")
        if re.search(r"permis\s+b|driving licen[cs]e", text):
            check.append("Driving licence")
        if re.search(r"astreintes?|on-call", text):
            check.append("On-call duty")

        total = len(met) + len(missing)
        fit = round(100 * len(met) / total) if total >= 3 else None
        return {"fit": fit, "met": met, "missing": missing, "check": check, "languages": asked,
                "language_levels": levels}


# Words that name each language, in French and English (accents removed).
LANGUAGES = {
    "french": ["francais", "french"],
    "english": ["anglais", "english"],
    "spanish": ["espagnol", "spanish", "castillan"],
    "german": ["allemand", "german"],
    "italian": ["italien", "italian"],
    "portuguese": ["portugais", "portuguese"],
    "dutch": ["neerlandais", "dutch", "flamand"],
    "arabic": ["arabe", "arabic"],
    "chinese": ["chinois", "mandarin", "chinese"],
    "japanese": ["japonais", "japanese"],
    "russian": ["russe", "russian"],
    "polish": ["polonais", "polish"],
}
FLUENT = r"courant|bilingue|natif|native|fluent|fluency|maternelle|parfait|excellent|c1|c2"
FLUENT_LEVELS = {"native", "fluent", "bilingual", "natif", "courant", "bilingue", "c1", "c2"}

# Level words near a language name (text is lower-case, accents removed). First match wins
# when two are equally close, so the more precise CEFR levels come first.
LEVELS = [
    (r"c2", "C2"), (r"c1", "C1"), (r"b2", "B2"), (r"b1", "B1"), (r"a2", "A2"), (r"a1", "A1"),
    (r"natif|native|maternelle|mother tongue", "Native"),
    (r"bilingue|bilingual", "Bilingual"),
    (r"courant|courante|fluent|fluency|parfaite? maitrise|maitrise parfaite|excellent", "Fluent"),
    (r"professionnel(?:le)?|professional|operationnel(?:le)?|operational|business|full working", "Professional"),
    (r"technique|technical", "Technical"),
    (r"intermediaire|intermediate|bon niveau|good command|conversationnel", "Intermediate"),
    (r"notions|basique|basic|scolaire|debutant|beginner|elementaire", "Basic"),
]
HIGH_LEVELS = {"C1", "C2", "Native", "Bilingual", "Fluent"}
OPTIONAL = r"un plus|apprecie|souhaite|souhaitable|atout|nice to have|is a plus|a plus|bonus|preferred|ideally|idealement"
ANY_LANGUAGE = r"(?<![a-z])(" + "|".join(w for ws in LANGUAGES.values() for w in ws) + r")(?![a-z])"


# Her own level, from a CV line like "English: fluent (C1, TOEIC 945)" or "Espagnol - B2".
CV_LEVELS = [(r"natif|native|maternelle|mother tongue", "native"), (r"bilingue|bilingual", "bilingual"),
             (r"courant|fluent|fluently", "fluent"), (r"professionnel|professional|operationnel|business|full working", "professional"),
             (r"intermediaire|intermediate|conversationnel|conversational", "intermediate"),
             (r"notions|basique|basic|scolaire|debutant|beginner|elementaire|elementary", "basic")]
CEFR_LEVELS = {"c2": "fluent", "c1": "fluent", "b2": "professional", "b1": "intermediate", "a2": "basic", "a1": "basic"}


def cv_languages(resume):
    """{'english': {'level': 'fluent', 'shown': 'fluent (C1)'}, ...} from the CV's '## Languages'
    (or '## Langues') section. Empty when there is no such section."""
    body, inside = [], False
    for line in resume.split("\n"):
        if line.startswith("## "):
            inside = bool(re.search(r"\b(languages?|langues?)\b", fold(line)))
        elif inside:
            body.append(line)
    out = {}
    for line in body:
        f = fold(line)
        for lang, words in LANGUAGES.items():
            m = re.search(r"(?<![a-z])(" + "|".join(words) + r")(?![a-z])", f)
            if not m or lang in out:
                continue
            rest = f[m.end():]
            word = next((label for rx, label in CV_LEVELS if re.search(r"(?<![a-z])(" + rx + r")(?![a-z])", rest)), None)
            cefr = re.search(r"(?<![a-z0-9])([abc][12])(?![0-9])", rest)
            level = word or (CEFR_LEVELS[cefr.group(1)] if cefr else "speaks")
            shown = level + (f", {cefr.group(1).upper()}" if cefr and word else "")
            out[lang] = {"level": level, "shown": shown if word or not cefr else cefr.group(1).upper()}
    return out


def language_level(text, hits):
    """(level, optional) for one language: the level word closest to any mention of it, within the
    same phrase. A list like "fluent English and French" shares its level; "English fluent, German
    a plus" does not."""
    best, optional = None, False
    for hit in hits:
        # after: up to punctuation or the next language
        after = text[hit.end():hit.end() + 45]
        cut = re.search(r"[.,;:!?\n•|]", after)
        after = after[:cut.start()] if cut else after
        other = re.search(ANY_LANGUAGE, after)
        after = after[:other.start()] if other else after
        # before: skip back over a list of languages joined by and/et/or/, then up to a comma,
        # punctuation or an unrelated language
        window = text[max(0, hit.start() - 60):hit.start()]
        stop = list(re.finditer(r"[.;:!?\n•|]", window))
        window = window[stop[-1].end():] if stop else window
        pos = len(window)
        for m in reversed(list(re.finditer(ANY_LANGUAGE, window))):
            if re.fullmatch(r"[\s,/&]*(?:and|et|or|ou)?[\s,/&]*", window[m.end():pos]):
                pos = m.start()
            else:
                break
        head = window[:pos]
        cuts = list(re.finditer(r",", head)) + list(re.finditer(ANY_LANGUAGE, head))
        before = head[max(m.end() for m in cuts):] if cuts else head
        for rx, label in LEVELS:
            for m in re.finditer(r"(?<![a-z0-9])(?:" + rx + r")(?![a-z0-9])", before):
                d = len(before) - m.end()
                if best is None or d < best[0]:
                    best = (d, label)
            m = re.search(r"(?<![a-z0-9])(?:" + rx + r")(?![a-z0-9])", after)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), label)
        if re.search(OPTIONAL, before + " " + after):
            optional = True
    return (best[1] if best else None), optional
