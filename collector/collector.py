#!/usr/bin/env python3
"""Job search engine behind Sprout's Search tab: fetch job ads, store them in SQLite,
and match them against master-resume.md. Sprout (../server.py) calls this module.

Standard library only, so it runs unchanged on Windows and on a Raspberry Pi.

    python collector.py fetch                 # fetch from every source that has credentials
    python collector.py fetch --source sample # fetch the built-in test ads (no API keys needed)
    python collector.py list [--status new]
    python collector.py status ft-178KQPZ applied
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

from match import Matcher, unescape_breaks

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "my-data" / "search"  # the person's search files; this folder (collector/) is only code
CONFIG_PATH = DATA / "config.json"
DEFAULT_CONFIG_PATH = HERE / "config.default.json"  # copied to config.json on first run
TITLE_SUGGESTIONS_PATH = HERE / "title-suggestions.json"  # shared starter, shown under each title group
SECRETS_PATH = DATA / "secrets.json"
SAMPLE_PATH = HERE / "sample_jobs.json"
DEFAULT_DB = DATA / "jobs.db"
DEFAULT_SHORTLIST = HERE.parent / "shortlist"
STATUSES = ("new", "kept", "skipped", "applied", "removed")  # removed: binned, hidden everywhere, kept so it isn't fetched again


# --------------------------------------------------------------------------- config

def load_config():
    if not CONFIG_PATH.exists():
        DATA.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    secrets = {}
    if SECRETS_PATH.exists():
        secrets = json.loads(SECRETS_PATH.read_text(encoding="utf-8"))
    # Environment variables win over secrets.json.
    for key in ("THEIRSTACK_API_KEY", "TECHMAP_RAPIDAPI_KEY", "PI_JOBS_URL", "PI_JOBS_KEY"):
        if os.environ.get(key):
            secrets[key] = os.environ[key]
    cfg["_secrets"] = secrets
    cfg.setdefault("sources", {}).setdefault("techmap", {"enabled": True})  # configs from before Techmap
    cfg["sources"].setdefault("pi", {"enabled": False})  # configs from before the Pi source: off until switched on
    cfg["_db"] = Path(cfg.get("db_path") or DEFAULT_DB)
    sl = cfg.get("shortlist_dir")
    cfg["_shortlist"] = (HERE / sl).resolve() if sl else None  # empty = no shortlist files (Sprout inbox is used)
    cfg["_matcher"] = shared_matcher(cfg.get("profile"))
    crit = cfg.setdefault("criteria", {})
    crit["keyword_groups"] = keyword_groups(crit)
    crit["keywords"] = group_keywords(crit["keyword_groups"])  # what the French sources search for
    crit["remote_keywords"] = group_keywords(crit["keyword_groups"], "remote")  # titles kept from the Pi's remote ads
    return cfg


_matcher = None


def shared_matcher(profile):
    """One Matcher for every request, so its remembered results survive between page loads.
    A new one only when the profile (languages for a CV without them) changes."""
    global _matcher
    if _matcher is None or _matcher.profile != (profile or {}):
        _matcher = Matcher(profile)
    return _matcher


FEEDS = ("french", "remote")  # Search tabs: French (TheirStack, Techmap, the Pi's French sites) and Remote (the Pi's remote boards)
GROUP_FEEDS = FEEDS + ("both",)


def feed_of(job):
    """The Search tab a job belongs in. No feed (every job saved before feeds existed) = French."""
    return job.get("feed") if job.get("feed") in FEEDS else "french"


def keyword_groups(crit):
    """Job titles in named groups that can be switched on and off, each for the French tab, the Remote tab or
    both (`feed`; French when missing). A config from before groups existed has a flat 'keywords' list: that
    becomes one group."""
    groups = crit.get("keyword_groups")
    if not isinstance(groups, list):
        groups = [{"name": "My titles", "on": True, "keywords": crit.get("keywords", [])}]
    return [{"name": str(g.get("name") or "Untitled").strip(), "on": g.get("on", True) is not False,
             "feed": g.get("feed") if g.get("feed") in GROUP_FEEDS else "french",
             "keywords": [str(k).strip() for k in g.get("keywords", []) if str(k).strip()]} for g in groups]


def for_feed(group, feed):
    return feed is None or group.get("feed", "french") in (feed, "both")


def group_keywords(groups, feed="french"):
    """The titles of the switched-on groups for one tab. TheirStack and Techmap search the French ones, so a
    Remote group never costs credits, and adding one doesn't restart their search."""
    out, seen = [], set()
    for g in groups:
        if g["on"] and for_feed(g, feed):
            for k in g["keywords"]:
                if fold(k) not in seen:
                    seen.add(fold(k))
                    out.append(k)
    return out


def groups_for_title(cfg, title, feed=None):
    """Names of the groups with a title that this job title contains (all its words, any order).
    With a feed: only that tab's groups (switched off ones included, so a card keeps its group label)."""
    words = set(re.findall(r"[a-z0-9+#]+", fold(title)))
    return [g["name"] for g in cfg["criteria"]["keyword_groups"]
            if for_feed(g, feed) and any(set(re.findall(r"[a-z0-9+#]+", fold(k))) <= words for k in g["keywords"])]


def fold(text):
    """Lowercase and strip accents, so 'Ingénieur' matches 'ingenieur'."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


# --------------------------------------------------------------------------- database

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    title TEXT, company TEXT, location TEXT,
    remote TEXT, contract TEXT,
    salary_min INTEGER, salary_max INTEGER,
    source TEXT, url TEXT,
    posted TEXT, fetched TEXT,
    description TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    score INTEGER DEFAULT 0,
    dedupe_key TEXT,
    status_changed TEXT
);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS jobs_dedupe ON jobs(dedupe_key);
CREATE TABLE IF NOT EXISTS fetches (at TEXT);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS runs (
    at TEXT, source TEXT, seen INTEGER, added INTEGER, filtered INTEGER, duplicates INTEGER, error TEXT
);
"""


