"""Compare a job ad with the master resume: which skills and requirements you meet, which you miss.

Offline keyword matching (collector/ai_check.py can then have an AI correct it): skills come from my-data/search/skills.local.json (the person's own list) or,
without one, the shared starter skills.json; you "have" a skill when one of its
aliases appears in my-data/master-resume.md. Re-read automatically when either file changes.
"""
import datetime
import json
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHARED_SKILLS = HERE / "skills.json"       # starter list that ships with Sprout
DATA = HERE.parent / "my-data"
LOCAL_SKILLS = DATA / "search" / "skills.local.json"  # the person's own list: wins when it exists
RESUME = DATA / "master-resume.md"


def skills_path():
    return LOCAL_SKILLS if LOCAL_SKILLS.exists() else SHARED_SKILLS


MIN_ITEMS = 5  # fewer met + missing than this: no score (3 of 3 matched would show 100% on almost nothing)


def unescape_breaks(text):
    """Some ads (France Travail) arrive with line breaks written as the two characters \\n."""
    text = text or ""
    return text.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", "\t") if "\\n" in text else text


def fold(text):
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return text.replace("’", "'")


def _pattern(alias):
    """(regex, case-sensitive?, literal). The literal must appear in the text for the regex to match, so a plain
    substring test (fast) can skip the regex (slow) for the many aliases an ad never mentions."""
    cs = alias.startswith("=")  # case-sensitive, e.g. =MES
    a = alias[1:] if cs else fold(alias)
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(a) + r"(?![A-Za-z0-9])"), cs, a


