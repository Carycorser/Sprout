"""Tiny local server for the job-search UI.

Serves ui/index.html and a small JSON API over inbox.md and applications.csv.
Every write re-reads the file first, so edits Claude makes to the same files are kept.
Run:  python server.py   then open http://127.0.0.1:8765
"""
import csv
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INBOX = ROOT / "inbox.md"
CSV_PATH = ROOT / "applications.csv"
UI = ROOT / "ui" / "index.html"
PORT = 8765
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".png": "image/png",
}

COLUMNS = [
    "ID", "Date Added", "Company", "Role", "Location", "Link", "Source", "Status",
    "Date Applied", "Last Update", "Follow-up Date", "Interview Date",
    "Fit (1-5)", "Salary", "Contact", "Folder", "Notes",
]

INBOX_HEADER = """# Job Inbox

Paste job postings below, one after another, separated by a line with `---`.
Include the link and the full posting text. Then ask Claude: "process the inbox".
(The tracker UI at http://127.0.0.1:8765 edits this file too.)
"""


# ---------- inbox.md ----------

def read_inbox():
    if not INBOX.exists():
        return []
    text = INBOX.read_text(encoding="utf-8")
    chunks = re.split(r"^---\s*$", text, flags=re.M)[1:]  # first chunk is the header
    items = []
    for chunk in chunks:
        body = chunk.strip("\n")
        if not body.strip():
            continue
        item = {"id": "", "title": "", "link": "", "company_link": "", "text": "", "added": ""}
        lines = body.split("\n")
        rest = []
        for line in lines:
            m_id = re.match(r"^<!--\s*id:(\S+)\s*(added:(\S+))?\s*-->$", line.strip())
            if m_id and not item["id"]:
                item["id"] = m_id.group(1)
                item["added"] = m_id.group(3) or ""
            elif line.startswith("## ") and not item["title"] and not rest:
                item["title"] = line[3:].strip()
            elif line.lower().startswith("link:") and not item["link"] and not rest:
                item["link"] = line[5:].strip()
            elif line.lower().startswith("company link:") and not item["company_link"] and not rest:
                item["company_link"] = line[13:].strip()
            else:
                rest.append(line)
        item["text"] = "\n".join(rest).strip()
        if not item["id"]:
            item["id"] = secrets.token_hex(4)
        items.append(item)
    return items


def write_inbox(items):
    out = [INBOX_HEADER.rstrip("\n"), ""]
    for it in items:
        out.append("---")
        out.append(f"<!-- id:{it['id']} added:{it.get('added') or date.today().isoformat()} -->")
        if it.get("title"):
            out.append(f"## {it['title']}")
        if it.get("link"):
            out.append(f"Link: {it['link']}")
        if it.get("company_link"):
            out.append(f"Company link: {it['company_link']}")
        out.append("")
        out.append((it.get("text") or "").strip())
        out.append("")
    INBOX.write_text("\n".join(out).rstrip("\n") + "\n", encoding="utf-8", newline="\n")


# ---------- applications.csv ----------

def read_apps():
    if not CSV_PATH.exists():
        return []
    with CSV_PATH.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return [{c: (r.get(c) or "") for c in COLUMNS} | {k: v for k, v in r.items() if k and k not in COLUMNS} for r in rows]


def write_apps(rows):
    extra = []
    for r in rows:
        for k in r:
            if k not in COLUMNS and k not in extra:
                extra.append(k)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS + extra, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: r.get(k, "") for k in COLUMNS + extra})
    CSV_PATH.write_text(buf.getvalue(), encoding="utf-8", newline="\n")


def next_id(rows):
    ids = [int(r["ID"]) for r in rows if str(r.get("ID", "")).isdigit()]
    return str(max(ids, default=0) + 1)


# ---------- master-resume.md ----------

MASTER = ROOT / "master-resume.md"


def split_master(text):
    """Return (preamble, [[heading, body], ...]) split on level-2 '## ' headings.
    Joining "\\n".join([preamble] + ["## h\\nbody", ...]) gives back the exact original text."""
    pre, sections, cur = [], [], None
    for line in text.split("\n"):
        if line.startswith("## "):
            cur = [line[3:].strip(), []]
            sections.append(cur)
        elif cur is None:
            pre.append(line)
        else:
            cur[1].append(line)
    return "\n".join(pre), [[h, "\n".join(b)] for h, b in sections]