def connect(cfg):
    db = sqlite3.connect(cfg["_db"])
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    cols = {r[1] for r in db.execute("PRAGMA table_info(jobs)")}
    if "inbox_id" not in cols:  # id of the Sprout inbox entry made when the job was kept
        db.execute("ALTER TABLE jobs ADD COLUMN inbox_id TEXT")
    if "auto_skipped" not in cols:  # 1 when tidy_old() moved an old unread job to skipped
        db.execute("ALTER TABLE jobs ADD COLUMN auto_skipped INTEGER NOT NULL DEFAULT 0")
    if "board" not in cols:  # the board or hiring tool a Pi ad really comes from (e.g. APEC via France Travail)
        db.execute("ALTER TABLE jobs ADD COLUMN board TEXT")
    for col in ("hiring_team", "company_linkedin", "company_domain",  # People popup: who posted it (JSON list), company links
                "feed", "open_to", "salary_text", "contract_text"):
        # feed: the Search tab ('remote'; NULL = French). Remote ads also say where the employer hires from
        # (open_to), the salary in its own currency (salary_text) and the ad's contract wording (contract_text)
        if col not in cols:
            db.execute(f"ALTER TABLE jobs ADD COLUMN {col} TEXT")
    if "seen" not in cols:  # 1 once the job has been opened, kept or skipped in Sprout
        db.execute("ALTER TABLE jobs ADD COLUMN seen INTEGER NOT NULL DEFAULT 0")
        db.execute("UPDATE jobs SET seen=1 WHERE status != 'new'")
        db.commit()
    if kv_get(db, "dedupe_version") != DEDUPE_VERSION:
        rekey_jobs(db)
    if kv_get(db, "breaks_fixed") != "1":  # ads saved with line breaks written as \\n (France Travail)
        for r in db.execute("SELECT id, description FROM jobs WHERE instr(description, '\\n') > 0").fetchall():
            db.execute("UPDATE jobs SET description=? WHERE id=?", (unescape_breaks(r["description"]), r["id"]))
        kv_set(db, "breaks_fixed", "1")
        db.commit()
    return db


def rekey_jobs(db):
    """Give saved jobs the current dedupe_key. A new, unread job that now matches one fetched earlier
    was shown twice: it's moved to removed (hidden, and not fetched again)."""
    first = {}
    for r in db.execute("SELECT id, company, title, status, seen FROM jobs ORDER BY fetched, id").fetchall():
        key = dedupe_key(dict(r))
        db.execute("UPDATE jobs SET dedupe_key=? WHERE id=?", (key, r["id"]))
        if not key:
            continue
        if key in first and r["status"] == "new" and not r["seen"]:
            db.execute("UPDATE jobs SET status='removed', status_changed=? WHERE id=?", (date.today().isoformat(), r["id"]))
            print(f"[dedupe] {r['id']} is the same job as {first[key]}: hidden")
        first.setdefault(key, r["id"])
    kv_set(db, "dedupe_version", DEDUPE_VERSION)
    db.commit()


def tidy_old(cfg, db):
    """Move unread new jobs posted more than tidy_after_days ago to skipped (0 = never). Returns how many."""
    days = int(cfg["criteria"].get("tidy_after_days", 30) or 0)
    if days <= 0:
        return 0
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    cur = db.execute(
        "UPDATE jobs SET status='skipped', auto_skipped=1, seen=1, status_changed=? "
        "WHERE status='new' AND seen=0 AND COALESCE(NULLIF(posted, ''), fetched) < ?",
        (date.today().isoformat(), cutoff))
    db.commit()
    return cur.rowcount


def kv_get(db, key, default=None):
    r = db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def kv_set(db, key, value):
    db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (key, None if value is None else str(value)))


def fetches_today(db):
    return db.execute("SELECT COUNT(*) FROM fetches WHERE substr(at,1,10)=?", (date.today().isoformat(),)).fetchone()[0]


COMPANY_NOISE = {"groupe", "group", "france", "sas", "sasu", "sarl", "sa", "eurl", "sca", "inc", "ltd", "llc",
                 "gmbh", "holding", "the", "le", "la", "les", "et", "de", "du", "des"}
DEDUPE_VERSION = "2"  # bump when dedupe_key changes, so saved jobs get the new key


def company_key(name):
    """'GROUPE RESTALLIANCE' and 'Restalliance', 'Manpower France' and 'Manpower' -> the same key."""
    words = re.findall(r"[a-z0-9]+", fold(name))
    kept = [w for w in words if w not in COMPANY_NOISE]
    return "".join(kept or words)


def dedupe_key(job):
    """Same company + same title = same job, whichever source it came from."""
    company = company_key(job.get("company"))
    title = re.sub(r"\(?\s*[hf]\s*/\s*[hf]\s*\)?", " ", fold(job.get("title")))  # drop "H/F"
    title = re.sub(r"[^a-z0-9]", "", title)
    return f"{company}|{title}" if company else ""


# --------------------------------------------------------------------------- helpers for sources