class Matcher:
    def __init__(self, profile):
        self.profile = profile or {}
        self.resume_path = RESUME  # profile "resume" in old configs pointed at the old place: ignored
        self._stamp = None
        self._cache = {}  # (title, description) -> result; emptied when the CV or skills.json changes

    def _load(self):
        path = skills_path()
        stamp = (str(path), path.stat().st_mtime,
                 self.resume_path.stat().st_mtime if self.resume_path.exists() else 0)
        if stamp == self._stamp:
            return
        self._stamp = stamp
        self._cache = {}
        skills = json.loads(path.read_text(encoding="utf-8"))["skills"]
        resume = self.resume_path.read_text(encoding="utf-8") if self.resume_path.exists() else ""
        self.has_resume = bool(resume)
        self.cv_languages = cv_languages(resume)
        self.cv_years = cv_years(resume)
        self.cv_degree = cv_degree(resume)
        resume = cv_claims(resume)  # skills count only where the CV claims them, not in wishes or notes
        folded = fold(resume)
        self.skills = []
        for s in skills:
            pats = [_pattern(a) for a in s["aliases"]]
            have = any(lit in (resume if cs else folded) and rx.search(resume if cs else folded) for rx, cs, lit in pats)
            self.skills.append({"name": s["name"], "group": s["group"], "pats": pats, "have": have})

    def languages_from_cv(self):
        """{'english': 'fluent (C1)', ...} as read from the CV's Languages section."""
        self._load()
        return {k: v["shown"] for k, v in self.cv_languages.items()}

    def skill_have(self):
        """{skill name: True if the CV shows it} for every skill on the list."""
        self._load()
        return {s["name"]: s["have"] for s in self.skills}

    def facts_from_cv(self):
        """{'years_experience': 5 or None, 'degree_level': 5 or None} as read from the CV."""
        self._load()
        return {"years_experience": self.cv_years, "degree_level": self.cv_degree}

    def match(self, title, description):
        """Return {'fit': 0-100 or None, 'met': [...], 'missing': [...], 'check': [...]}.
        Results are remembered: matching every ad against every skill takes a while, and the Search
        page asks for the whole list on every filter click."""
        self._load()
        key = (title or "", description or "", json.dumps(self.profile.get("languages", {}), sort_keys=True))
        if key not in self._cache:
            if len(self._cache) > 5000:
                self._cache = {}
            self._cache[key] = self._match(title, description)
        return json.loads(json.dumps(self._cache[key]))  # a copy, so callers can't change the cached one

    def _match(self, title, description):
        # a language glued to the word before it ("digitalAnglais courant") from scraped layouts
        desc = re.sub(r"(?<=[a-z])(?=(?:Anglais|English|Fran[cç]ais|French|Espagnol|Spanish|Allemand|German|Italien|Italian)\b)",
                      " ", unescape_breaks(description))
        raw = f"{title or ''}\n{desc}"
        text = fold(raw)
        title_end = len(title or "")
        # skills are looked for only in what the ad asks of the candidate, not in what it says about the company
        # ("…have reached €800M+ in ARR", "Nous intervenons sur : ERP, infrastructure…"): same length, so offsets hold
        raw_ask = f"{title or ''}\n{without_company(desc, title or '')}"
        text_ask = fold(raw_ask)
        met, missing, check = [], [], []
        for s in self.skills:
            hits = [m for rx, cs, lit in s["pats"] if lit in (raw_ask if cs else text_ask)
                    for m in rx.finditer(raw_ask if cs else text_ask)]
            if not hits:
                continue
            if s["have"]:
                met.append(s["name"])
            elif not any(m.start() < title_end for m in hits) and any(is_optional(text_ask, m) for m in hits):
                # the ad says outright it's "un plus / apprécié": other mentions are context (e.g. what the company does).
                # Never when it's in the job title itself.
                check.append(f"{s['name']} (a plus)")
            else:
                missing.append(s["name"])

        # Years of experience
        years_have = self.cv_years
        need, wished = years_asked(text)
        if need and years_have is not None:
            label = f"{need}+ yrs experience (you: {years_have})"
            if years_have >= need:
                met.append(label)
            elif wished:  # France Travail's "Expérience : 3 An(s) (souhaitée)"
                check.append(label + " (a plus)")
            else:
                missing.append(label)

        # Degree level
        level_have = self.cv_degree  # 2 = Bac+2 / associate degree
        need = None
        bac = re.findall(r"bac\s*\+\s*(\d)", text)
        if bac:
            need = min(int(b) for b in bac)
        elif re.search(r"(diplome|ecole|formation)\s+d'ingenieur|engineering degree|master'?s? degree|\bbac\s*\+\s*5", text):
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
            if level in HIGH_LEVELS and langs[lang] not in FLUENT_LEVELS:
                # a level below the one asked doesn't meet it: a gap if required, worth knowing if "a plus"
                (check if optional else missing).append(f"{level} {name} (you: {shown[lang]})")
            else:
                met.append(f"{name} (you: {shown[lang]})")

        # Worth knowing, not scored
        if re.search(r"deplacements?\s+(frequents?|reguliers?|nationaux|internationaux|a l'etranger)|grands? deplacements|\d{2}\s*%\s*(de\s+)?deplacements?|travel extensively|extensive travel|frequent travel|regular (?:\w+\s+){0,3}travel|\d{2}\s*%\s*travel", text):
            check.append("Frequent travel")
        licence = driving_licence(text)
        if licence:
            check.append("Driving licence" + (" (a plus)" if licence == "optional" else ""))
        if re.search(r"astreintes?|on-call", text):
            check.append("On-call duty")

        total = len(met) + len(missing)
        fit = round(100 * len(met) / total) if total >= MIN_ITEMS else None
        return {"fit": fit, "met": met, "missing": missing, "check": check, "languages": asked,
                "language_levels": levels, "licence": licence}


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
    (r"natifs?|natives?|maternelle|mother tongue", "Native"),
    (r"bilingues?|bilingual", "Bilingual"),
    (r"courante?s?|fluent|fluency|parfaite? maitrise|maitrise parfaite|excellent|tres bon(?:ne)?(?: niveau| maitrise)?|very good", "Fluent"),
    (r"professionnel(?:le)?|professional|operationnel(?:le)?|operational|business|full working|bon niveau|good command", "Professional"),
    (r"technique|technical", "Technical"),
    (r"intermediaire|intermediate|conversationnel", "Intermediate"),
    (r"notions|basique|basic|scolaire|debutant|beginner|elementaire", "Basic"),
]
HIGH_LEVELS = {"C1", "C2", "Native", "Bilingual", "Fluent"}
OPTIONAL = r"\b(?:un plus|apprecie(?:e|s|es)?|(?<!tu )souhaitee?s?|souhaitable|valorisee?s?|atout|nice to have|is a plus|bonus|preferred|" \
           r"ideally|idealement|de preference|preferably)\b|(?<![a-z])a plus(?! de\b| d')"
# these only cover what comes after them: "5 ans de KAM, idéalement dans l'alimentaire" doesn't make KAM optional
OPTIONAL_BEFORE = r"\b(?:ideally|idealement|de preference|preferably)\b"