def join_master(pre, sections):
    return "\n".join(([pre] if pre else []) + [f"## {h}\n{b}" for h, b in sections])


def save_master_section(data):
    text = MASTER.read_text(encoding="utf-8") if MASTER.exists() else "# Master Resume\n"
    pre, sections = split_master(text)
    orig = (data.get("original_heading") or "").strip()
    heading = (data.get("heading") or "").strip()
    body = (data.get("body") or "").rstrip("\n") + "\n"  # one blank line before the next heading
    if orig:
        idx = next((i for i, s in enumerate(sections) if s[0] == orig), None)
        if idx is None:
            return False
        if data.get("delete"):
            sections.pop(idx)
        else:
            old = sections[idx][1]
            if old.strip("\n") != body.strip("\n") or heading != orig:
                lead = old[: len(old) - len(old.lstrip("\n"))]  # keep the original spacing under the heading
                sections[idx] = [heading or orig, lead + body.lstrip("\n")]
    else:
        if not heading:
            return False
        if sections:
            sections[-1][1] = sections[-1][1].rstrip("\n") + "\n"
        sections.append([heading, body])
    MASTER.write_text(join_master(pre, sections).rstrip("\n") + "\n", encoding="utf-8", newline="\n")
    return True


# ---------- job search (collector/) ----------
# The Search tab: fetch ads from TheirStack, match them against master-resume.md, keep or skip.
# Keeping a job adds it to inbox.md, so "process the inbox" tailors it like any other posting.

sys.path.insert(0, str(ROOT / "collector"))
try:
    import collector as jobsearch
except Exception as e:  # Sprout still works without the collector folder
    jobsearch, JOBSEARCH_ERROR = None, str(e)


def search_cfg():
    return jobsearch.load_config()


TITLE_NOISE = {"h", "f", "x", "hf", "fh", "cdi", "cdd", "de", "du", "des", "la", "le", "les", "en", "et", "a", "of", "the", "and"}


def _company_key(s):
    return re.sub(r"[^a-z0-9]", "", jobsearch.fold(s or ""))


def _title_words(s):
    return {w for w in re.split(r"[^a-z0-9+#]+", jobsearch.fold(s or "")) if w and w not in TITLE_NOISE}


def _url_key(u):
    u = (u or "").strip().lower().split("#")[0].split("?")[0].rstrip("/")
    return re.sub(r"^https?://(www\.)?", "", u)


def _same_job(company_a, title_a, company_b, title_b):
    ca, cb = _company_key(company_a), _company_key(company_b)
    if len(ca) < 3 or len(cb) < 3 or not (ca in cb or cb in ca):
        return False
    ta, tb = _title_words(title_a), _title_words(title_b)
    if not ta or not tb:
        return False
    return ta <= tb or tb <= ta or len(ta & tb) / len(ta | tb) >= 0.5


def tracked_job_ids(cfg, db):
    """Ids of new jobs already in the tracker or inbox: same ad link, or same company with a very
    similar title (e.g. the same job on another site). Worked out each time; nothing is stored."""
    rows, items = read_apps(), read_inbox()
    kept = db.execute("SELECT company, title FROM jobs WHERE status IN ('kept', 'applied')").fetchall()
    links = {_url_key(r.get("Link")) for r in rows} | {_url_key(i.get("link")) for i in items}
    links.discard("")
    known = [(r.get("Company"), r.get("Role")) for r in rows] + [(k[0], k[1]) for k in kept]
    return {j["id"] for j in db.execute("SELECT id, company, title, url FROM jobs WHERE status='new'")
            if _url_key(j["url"]) in links or any(_same_job(j["company"], j["title"], c, t) for c, t in known)}


def tracker_status(job, rows):
    """(status, date applied) from the Tracker if this job has gone past 'To Apply', else (None, None)."""
    for r in rows:
        st = (r.get("Status") or "").strip()
        if not st or st == "To Apply":
            continue
        same_link = _url_key(job["url"]) and _url_key(job["url"]) == _url_key(r.get("Link"))
        if same_link or _same_job(job["company"], job["title"], r.get("Company"), r.get("Role")):
            return st, (r.get("Date Applied") or "").strip() or None
    return None, None