def http_json(url, data=None, headers=None, timeout=30):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers or {})
    req.add_header("Accept", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        return json.loads(raw) if raw.strip() else {}


def guess_remote(text):
    t = fold(text)
    if re.search(r"full remote|100\s*% (en )?teletravail|teletravail (complet|total|integral)|fully remote", t):
        return "remote"
    if re.search(r"teletravail|hybride|hybrid|remote", t):
        return "hybrid"
    return "unknown"


def thousands(n):
    """Some ads give a yearly salary in thousands (40 for 40k€)."""
    return int(n * 1000) if n and n < 1000 else (int(n) if n else None)


SALARY_WORDS = r"remuneration|salaire|salary|package|fourchette|compensation|pay range|brut annuel|brut mensuel|\d\s?k ?(?:€|eur)"
_AMOUNT = r"(\d{1,3}(?:[ \u00a0\u202f.,]\d{3})+|\d+)(?:[.,](\d{1,2}))?\s*(k)?\s*(?:€|eur(?:os?)?)?"


def parse_salary_text(text):
    """(min, max) yearly euros from an ad's text, or (None, None). Reads 'Rémunération : 39 000€ à
    45 000€', '40-45k€', '45K€ brut annuel', '2 500 € brut mensuel' (x12), '€40,000 - €50,000'.
    Hourly rates and amounts that don't look like a salary are ignored."""
    t = fold(text or "").replace("\u2013", "-").replace("\u2014", "-")
    for m in re.finditer(SALARY_WORDS, t):
        window = t[max(0, m.start() - 60): m.end() + 90]
        if re.search(r"/\s*h\b|par heure|horaire|per hour|hourly|/\s*jour|par jour|per day|tjm", window):
            continue
        monthly = re.search(r"/\s*mois|par mois|mensuel|per month|monthly|x ?1[23] ?mois", window)
        nums = []
        for a in re.finditer(_AMOUNT, window):
            raw, dec, k = a.group(1), a.group(2), a.group(3)
            if re.fullmatch(r"\d{1,3}(?:[ \u00a0\u202f.,]\d{3})+", raw):
                n = int(re.sub(r"[^0-9]", "", raw))
            else:
                n = int(raw)
            # "40-45k€": the k after the second number applies to the first one too
            if k or (n < 1000 and re.match(r"\s*(?:-|a|to|et)?\s*\d*\s*k", window[a.end():a.end() + 12])):
                n *= 1000
            if monthly and 800 <= n <= 15000:
                n *= 12
            if 15000 <= n <= 300000:
                nums.append(n)
        if nums:
            return min(nums[:2]), max(nums[:2])
    return None, None


# --------------------------------------------------------------------------- sources
# Each source returns a list of dicts with the jobs-table fields (no status/score/fetched).

ACCENTS = {"a": "[aàâä]", "e": "[eéèêë]", "i": "[iîï]", "o": "[oôö]", "u": "[uùûü]", "c": "[cç]"}


def accent_pattern(name):
    """'Vénissieux' -> 'v[eéèêë]n[iîï]ss[iîï][eéèêë][uùûü]x', so it matches with or without accents.
    A value that already contains [ ] is treated as a hand-written pattern and left alone."""
    if "[" in name:
        return name.lower()
    return "".join(ACCENTS.get(ch) or (ch if ch.isalnum() or ch in " -'" else re.escape(ch)) for ch in fold(name))


MAX_CATCH_UP_DAYS = 14  # never reach further back than this, however long since the last search


def source_since(db, name, window_days):
    """First day to ask a source for: the day of its last search that got everything on offer, so days
    without a search aren't lost. The first search ever looks back the whole 'posted in the last N days' window."""
    since = kv_get(db, f"{name}_caught_up")
    if not since:  # first search with this version: start from the last successful search, if any
        last = db.execute("SELECT at FROM runs WHERE source=? AND error IS NULL ORDER BY at DESC LIMIT 1", (name,)).fetchone()
        since = last[0][:10] if last else (date.today() - timedelta(days=window_days)).isoformat()
    floor = (date.today() - timedelta(days=max(MAX_CATCH_UP_DAYS, window_days))).isoformat()
    return max(since, floor)


def restart_if_changed(db, name, what, window_days):
    """New search criteria (titles, skip words, area, window...) are a new search: look back the whole
    window again. Returns True when the criteria changed."""
    stamp = hashlib.sha1(json.dumps(what, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    old = kv_get(db, f"{name}_criteria")
    if old == stamp:
        return False
    if old is not None or kv_get(db, f"{name}_caught_up"):
        kv_set(db, f"{name}_caught_up", (date.today() - timedelta(days=window_days)).isoformat())
    kv_set(db, f"{name}_criteria", stamp)
    db.commit()
    return True


def theirstack_since(db, window_days):
    return source_since(db, "theirstack", window_days)


def theirstack_restart_if_changed(db, body):
    """Ads already fetched are still excluded after a restart, so only unseen ads cost credits."""
    what = {k: v for k, v in body.items() if k not in ("page", "limit", "job_id_not", "discovered_at_gte", "discovered_at_max_age_days")}
    restart_if_changed(db, "theirstack", what, body["posted_at_max_age_days"])


def theirstack_body(cfg, db):
    opts, crit = cfg["sources"]["theirstack"], cfg["criteria"]
    seen = [int(r[0][3:]) for r in db.execute(
        "SELECT id FROM jobs WHERE source='theirstack' ORDER BY fetched DESC LIMIT 500") if r[0][3:].isdigit()]
    body = {
        "page": 0,
        "limit": min(int(opts.get("max_jobs_per_run", 10)), 25),
        "posted_at_max_age_days": opts.get("published_within_days", 7),
        "job_country_code_or": opts.get("countries", ["FR"]),
        "job_title_or": [k.replace(",", " ") for k in crit["keywords"]],
        "job_title_not": [w.replace(",", " ") for w in crit.get("exclude_title", [])],
    }
    if opts.get("location_patterns"):
        body["job_location_pattern_or"] = [accent_pattern(x) for x in opts["location_patterns"]]
    body.update(theirstack_filters(crit))
    theirstack_restart_if_changed(db, body)
    body["discovered_at_gte"] = theirstack_since(db, int(body["posted_at_max_age_days"]))
    if seen:
        body["job_id_not"] = seen
    return body


def theirstack_filters(crit):
    """Criteria to let TheirStack apply itself. Deliberately none: checked with TheirStack's count tool
    on 10 Dec 2026 (customer success, France, 30 days: 561 jobs), its filters also drop ads that don't
    state the detail, which Sprout keeps. Contract filter with every value ticked: 528 (-6%);
    min_salary_usd=1: 116 (-79%). Workplace with every value kept all 561, but a narrower choice would
    drop ads that only mention remote work in the text. So contract, salary and workplace stay local."""
    return {}


def source_theirstack(cfg):
    """TheirStack: LinkedIn, Indeed, Glassdoor and ATS ads. Costs 1 credit per job returned,
    so ask only for jobs discovered since the last complete search, skip ids already stored, and cap each run."""
    key = cfg["_secrets"].get("THEIRSTACK_API_KEY")
    if not key:
        raise SkipSource("no THEIRSTACK_API_KEY")
    db = connect(cfg)
    body = theirstack_body(cfg, db)
    db.close()
    req = urllib.request.Request(
        "https://api.theirstack.com/v1/jobs/search", data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read())
            left = resp.headers.get("X-Credits-Remaining")
            charged = resp.headers.get("X-Credits-Charged")
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode(errors="replace")
        if e.code == 402 or "credit" in detail.lower():
            raise RuntimeError("You've used all your TheirStack credits. They renew each month "
                               "(see theirstack.com > Billing); your saved jobs are all still here.") from None
        raise RuntimeError(f"HTTP {e.code}: {detail}") from None
    print(f"[theirstack] credits charged {charged}, remaining {left}")
    cfg["_credits_left"] = left
    if len(data.get("data", [])) < body["limit"]:  # got everything on offer: next search can start from today
        db = connect(cfg)
        kv_set(db, "theirstack_caught_up", date.today().isoformat())
        db.commit()
        db.close()
    contract_map = {"temporary": "CDD", "contract": "CDD", "freelance": "freelance",
                    "internship": "stage", "apprenticeship": "alternance"}
    jobs = []
    for r in data.get("data", []):
        statuses = r.get("employment_statuses") or []
        contract = next((contract_map[s] for s in statuses if s in contract_map), "")
        eur = (r.get("salary_currency") or "").upper() == "EUR"
        locs = r.get("locations") or []
        location = (locs[0].get("display_name") or locs[0].get("name")) if locs else (r.get("location") or "")
        desc = r.get("description") or ""
        remote = "remote" if r.get("remote") else "hybrid" if r.get("hybrid") else guess_remote(desc)
        co = r.get("company_object") or {}
        team = [{"name": (h.get("full_name") or h.get("first_name") or "").strip(), "role": (h.get("role") or "").strip(),
                 "linkedin": (h.get("linkedin_url") or "").strip()} for h in (r.get("hiring_team") or []) if isinstance(h, dict)]
        team = [t for t in team if t["name"] or t["linkedin"]]
        jobs.append({
            "id": f"ts-{r['id']}",
            "title": r.get("job_title", ""),
            "company": (r.get("company_object") or {}).get("name") or r.get("company") or "",
            "location": location,
            "remote": remote,
            "contract": contract,
            "salary_min": thousands(r.get("min_annual_salary")) if eur else None,
            "salary_max": thousands(r.get("max_annual_salary")) if eur else None,
            "source": "theirstack",
            "url": r.get("final_url") or r.get("url") or r.get("source_url") or "",
            "posted": (r.get("date_posted") or "")[:10],
            "description": desc,
            "hiring_team": json.dumps(team, ensure_ascii=False) if team else None,  # the people who posted the ad on LinkedIn
            "company_linkedin": co.get("linkedin_url") or "",
            "company_domain": r.get("company_domain") or co.get("domain") or "",
        })
    return jobs


TECHMAP_HOST = "daily-international-job-postings.p.rapidapi.com"
TECHMAP_CAP = 90  # requests a month: stays under the free plan's 100, because Techmap bills extra ones rather than refusing them
TECHMAP_GAP = 1.1  # seconds between requests: the free plan allows about one a second and answers faster ones with 429
TECHMAP_RETRIES = 2  # extra tries for a page refused with 429 (per-second limit), each after another TECHMAP_GAP


def techmap_quota(db):
    """{'limit', 'remaining', 'reset_at'} as of the last Techmap request, or None. Past the reset time the
    month has started again, so the stored numbers no longer count."""
    raw = kv_get(db, "techmap_quota")
    if not raw:
        return None
    q = json.loads(raw)
    if q.get("reset_at") and datetime.now().isoformat(timespec="seconds") >= q["reset_at"]:
        return None
    return q


def techmap_used(cfg, db):
    """(requests used this month, cap). Used = the plan's allowance minus what Techmap says is left."""
    cap = int(cfg["sources"].get("techmap", {}).get("monthly_request_cap") or TECHMAP_CAP)
    q = techmap_quota(db)
    if not q or q.get("limit") is None or q.get("remaining") is None:
        return 0, cap
    return max(0, int(q["limit"]) - int(q["remaining"])), cap


def techmap_title_query(keywords):
    """Titles as one OR query: comma = OR, quotes = whole phrase. '+' and a leading '-' mean AND / NOT to
    Techmap, so they're dropped from the words themselves."""
    parts = []
    for k in keywords:
        k = re.sub(r'[,"+]', " ", k).strip().lstrip("-").strip()
        k = re.sub(r"\s+", " ", k)
        if k:
            parts.append(f'"{k}"' if re.search(r"[^\w]", k) else k)
    return ",".join(parts)


def techmap_geo(cfg, db):
    """(lat, lng, radius_km) of the search area (the town set in Criteria), or None. The town's centre comes
    from the free government geography API and is remembered."""
    area = cfg["sources"].get("theirstack", {}).get("area") or {}
    city = (area.get("city") or "").strip()
    if not city:
        return None
    cached = kv_get(db, "geo:" + fold(city))
    if cached:
        lat, lng = json.loads(cached)
    else:
        q = urllib.parse.urlencode({"nom": city, "fields": "nom,centre", "boost": "population", "limit": 1})
        found = http_json(f"{GEO_API}?{q}")
        if not found or not found[0].get("centre"):
            return None
        lng, lat = found[0]["centre"]["coordinates"]
        kv_set(db, "geo:" + fold(city), json.dumps([lat, lng]))
        db.commit()
    return lat, lng, max(1, min(200, int(area.get("radius_km") or 30)))


TECHMAP_CONTRACTS = (("permanent", "CDI"), ("freelance", "freelance"), ("internship", "stage"),
                     ("apprentice", "alternance"), ("temporary", "CDD"), ("contract", "CDD"))


def techmap_job(r):
    ld = r.get("jsonLD") or {}
    types = " ".join(r.get("contractType") or []) + " " + (ld.get("employmentType") or "")
    contract = next((c for word, c in TECHMAP_CONTRACTS if word in types.lower()), "")
    places = [p.lower() for p in r.get("workPlace") or []]
    desc = ld.get("description") or ""
    remote = "remote" if "remote" in places else "hybrid" if "hybrid" in places else guess_remote(desc)
    lo = hi = None
    pay = ld.get("baseSalary") or {}
    val = pay.get("value") if isinstance(pay, dict) else None
    if isinstance(val, dict) and (pay.get("currency") or ld.get("salaryCurrency") or "").upper() == "EUR":
        per = {"YEAR": 1, "MONTH": 12}.get((val.get("unitText") or "").upper())  # hourly/daily rates are left out
        nums = [float(val[k]) for k in ("minValue", "maxValue", "value") if str(val.get(k) or "").replace(".", "", 1).isdigit()]
        if per and nums:
            lo, hi = int(min(nums) * per), int(max(nums) * per)
    loc = ld.get("jobLocation")
    location = r.get("city") or (loc.get("name") if isinstance(loc, dict) else "") or ""  # city is clean; the name can be a street address
    return {
        "id": "tm-" + str(ld.get("identifier") or hashlib.sha1((ld.get("url") or json.dumps(r, sort_keys=True)).encode()).hexdigest()[:24]),
        "title": r.get("title") or ld.get("title") or "",
        "company": r.get("company") or (ld.get("hiringOrganization") or {}).get("name") or "",
        "location": location,
        "remote": remote,
        "contract": contract,
        "salary_min": lo, "salary_max": hi,
        "source": "techmap",
        "url": ld.get("url") or "",
        "posted": (r.get("dateCreated") or ld.get("datePosted") or "")[:10],
        "description": desc,
    }


def source_techmap(cfg):
    """Techmap (RapidAPI): LinkedIn, HelloWork, France Travail and company career-site ads. Billed per request
    of 10 ads, and requests past the monthly allowance are charged, not refused: so every run is capped
    (max_requests_per_run) and the month too (monthly_request_cap, under the free 100).
    Pages are read oldest first, so ads that arrive meanwhile only add pages at the end, and a search
    that hits its cap carries on from the next page the next time."""
    key = (cfg["_secrets"].get("TECHMAP_RAPIDAPI_KEY") or "").strip()
    if not key:
        raise SkipSource("no TECHMAP_RAPIDAPI_KEY")
    opts, crit = cfg["sources"].get("techmap", {}), cfg["criteria"]
    window = int(cfg["sources"].get("theirstack", {}).get("published_within_days", 7))
    per_run = max(1, int(opts.get("max_requests_per_run", 3)))
    db = connect(cfg)
    try:
        params = {"title": techmap_title_query(crit["keywords"]), "isDuplicate": "false", "sort": "oldest"}
        geo = techmap_geo(cfg, db)
        if geo:
            params.update(geoPointLat=f"{geo[0]:.4f}", geoPointLng=f"{geo[1]:.4f}", geoDistance=f"{geo[2]}km")
        else:  # no area set: the whole (first) country
            params["countryCode"] = (cfg["sources"].get("theirstack", {}).get("countries") or ["FR"])[0].lower()
        restart = restart_if_changed(db, "techmap", params, window)
        prog = json.loads(kv_get(db, "techmap_progress") or "null")
        if restart or not prog:
            prog = {"since": source_since(db, "techmap", window), "page": 1}
        params.update(dateCreatedMin=prog["since"], dateCreatedMax=date.today().isoformat())
        jobs, done = {}, False
        for n in range(per_run):
            if n:
                time.sleep(TECHMAP_GAP)
            used, cap = techmap_used(cfg, db)
            if used >= cap:
                q = techmap_quota(db)
                when = f" It starts again on {q['reset_at'][:10]}." if q and q.get("reset_at") else ""
                if not jobs:
                    raise SkipSource(f"monthly limit reached ({used} of {cap} requests).{when}")
                print(f"[techmap] monthly limit reached ({used} of {cap}); stopping here")
                break
            url = f"https://{TECHMAP_HOST}/api/v2/jobs/search?" + urllib.parse.urlencode({**params, "page": prog["page"]})
            req = urllib.request.Request(url, headers={"X-RapidAPI-Key": key, "X-RapidAPI-Host": TECHMAP_HOST,
                                                       "Accept": "application/json"})
            data = None
            for attempt in range(TECHMAP_RETRIES + 1):
                try:
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        data = json.loads(resp.read() or b"{}")
                        h = resp.headers
                    break
                except urllib.error.HTTPError as e:
                    detail = e.read()[:300].decode(errors="replace")
                    if e.code == 429 and attempt < TECHMAP_RETRIES:  # too fast for the plan: wait and ask again
                        print(f"[techmap] page {prog['page']} refused as too fast; retrying")
                        time.sleep(TECHMAP_GAP)
                        continue
                    if e.code in (401, 403):
                        raise RuntimeError("Techmap refused the key. Check TECHMAP_RAPIDAPI_KEY, and that you're "
                                           "subscribed to the free Basic plan on RapidAPI.") from None
                    if e.code == 429 and jobs:  # keep what we have; the next search carries on from this page
                        print(f"[techmap] still refused as too fast; stopping at page {prog['page']}")
                        break
                    if e.code == 429:
                        raise RuntimeError("Techmap says the requests came too fast (HTTP 429). "
                                           "Wait a minute and search again.") from None
                    raise RuntimeError(f"Techmap HTTP {e.code}: {detail}") from None
            if data is None:  # gave up on this page after 429s
                break
            if h.get("X-RateLimit-Requests-Remaining") is not None:
                reset = int(h.get("X-RateLimit-Requests-Reset") or 0)
                kv_set(db, "techmap_quota", json.dumps({
                    "limit": int(h.get("X-RateLimit-Requests-Limit") or 0),
                    "remaining": int(h["X-RateLimit-Requests-Remaining"]),
                    "reset_at": (datetime.now() + timedelta(seconds=reset)).isoformat(timespec="seconds") if reset else None}))
            results = data.get("result") or []
            for r in results:
                j = techmap_job(r)
                jobs[j["id"]] = j
            total = int(data.get("totalCount") or 0)
            if not results or prog["page"] * int(data.get("pageSize") or 10) >= total:
                done = True
                break
            prog["page"] += 1
        if done:  # read everything on offer: the next search starts from today
            kv_set(db, "techmap_caught_up", date.today().isoformat())
            db.execute("DELETE FROM kv WHERE key='techmap_progress'")
        else:
            kv_set(db, "techmap_progress", json.dumps(prog))
        db.commit()
        used, cap = techmap_used(cfg, db)
        print(f"[techmap] {len(jobs)} ads read, {used} of {cap} requests used this month" + ("" if done else ", more next search"))
    finally:
        db.close()
    return list(jobs.values())


PI_TIMEOUT = 20  # seconds; the Pi answers from its own database, so a slow answer means it's unreachable


def pi_settings(cfg):
    """The Pi's address and this person's key, from secrets.json (or PI_JOBS_URL / PI_JOBS_KEY)."""
    s = cfg["_secrets"]
    url = (s.get("PI_JOBS_URL") or "").strip().rstrip("/")
    if url and "://" not in url:
        url = "http://" + url
    return url, (s.get("PI_JOBS_KEY") or "").strip()


def pi_get(cfg, path, params=None):
    """GET from the Pi's job collector (jobhub). Raises SkipSource when it's not set up or can't be reached."""
    url, key = pi_settings(cfg)
    if not url or not key:
        raise SkipSource("no PI_JOBS_URL / PI_JOBS_KEY")
    full = url + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(full, headers={"X-API-Key": key, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=PI_TIMEOUT) as resp:
            return json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise SkipSource("the Pi refused the key (check PI_JOBS_KEY)") from None
        if e.code == 429:
            raise SkipSource("the Pi is refusing requests for a while (too many wrong keys or requests); try later") from None
        raise SkipSource(f"the Pi answered HTTP {e.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        reason = getattr(e, "reason", e)
        raise SkipSource(f"the Pi at {url} didn't answer ({reason}). Is the Pi on, and is the address right?") from None
    except ValueError:
        raise SkipSource(f"the Pi at {url} didn't send JSON: is that the right address?") from None


def source_pi(cfg):
    """Your Raspberry Pi's job collector (jobhub): ads from France Travail (with its partner boards), Meteojob and
    company career pages, found by the searches in its own config. Asks only for the days since the last search
    here; each ad keeps its Pi source as `source` and its real board as `board`. Free and unlimited, so it's
    caught up after every successful call."""
    window = int(cfg["sources"].get("theirstack", {}).get("published_within_days", 7))
    db = connect(cfg)
    try:
        since = source_since(db, "pi", window)
        data = pi_get(cfg, "/jobs", {"since": since})
        if not isinstance(data, list):
            raise SkipSource("the Pi's answer isn't a list of jobs: update jobhub on the Pi?")
        jobs = []
        for j in data:
            if not isinstance(j, dict) or not j.get("id") or not j.get("title"):
                continue
            job = {k: j.get(k) for k in ("id", "title", "company", "location", "remote", "contract", "salary_min",
                                          "salary_max", "source", "url", "posted", "description", "board",
                                          "feed", "open_to", "salary_text", "contract_text")}
            job["source"] = job["source"] or "pi"
            job["board"] = str(job["board"] or "")[:60]
            job["feed"] = feed_of(job) if job.get("feed") else None
            for k in ("open_to", "salary_text", "contract_text"):
                job[k] = str(job[k] or "")[:200] or None
            for k in ("company", "location", "contract", "url", "posted", "description"):
                job[k] = job[k] or ""
            job["remote"] = job["remote"] or guess_remote(job["description"])
            jobs.append(job)
        kv_set(db, "pi_caught_up", date.today().isoformat())
        db.commit()
        print(f"[pi] {len(jobs)} ads since {since}")
        return jobs
    finally:
        db.close()


def source_sample(cfg):
    """Built-in test ads, re-dated to today so they pass the date filter."""
    jobs = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))
    for i, j in enumerate(jobs):
        j.setdefault("posted", (date.today() - timedelta(days=i % 3)).isoformat())
    return jobs


class SkipSource(Exception):
    pass


SOURCES = {"theirstack": source_theirstack, "techmap": source_techmap, "pi": source_pi, "sample": source_sample}


# --------------------------------------------------------------------------- filtering and scoring

COUNTRY_NAMES = {"FR": ["france"], "BE": ["belgique", "belgium"], "CH": ["suisse", "switzerland", "schweiz"],
                 "LU": ["luxembourg"], "DE": ["germany", "allemagne", "deutschland"], "ES": ["spain", "espagne", "espana"]}


def outside_area(job, ts):
    """Safety net for TheirStack's own location filter, which now and then returns an ad from abroad:
    True when the ad's location names none of the area's towns and none of the searched countries.
    An ad without a location is kept (nothing to judge by)."""
    loc = fold(job.get("location"))
    if not loc.strip():
        return False
    if any(re.search(accent_pattern(t), loc) for t in ts.get("location_patterns", [])):
        return False
    countries = [w for c in ts.get("countries", ["FR"]) for w in COUNTRY_NAMES.get(c.upper(), [c.lower()])]
    if any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", loc) for w in countries):
        # in the country: fine when no area is set; with an area, only if TheirStack matched a town we
        # can't see here (e.g. a district name), so keep it rather than lose a real local ad
        return False
    return True


def passes_filters(job, crit):
    """Return None if the job passes, else the reason it was dropped."""
    title = fold(job.get("title"))
    for word in crit.get("exclude_title", []):
        if fold(word) in title:
            return f"title has '{word}'"
    inc = crit.get("include_title", [])
    if inc and not any(fold(w) in title for w in inc):
        return "title matches no include_title word"
    contracts = crit.get("contracts")
    if contracts and job.get("contract") and job["contract"] not in contracts:
        return f"contract {job['contract']}"
    if crit.get("min_salary") and job.get("salary_max") and job["salary_max"] < crit["min_salary"]:
        return f"salary {job['salary_max']} below minimum"
    if crit.get("remote") and job.get("remote") not in crit["remote"] + ["unknown"]:
        return f"remote {job['remote']}"
    return None


def remote_title_ok(job, crit):
    """Remote ads come from the Pi unfiltered (the boards match words anywhere in the ad): keep those whose title
    has every word of one of the Remote title groups' titles, any order. No Remote group = no remote ads."""
    words = set(re.findall(r"[a-z0-9+#]+", fold(job.get("title"))))
    return any(set(re.findall(r"[a-z0-9+#]+", fold(k))) <= words for k in crit.get("remote_keywords", []))


def score(job, crit):
    """Count distinct profile keywords found in the title and description. Title hits count double."""
    title, body = fold(job.get("title")), fold(job.get("description"))
    total = 0
    for word in crit.get("score_keywords", []):
        w = re.compile(r"(?<![a-z0-9])" + re.escape(fold(word)) + r"(?![a-z0-9])")  # whole word: "mes" not "mesure"
        if w.search(title):
            total += 2
        elif w.search(body):
            total += 1
    return total


# --------------------------------------------------------------------------- fetch

class LimitReached(Exception):
    pass


def fetch(cfg, only=None, enforce_limit=False):
    """Fetch from the sources and return one summary dict per source.
    Every fetch except the free sample one counts towards fetch_limit_per_day."""
    db = connect(cfg)
    limit = cfg.get("fetch_limit_per_day")
    counts = only != "sample"
    if enforce_limit and counts and limit and fetches_today(db) >= limit:
        raise LimitReached(f"Already searched {limit} time(s) today. Try again tomorrow.")
    if counts:
        db.execute("INSERT INTO fetches VALUES (?)", (datetime.now().isoformat(timespec="seconds"),))
        db.commit()
    results = []
    crit = cfg["criteria"]
    names = [only] if only else [n for n, o in cfg["sources"].items() if o.get("enabled", True)]
    today = date.today().isoformat()
    any_ran = False
    for name in names:
        if name not in SOURCES:  # e.g. a source Sprout no longer has, left in an old config.json
            continue
        try:
            found = SOURCES[name](cfg)
        except SkipSource as e:
            print(f"[{name}] skipped: {e}")
            results.append({"source": name, "skipped": str(e)})
            continue
        except Exception as e:  # one broken source must not stop the others
            print(f"[{name}] ERROR: {e}")
            results.append({"source": name, "error": str(e)})
            db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)", (datetime.now().isoformat(timespec="seconds"), name, 0, 0, 0, 0, str(e)))
            db.commit()
            continue
        any_ran = True
        added = filtered = dupes = 0
        for job in found:
            job["description"] = unescape_breaks(job.get("description"))
            if db.execute("SELECT 1 FROM jobs WHERE id=?", (job["id"],)).fetchone():
                dupes += 1
                continue
            key = dedupe_key(job)
            same = db.execute("SELECT id, feed, status, seen FROM jobs WHERE dedupe_key=? ORDER BY fetched LIMIT 1",
                              (key,)).fetchone() if key else None
            if same:
                dupes += 1
                if feed_of(job) == "remote" and feed_of(dict(same)) == "french" and same["status"] == "new" and not same["seen"] \
                        and remote_title_ok(job, crit):
                    # the same job, found again as remote: it belongs in the Remote tab (never in both)
                    db.execute("UPDATE jobs SET feed='remote', open_to=? WHERE id=?", (job.get("open_to"), same["id"]))
                continue
            if not job.get("salary_min") and not job.get("salary_max") and not job.get("salary_text"):
                job["salary_min"], job["salary_max"] = parse_salary_text(job.get("description"))  # many ads only state it in the text
            if passes_filters(job, crit) or (feed_of(job) == "remote" and not remote_title_ok(job, crit)):
                filtered += 1
                continue
            outside = name == "theirstack" and outside_area(job, cfg["sources"]["theirstack"])
            if outside:  # kept as 'removed' so the same ad isn't fetched (and paid for) again
                filtered += 1
                print(f"[{name}] dropped {job['id']}: location '{job.get('location')}' is outside the search area")
            row = {f: job.get(f) for f in ("id", "title", "company", "location", "remote", "contract",
                                           "salary_min", "salary_max", "source", "url", "posted", "description", "board",
                                           "hiring_team", "company_linkedin", "company_domain",
                                           "feed", "open_to", "salary_text", "contract_text")}
            row.update(status="removed" if outside else "new", score=score(job, crit), dedupe_key=key, status_changed=today,
                       fetched=datetime.now().isoformat(timespec="seconds"))  # date and time, for "where you left off"
            cols = ",".join(row)
            db.execute(f"INSERT INTO jobs ({cols}) VALUES ({','.join('?' * len(row))})", list(row.values()))
            added += 0 if outside else 1
        db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)",
                   (datetime.now().isoformat(timespec="seconds"), name, len(found), added, filtered, dupes, None))
        db.commit()
        if cfg.get("_credits_left") is not None:
            kv_set(db, "theirstack_credits_left", cfg["_credits_left"])
            db.commit()
        print(f"[{name}] {len(found)} found, {added} new, {filtered} filtered out, {dupes} already seen")
        results.append({"source": name, "found": len(found), "added": added, "filtered": filtered, "duplicates": dupes})
    if not any_ran and not only:
        print("No source ran. Add API keys to my-data/search/secrets.json, or test with: python collector.py fetch --source sample")
    db.close()
    return results