# Headings that open a part about the company or the offer, and headings that go back to the job
COMPANY_HEADING = r"(?:l'|l )?entreprise\b.*|(?:a propos|about)\b.*|qui sommes[- ]nous|presentation (?:de l'entreprise|de la societe|du groupe)|" \
                  r"(?:notre|la) (?:societe|entreprise|client|groupe|structure)|(?:pourquoi|why) (?:nous rejoindre|join us|rejoindre)\b.*|" \
                  r"ce que nous (?:offrons|proposons|vous offrons|t'offrons)|nos avantages|avantages?|what we offer|benefits|perks|" \
                  r"bienvenue chez\b.*|mais aussi|informations? complementaires?|(?:le )?process(?:us)? de recrutement|" \
                  r"(?:our|notre) (?:mission|story|histoire|culture|valeurs)|who we are|life at\b.*|conditions(?: du poste)?|le groupe\b.*|" \
                  r"(?:the|our) company|company description"
JOB_HEADING = r"(?:les |vos |tes |the |your |key )?(?:missions?|responsabilites|responsibilities|taches|activites)\b.*|" \
              r"(?:le |the |votre |ton |your )?(?:poste|role|position|job)\b.*|description du poste|descriptif\b.*|" \
              r"(?:le |votre |ton )?profil\b.*|(?:competences|qualifications|requirements|exigences|prerequis)\b.*|" \
              r"(?:what|who) (?:you|we're looking|we are looking)\b.*|you will\b.*|in this role\b.*|the essential requirements\b.*|" \
              r"savoir[- ](?:etre|faire)|formation|experience|ce que (?:vous ferez|tu feras)|is it you\b.*|" \
              r"(?:les )?indispensables?|(?:les )?(?:plus|atouts?)\b.*|ce poste est fait pour\b.*|(?:vos |tes )?qualites|" \
              r"(?:hard |soft )?skills|must[- ]haves?|nice[- ]to[- ]haves?|bonus|(?:vous|tu) (?:etes|es|avez|as)\b.*|" \
              r"environnement (?:technique|technologique|fonctionnel)\b.*|(?:your |votre |ton )?(?:day[- ]to[- ]day|quotidien)\b.*|au quotidien|" \
              r"about the (?:role|job|position)|the opportunity|l'opportunite|(?:technical )?environment|stack\b.*|(?:les |vos )?outils\b.*|tools"
# France Travail's own fields: "Entreprise : …" is about the company, the others aren't
FIELD = r"(?:poste|description|profil|contrat|langues|experience|qualification|secteur|salaire|permis|competences|entreprise)\s*:"
# a sentence in the company's voice about itself (not "Promouvoir nos offres", which is the job)
COMPANY_WORDS = r"\b(?:nous|we)\b|\bnotre (?:client|societe|entreprise|groupe|mission|ambition|histoire|vision|objectif|equipe)\s+(?:est|a|:|accompagne|developpe|concoit|propose|evolue|compte|emploie|intervient)|" \
                r"\b(?:la societe|l'entreprise|le groupe)\s+(?:est|a|evolue|accompagne|developpe|propose|emploie|compte|beneficie|s'appuie|concoit|fabrique|distribue|opere|intervient)\b|\bpresente? dans (?:plus de )?\d+ pays\b|\bpresente? dans les domaines\b|" \
                r"\b(?:acteur|operateur|specialiste|fournisseur|editeur|fabricant)\s+(?:majeur|mondial|europeen|francais|international|" \
                r"reconnu|historique|national|de reference|du|des|de la|de l')|chiffre d'affaires de \d|" \
                r"\b\d[\d\s,.]*\s*(?:collaborateurs|salaries|employes|employees|agences|implantations)\b|" \
                r"\bour (?:mission|company|team of|vision|purpose|customers include)\b|^\W*(?:chez|at)\s+[a-z]|" \
                r"\b(?:leader|fondee?|creee?|founded|implantee?)\s+(?:en|in|mondial|europeen|francais|du|de|des|sur)\b|\bdepuis (?:plus de |pres de )?\d+ ans\b|" \
                r"\best (?:un|une|le|la|l') ?(?:acteur|actrice|leader|groupe|editeur|cabinet|specialiste|entreprise|societe|reseau|marque|plateforme|" \
                r"startup|start-up|scale-up|filiale|fabricant|portail|esn|reference)\b|\bis (?:a|an|the) (?:leading|global|world)"
