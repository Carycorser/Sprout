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
        folded = fold(resume)
        self.skills = []
        for s in skills:
            pats = [_pattern(a) for a in s["aliases"]]
            have = any(rx.search(resume if cs else folded) for rx, cs in pats)
            self.skills.append({"name": s["name"], "group": s["group"], "pats": pats, "have": have})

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
        langs = {fold(k): fold(v) for k, v in self.profile.get("languages", {}).items()}
        asked = []
        for lang, words in LANGUAGES.items():
            rx = r"(?<![a-z])(" + "|".join(words) + r")(?![a-z])"
            hit = re.search(rx, text)
            if not hit:
                continue
            asked.append(lang.capitalize())
            if lang not in langs:
                missing.append(lang.capitalize())
                continue
            met.append(f"{lang.capitalize()} (you: {langs[lang]})")
            near = text[max(0, hit.start() - 40): hit.end() + 40]
            if re.search(FLUENT, near) and langs[lang] not in FLUENT_LEVELS:
                check.append(f"Fluent {lang.capitalize()} asked (you: {langs[lang]})")

        # Worth knowing, not scored
        if re.search(r"deplacements?\s+(frequents?|reguliers?|nationaux|internationaux|a l'etranger)|grands? deplacements|\d{2}\s*%\s*(de\s+)?deplacements?", text):
            check.append("Frequent travel")
        if re.search(r"permis\s+b|driving licen[cs]e", text):
            check.append("Driving licence")
        if re.search(r"astreintes?|on-call", text):
            check.append("On-call duty")

        total = len(met) + len(missing)
        fit = round(100 * len(met) / total) if total >= 3 else None
        return {"fit": fit, "met": met, "missing": missing, "check": check, "languages": asked}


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