# --------------------------------------------------------------------------- settings editable from Sprout

GEO_API = "https://geo.api.gouv.fr/communes"


def towns_near(city, radius_km, min_population=5000):
    """Towns in France within radius_km of city (with at least min_population people), biggest first.
    Uses the free government geography API; TheirStack itself has no radius filter."""
    import math
    q = urllib.parse.urlencode({"nom": city, "fields": "nom,centre,population", "boost": "population", "limit": 1})
    found = http_json(f"{GEO_API}?{q}")
    if not found or not found[0].get("centre"):
        raise ValueError(f"Couldn't find a town called '{city}' in France.")
    lon0, lat0 = found[0]["centre"]["coordinates"]
    every = http_json(f"{GEO_API}?fields=nom,centre,population&format=json", timeout=90)

    def km(lon, lat):
        r = math.radians
        a = math.sin(r(lat - lat0) / 2) ** 2 + math.cos(r(lat0)) * math.cos(r(lat)) * math.sin(r(lon - lon0) / 2) ** 2
        return 2 * 6371 * math.asin(math.sqrt(a))

    near = [c for c in every if c.get("centre") and (c.get("population") or 0) >= min_population
            and km(*c["centre"]["coordinates"]) <= radius_km]
    near.sort(key=lambda c: -(c.get("population") or 0))
    names = [c["nom"] for c in near]
    if found[0]["nom"] not in names:
        names.insert(0, found[0]["nom"])
    return found[0]["nom"], names