ABOUT_THE_JOB = r"\b(?:vous|tu|toi|ton|ta|tes|votre|vos|you|your|yours|candidat|candidate|profil|poste|role|position|job|mission|missions|" \
                r"recherch\w*|recrut\w*|looking for|hiring|seeking|experiences?|maitrise|connaissances?|competences?|diplome|" \
                r"bac\s*\+|years|knowledge|skills|proficiency|degree|requirements?)\b"
# a line that starts with what the person will do: "- Négocier les accords-cadres", "· Build and maintain…"
MISSION_LINE = r"^\W*(?:gestion|suivi|pilotage|animation|prospection|negociation|developpement|developper|negocier|gerer|assurer|piloter|accompagner|prospecter|identifier|suivre|animer|conseiller|" \
               r"participer|contribuer|representer|fideliser|construire|definir|mettre|preparer|realiser|garantir|coordonner|" \
               r"organiser|elaborer|promouvoir|detecter|qualifier|recueillir|analyser|proposer|presenter|former|traiter|repondre|" \
               r"accueillir|effectuer|veiller|travailler|collaborer|concevoir|deployer|optimiser|superviser|manager|encadrer|" \
               r"vendre|conquerir|entretenir|maintenir|rediger|assister|apporter|tenir|remonter|chiffrer|planifier|relancer|mener|" \
               r"conduire|ouvrir|signer|build|maintain|manage|drive|develop|own|lead|work|collaborate|partner|deliver|prepare|" \
               r"identify|ensure|support|handle|grow|create|sell|negotiate|track|monitor|analy[sz]e|coordinate|act|help|" \
               r"focus|conduct|define|execute|achieve|close|generate|engage|promote|represent|communicate|onboard|train|report|" \
               r"serve|run|design|implement|participate|articulate|expand|secure|prospect|qualify|follow)\b"


def _heading(line):
    """A short line that reads as a heading, folded and without its markdown, or None."""
    h = fold(line).strip().strip("*#-_=:|>•·⭐️ ").strip()
    h = re.sub(r"[\s*_:?!]+$", "", h)
    return h if 0 < len(h) <= 60 and not re.search(r"[.;,]$", line.strip()) else None


def without_company(desc, title=""):
    """The ad with what it says about the company blanked out (spaces, so it keeps its length): parts under
    headings such as "L'entreprise" or "Pourquoi nous rejoindre", France Travail's "Entreprise :" field, and
    sentences in the company's own voice that say nothing about the job or the candidate."""
    out, in_company = [], False
    title_words = set(re.findall(r"[a-z]{3,}", fold(title))) - {"h/f", "f/h"}
    for line in desc.split("\n"):
        f = fold(line).strip()
        field = re.match(FIELD, f)
        if field:
            in_company = f.startswith("entreprise")
            if re.match(r"(?:salaire|secteur|contrat|qualification)\s*:", f):
                # France Travail's own fields: "Salaire : à négocier", "Secteur : Défense" (the employer's sector)
                out.append(" " * len(line))
                continue
        else:
            h = _heading(line)
            words = set(re.findall(r"[a-z]{3,}", h or ""))
            if h and (re.fullmatch(JOB_HEADING, h) or (len(words) >= 2 and len(words & title_words) >= 0.6 * len(words))):
                # a job heading, or the job title repeated ("**Enterprise Account Manager, France**")
                in_company = False
            elif h and re.fullmatch(COMPANY_HEADING, h):
                in_company = True
        # sentence by sentence: keep the ones about the job or the candidate. Under a company heading every
        # other sentence goes; elsewhere only the ones in the company's own voice.
        parts = re.split(r"(?<=[.!?])(\s+)", line)
        if re.search(MISSION_LINE, f):
            out.append(line)
            continue
        out.append("".join(" " * len(x) if not re.search(ABOUT_THE_JOB, fold(x).strip())
                           and (in_company or re.search(COMPANY_WORDS, fold(x).strip())) else x for x in parts))
    return "\n".join(out)