def hide_tracked_on(cfg):
    return cfg["criteria"].get("hide_tracked", True)


def _all_jobs(cfg):
    """Every job with 'tracked' (already in tracker/inbox, new jobs only), 'applied' (its tracker status
    once past To Apply) and 'listed' (False when hidden by the hide-tracked setting)."""
    db = jobsearch.connect(cfg)
    jobsearch.tidy_old(cfg, db)
    rows = [dict(r) for r in db.execute("SELECT * FROM jobs").fetchall()]
    tracked = tracked_job_ids(cfg, db)
    db.close()
    apps, hide = read_apps(), hide_tracked_on(cfg)
    inbox_ids = {i["id"] for i in read_inbox()}
    for j in rows:
        j["tracked"] = j["id"] in tracked
        j["applied"], j["applied_on"] = tracker_status(j, apps)
        j["listed"] = not (j["tracked"] and hide)
        # where a kept job is now: still waiting in the inbox, or already moved to the tracker by Claude
        j["in_inbox"] = bool(j.get("inbox_id")) and j["inbox_id"] in inbox_ids
        j["in_tracker"] = any(_url_key(j["url"]) and _url_key(j["url"]) == _url_key(r.get("Link"))
                              or _same_job(j["company"], j["title"], r.get("Company"), r.get("Role")) for r in apps)
    return rows


def _in_filter(j, f):
    if f == "applied":
        return bool(j["applied"])
    return j["listed"] and (f == "all" or j["status"] == f)


SEARCH_FILTERS = ("all", "new", "kept", "skipped", "applied")


def search_mark_seen(cfg, ids=None):
    """Mark jobs as read: the given ids, or every unread job when ids is None."""
    db = jobsearch.connect(cfg)
    if ids is None:
        db.execute("UPDATE jobs SET seen=1 WHERE seen=0")
    else:
        db.executemany("UPDATE jobs SET seen=1 WHERE id=?", [(str(i),) for i in ids])
    db.commit()
    db.close()


def search_meta(cfg):
    jobs = _all_jobs(cfg)
    counts = {f: sum(_in_filter(j, f) for j in jobs) for f in SEARCH_FILTERS}
    counts["unread"] = sum(1 for j in jobs if _in_filter(j, "all") and not j["seen"])
    db = jobsearch.connect(cfg)
    last = db.execute("SELECT at FROM runs WHERE error IS NULL AND source != 'sample' ORDER BY at DESC LIMIT 1").fetchone()
    meta = {
        "counts": counts,
        "tracked": sum(j["tracked"] for j in jobs),
        "hide_tracked": hide_tracked_on(cfg),
        "fetches_today": jobsearch.fetches_today(db),
        "fetch_limit": cfg.get("fetch_limit_per_day", 1),
        "credits_left": jobsearch.kv_get(db, "theirstack_credits_left"),
        "jobs_per_search": cfg["sources"].get("theirstack", {}).get("max_jobs_per_run", 10),
        "last_fetch": last[0] if last else None,
        "has_key": bool(cfg["_secrets"].get("THEIRSTACK_API_KEY")),
    }
    db.close()
    return meta


def search_jobs(cfg, status):
    if status not in SEARCH_FILTERS:
        status = "new"
    jobs = [j for j in _all_jobs(cfg) if _in_filter(j, status)]
    for j in jobs:
        j["site"] = jobsearch.site_name(j["url"])
        j["match"] = cfg["_matcher"].match(j["title"], j["description"])
    jobs.sort(key=lambda j: (not j["applied"], not j["tracked"], j["match"]["fit"] is not None, j["match"]["fit"] or 0, j["posted"] or ""), reverse=True)
    return jobs