def title_suggestions():
    """Job-title families offered under each title group in Criteria (an empty list if the file is missing)."""
    try:
        data = json.loads(TITLE_SUGGESTIONS_PATH.read_text(encoding="utf-8"))
        return [{"name": f["name"], "titles": list(f.get("titles", []))} for f in data.get("families", []) if f.get("name")]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def get_settings(cfg):
    """The parts of config.json the Search page lets you edit."""
    crit, ts, prof = cfg["criteria"], cfg["sources"].get("theirstack", {}), cfg.get("profile", {})
    return {
        "keywords": crit.get("keywords", []),
        "remote_keywords": crit.get("remote_keywords", []),
        "keyword_groups": crit.get("keyword_groups", []),
        "exclude_title": crit.get("exclude_title", []),
        "include_title": crit.get("include_title", []),
        "contracts": crit.get("contracts", []),
        "min_salary": crit.get("min_salary") or 0,
        "hide_tracked": crit.get("hide_tracked", True),
        "no_driving_licence": crit.get("no_driving_licence", False),
        "tidy_after_days": crit.get("tidy_after_days", 30),
        "remote": crit.get("remote", []),
        "area_city": (ts.get("area") or {}).get("city", ""),
        "area_radius_km": (ts.get("area") or {}).get("radius_km", 30),
        "area_towns": ts.get("area_towns", []),
        "extra_towns": ts.get("extra_towns", ts.get("location_patterns", []) if not ts.get("area") else []),
        "countries": ts.get("countries", ["FR"]),
        "max_jobs_per_run": ts.get("max_jobs_per_run", 10),
        "published_within_days": ts.get("published_within_days", 7),
        "fetch_limit_per_day": cfg.get("fetch_limit_per_day", 1),
        "languages": prof.get("languages", {}),
        "cv_languages": cfg["_matcher"].languages_from_cv(),
        **cfg["_matcher"].facts_from_cv(),  # years_experience, degree_level: read from the CV
        "has_theirstack_key": bool(cfg["_secrets"].get("THEIRSTACK_API_KEY")),
        "title_suggestions": title_suggestions(),
    }