OPTIONAL_HEADING = r"\b(?:les plus|un (?:vrai |reel )?plus|serait un (?:vrai |reel )?plus|(?<!vos )(?<!tes )(?<!your )atouts?|nice[- ]to[- ]haves?|bonus|" \
                   r"(?:would be )?a plus|preferred|appreciee?s?|idealement|ideally)\b"


def under_optional_heading(text, at):
    """Whether the nearest heading-like line above `at` (within ~15 lines) says what follows is a plus."""
    lines = text[:at].split("\n")[:-1][-15:]
    for line in reversed(lines):
        h = line.strip().strip("*#-_=:|>•·o ").strip()
        if not h:
            continue
        if len(h) <= 60 and not re.search(r"[.;,]$", h):
            return bool(re.search(OPTIONAL_HEADING, h))
    return False


def is_optional(text, m):
    """Whether the ad calls this mention of a skill a plus rather than a requirement. Text is folded."""
    if under_optional_heading(text, m.start()):
        return True
    sent_start = max(text.rfind(c, 0, m.start()) for c in ".\n;!?") + 1
    sentence = sentence_around(text, m.start(), m.end())
    for o in re.finditer(OPTIONAL, sentence):
        if not re.fullmatch(OPTIONAL_BEFORE, o.group(0)) or sent_start + o.start() < m.start():
            return True
    return False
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


# CV sections that are notes about the person, not claims ("## Preferences & notes", "## Sources"),
# and lines about things they want to learn. A skill named only there isn't one they have.
NOT_CLAIMS = r"\b(preferences?|notes?|sources?|souhaits?|objectifs?|goals?|wishlist)\b"
LEARNING = r"learning interests?|interested in learning|want(?:s)? to learn|would like to learn|currently learning|" \
           r"(?:keen|hoping|plan(?:s|ning)?) to learn|souhaite apprendre|aimerait apprendre|j'aimerais apprendre|" \
           r"en cours d'apprentissage|centres? d'interet (?:a|pour) (?:apprendre|developper)|competences? a (?:acquerir|developper)"


def cv_claims(resume):
    """The CV without its notes sections and without 'learning interests' lines."""
    out, skip = [], False
    for line in resume.split("\n"):
        if line.startswith("## "):
            skip = bool(re.search(NOT_CLAIMS, fold(line)))
        if skip or re.search(LEARNING, fold(line)):
            continue
        out.append(line)
    return "\n".join(out)


def cv_section(resume, rx):
    """The lines of the first '## ' section whose heading matches rx (folded)."""
    body, inside = [], False
    for line in resume.split("\n"):
        if line.startswith("## "):
            if inside:
                break
            inside = bool(re.search(rx, fold(line)))
        elif inside:
            body.append(line)
    return body


INTERNSHIP = r"\b(?:intern|interns|internship|stage|stagiaire|alternance|alternant|alternante|apprenti|apprentie|" \
             r"apprentissage|apprentice|apprenticeship)\b"
# the same words with another meaning: "early-stage startup", "apprentissage automatique" (machine learning)
NOT_INTERNSHIP = r"\b(?:early|late|growth|seed|mid|final|next|multi|single|two|three)[- ]stages?\b|" \
                 r"\bstages?\s+(?:de\s+(?:croissance|maturite|developpement)|gate)\b|apprentissage\s+(?:automatique|profond|machine)"
# "Relevant experience: 4 years" / "Expérience pertinente : 4 ans" written in the CV wins over adding up dates
RELEVANT_YEARS = r"(?:relevant experience|years of relevant experience|experience pertinente|experience dans le domaine)" \
                 r"\s*(?::|-|–|—)?\s*(?:about|around|environ|~)?\s*(\d{1,2})\b"