def search_set_status(cfg, job_id, status):
    """Keep -> add to the inbox; moving it back out of kept removes that inbox entry."""
    db = jobsearch.connect(cfg)
    row = jobsearch.set_status(cfg, db, job_id, status)
    db.execute("UPDATE jobs SET seen=1 WHERE id=?", (job_id,))
    if status == "kept" and not row.get("inbox_id"):
        m = cfg["_matcher"].match(row["title"], row["description"])
        site = jobsearch.site_name(row["url"]) or row["source"]
        fit = "" if m["fit"] is None else f" · fit {m['fit']}%"
        lines = [f"Found with Sprout Search: {site} · {row['location']} · id {row['id']}{fit}"]
        for label, key in (("Have", "met"), ("Missing", "missing"), ("Check", "check")):
            if m[key]:
                lines.append(f"{label}: {', '.join(m[key])}")
        item = {"id": secrets.token_hex(4), "added": date.today().isoformat(),
                "title": ", ".join(x for x in (row["company"], row["title"]) if x),
                "link": row["url"] or "", "company_link": "",
                "text": "\n".join(lines) + "\n\n" + (row["description"] or "").strip()}
        items = read_inbox()
        items.append(item)
        write_inbox(items)
        db.execute("UPDATE jobs SET inbox_id=? WHERE id=?", (item["id"], job_id))
    elif status != "kept" and row.get("inbox_id"):
        write_inbox([i for i in read_inbox() if i["id"] != row["inbox_id"]])
        db.execute("UPDATE jobs SET inbox_id=NULL WHERE id=?", (job_id,))
    db.commit()
    db.close()
    return {"ok": True, "status": status}


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def _parts(self):
        return [p for p in self.path.split("?")[0].split("/") if p]

    def _static(self, rel):
        target = (UI.parent / rel).resolve()
        if UI.parent.resolve() not in target.parents or not target.is_file():
            return self._json({"error": "not found"}, 404)
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", STATIC_TYPES.get(target.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        backup_today()  # cheap after the first call of the day
        p = self._parts()
        if not p:
            self._static("index.html")
        elif p[0] != "api":
            self._static("/".join(p))
        elif p == ["api", "inbox"]:
            self._json(read_inbox())
        elif p == ["api", "applications"]:
            self._json(read_apps())
        elif p[:2] == ["api", "search"]:
            if not jobsearch:
                return self._json({"error": f"Job search isn't available: {JOBSEARCH_ERROR}"}, 500)
            cfg = search_cfg()
            q = parse_qs(urlparse(self.path).query)
            if p == ["api", "search", "jobs"]:
                self._json(search_jobs(cfg, q.get("status", ["new"])[0]))
            elif p == ["api", "search", "meta"]:
                self._json(search_meta(cfg))
            elif p == ["api", "search", "settings"]:
                self._json(jobsearch.get_settings(cfg))
            else:
                self._json({"error": "not found"}, 404)
        elif p == ["api", "settings"]:
            self._json(settings_view())
        elif p == ["api", "master"]:
            text = MASTER.read_text(encoding="utf-8") if MASTER.exists() else ""
            pre, sections = split_master(text)
            self._json({"preamble": pre, "sections": [{"heading": h, "body": b.strip("\n")} for h, b in sections]})
        else:
            self._json({"error": "not found"}, 404)

    def do_PUT(self):
        p, data = self._parts(), self._body()
        if p == ["api", "settings"]:
            try:
                return self._json(save_settings(data))
            except (ValueError, TypeError) as e:
                return self._json({"error": str(e)}, 400)
            except OSError as e:
                return self._json({"error": f"Can't use that folder: {e.strerror or e}"}, 400)
        if p == ["api", "search", "settings"] and jobsearch:
            try:
                jobsearch.save_settings(data)
            except (ValueError, TypeError) as e:
                return self._json({"error": f"Couldn't save: {e}"}, 400)
            except OSError as e:  # town lookup needs the internet
                return self._json({"error": f"Couldn't look up the towns (no internet?): {e}"}, 502)
            return self._json(jobsearch.get_settings(search_cfg()))
        if p == ["api", "master", "section"]:
            if save_master_section(data):
                return self._json({"ok": True})
            return self._json({"error": "That section changed or was renamed. Reload and try again."}, 409)
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        p, data = self._parts(), self._body()
        if p == ["api", "backup", "now"]:
            try:
                return self._json({"path": backup_today(force=True), **settings_view()})
            except OSError as e:
                return self._json({"error": f"Backup failed: {e.strerror or e}"}, 500)
        if p == ["api", "backup", "open"]:
            folder = backup_dir()
            folder.mkdir(parents=True, exist_ok=True)
            try:
                os.startfile(folder)  # Windows: opens the folder in File Explorer
            except (AttributeError, OSError) as e:
                return self._json({"error": f"Couldn't open {folder}: {e}"}, 500)
            return self._json({"ok": True})
        if p[:2] == ["api", "search"] and jobsearch:
            cfg = search_cfg()
            if p == ["api", "search", "fetch"]:
                try:
                    results = jobsearch.fetch(cfg, data.get("source"), enforce_limit=True)
                except jobsearch.LimitReached as e:
                    return self._json({"error": str(e)}, 429)
                return self._json({"results": results, "meta": search_meta(cfg)})
            if p == ["api", "search", "seen"]:
                search_mark_seen(cfg, None if data.get("all") else data.get("ids") or [])
                return self._json({"ok": True})
            if len(p) == 5 and p[2] == "jobs" and p[4] == "status":
                try:
                    return self._json(search_set_status(cfg, p[3], data.get("status")))
                except KeyError:
                    return self._json({"error": "unknown job"}, 404)
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
            return self._json({"error": "not found"}, 404)
        if p == ["api", "inbox"]:
            items = read_inbox()
            item = {"id": secrets.token_hex(4), "added": date.today().isoformat(),
                    "title": data.get("title", "").strip(), "link": data.get("link", "").strip(),
                    "company_link": data.get("company_link", "").strip(),
                    "text": data.get("text", "").strip()}
            items.append(item)
            write_inbox(items)
            self._json(item, 201)
        elif p == ["api", "applications"]:
            rows = read_apps()
            row = {c: "" for c in COLUMNS} | {k: str(v) for k, v in data.items()}
            row["ID"] = next_id(rows)
            row["Date Added"] = row["Date Added"] or date.today().isoformat()
            row["Status"] = row["Status"] or "To Apply"
            rows.append(row)
            write_apps(rows)
            self._json(row, 201)
        else:
            self._json({"error": "not found"}, 404)

    def do_PATCH(self):
        p, data = self._parts(), self._body()
        if len(p) == 3 and p[:2] == ["api", "inbox"]:
            items = read_inbox()
            for it in items:
                if it["id"] == p[2]:
                    it.update({k: v for k, v in data.items() if k in ("title", "link", "company_link", "text")})
                    write_inbox(items)
                    return self._json(it)
        elif len(p) == 3 and p[:2] == ["api", "applications"]:
            rows = read_apps()
            for r in rows:
                if r["ID"] == p[2]:
                    r.update({k: str(v) for k, v in data.items() if k != "ID"})
                    write_apps(rows)
                    return self._json(r)
        self._json({"error": "not found"}, 404)

    def do_DELETE(self):
        p = self._parts()
        if len(p) == 3 and p[:2] == ["api", "inbox"]:
            items = read_inbox()
            write_inbox([i for i in items if i["id"] != p[2]])
            return self._json({"ok": True})
        if len(p) == 3 and p[:2] == ["api", "applications"]:
            rows = read_apps()
            write_apps([r for r in rows if r["ID"] != p[2]])
            return self._json({"ok": True})
        self._json({"error": "not found"}, 404)