def set_source_enabled(name, on):
    """Switch one source on or off in config.json (e.g. the Pi, from Settings)."""
    if not CONFIG_PATH.exists():
        load_config()  # writes the default config.json first
    raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    raw.setdefault("sources", {}).setdefault(name, {})["enabled"] = bool(on)
    CONFIG_PATH.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def save_settings(data):
    """Write edited settings back to config.json (and the API key to secrets.json)."""
    raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    crit = raw.setdefault("criteria", {})
    ts = raw.setdefault("sources", {}).setdefault("theirstack", {"enabled": True})
    prof = raw.setdefault("profile", {})
    clean = lambda xs: [str(x).strip() for x in xs if str(x).strip()]
    for k in ("keywords", "exclude_title", "include_title", "contracts", "remote"):
        if k in data:
            crit[k] = clean(data[k])
    if "keyword_groups" in data:
        crit["keyword_groups"] = [g for g in keyword_groups({"keyword_groups": data["keyword_groups"]}) if g["keywords"] or g["name"] != "Untitled"]
        crit["keywords"] = group_keywords(crit["keyword_groups"])
    if "min_salary" in data:
        crit["min_salary"] = int(data["min_salary"] or 0)
    if "hide_tracked" in data:
        crit["hide_tracked"] = bool(data["hide_tracked"])
    if "no_driving_licence" in data:
        crit["no_driving_licence"] = bool(data["no_driving_licence"])
    if "tidy_after_days" in data:
        crit["tidy_after_days"] = max(0, int(data["tidy_after_days"] or 0))
    if "area_city" in data or "extra_towns" in data:
        city = str(data.get("area_city", "")).strip()
        radius = int(data.get("area_radius_km") or 30)
        old = ts.get("area") or {}
        if not city:
            ts.pop("area", None)
            ts["area_towns"] = []
        elif fold(city) != fold(old.get("city", "")) or radius != old.get("radius_km") or not ts.get("area_towns"):
            name, towns = towns_near(city, radius)  # may raise ValueError / network errors
            ts["area"] = {"city": name, "radius_km": radius}
            ts["area_towns"] = towns
        ts["extra_towns"] = clean(data.get("extra_towns", ts.get("extra_towns", [])))
        seen, patterns = set(), []
        for t in ts["area_towns"] + ts["extra_towns"]:
            if fold(t) not in seen:
                seen.add(fold(t))
                patterns.append(t.lower())
        ts["location_patterns"] = patterns  # what TheirStack is asked for; empty = anywhere in the country
    if "countries" in data:
        ts["countries"] = [c.upper() for c in clean(data["countries"])]
    for k in ("max_jobs_per_run", "published_within_days"):
        if k in data:
            ts[k] = max(1, int(data[k]))
    ts["max_jobs_per_run"] = min(ts.get("max_jobs_per_run", 10), 25)
    if "fetch_limit_per_day" in data:
        raw["fetch_limit_per_day"] = max(1, int(data["fetch_limit_per_day"]))
    if "languages" in data:
        prof["languages"] = {fold(k).strip(): str(v).strip() for k, v in data["languages"].items() if str(k).strip()}
    CONFIG_PATH.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    key = (data.get("theirstack_api_key") or "").strip()
    if key:
        secrets = json.loads(SECRETS_PATH.read_text(encoding="utf-8")) if SECRETS_PATH.exists() else {}
        secrets["THEIRSTACK_API_KEY"] = key
        SECRETS_PATH.write_text(json.dumps(secrets, indent=2) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- original site

KNOWN_SITES = {
    "linkedin": "LinkedIn", "indeed": "Indeed", "hellowork": "HelloWork", "welcometothejungle": "Welcome to the Jungle",
    "glassdoor": "Glassdoor", "apec": "APEC", "francetravail": "France Travail", "pole-emploi": "France Travail",
    "monster": "Monster", "cadremploi": "Cadremploi", "meteojob": "Meteojob", "jobteaser": "JobTeaser",
    "adzuna": "Adzuna", "talent": "Talent.com", "jobijoba": "Jobijoba", "regionsjob": "RegionsJob",
    "workday": "Workday", "myworkdayjobs": "Workday", "smartrecruiters": "SmartRecruiters", "lever": "Lever",
    "greenhouse": "Greenhouse", "teamtailor": "Teamtailor", "taleo": "Taleo", "successfactors": "SuccessFactors",
    "directemploi": "Direct Emploi", "pmejob": "PMEJob", "talentplug": "TalentPlug", "xtramile": "Xtramile",
}


def site_name(url):
    """'https://www.linkedin.com/jobs/view/1' -> 'LinkedIn'; unknown sites -> their domain."""
    host = (urllib.parse.urlparse(url or "").hostname or "").lower()
    if not host:
        return ""
    parts = host.split(".")
    for p in parts:
        if p in KNOWN_SITES:
            return KNOWN_SITES[p]
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def source_label(row):
    """Where an ad really comes from, for people: 'APEC via France Travail', 'Career site (Lever)', 'LinkedIn'.
    Pi ads carry their board; other ads are named from their link."""
    row = dict(row)
    board, src = (row.get("board") or "").strip(), row.get("source")
    if not board and src == "francetravail":  # ads fetched before the Pi sent `board`: it's in the text
        m = re.search(r"Annonce partenaire : (.+?) \(via France Travail\)", row.get("description") or "")
        board = m.group(1).strip() if m else ""
        board = KNOWN_SITES.get(re.sub(r"[^a-z]", "", board.lower()), board)
    if src == "careers":
        return f"Career site ({board})" if board else "Career site"
    if board and src == "francetravail" and board != "France Travail":
        return f"{board} via France Travail"
    return board or site_name(row.get("url"))


# --------------------------------------------------------------------------- shortlist files

def salary_text(row):
    lo, hi = row["salary_min"], row["salary_max"]
    if not lo and not hi:
        return ""
    k = lambda n: f"{round(n / 1000)}k€"
    return f"{k(lo)}–{k(hi)}" if lo and hi and lo != hi else k(lo or hi)


def yaml_value(v):
    v = "" if v is None else str(v)
    return json.dumps(v, ensure_ascii=False) if re.search(r"[:#\"'\n]|^\s|\s$|^[\[{>|*&!%@`-]", v) else v


def write_shortlist(cfg, row):
    folder = cfg["_shortlist"]
    folder.mkdir(parents=True, exist_ok=True)
    fields = {
        "id": row["id"], "title": row["title"], "company": row["company"], "location": row["location"],
        "remote": row["remote"], "contract": row["contract"], "salary": salary_text(row),
        "source": row["source"], "site": source_label(row), "url": row["url"], "posted": row["posted"],
        "score": row["score"], "status": row["status"],
    }
    m = cfg["_matcher"].match(row["title"], row["description"])
    fields["fit"] = "" if m["fit"] is None else f"{m['fit']}%"
    front = "\n".join(f"{k}: {yaml_value(v)}" for k, v in fields.items())
    lines = ["## Quick match (keyword check against master-resume.md)", ""]
    for label, key in (("Have", "met"), ("Missing", "missing"), ("Check", "check")):
        if m[key]:
            lines.append(f"- {label}: {', '.join(m[key])}")
    quick = "\n".join(lines) + "\n\n" if len(lines) > 2 else ""
    text = f"---\n{front}\n---\n\n{quick}## Description\n\n{(row['description'] or '').strip()}\n"
    (folder / f"{row['id']}.md").write_text(text, encoding="utf-8")


def set_status(cfg, db, job_id, status):
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    cur = db.execute("UPDATE jobs SET status=?, status_changed=? WHERE id=?", (status, date.today().isoformat(), job_id))
    if not cur.rowcount:
        raise KeyError(job_id)
    db.commit()
    row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not cfg["_shortlist"]:
        return dict(row)
    path = cfg["_shortlist"] / f"{job_id}.md"
    if status in ("kept", "applied"):
        write_shortlist(cfg, row)
    elif path.exists():  # moved back to new/skipped: the hand-off file is generated, so remove it
        path.unlink()
    return dict(row)


# --------------------------------------------------------------------------- CLI

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Job collector MVP")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="fetch new ads from the sources")
    f.add_argument("--source", choices=list(SOURCES), help="fetch from this source only")
    ls = sub.add_parser("list", help="list jobs")
    ls.add_argument("--status", choices=STATUSES)
    st = sub.add_parser("status", help="set a job's status")
    st.add_argument("id")
    st.add_argument("status", choices=STATUSES)
    a = p.parse_args()
    cfg = load_config()

    if a.cmd == "fetch":
        fetch(cfg, a.source)
    elif a.cmd == "list":
        db = connect(cfg)
        q, args = "SELECT * FROM jobs", []
        if a.status:
            q, args = q + " WHERE status=?", [a.status]
        for r in db.execute(q + " ORDER BY status, score DESC", args):
            fit = cfg["_matcher"].match(r["title"], r["description"])["fit"]
            fit = "  -" if fit is None else f"{fit:>3}%"
            print(f"{r['id']:<16} {r['status']:<8} {fit:>4}  {r['title'][:50]:<50}  {r['company'][:28]}")
    elif a.cmd == "status":
        db = connect(cfg)
        try:
            set_status(cfg, db, a.id, a.status)
            print(f"{a.id} -> {a.status}")
        except KeyError:
            sys.exit(f"No job with id {a.id}")


if __name__ == "__main__":
    main()