def cv_years(resume):
    """Years of work experience from the dates in the CV's '## Experience' section: every year range
    ("2021 - 2023", "2023 - today", "2020") counted once, internships and apprenticeships left out.
    A job's dates are read from its '### ' heading or, failing that, the lines under it. None when no
    dates are found. A "Relevant experience: N years" line in the CV is used instead when there is one:
    years in other fields shouldn't count against what an ad asks."""
    m = re.search(RELEVANT_YEARS, fold(resume))
    if m and 0 < int(m.group(1)) <= 50:
        return int(m.group(1))
    this_year = datetime.date.today().year
    jobs = []  # one list of folded lines per '### ' job: heading first
    for line in cv_section(resume, r"\b(experience|experiences|parcours|work history|employment)\b"):
        if line.startswith("#"):
            jobs.append([fold(line)])
        elif jobs and line.strip():
            jobs[-1].append(fold(line))
    spans = []
    for lines in jobs:
        if any(re.search(INTERNSHIP, re.sub(NOT_INTERNSHIP, " ", f)) for f in lines[:3]):
            continue
        for f in lines:  # the first line with a date: the heading, else the first bullet that has one
            m = re.search(r"((?:19|20)\d\d)\s*(?:-|–|—|to|a|au)\s*(?:[a-z]+\s+){0,3}((?:19|20)\d\d|today|present|now|aujourd'hui|maintenant|actuel|en cours)", f)
            if m:
                end = int(m.group(2)) if m.group(2)[0].isdigit() else this_year
                spans.append((int(m.group(1)), end))
                break
            one = re.findall(r"(?:19|20)\d\d", f)
            if one:
                spans.append((int(one[-1]), int(one[-1])))
                break
    if not spans:
        return None
    total, covered = 0, None  # years already counted up to here, so overlapping jobs count once
    for start, end in sorted(spans):
        start = max(start, covered or start)
        if end > start:
            total += end - start
        covered = max(covered or end, end)
    return total


DEGREE_WORDS = [(r"doctorat|\bphd\b|doctorate", 8), (r"master|\bmsc\b|\bmba\b|ingenieur|engineering degree|\bdea\b|\bdess\b", 5),
                (r"maitrise", 4), (r"licence|bachelor|\bbut\b|\bba\b|\bbsc\b", 3), (r"\bbts\b|\bdut\b|\bdeug\b|associate", 2),
                (r"baccalaureat|\bbac\b|high school", 0)]


def cv_degree(resume):
    """Highest degree level (the French Bac+N) in the CV's '## Education' section: a written 'Bac+5'
    wins, else the degree's name (master's = 5, bachelor's = 3, BTS = 2...). None when nothing is found."""
    best = None
    for line in cv_section(resume, r"\b(education|formation|formations|etudes|diplomes?)\b"):
        f = fold(line)
        bac = [int(n) for n in re.findall(r"bac\s*\+\s*(\d)", f)]
        level = max(bac) if bac else next((n for rx, n in DEGREE_WORDS if re.search(rx, f)), None)
        if level is not None and (best is None or level > best):
            best = level
    return best