# ---------- settings (Settings tab) ----------
SETTINGS_PATH = ROOT / "settings.json"  # personal: backup choices for this computer
SETTINGS_DEFAULTS = {"backup_enabled": True, "backup_dir": "", "backup_keep": 30}


def read_settings():
    try:
        saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {**SETTINGS_DEFAULTS, **{k: v for k, v in saved.items() if k in SETTINGS_DEFAULTS}}


def write_settings(new):
    SETTINGS_PATH.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")


def secrets_path():
    return jobsearch.SECRETS_PATH if jobsearch else ROOT / "collector" / "secrets.json"


def read_secrets():
    try:
        return json.loads(secrets_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def settings_view():
    st = read_settings()
    base = backup_dir()
    dates = sorted((d.name for d in base.iterdir() if d.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.name)), reverse=True) \
        if base.is_dir() else []
    credits = None
    if jobsearch:
        try:
            db = jobsearch.connect(search_cfg())
            credits = jobsearch.kv_get(db, "theirstack_credits_left")
            db.close()
        except Exception:
            pass
    return {
        "backup": {**st, "auto_dir": str(auto_backup_dir()), "dir_in_use": str(base), "dates": dates[:60],
                   "last": dates[0] if dates else None},
        "theirstack": {"has_key": bool(read_secrets().get("THEIRSTACK_API_KEY")), "credits_left": credits},
    }