YEARS_ASKED = [
    # France Travail's own field: "Expérience : 2 An(s) (exigée)" / "Expérience : 3 An(s) - souhaitée"
    r"experience\s*:\s*(\d{1,2})\s*(?:ans?|annees?)\s*(?:\(s\))?",
    r"(\d{1,2})\s*(?:a\s*\d{1,2}\s*)?\+?\s*(?:ans?|annees?)\)?\s+(?:minimum\s+|au moins\s+)?(?:d'|d\s|de\s)?experiences?",
    r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?years?(?:'| of)?\s+(?:of\s+)?(?:relevant\s+|professional\s+)?experience",
    # "expérience confirmée (minimum 5 ans)", "expérience significative de 3 à 5 ans", "expérience d'au moins 4 ans"
    r"experiences?\b[^.;:\n]{0,50}?\(?\s*(?:de\s+|minimum\s+|au minimum\s+|d'au moins\s+|au moins\s+|plus de\s+)?(\d{1,2})\s*(?:a\s*\d{1,2}\s*)?\+?\s*(?:ans|annees?)\b",
    r"(?:minimum|au moins)\s+(\d{1,2})\s*(?:ans|annees?)",
]


# "Forte de 20 ans d'expérience, notre société…": the company's history, not a requirement
COMPANY_HISTORY = r"\b(?:forte?s?|riches?) de\s*$|\b(?:notre|nos|leur|son|sa)\s+(?:\w+\s+){0,2}$|\bdepuis (?:plus de\s+)?$|" \
                  r"\b(?:we have|with over|with more than|boasting)\s*$"


# "...un directeur commercial expérimenté (20-25 ans d'expérience)": the manager's, not what's asked
SOMEONE_ELSE = r"\b(?:directeur|directrice|fondateur|fondatrice|ceo|associes|nos experts|nos consultants|nos equipes)\b[^.;\n]{0,40}$"


def about_someone_else(text, m):
    """Whether a years-of-experience mention is about the company or its people, not the candidate."""
    for at in (m.start(), m.start(1)):
        before = text[max(0, at - 60):at]
        if re.search(COMPANY_HISTORY, before[-40:]) or re.search(SOMEONE_ELSE, before):
            return True
    # "avec plus de 25 années d'expérience, nous..."
    return bool(re.match(r"[^.;\n]{0,30}?,\s*(?:nous|notre|nos|we|our|la societe|l'entreprise|le groupe)\b", text[m.end():m.end() + 40]))


def years_asked(text):
    """(years, wished) for the most experience an ad asks for, or (None, False). France Travail's own
    field is often "1 An(s)" while the text asks for 5, so every mention counts and the highest wins. wished: the ad says it's
    only wished for ("souhaitée"), not required. When France Travail's field says "Débutant accepté", years the
    text asks for count as wished: the employer has said beginners can apply. Text is folded."""
    words = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9,
             "dix": 10, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
    text = re.sub(r"\b(" + "|".join(words) + r")(?=\s*(?:\+\s*)?(?:ans?|annees?|years?)\b)", lambda w: str(words[w.group(1)]), text)
    beginners = bool(re.search(r"debutants?\s+acceptes?|debutant\(e\)\s+accepte|no experience required|entry[- ]level", text))
    found = []  # (years, wished)
    for rx in YEARS_ASKED:
        for m in re.finditer(rx, text):
            if not 0 < int(m.group(1)) <= 30 or about_someone_else(text, m):
                continue
            wished = "souhait" in m.group(0) or bool(re.match(r"[\s\-()]*souhait", text[m.end():m.end() + 15])) \
                or bool(re.search(r"\b(?:idealement|ideally|de preference|preferably|si possible)\b[^.;\n]{0,40}$", text[max(0, m.start() - 60):m.start()]))
            found.append((int(m.group(1)), wished))
    if not found:
        return None, False
    if beginners:
        found = [(n, True) for n, _ in found]
    # the highest number asked; required beats wished at the same number
    return max(found, key=lambda f: (f[0], not f[1]))


LICENCE = r"permis\s*(?:de\s+conduire|b)\b|driving\s+licen[cs]e|driver'?s\s+licen[cs]e|vehicule(?:e|\(e\))(?![a-z])|vehicule de (?:fonction|service)|voiture\s+personnelle"


def sentence_around(text, start, end):
    """The line or sentence a match sits in (text is folded), for spotting 'is a plus' next to it."""
    left = max(text.rfind(c, 0, start) for c in ".\n;!?")
    right = min([i for i in (text.find(c, end) for c in ".\n;!?") if i != -1] or [len(text)])
    return text[left + 1:right]


def driving_licence(text):
    """'required', 'optional' (permis B appreciated / a plus) or None. Text is folded."""
    found = None
    for m in re.finditer(LICENCE, text):
        after = text[m.end(): m.end() + 30]
        if re.match(r"[\W_]*(?:nc|n/c|non (?:communique|requis|necessaire|exige|obligatoire)|pas (?:necessaire|requis|obligatoire|exige)|aucun|not (?:required|needed|necessary))\b", after) \
                or re.search(r"(?:sans|no|not|pas de|aucun)\s+(?:\w+\s+)?$", text[max(0, m.start() - 20): m.start()]):
            continue  # "Permis de conduire : NC", "pas de permis nécessaire", "no driving licence needed"
        near = text[max(0, m.start() - 40): m.end() + 50]
        if re.search(OPTIONAL, near):
            found = found or "optional"
        else:
            return "required"
    return found


def language_level(text, hits):
    """(level, optional) for one language: the level word closest to any mention of it, within the
    same phrase. A list like "fluent English and French" shares its level; "English fluent, German
    a plus" does not."""
    best, optional = None, False
    for hit in hits:
        # after: up to punctuation or an unrelated language; "French and English fluent" skips over the
        # other languages of the list so the shared level after them still counts
        after = text[hit.end():hit.end() + 60]
        cut = re.search(r"[.,;:!?\n•|]", after)
        after = after[:cut.start()] if cut else after
        pos = 0
        for m in re.finditer(ANY_LANGUAGE, after):
            if re.fullmatch(r"[\s,/&]*(?:and|et|or|ou)?[\s,/&]*", after[pos:m.start()]):
                pos = m.end()
            else:
                after = after[:m.start()]
                break
        after = after[pos:] if pos else after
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