def save_settings(data):
    st = read_settings()
    if "backup_enabled" in data:
        st["backup_enabled"] = bool(data["backup_enabled"])
    if "backup_keep" in data:
        st["backup_keep"] = max(1, min(365, int(data["backup_keep"] or 30)))
    if "backup_dir" in data:
        d = str(data["backup_dir"] or "").strip().strip('"')
        if d:
            path = Path(d).expanduser()
            if not path.is_absolute():
                raise ValueError("Give the full folder path, e.g. D:\\Sprout backups")
            path.mkdir(parents=True, exist_ok=True)  # OSError -> reported to the user
        st["backup_dir"] = d
    write_settings(st)
    key = str(data.get("theirstack_api_key") or "").strip()
    if key or data.get("remove_theirstack_key"):
        sec = read_secrets()
        if key:
            sec["THEIRSTACK_API_KEY"] = key
        else:
            sec.pop("THEIRSTACK_API_KEY", None)
        secrets_path().write_text(json.dumps(sec, indent=2) + "\n", encoding="utf-8")
    return settings_view()


# ---------- daily backups ----------
BACKUP_FILES = ["applications.csv", "inbox.md", "master-resume.md", "learnings.md", "canva-layout.md",
                "settings.json", "collector/config.json"]
_last_backup = None


def auto_backup_dir():
    """OneDrive (so a backup survives the computer) unless Sprout's folder is already in OneDrive."""
    for var in ("OneDrive", "OneDriveConsumer"):
        od = os.environ.get(var)
        if od and Path(od).is_dir():
            od = Path(od).resolve()
            if od not in ROOT.parents:
                return od / "Sprout backups"
    return ROOT / "backups"


def backup_dir():
    chosen = read_settings()["backup_dir"]
    return Path(chosen) if chosen else auto_backup_dir()


def backup_today(force=False):
    """Once a day (or now, when forced): copy the tracker, inbox, CV, notes, job folders, settings and
    search data into a folder named after the date. Keeps the newest backup_keep days."""
    global _last_backup
    today = date.today().isoformat()
    st = read_settings()
    if not force and (_last_backup == today or not st["backup_enabled"]):
        return None
    _last_backup = today
    base = backup_dir()
    dest = base / today
    if dest.exists():
        if not force:
            return None
        shutil.rmtree(dest)  # "Back up now" replaces today's copy with a fresh one
    try:
        dest.mkdir(parents=True)
        for name in BACKUP_FILES:
            src = ROOT / name
            if src.exists():
                (dest / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest / name)
        db = ROOT / "collector" / "jobs.db"
        if db.exists():  # SQLite's own backup, safe while Sprout is using the file
            (dest / "collector").mkdir(exist_ok=True)
            src, out = sqlite3.connect(db), sqlite3.connect(dest / "collector" / "jobs.db")
            try:
                src.backup(out)
            finally:
                src.close()
                out.close()
        if (ROOT / "jobs").is_dir():
            shutil.copytree(ROOT / "jobs", dest / "jobs")
        old = sorted(d for d in base.iterdir() if d.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.name))
        for d in old[:-int(st["backup_keep"])]:
            shutil.rmtree(d, ignore_errors=True)
        print(f"Backed up to {dest}")
        return str(dest)
    except OSError as e:
        print(f"Backup failed: {e}")
        if force:
            raise
        return None


if __name__ == "__main__":
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"Sprout is already running at http://127.0.0.1:{PORT}")
        raise SystemExit(0)
    write_apps(read_apps())  # migrate the CSV to the current column set
    backup_today()
    print(f"Sprout running at http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    server.serve_forever()
