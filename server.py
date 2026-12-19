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
import subprocess
import sys
import threading
import time
import unicodedata
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "my-data"  # everything personal lives here; the rest of the folder is code
INBOX = DATA / "inbox.md"
CSV_PATH = DATA / "applications.csv"
UI = ROOT / "ui" / "index.html"
PORT = int(os.environ.get("SPROUT_PORT") or 8765)  # SPROUT_PORT: only for testing a second copy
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
    rows = [{c: (r.get(c) or "") for c in COLUMNS} | {k: v for k, v in r.items() if k and k not in COLUMNS} for r in rows]
    sync_history(rows, "file")  # picks up status changes made outside Sprout (e.g. by the AI)
    return rows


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
    sync_history(rows, "app")


# ---------- history.csv (stage history, for Insights) ----------
# One line per status change. The tracker only holds each job's current status; this keeps the path
# it took. Sprout is the only writer: on every tracker write ("app") and read ("file": a change made
# outside Sprout, e.g. by the AI) it compares each row's Status with its last logged one.
# Going back to the previous status on the same day counts as an undo and removes the last line.
HISTORY = DATA / "history.csv"
HIST_COLS = ["When", "ID", "Company", "Role", "Status", "Via"]
_hist_lock = threading.Lock()


def read_history():
    if not HISTORY.exists():
        return []
    with HISTORY.open(encoding="utf-8-sig", newline="") as f:
        return [{c: (r.get(c) or "") for c in HIST_COLS} for r in csv.DictReader(f)]


def _write_history(events):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=HIST_COLS, lineterminator="\n")
    w.writeheader()
    w.writerows(events)
    HISTORY.write_text(buf.getvalue(), encoding="utf-8", newline="\n")


def _is_date(s):
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", s or ""))


def _backfill(rows):
    """First run: rebuild a best-guess history from the dates already in the tracker."""
    events = []
    for r in rows:
        ev = lambda when, st: events.append({"When": when, "ID": r["ID"], "Company": r["Company"], "Role": r["Role"], "Status": st, "Via": "backfill"})
        added, applied, iv, last = (r.get(k, "") for k in ("Date Added", "Date Applied", "Interview Date", "Last Update"))
        st = r.get("Status") or "To Apply"
        if _is_date(added) and (not applied or added < applied):
            ev(added, "To Apply")
        if _is_date(applied):
            ev(applied, "Applied")
        if _is_date(iv) and st in ("Offer", "Rejected", "Withdrawn"):
            ev(min(iv, last) if _is_date(last) else iv, "Interviewing")
        prev = [e for e in events if e["ID"] == r["ID"]]
        if not prev or prev[-1]["Status"] != st:
            when = last if _is_date(last) else (prev[-1]["When"] if prev else (added if _is_date(added) else date.today().isoformat()))
            ev(when, st)
    return events


def sync_history(rows, via):
    try:
        with _hist_lock:
            if not HISTORY.exists():
                _write_history(_backfill(rows))
                return
            events = read_history()
            by_id = {}
            for e in events:
                by_id.setdefault(e["ID"], []).append(e)
            now = datetime.now().isoformat(timespec="minutes")
            changed = False
            for r in rows:
                st, mine = r.get("Status", ""), by_id.get(r.get("ID", ""), [])
                if not st or not r.get("ID") or (mine and mine[-1]["Status"] == st):
                    continue
                if len(mine) >= 2 and mine[-2]["Status"] == st and mine[-1]["When"][:10] == now[:10] and mine[-1]["Via"] != "backfill":
                    events.remove(mine[-1])  # an undo
                else:
                    last = r.get("Last Update", "")
                    when = now if via == "app" or not _is_date(last) or last == now[:10] else last
                    events.append({"When": when, "ID": r["ID"], "Company": r.get("Company", ""), "Role": r.get("Role", ""), "Status": st, "Via": via})
                changed = True
            if changed:
                _write_history(events)
    except Exception as e:  # history must never break the tracker
        print(f"History not updated: {e}")


def next_id(rows):
    ids = [int(r["ID"]) for r in rows if str(r.get("ID", "")).isdigit()]
    return str(max(ids, default=0) + 1)


# ---------- master-resume.md ----------

MASTER = DATA / "master-resume.md"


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


# ---------- profile-guide.md (how the AI writes the Profile box) ----------
# The user's rules and examples for the résumé Profile. Copied from the shipped starter on first run,
# edited in the My CV tab, read by every tailoring / review / apply run (see AGENTS.md).

PROFILE_GUIDE = DATA / "profile-guide.md"
PROFILE_GUIDE_START = ROOT / "docs" / "profile-guide.example.md"


def ensure_profile_guide():
    """Give a new user the starter guide. Never overwrites: an existing guide (even an empty one) is theirs."""
    if not PROFILE_GUIDE.exists() and PROFILE_GUIDE_START.exists():
        shutil.copyfile(PROFILE_GUIDE_START, PROFILE_GUIDE)


def profile_guide_view():
    ensure_profile_guide()
    if not PROFILE_GUIDE.exists():
        return {"body": "", "updated": None}
    return {"body": PROFILE_GUIDE.read_text(encoding="utf-8"),
            "updated": date.fromtimestamp(PROFILE_GUIDE.stat().st_mtime).isoformat()}


def save_profile_guide(body):
    PROFILE_GUIDE.write_text(str(body or "").rstrip("\n") + "\n", encoding="utf-8", newline="\n")
    return profile_guide_view()


# ---------- job folders (the Review popup) ----------
# Each tracked job can have jobs/<date>-<company>-<role>/ with posting.md, resume.md, cover-letter.md
# and notes.md. resume.md and cover-letter.md have one '## ' heading per Canva text box, so the popup
# shows one card per box. canva-layout.md gives the box names and their space limits.

JOBS_DIR = DATA / "jobs"
LAYOUT = DATA / "canva-layout.md"
DOC_FILES = {"resume": "resume.md", "cover": "cover-letter.md", "notes": "notes.md", "posting": "posting.md"}


def folder_slug(s, limit=40):
    s = re.sub(r"[^a-z0-9]+", "-", (jobsearch.fold(s) if jobsearch else (s or "").lower())).strip("-")
    return s[:limit].strip("-")


def job_folder(row):
    """The job's folder as a Path, only if it is inside my-data/jobs/ (the Folder column is plain text).
    The Folder column holds 'my-data/jobs/<name>'; an old 'jobs/<name>' value still works."""
    rel = (row.get("Folder") or "").strip().replace("\\", "/").strip("/")
    if not rel:
        return None
    path = ((DATA if rel.startswith("jobs/") else ROOT) / rel).resolve()
    return path if JOBS_DIR.resolve() in path.parents else None


def parse_limit(text):
    """Numbers out of a free-text limit like 'max 4 bullets, ~90 characters per line'."""
    t = (text or "").lower()
    lim = {}
    for key, pat in (("per_line", r"(\d+)\s*(?:char(?:acter)?s?|chars?)\s*(?:per|each|/|a)\s*(?:line|bullet)"),
                     ("chars", r"(\d+)\s*(?:char(?:acter)?s?)\b(?!\s*(?:per|each|/|a)\s*(?:line|bullet))"),
                     ("words", r"(\d+)\s*words?"), ("bullets", r"(\d+)\s*(?:bullets?|points?)"),
                     ("lines", r"(\d+)\s*lines?\b")):
        m = re.search(pat, t)
        if m:
            lim[key] = int(m.group(1))
    return lim


def read_layout():
    """{'resume': [(box, limit_text)], 'cover': [...]} from canva-layout.md:
    '## Resume' / '## Cover letter' sections with one '### Box name' per text box.
    A box whose text starts with 'Fixed' is already in the Canva template and the same for every job,
    so it is left out: no card, and no heading in new resume.md / cover-letter.md files."""
    out = {"resume": [], "cover": []}
    if not LAYOUT.exists():
        return out
    _, sections = split_master(LAYOUT.read_text(encoding="utf-8"))
    for heading, body in sections:
        h = heading.lower()
        kind = "cover" if "cover" in h or "lettre" in h else "resume" if ("resume" in h or "cv" in h.split()) else None
        if not kind:
            continue
        boxes = []
        for line in body.split("\n"):
            if line.startswith("### "):
                boxes.append([line[4:].strip(), []])
            elif boxes and line.strip():
                boxes[-1][1].append(line.strip().lstrip("-* ").strip())
        out[kind] += [(name, " ".join(lines)) for name, lines in boxes
                      if not (lines and lines[0].lower().startswith("fixed"))]
    return out


def _box_key(s):
    return re.sub(r"[^a-z0-9]", "", (jobsearch.fold(s) if jobsearch else (s or "").lower()))


def read_doc(path, layout_boxes):
    """Boxes of resume.md / cover-letter.md. A file without '## ' headings is one box (heading '')."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    pre, sections = split_master(text)
    limits = {_box_key(b): t for b, t in layout_boxes}
    if not sections:
        body = re.sub(r"^# .*\n?", "", pre.strip("\n"), count=1).strip("\n")
        return {"exists": path.exists(), "boxes": [{"heading": "", "body": body, "limit_text": "", "limit": {}}]}
    boxes = []
    for h, b in sections:
        lt = limits.get(_box_key(h), "")
        boxes.append({"heading": h, "body": b.strip("\n"), "limit_text": lt, "limit": parse_limit(lt)})
    return {"exists": True, "boxes": boxes}


def save_box(path, heading, body):
    """Replace one '## heading' section's text (or the whole file when heading is '')."""
    body = (body or "").rstrip("\n")
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    pre, sections = split_master(text)
    if not heading:
        title = re.match(r"^# .*", pre.strip("\n"))
        out = (title.group(0) + "\n\n" if title and not sections else "") + body
    else:
        for s in sections:
            if s[0] == heading:
                s[1] = "\n" + body + "\n"
                break
        else:
            if sections:
                sections[-1][1] = sections[-1][1].rstrip("\n") + "\n"
            sections.append([heading, "\n" + body + "\n"])
        out = join_master(pre, sections)
    path.write_text(out.rstrip("\n") + "\n", encoding="utf-8", newline="\n")


def job_docs(row):
    folder = job_folder(row)
    layout = read_layout()
    if not folder or not folder.is_dir():
        return {"folder": row.get("Folder") or "", "exists": False}
    read = lambda k: (folder / DOC_FILES[k]).read_text(encoding="utf-8") if (folder / DOC_FILES[k]).exists() else ""
    return {"folder": row.get("Folder"), "exists": True,
            "resume": read_doc(folder / DOC_FILES["resume"], layout["resume"]),
            "cover": read_doc(folder / DOC_FILES["cover"], layout["cover"]),
            "posting": read("posting"), "notes": read("notes"),
            "ai_note": (folder / AI_NOTE_FILE).read_text(encoding="utf-8").strip() if (folder / AI_NOTE_FILE).exists() else "",
            "review": (folder / REVIEW_FILE).read_text(encoding="utf-8") if (folder / REVIEW_FILE).exists() else "",
            "review_updated": _mtime(folder / REVIEW_FILE),
            "resume_updated": _mtime(folder / DOC_FILES["resume"]),
            "cover_updated": _mtime(folder / DOC_FILES["cover"]),
            "pdfs": {k: _mtime(folder / f) for k, f in PDF_FILES.items()},
            "canva": read_canva_link(folder)}


def read_canva_link(folder):
    """{'design_id', 'edit_url', 'updated', 'archived'} written by "Build in Canva" (and "archived", the date it was
    moved to the archive folder, by an archive run), or None."""
    try:
        d = json.loads((folder / CANVA_FILE).read_text(encoding="utf-8"))
        return {k: str(d.get(k) or "") for k in ("design_id", "edit_url", "updated", "archived")} if d.get("edit_url") else None
    except (OSError, ValueError, AttributeError):
        return None


def _mtime(path):
    """A file's last change as local ISO time, or None if it doesn't exist."""
    return datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds") if path.exists() else None


AI_NOTE_FILE = ".ai-note.txt"   # the note given with the last "Tailor with AI" run
CANVA_FILE = "canva.json"        # this job's Canva copy of the template, written by "Build in Canva"
REVIEW_FILE = "review.md"        # the AI's review of the CV (CV Review tab), shape in AGENTS.md
ATS_REPORT = "ats-report.md"     # scripts/ats_check.py's report, made by Sprout before a review run
PDF_FILES = {"resume": "resume.pdf", "cover": "cover-letter.pdf"}  # exported from Canva, dropped in CV Review
PDF_MAX = 25 * 1024 * 1024
ALT_HEADING = "Alternatives"     # spare Experience bullets at the end of resume.md; not a Canva box


def _ensure_alternatives(folder):
    """Older job folders have no Alternatives section: add the empty heading so the AI fills it."""
    path = folder / DOC_FILES["resume"]
    if path.exists():
        text = path.read_text(encoding="utf-8")
        if not re.search(rf"^## {ALT_HEADING}\s*$", text, re.M):
            path.write_text(text.rstrip("\n") + f"\n\n## {ALT_HEADING}\n\n", encoding="utf-8", newline="\n")


def create_job_folder(row, posting=None):
    """Make my-data/jobs/<date>-<company>-<role>/ with the posting and empty boxes from canva-layout.md.
    Files that already exist are left alone. Returns the Folder value for the tracker."""
    name = "-".join(x for x in (row.get("Date Added") or date.today().isoformat(),
                                folder_slug(row.get("Company"), 30), folder_slug(row.get("Role"), 40)) if x)
    folder = JOBS_DIR / name
    folder.mkdir(parents=True, exist_ok=True)
    layout = read_layout()
    title = " - ".join(x for x in (row.get("Company"), row.get("Role")) if x) or "Job"

    def write_new(fname, text):
        if not (folder / fname).exists():
            (folder / fname).write_text(text.rstrip("\n") + "\n", encoding="utf-8", newline="\n")

    links = [f"Link: {row['Link']}"] if row.get("Link") else []
    if posting and posting.get("company_link"):
        links.append(f"Company link: {posting['company_link']}")
    write_new("posting.md", "\n".join([f"# {title}", *links, "", (posting or {}).get("text", "")]))
    for kind, label in (("resume", "Resume"), ("cover", "Cover letter")):
        boxes = "".join(f"\n## {b}\n\n" for b, _ in layout[kind] + ([(ALT_HEADING, "")] if kind == "resume" else []))
        write_new(DOC_FILES[kind], f"# {label} - {title}\n{boxes}")
    write_new("notes.md", f"# Notes - {title}\n\nFit:\n\nMatched keywords:\n\nGaps:\n\nTalking points:\n")
    return "my-data/jobs/" + name


def begin_from_inbox(inbox_id, data):
    """Inbox 'Begin': tracker row (To Apply) + job folder, then the posting leaves the inbox.
    If the same company + role (or link) is already tracked, that row is reused."""
    items = read_inbox()
    post = next((i for i in items if i["id"] == inbox_id), None)
    if not post:
        return None
    rows = read_apps()
    fields = {k: str(v).strip() for k, v in (data.get("row") or {}).items() if k in COLUMNS and k != "ID"}
    key = lambda c, r: (_company_key(c) if jobsearch else (c or "").lower(), (r or "").strip().lower())
    row = next((r for r in rows if (fields.get("Link") and _url_key(r.get("Link")) == _url_key(fields["Link"]))
                or (fields.get("Company") and key(r.get("Company"), r.get("Role")) == key(fields.get("Company"), fields.get("Role")))), None)
    if row is None:
        row = {c: "" for c in COLUMNS} | fields
        row["ID"] = next_id(rows)
        row["Date Added"] = date.today().isoformat()
        row["Status"] = "To Apply"
        rows.append(row)
    if not job_folder(row) or not job_folder(row).is_dir():
        row["Folder"] = create_job_folder(row, post)
    row["Last Update"] = date.today().isoformat()
    write_apps(rows)
    write_inbox([i for i in items if i["id"] != inbox_id])
    return row


# ---------- insights (the Insights tab) ----------
# One record per job that was applied to, with the facts the charts count. The page does the counting.
REPLIES = {"Heard Back", "Interviewing", "Offer", "Rejected"}  # any answer counts as a reply, a no too
FR_WORDS = {"le", "la", "les", "des", "et", "vous", "nous", "pour", "avec", "une", "dans", "est", "sur", "votre"}
EN_WORDS = {"the", "and", "you", "we", "for", "with", "our", "your", "are", "will", "to", "of", "in", "is"}


def _posting_body(posting):
    """posting.md without Sprout's own lines (title, links, Search's keyword hints), so only the ad's words are left."""
    return "\n".join(l for l in (posting or "").splitlines()
                     if not re.match(r"^(#|Link:|Company link:|Found with Sprout Search|Have:|Missing:|Check:)", l))


def _ad_language(text):
    words = re.findall(r"[a-zà-ÿ']+", (text or "").lower())
    fr, en = sum(w in FR_WORDS for w in words), sum(w in EN_WORDS for w in words)
    if fr + en < 15:
        return "Unknown"
    return "French" if fr >= en else "English"


def _place(loc):
    l = jobsearch.fold(loc or "") if jobsearch else (loc or "").lower()
    if re.search(r"remote|teletravail|full remote|a distance", l):
        return "Remote"
    if re.search(r"hybrid|hybride", l):
        return "Hybrid"
    city = re.sub(r"\s*\d+.*$", "", (loc or "").split(",")[0]).strip()  # "Lyon 09, Auvergne..." -> "Lyon"
    return city or "Unknown"


def _days(a, b):
    try:
        return (date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days
    except ValueError:
        return None


def insights():
    rows, hist = read_apps(), read_history()
    by_id = {}
    for e in hist:
        by_id.setdefault(e["ID"], []).append(e)
    cfg = None
    if jobsearch:
        try:
            cfg = search_cfg()
        except Exception:
            cfg = None
    out = []
    for r in rows:
        events = by_id.get(r["ID"], [])
        seen = {e["Status"] for e in events} | {r["Status"]}
        applied = r.get("Date Applied") or next((e["When"][:10] for e in events if e["Status"] == "Applied"), "")
        if not _is_date(applied) or r["Status"] == "To Apply":
            continue  # Insights starts at "applied"
        reply = next((e for e in events if e["Status"] in REPLIES and e["When"][:10] >= applied), None)
        reply_day = reply["When"][:10] if reply else (r.get("Last Update") if r["Status"] in REPLIES else "")
        rd = _days(applied, reply_day) if reply_day else None
        posting, title = "", r.get("Role", "")
        folder = job_folder(r)
        if folder and (folder / "posting.md").exists():
            posting = (folder / "posting.md").read_text(encoding="utf-8")
        body = _posting_body(posting)
        gaps, role_type = [], "Other"
        if cfg:
            if body.strip():
                gaps = [g for g in cfg["_matcher"].match(title, body).get("missing", []) if "(you:" not in g]
            groups = jobsearch.groups_for_title(cfg, title)
            role_type = groups[0] if groups else "Other"
        fit = (r.get("Fit (1-5)") or "").strip()[:1]
        out.append({
            "id": r["ID"], "company": r["Company"], "title": title, "status": r["Status"],
            "source": (r.get("Source") or "").strip() or "Unknown", "fit": int(fit) if fit.isdigit() else None,
            "place": _place(r.get("Location")), "lang": _ad_language(body), "role_type": role_type,
            "applied": applied, "replied": bool(seen & REPLIES),
            "reply_days": max(0, rd) if rd is not None else None,
            "reply_approx": bool(reply and reply["Via"] == "backfill") or (not reply and rd is not None),
            "interview": bool(seen & {"Interviewing", "Offer"}) or bool(r.get("Interview Date")),
            "offer": "Offer" in seen, "gaps": gaps,
        })
    return {"today": date.today().isoformat(), "jobs": out}


# ---------- job search (collector/) ----------
# The Search tab: fetch ads from TheirStack and Techmap, match them against master-resume.md, keep or skip.
# Keeping a job adds it to inbox.md, so "process the inbox" tailors it like any other posting.

sys.path.insert(0, str(ROOT / "collector"))
try:
    import collector as jobsearch
except Exception as e:  # Sprout still works without the collector folder
    jobsearch, JOBSEARCH_ERROR = None, f"{type(e).__name__}: {e}"
AI_CHECK_IMPORT_ERROR = ""
try:
    import ai_check
except Exception as e:  # Search still works without the AI check: keyword match only
    ai_check, AI_CHECK_IMPORT_ERROR = None, f"{type(e).__name__}: {e}"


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
    no_licence = cfg["criteria"].get("no_driving_licence", False)
    inbox_ids = {i["id"] for i in read_inbox()}
    for j in rows:
        j["feed"] = jobsearch.feed_of(j)  # the Search tab: french or remote
        j["tracked"] = j["id"] in tracked
        j["applied"], j["applied_on"] = tracker_status(j, apps)
        j["needs_licence"] = no_licence and cfg["_matcher"].match(j["title"], j["description"]).get("licence") == "required"
        j["listed"] = not (j["tracked"] and hide) and not j["needs_licence"]
        # where a kept job is now: still waiting in the inbox, or already moved to the tracker by Claude
        j["in_inbox"] = bool(j.get("inbox_id")) and j["inbox_id"] in inbox_ids
        j["in_tracker"] = any(_url_key(j["url"]) and _url_key(j["url"]) == _url_key(r.get("Link"))
                              or _same_job(j["company"], j["title"], r.get("Company"), r.get("Role")) for r in apps)
    return rows


def _in_filter(j, f):
    if j["status"] == "removed":
        return False
    if f == "applied":
        return bool(j["applied"])
    if j["applied"] and f != "all":  # once applied it lives under Applied, not still under Kept / New / Skipped
        return False
    return j["listed"] and (f == "all" or j["status"] == f)


SEARCH_FILTERS = ("all", "new", "kept", "skipped", "applied")


def search_mark_seen(cfg, ids=None, feed=None):
    """Mark jobs as read: the given ids, or every unread job when ids is None (only one tab's with feed)."""
    db = jobsearch.connect(cfg)
    if ids is None and feed in jobsearch.FEEDS:
        db.execute("UPDATE jobs SET seen=1 WHERE seen=0 AND COALESCE(feed, 'french')=?", (feed,))
    elif ids is None:
        db.execute("UPDATE jobs SET seen=1 WHERE seen=0")
    else:
        db.executemany("UPDATE jobs SET seen=1 WHERE id=?", [(str(i),) for i in ids])
    db.commit()
    db.close()


def _counts(jobs):
    counts = {f: sum(_in_filter(j, f) for j in jobs) for f in SEARCH_FILTERS}
    counts["unread"] = sum(1 for j in jobs if _in_filter(j, "all") and not j["seen"])
    return counts


def search_meta(cfg, feed=None):
    """Counts for one Search tab (feed), or for all jobs; `feeds` always has both tabs' counts, and
    `remote_groups` says whether a Remote title group exists (without one, the Remote tab explains how to add it)."""
    jobs = _all_jobs(cfg)
    by_feed = {f: [j for j in jobs if j["feed"] == f] for f in jobsearch.FEEDS}
    counts = _counts(by_feed[feed] if feed in jobsearch.FEEDS else jobs)
    db = jobsearch.connect(cfg)
    last = db.execute("SELECT at FROM runs WHERE error IS NULL AND source != 'sample' ORDER BY at DESC LIMIT 1").fetchone()
    meta = {
        "counts": counts,
        "feeds": {f: _counts(js) for f, js in by_feed.items()},
        "remote_groups": bool(cfg["criteria"].get("remote_keywords")),
        "tracked": sum(j["tracked"] for j in jobs),
        "licence_hidden": sum(1 for j in jobs if j["needs_licence"] and j["status"] != "removed"),
        "hide_tracked": hide_tracked_on(cfg),
        "fetches_today": jobsearch.fetches_today(db),
        "fetch_limit": cfg.get("fetch_limit_per_day", 1),
        "credits_left": jobsearch.kv_get(db, "theirstack_credits_left"),
        "jobs_per_search": cfg["sources"].get("theirstack", {}).get("max_jobs_per_run", 10),
        "last_fetch": last[0] if last else None,
        "has_theirstack_key": bool(cfg["_secrets"].get("THEIRSTACK_API_KEY")),
        "theirstack_on": source_on(cfg, "theirstack"),
        "has_key": bool(cfg["_secrets"].get("THEIRSTACK_API_KEY") or cfg["_secrets"].get("TECHMAP_RAPIDAPI_KEY")
                        or pi_meta(cfg)["ready"]),
        "techmap": techmap_meta(cfg, db),
        "pi": pi_meta(cfg),
    }
    db.close()
    return meta


def source_on(cfg, name):
    """TheirStack and Techmap are on unless switched off in Settings (sources.<name>.enabled = false)."""
    return cfg["sources"].get(name, {}).get("enabled", True) is not False


def pi_meta(cfg):
    """The Raspberry Pi source: set up (address + key saved) and switched on?"""
    url, key = jobsearch.pi_settings(cfg)
    on = cfg["sources"].get("pi", {}).get("enabled") is True
    return {"url": url, "has_key": bool(key), "on": on, "ready": bool(on and url and key)}


def pi_test():
    """Ask the Pi for /health, for the Settings card's Test button."""
    try:
        h = jobsearch.pi_get(search_cfg(), "/health")
    except jobsearch.SkipSource as e:
        return {"ok": False, "message": str(e)}
    if not isinstance(h, dict):
        return {"ok": False, "message": "The Pi answered, but not with jobhub's /health. Is that the right address?"}
    last = (h.get("last_run") or "")[:16].replace("T", " ")
    msg = f"Connected as {h.get('user')}. {h.get('ads', 0)} ads on the Pi" + (f", last run {last} UTC." if last else ", no run yet.")
    if h.get("last_error"):
        msg += f" Last error: {h['last_error']}"
    return {"ok": not h.get("last_error"), "message": msg, "health": h}


def techmap_meta(cfg, db):
    """Techmap's monthly request meter: None when there's no key."""
    if not cfg["_secrets"].get("TECHMAP_RAPIDAPI_KEY"):
        return None
    used, cap = jobsearch.techmap_used(cfg, db)
    q = jobsearch.techmap_quota(db)
    return {"used": used, "cap": cap, "reset_at": (q or {}).get("reset_at"),
            "on": source_on(cfg, "techmap")}


def search_jobs(cfg, status, feed=None):
    if status not in SEARCH_FILTERS:
        status = "new"
    jobs = [j for j in _all_jobs(cfg) if _in_filter(j, status) and (feed not in jobsearch.FEEDS or j["feed"] == feed)]
    for j in jobs:
        j["site"] = jobsearch.source_label(j)
        j["match"] = cfg["_matcher"].match(j["title"], j["description"])
        j["groups"] = jobsearch.groups_for_title(cfg, j["title"], j["feed"])
    apply_ai_checks(cfg, jobs)
    try:
        ai_check_start()
    except Exception as e:
        print(f"AI check not started: {type(e).__name__}: {e}", file=sys.stderr)
    jobs.sort(key=lambda j: (not j["applied"], not j["tracked"], j["match"]["fit"] is not None, j["match"]["fit"] or 0, j["posted"] or ""), reverse=True)
    return jobs


def search_set_status(cfg, job_id, status):
    """Keep -> add to the inbox; moving it back out of kept removes that inbox entry."""
    db = jobsearch.connect(cfg)
    row = jobsearch.set_status(cfg, db, job_id, status)
    db.execute("UPDATE jobs SET seen=1 WHERE id=?", (job_id,))
    in_inbox = bool(row.get("inbox_id")) and any(i["id"] == row["inbox_id"] for i in read_inbox())
    if status == "kept" and not in_inbox:  # new keep, or kept again after its inbox entry was removed
        m = cfg["_matcher"].match(row["title"], row["description"])
        apply_ai_checks(cfg, [{"id": row["id"], "title": row["title"], "description": row["description"], "match": m}])
        site = jobsearch.source_label(row) or row["source"]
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


# ---------- People (who to contact about a job) ----------
# The People popup lists the people worth contacting about a job: the hiring team TheirStack gives with
# LinkedIn ads (stored with the job in jobs.db), plus people the user adds. Sprout never logs into LinkedIn
# or sends anything: it builds search links, drafts notes (with the AI if set up) and keeps a log.
CONTACTS = DATA / "contacts.json"
PEOPLE_STATUSES = ["To contact", "Sent", "Accepted", "Replied"]
PEOPLE_FIELDS = ("name", "role", "linkedin", "company", "status", "kind", "draft", "sent_on", "follow_up",
                 "note", "search_id", "app_id", "job_title", "source")
PEOPLE_KINDS = {  # what the draft is for -> (label for the prompt, character limit)
    "note": ("a LinkedIn connection request note", 300),
    "message": ("a LinkedIn message to send once they have accepted the connection", 900),
    "referral": ("a message to someone the user already knows, asking for a short chat or a referral", 900),
}
PEOPLE_AI_TIMEOUT = 4 * 60
_contacts_lock = threading.Lock()


def _fold(s):
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def _co_key(s):
    return re.sub(r"[^a-z0-9]", "", _fold(s))


def _li_key(u):
    """A LinkedIn profile link reduced to 'linkedin.com/in/<name>', so the same person matches however it was copied."""
    u = (u or "").strip().lower().split("?")[0].split("#")[0].rstrip("/")
    u = re.sub(r"^https?://", "", u)
    return re.sub(r"^([a-z]{2,3}\.|www\.)?linkedin\.com", "linkedin.com", u)


def _person_key(p):
    return _li_key(p.get("linkedin")) or (_co_key(p.get("company")) + ":" + _fold(p.get("name")).strip())


def read_contacts():
    try:
        data = json.loads(CONTACTS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [p for p in (data.get("people") if isinstance(data, dict) else data) or [] if isinstance(p, dict)]


def write_contacts(people):
    CONTACTS.write_text(json.dumps({"_help": "People to contact about jobs, kept by Sprout's People popup.",
                                    "people": people}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _clean_person(data, old=None):
    p = dict(old or {})
    for k in PEOPLE_FIELDS:
        if k in data:
            p[k] = str(data[k] or "").strip() if k != "draft" else str(data[k] or "")
    if p.get("linkedin") and not re.match(r"^https?://", p["linkedin"]):
        p["linkedin"] = "https://" + p["linkedin"]
    if p.get("status") not in PEOPLE_STATUSES:
        p["status"] = "To contact"
    if p.get("kind") not in PEOPLE_KINDS:
        p["kind"] = "note"
    return p


def people_add(data):
    """Add a person (from the hiring team or by hand). The same person twice (same LinkedIn link, or same
    name at the same company) updates the one already saved."""
    if not str(data.get("name") or "").strip() and not str(data.get("linkedin") or "").strip():
        raise ValueError("Give at least a name or a LinkedIn link.")
    with _contacts_lock:
        people = read_contacts()
        new = _clean_person(data)
        old = next((p for p in people if _person_key(p) == _person_key(new)), None)
        if old:
            old.update({k: v for k, v in _clean_person(data, old).items() if k in data or k not in old})
            old["updated"] = date.today().isoformat()
            write_contacts(people)
            return old
        new.update(id=secrets.token_hex(4), added=date.today().isoformat(), updated=date.today().isoformat())
        new.setdefault("source", "Added by you")
        people.append(new)
        write_contacts(people)
        return new


def people_update(pid, data):
    with _contacts_lock:
        people = read_contacts()
        p = next((x for x in people if x.get("id") == pid), None)
        if not p:
            return None
        p.update(_clean_person(data, p))
        p["updated"] = date.today().isoformat()
        write_contacts(people)
        return p


def people_delete(pid):
    with _contacts_lock:
        people = read_contacts()
        write_contacts([p for p in people if p.get("id") != pid])


def _search_job(sid):
    if not (sid and jobsearch):
        return None
    try:
        db = jobsearch.connect(search_cfg())
        r = db.execute("SELECT * FROM jobs WHERE id=?", (sid,)).fetchone()
        db.close()
        return dict(r) if r else None
    except Exception as e:
        print(f"People: couldn't read search job {sid}: {e}", file=sys.stderr)
        return None


def _search_id_in(text):
    """The Search id a tracker row came from ('Found with Sprout Search, id ts-123' in its Notes)."""
    m = re.search(r"\bid ([a-z]{2,8}-[A-Za-z0-9_.-]+)", text or "")
    return m.group(1).rstrip(".") if m else None


def _plain_title(title):
    """'Customer Success Manager (H/F)' -> 'Customer Success Manager', for searches."""
    t = re.sub(r"\((?:[hfmwx]\s*/\s*[hfmwx](?:\s*/\s*[hfmwx])?|cdi|cdd)\)|\b[hf]\s*/\s*[hf]\b", " ", title or "", flags=re.I)
    return " ".join(re.sub(r"[-–|,].*$", "", t).split())


def _schools():
    """School names from the CV's Education section ('### Master ... | ESDES Business School, UCLy' -> 'ESDES Business School')."""
    text = MASTER.read_text(encoding="utf-8") if MASTER.exists() else ""
    _, sections = split_master(text)
    out = []
    for h, body in sections:
        if _fold(h).strip() in ("education", "formation", "formations", "education and training"):
            for line in body.splitlines():
                if line.startswith("### ") and "|" in line:
                    school = line.split("|", 1)[1].split(",")[0].strip()
                    if school and school not in out:
                        out.append(school)
    return out[:2]


def people_links(company, title, company_linkedin=""):
    """Searches that open in the user's own browser. Sprout doesn't fetch them (LinkedIn needs a login)."""
    if not company:
        return []
    from urllib.parse import quote
    li = lambda q: "https://www.linkedin.com/search/results/people/?keywords=" + quote(q)
    role = _plain_title(title)
    words = role.split()
    team = " ".join(w for w in words if _fold(w) not in ("manager", "specialist", "charge", "chargee", "senior", "junior", "lead")) or role
    links = [
        {"label": f"Recruiters at {company}", "url": li(f'{company} (recruiter OR "talent acquisition" OR recrutement OR RH)')},
        {"label": f"{team} at {company}" if team else f"People at {company}", "url": li(f"{company} {team}".strip())},
        {"label": "Possible managers", "url": li(f'{company} {team} (head OR director OR directrice OR directeur OR responsable OR VP)'.strip())},
    ]
    for s in _schools():
        links.append({"label": f"{s} alumni there", "url": li(f'{company} "{s}"')})
    if company_linkedin:
        links.append({"label": "Company page, People tab", "url": company_linkedin.rstrip("/") + "/people/"})
    links.append({"label": "Profiles via Google", "url": "https://www.google.com/search?q=" +
                  quote(f'site:linkedin.com/in "{company}" "{role}"' if role else f'site:linkedin.com/in "{company}"')})
    return links


def people_context(search_id=None, app_id=None):
    """Everything the People popup shows for one job: saved people at that company, the ad's hiring team
    not saved yet (suggested), search links and the ad's language."""
    row = next((r for r in read_apps() if r["ID"] == app_id), None) if app_id else None
    sid = search_id or (_search_id_in(row.get("Notes")) if row else None)
    job = _search_job(sid)
    if not row and not job:
        return None
    company = (row or {}).get("Company") or (job or {}).get("company") or ""
    title = (row or {}).get("Role") or (job or {}).get("title") or ""
    posting = _people_posting(row, job)
    ckey = _co_key(company)
    saved = [p for p in read_contacts() if (ckey and _co_key(p.get("company")) == ckey)
             or (app_id and p.get("app_id") == app_id) or (sid and p.get("search_id") == sid)]
    keys = {_person_key(p) for p in saved}
    try:
        team = json.loads((job or {}).get("hiring_team") or "[]")
    except ValueError:
        team = []
    suggested = []
    for t in team:
        s = {"name": t.get("name", ""), "role": t.get("role", ""), "linkedin": t.get("linkedin", ""), "company": company,
             "source": "Hiring team", "status": "", "suggested": True}
        if _person_key(s) not in keys:
            keys.add(_person_key(s))
            suggested.append(s)
    return {"company": company, "title": title, "title_plain": _plain_title(title) or title, "location": (row or {}).get("Location") or (job or {}).get("location") or "",
            "search_id": sid, "app_id": app_id or "", "lang": _ad_language(posting), "has_posting": bool(posting.strip()),
            "people": saved + suggested, "links": people_links(company, title, (job or {}).get("company_linkedin") or ""),
            "statuses": PEOPLE_STATUSES, "ai": _people_ai_ready()}


def _people_posting(row, job):
    folder = job_folder(row) if row else None
    if folder and (folder / "posting.md").exists():
        return (folder / "posting.md").read_text(encoding="utf-8")
    return (job or {}).get("description") or ""


def _people_ai_ready():
    st = read_settings()
    return {"found": bool(find_cli(st["ai_tool"], st["ai_path"])), "name": AI_TOOLS[st["ai_tool"]]}


def people_prompt(ctx, person, kind, posting, note=""):
    what, limit = PEOPLE_KINDS[kind]
    master = MASTER.read_text(encoding="utf-8") if MASTER.exists() else ""
    learn = DATA / "learnings.md"
    learnings = learn.read_text(encoding="utf-8") if learn.exists() else ""
    lang = ctx["lang"] if ctx["lang"] != "Unknown" else "the language of the job ad"
    who = ", ".join(x for x in (person.get("name"), person.get("role")) if x) or "someone at the company"
    return f"""You write short networking messages for a job seeker. Write {what}, from the job seeker to {who} at {ctx['company']},
about the job "{ctx['title']}".

Rules:
- Write in {lang}. Use the person's first name. Plain text only: no subject line, no quotes, no markdown, no signature placeholder.
- At most {limit} characters, counting spaces.{" Aim for 220 to 290." if kind == "note" else " Three to five short sentences."}
- Never invent anything. Every fact about the job seeker must come from the CV below; every fact about the job from the ad.
- Be specific: name one concrete thing from the ad (a task, product, client type or challenge) and one matching fact from
  the CV, ideally with a number. Generic praise ("I'm passionate about...", "your impressive company") is not allowed.
- Sound like a person, not a template: no "I hope this message finds you well", no "I came across your profile".
- {"End with a light, easy ask (connect, or a 10-minute chat)." if kind != "referral" else "Ask for a short chat about the team, or a referral if they think it fits. Make it easy to say no."}
- Say the job seeker has applied only if the ad is in their tracker as Applied: {"yes" if ctx.get("applied") else "no, say they are interested / applying"}.
{f"- The job seeker's own instructions for this message: {note}" if note.strip() else ""}

Answer with the message only.

=== Job ad ===
{posting[:7000]}

=== The job seeker's CV (the only source of facts about them) ===
{master[:20000]}

=== The job seeker's writing preferences (follow them where they apply) ===
{learnings[:4000]}
"""


def people_draft(data):
    """Have the AI write a note for one person. Runs while the request waits (well under a minute usually)."""
    st = read_settings()
    tool, exe = st["ai_tool"], find_cli(st["ai_tool"], st["ai_path"])
    if not exe:
        raise RuntimeError(f"{AI_TOOLS[tool]} isn't set up on this computer (Settings > AI assistant).")
    ctx = people_context(data.get("search_id"), data.get("app_id"))
    if not ctx:
        raise LookupError("That job isn't in Search or the Tracker any more.")
    row = next((r for r in read_apps() if r["ID"] == ctx["app_id"]), None) if ctx["app_id"] else None
    ctx["applied"] = bool(row and row.get("Date Applied"))
    kind = data.get("kind") if data.get("kind") in PEOPLE_KINDS else "note"
    posting = _people_posting(row, _search_job(ctx["search_id"]))
    prompt = people_prompt(ctx, data, kind, posting, str(data.get("instructions") or ""))
    tmp = Path(os.environ.get("TEMP") or "/tmp") / "sprout-people"
    tmp.mkdir(exist_ok=True)  # an empty folder: no AGENTS.md or project files for the AI to pick up
    out_file = tmp / f"draft-{secrets.token_hex(4)}.txt"
    try:
        p = subprocess.run(ai_check_cmd(tool, exe, out_file), input=prompt, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", cwd=tmp, timeout=PEOPLE_AI_TIMEOUT, env=_ai_env(),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        text = out_file.read_text(encoding="utf-8", errors="replace") if out_file.exists() else p.stdout
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{AI_TOOLS[tool]} took too long. Try again in a minute.") from None
    finally:
        out_file.unlink(missing_ok=True)
    text = re.sub(r"^```\w*\n?|\n?```$", "", (text or "").strip()).strip().strip('"“”').strip()
    if p.returncode != 0 or not text:
        tail = " ".join(((p.stderr or "") + " " + (p.stdout or "")).split())[-300:]
        raise RuntimeError(f"{AI_TOOLS[tool]} didn't write a note (exit {p.returncode}). {tail}")
    return {"text": text, "kind": kind, "limit": PEOPLE_KINDS[kind][1]}


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _search_get(self, p):
        cfg = search_cfg()
        q = parse_qs(urlparse(self.path).query)
        if p == ["api", "search", "jobs"]:
            self._json(search_jobs(cfg, q.get("status", ["new"])[0], q.get("feed", [None])[0]))
        elif p == ["api", "search", "ai"]:
            self._json(ai_check_status())
        elif p == ["api", "search", "meta"]:
            self._json(search_meta(cfg, q.get("feed", [None])[0]))
        elif p == ["api", "search", "settings"]:
            self._json(jobsearch.get_settings(cfg))
        else:
            self._json({"error": "not found"}, 404)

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
        elif p == ["api", "insights"]:
            self._json(insights())
        elif p[:2] == ["api", "search"]:
            if not jobsearch:
                return self._json({"error": f"Job search isn't available: {JOBSEARCH_ERROR}"}, 500)
            try:
                self._search_get(p)
            except Exception as e:  # say what went wrong: the page shows it
                import traceback
                where = traceback.extract_tb(e.__traceback__)[-1]
                self._json({"error": f"{type(e).__name__}: {e} ({Path(where.filename).name}, line {where.lineno})"}, 500)
        elif len(p) == 4 and p[:2] == ["api", "applications"] and p[3] == "docs":
            row = next((r for r in read_apps() if r["ID"] == p[2]), None)
            self._json(job_docs(row) if row else {"error": "not found"}, 200 if row else 404)
        elif len(p) == 5 and p[:2] == ["api", "applications"] and p[3] == "pdf" and p[4] in PDF_FILES:
            row = next((r for r in read_apps() if r["ID"] == p[2]), None)
            folder = job_folder(row) if row else None
            path = folder / PDF_FILES[p[4]] if folder else None
            if not path or not path.exists():
                return self._json({"error": "No PDF yet."}, 404)
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)
        elif p == ["api", "people"]:
            self._json({"people": read_contacts(), "statuses": PEOPLE_STATUSES})
        elif p == ["api", "people", "context"]:
            q = parse_qs(urlparse(self.path).query)
            ctx = people_context((q.get("search") or [None])[0], (q.get("app") or [None])[0])
            self._json(ctx if ctx else {"error": "That job isn't in Search or the Tracker any more."}, 200 if ctx else 404)
        elif p == ["api", "settings"]:
            self._json(settings_view())
        elif p == ["api", "version"]:
            self._json(version_view("refresh" in parse_qs(urlparse(self.path).query)))
        elif p == ["api", "linkedin"]:
            self._json(linkedin_view())
        elif p == ["api", "ai"]:
            st = read_settings()
            self._json({"runs": AI_RUNS, "tool": st["ai_tool"], "name": AI_TOOLS[st["ai_tool"]],
                        "found": bool(find_cli(st["ai_tool"], st["ai_path"]))})
        elif p == ["api", "linkedin", "pdf"]:
            if not LINKEDIN_PDF.exists():
                return self._json({"error": "No LinkedIn PDF yet."}, 404)
            body = LINKEDIN_PDF.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif p == ["api", "data", "export"]:
            try:
                name, body = export_zip()
            except OSError as e:
                return self._json({"error": f"Export failed: {e.strerror or e}"}, 500)
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif p == ["api", "profile-guide"]:
            self._json(profile_guide_view())
        elif p == ["api", "master"]:
            text = MASTER.read_text(encoding="utf-8") if MASTER.exists() else ""
            pre, sections = split_master(text)
            self._json({"preamble": pre, "sections": [{"heading": h, "body": b.strip("\n")} for h, b in sections]})
        else:
            self._json({"error": "not found"}, 404)

    def do_PUT(self):
        p = self._parts()
        if p == ["api", "linkedin", "pdf"]:  # raw PDF bytes, not JSON
            n = int(self.headers.get("Content-Length") or 0)
            if not n or n > 25 * 1024 * 1024:
                return self._json({"error": "The PDF is empty or too big (25 MB max)."}, 400)
            body = self.rfile.read(n)
            if not body.startswith(b"%PDF"):
                return self._json({"error": "That file isn't a PDF."}, 400)
            LINKEDIN_PDF.write_bytes(body)
            return self._json(linkedin_view())
        if len(p) == 5 and p[:2] == ["api", "applications"] and p[3] == "pdf" and p[4] in PDF_FILES:  # raw PDF bytes
            row = next((r for r in read_apps() if r["ID"] == p[2]), None)
            folder = job_folder(row) if row else None
            if not folder or not folder.is_dir():
                return self._json({"error": "This job has no folder yet."}, 404)
            n = int(self.headers.get("Content-Length") or 0)
            if not n or n > PDF_MAX:
                return self._json({"error": "The PDF is empty or too big (25 MB max)."}, 400)
            body = self.rfile.read(n)
            if not body.startswith(b"%PDF"):
                return self._json({"error": "That file isn't a PDF."}, 400)
            (folder / PDF_FILES[p[4]]).write_bytes(body)
            return self._json(job_docs(row))
        if p == ["api", "data", "import"]:  # raw zip bytes, not JSON
            n = int(self.headers.get("Content-Length") or 0)
            if not n or n > IMPORT_MAX:
                return self._json({"error": "The file is empty or too big (1 GB max)."}, 400)
            try:
                return self._json({"ok": True, "backup": import_zip(self.rfile.read(n))})
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            except RuntimeError as e:
                return self._json({"error": str(e)}, 409)
            except OSError as e:
                return self._json({"error": f"Import failed: {e.strerror or e}"}, 500)
        data = self._body()
        if p == ["api", "linkedin"]:
            try:
                return self._json(save_linkedin_url(data.get("url")))
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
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
        if len(p) == 4 and p[:2] == ["api", "applications"] and p[3] == "docs":
            row = next((r for r in read_apps() if r["ID"] == p[2]), None)
            folder = job_folder(row) if row else None
            kind = data.get("file")
            if not folder or not folder.is_dir() or kind not in ("resume", "cover", "notes"):
                return self._json({"error": "This job has no folder yet."}, 404)
            if kind == "notes":
                (folder / DOC_FILES["notes"]).write_text((data.get("body") or "").rstrip("\n") + "\n", encoding="utf-8", newline="\n")
            else:
                save_box(folder / DOC_FILES[kind], (data.get("heading") or "").strip(), data.get("body"))
            return self._json({"ok": True})
        if p == ["api", "profile-guide"]:
            return self._json(save_profile_guide(data.get("body")))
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
        if p == ["api", "people"]:
            try:
                return self._json(people_add(data))
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
        if p == ["api", "people", "draft"]:
            try:
                return self._json(people_draft(data))
            except LookupError as e:
                return self._json({"error": str(e)}, 404)
            except RuntimeError as e:
                return self._json({"error": str(e)}, 502)
        if p == ["api", "pi", "test"] and jobsearch:
            return self._json(pi_test())
        if p == ["api", "update"]:
            try:
                return self._json(start_update())
            except RuntimeError as e:
                return self._json({"error": str(e)}, 409)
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
                    results = jobsearch.fetch(cfg, data.get("source"))  # no daily cap: TheirStack credits and Techmap's monthly cap are the limits
                except jobsearch.LimitReached as e:
                    return self._json({"error": str(e)}, 429)
                ai_check_start()
                return self._json({"results": results, "meta": search_meta(cfg)})
            if p == ["api", "search", "ai"]:  # "Check now": also retries straight after an error
                ai_check_start(force=True)
                return self._json(ai_check_status())
            if p == ["api", "search", "seen"]:
                search_mark_seen(cfg, None if data.get("all") else data.get("ids") or [], data.get("feed"))
                return self._json({"ok": True})
            if len(p) == 5 and p[2] == "jobs" and p[4] == "status":
                try:
                    return self._json(search_set_status(cfg, p[3], data.get("status")))
                except KeyError:
                    return self._json({"error": "unknown job"}, 404)
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
            return self._json({"error": "not found"}, 404)
        if len(p) == 4 and p[:2] == ["api", "inbox"] and p[3] == "begin":
            row = begin_from_inbox(p[2], data)
            return self._json(row if row else {"error": "That posting is no longer in the inbox."}, 201 if row else 404)
        if p == ["api", "canva", "archive"]:  # Tracker: archive the Canva copies of finished jobs
            if not canva_folders()[1]:
                return self._json({"error": "Name your Canva archive folder in Settings > AI assistant first."}, 400)
            todo = [r["ID"] for r in read_apps() if r.get("Status") in FINISHED and job_folder(r)
                    and (lambda l: l and not l["archived"])(read_canva_link(job_folder(r)))]
            for rid in todo:
                ai_start(rid, mode="archive")
            return self._json({"queued": len(todo)})
        if len(p) == 4 and p[:2] == ["api", "applications"] and p[3] == "ai":
            if not any(r["ID"] == p[2] for r in read_apps()):
                return self._json({"error": "not found"}, 404)
            mode = data.get("mode") if data.get("mode") in AI_MODES else "tailor"
            pick = [int(x) for x in data.get("pick") or [] if str(x).isdigit()][:50]
            return self._json(ai_start(p[2], str(data.get("note") or "").strip()[:2000], mode, pick), 202)
        if p == ["api", "ai", "test"]:
            return self._json(ai_test(data.get("tool") if data.get("tool") in AI_TOOLS else "claude", str(data.get("path") or "").strip().strip('"')))
        if len(p) == 4 and p[:2] == ["api", "applications"] and p[3] == "folder":
            rows = read_apps()
            row = next((r for r in rows if r["ID"] == p[2]), None)
            if not row:
                return self._json({"error": "not found"}, 404)
            if not job_folder(row) or not job_folder(row).is_dir():
                row["Folder"] = create_job_folder(row)
                write_apps(rows)
            return self._json(row)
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
        elif len(p) == 3 and p[:2] == ["api", "people"]:
            person = people_update(p[2], data)
            if person:
                return self._json(person)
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
        if len(p) == 3 and p[:2] == ["api", "people"]:
            people_delete(p[2])
            return self._json({"ok": True})
        if len(p) == 3 and p[:2] == ["api", "applications"]:
            rows = read_apps()
            write_apps([r for r in rows if r["ID"] != p[2]])
            return self._json({"ok": True})
        self._json({"error": "not found"}, 404)


# ---------- AI tailoring ("Begin with AI") ----------
# Runs Claude Code (claude -p) or Codex (codex exec) in the background on one tracker row: it fills the
# job folder's resume.md / cover-letter.md / notes.md and that row, following AGENTS.md. One run at a
# time (a queue), so two runs never edit applications.csv together. State is kept in memory; each run's
# output goes to <job folder>/.ai-log.txt.

AI_TOOLS = {"claude": "Claude Code", "codex": "Codex"}
AI_TIMEOUT = 15 * 60
AI_RUNS = {}            # tracker row ID -> {"state": queued|running|done|error, ...}
_ai_queue, _ai_lock, _ai_worker = [], threading.Lock(), None


def find_cli(tool, override=""):
    """Full path of the AI's command-line tool, or None. Sprout starts silently at login, so besides
    PATH it also looks where the installers put it."""
    if override:
        return override if Path(override).is_file() else None
    found = shutil.which(tool)
    if found:
        return found
    home = Path.home()
    places = [home / ".local" / "bin" / f"{tool}.exe", home / ".local" / "bin" / tool, home / f".{tool}" / "bin" / f"{tool}.exe"]
    if os.environ.get("APPDATA"):
        places.insert(0, Path(os.environ["APPDATA"]) / "npm" / f"{tool}.cmd")
    if os.environ.get("LOCALAPPDATA"):
        places.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" / tool / f"{tool}.exe")
    return next((str(c) for c in places if c.is_file()), None)


def job_language(row):
    """The language of the job's ad ("French", "English" or "Unknown"), from its posting.md."""
    folder = job_folder(row)
    path = folder / DOC_FILES["posting"] if folder else None
    return _ad_language(_posting_body(path.read_text(encoding="utf-8"))) if path and path.exists() else "Unknown"


def language_rule(row):
    """The output-language instruction for the AI prompts: everything in the ad's language, job titles included."""
    lang = job_language(row)
    which = (f"The job ad is in {lang}, so write in {lang}" if lang != "Unknown"
             else "Write in the language the job ad (posting.md) is written in")
    return (f"{which}: every word of the text in resume.md and cover-letter.md (Alternatives included), whatever "
            f"language the master resume is in. That covers the profile, skills, section and line labels, dates "
            f"(month names) and the past job titles in Experience: translate each title to the natural equivalent "
            f"that keeps the same role and seniority (e.g. \"Chargée de clientèle senior\" -> \"Senior Account "
            f"Manager\"), as the same fact in other words, not a new claim. Keep proper names as they are: employers, "
            f"schools, product and tool names, and a degree's official name (add its translation in brackets if "
            f"useful). The \"## <Box name>\" headings are Sprout's box names: never translate or change them.")


def ai_prompt(row, canva, note=""):
    folder = row["Folder"]
    canva_line = ("Also build Canva copies as in AGENTS.md step 5. Nobody can approve a preview: make the copies "
                  "(never edit the template) and put their links in notes.md and the row's Notes."
                  if canva else "Do not touch Canva.")
    note_block = (f"""
The user's note for this job (follow it: it overrides the usual choices of what to stress, keep or leave out,
but never add facts that aren't in the master resume):
\"\"\"
{note}
\"\"\"
""" if note else "")
    return f"""You were started in the background by Sprout's "Begin with AI" button. Nobody can answer you:
never ask questions, decide sensibly, and write anything uncertain into notes.md.

Tailor the application for tracker row ID {row['ID']} in my-data/applications.csv: {row.get('Company') or '?'} - {row.get('Role') or '?'}.
Its folder is {folder}; the posting is in {folder}/posting.md.
{note_block}
Follow AGENTS.md ("Rules" and "Steps for each job"), my-data/learnings.md if it exists, and my-data/canva-layout.md.
Write the Profile box by my-data/profile-guide.md if it exists (length, structure, tone, what to stress for this
kind of role, and its examples for tone only).
The facts about the user are in my-data/master-resume.md.
{language_rule(row)}
- Write the tailored text into {folder}/resume.md and {folder}/cover-letter.md: one "## <Box name>" per
  Canva box (keep the headings already there), only the text for that box under each.
- Under "## Alternatives" at the end of resume.md (not a Canva box), write 2-3 spare Experience bullets per
  role, true to the master, that the user can swap in: each role's title line, then its spare bullets, roles
  separated by a blank line.
- Fill {folder}/notes.md: fit score, matched keywords, gaps, 2-3 interview talking points.
- Then review your draft (AGENTS.md step 5): fix mechanical problems and write {folder}/review.md in the
  "review.md format" (Round 0, draft text). The user exports the PDF later for the CV Review.
- Update row {row['ID']} in my-data/applications.csv (Fit (1-5), Location, Salary, Contact, Notes if useful).
  Don't add a row and don't change its Status or dates. Re-read the file right before editing it.
- Don't edit my-data/inbox.md or my-data/master-resume.md, or files outside the folder except
  my-data/applications.csv, my-data/learnings.md and my-data/profile-guide.md.
- {canva_line}

End with a 3-line summary: fit score, top gaps, anything the user should check."""


def review_prompt(row, note=""):
    """'Review' in the CV Review tab: grade the exported PDF and write review.md. Changes nothing else."""
    folder = row["Folder"]
    cover = (f"\n- The cover letter PDF is {folder}/cover-letter.pdf; its ATS report is in the same file."
             if (job_folder(row) / PDF_FILES["cover"]).exists() else "")
    note_block = f'\nThe user\'s note for this review (follow it):\n"""\n{note}\n"""\n' if note else ""
    return f"""You were started in the background by the "Review" button in Sprout's CV Review tab. Nobody can
answer you: never ask questions, decide sensibly.

Review the exported CV for tracker row ID {row['ID']}: {row.get('Company') or '?'} - {row.get('Role') or '?'}.
Its folder is {folder}. Follow AGENTS.md ("CV review"), docs/resume-standard.md and my-data/learnings.md.
Check the Profile against my-data/profile-guide.md if it exists (its rules, and its Good / Not like this examples).
{note_block}
- The user pasted {folder}/resume.md into Canva and exported {folder}/resume.pdf. Open the PDF and look at the page.
- Sprout already ran scripts/ats_check.py: the report is in {folder}/{ATS_REPORT}, and the text an ATS reads from
  the PDF is in {folder}/resume.ats.txt.{cover}
- Check against {folder}/posting.md, {folder}/notes.md, my-data/master-resume.md and my-data/canva-layout.md.
- Language: {language_rule(row)} The PDF must be in that language too, including the Canva template's own section
  headings: anything left in another language is a suggestion. Fixed boxes (e.g. Education) are the exception: they
  stay as they are in every language, so never suggest translating them.
- Keep it short: report only what the user must act on. No passes, no script false alarms, nothing a suggestion
  already covers, and don't copy the script report into {REVIEW_FILE} (it stays in {ATS_REPORT}).
- Write {folder}/{REVIEW_FILE} in the exact shape of "review.md format" in AGENTS.md. If it already exists, keep
  its History lines and add this round; suggestions from earlier rounds that are now done are not repeated.
- Only write {REVIEW_FILE}. Don't change resume.md, cover-letter.md, notes.md, the tracker or any other file.

End with one line: the verdict and the number of suggestions."""


def apply_prompt(row, note="", pick=None):
    """'Make these changes' in the CV Review tab: apply review.md's suggestions to the text."""
    folder = row["Folder"]
    which = (f"suggestions {', '.join(map(str, pick))}" if pick else "all suggestions with Status: open")
    note_block = (f'\nThe user\'s note (follow it: it can change or skip a suggestion, but never add facts that '
                  f'aren\'t in the master resume):\n"""\n{note}\n"""\n' if note else "")
    return f"""You were started in the background by "Make these changes" in Sprout's CV Review tab. Nobody can
answer you: never ask questions, decide sensibly.

For tracker row ID {row['ID']} ({row.get('Company') or '?'} - {row.get('Role') or '?'}), folder {folder}:
apply {which} from "## Suggestions" in {folder}/{REVIEW_FILE} to {folder}/resume.md and {folder}/cover-letter.md.
Follow AGENTS.md ("CV review"), docs/resume-standard.md, my-data/learnings.md and my-data/canva-layout.md.
A Profile change follows my-data/profile-guide.md if it exists.
{note_block}
- Re-read resume.md and cover-letter.md first: the user may have edited them. Keep every "## " heading.
- Keep each box within its limit (count it). Never add facts that aren't in my-data/master-resume.md.
- {language_rule(row)}
- In {REVIEW_FILE}, set each suggestion's Status to "applied" or "skipped (reason)", set the Verdict line to
  "Changes applied", and add a History line. Leave suggestions you weren't asked to apply as they are.
- If a change is a lasting rule (not only for this job), record it in my-data/learnings.md (Feedback loop); a lasting
  rule about how the Profile is written goes into my-data/profile-guide.md instead (right section + a Change log row).
- Don't change the tracker, notes.md, the master resume or any other file.

End with a 2-line summary: what changed, and which boxes to copy into Canva again."""


def canva_design_id(text):
    """'DAxxxx' from a Canva design link (canva.com/design/DAxxxx/...) or a bare ID, else ""."""
    m = re.search(r"(?:/design/|^)(DA[\w-]{6,}?)(?:/|\?|#|$)", (text or "").strip())
    return m.group(1) if m else ""


def canva_template():
    """The Canva template's design ID: Settings > AI assistant's template link, else canva-layout.md
    ("design DAxxxx", where it was written when the template was measured)."""
    own = canva_design_id(read_settings().get("canva_template", ""))
    if own:
        return own
    m = re.search(r"\bdesign\s+(DA[\w-]{6,})", LAYOUT.read_text(encoding="utf-8")) if LAYOUT.exists() else None
    return m.group(1) if m else ""


def canva_folders():
    """(folder, archive folder) names from Settings > AI assistant. The folder holds the active copies; the archive
    folder sits inside it. Either may be "" (then copies stay at the top level / there's nothing to archive into)."""
    st = read_settings()
    return st.get("canva_folder", ""), st.get("canva_archive", "")


FINISHED = ("Rejected", "Ghosted", "Withdrawn")  # their Canva copies go to the archive folder


def _file_line():
    home, _ = canva_folders()
    if not home:
        return ""
    return (f" Then file the copy in the Canva folder named \"{home}\": find it with search-folders (query \"{home}\", "
            f"ownership any; use the folder whose name is exactly \"{home}\", preferring one you own) and move the copy "
            f"there with move-item-to-folder. If there's no such folder, leave the copy where it is and add the line "
            f"\"FOLDER NOT FOUND: {home}\" to your summary.")


def canva_prompt(row, note=""):
    """'Build in Canva' in the job popup: put resume.md's boxes into this job's copy of the Canva template."""
    folder = row["Folder"]
    link = read_canva_link(job_folder(row))
    template = canva_template()
    target = (f"This job already has a Canva copy: design {link['design_id']} ({link['edit_url']}). Update that "
              f"design; don't make a new copy. If it can't be opened (deleted), make a new copy as below instead."
              + ("" if link["archived"] else _file_line())
              if link else
              f"Make a copy of the template design {template or '(see my-data/canva-layout.md)'} with copy-design "
              f"(never edit the template itself). copy-design keeps the template's title: the title is set in step 2."
              + _file_line())
    title = f"Resume - {row.get('Company') or '?'} - {row.get('Role') or '?'}"
    note_block = f'\nThe user\'s note for this run (follow it):\n"""\n{note}\n"""\n' if note else ""
    return f"""You were started in the background by the "Build in Canva" button in Sprout's job popup. Nobody can
answer you: never ask questions, decide sensibly. The user clicked the button to have this done: that click is their
approval to edit and save the copy (never the template), so commit the edits without waiting for a preview approval.

Job: tracker row ID {row['ID']}, {row.get('Company') or '?'} - {row.get('Role') or '?'}, folder {folder}.
{note_block}
Use your Canva tools (Canva connector / MCP server). If they're deferred, load them first (in Claude Code: ToolSearch
with the query "canva", max_results 40). If you have no Canva tools at all, change nothing, don't write {CANVA_FILE},
and end with the line "NO CANVA TOOLS: connect Canva to this AI's command-line tool".
1. {target}
2. Read the copy with read-design (open_transaction: true, fields design_content and thumbnails) and match each
   "## <Box name>" in {folder}/resume.md to its text element, using my-data/canva-layout.md (box names, order, limits).
   Skip "## Alternatives" (not a Canva box) and boxes marked Fixed in canva-layout.md (e.g. Education): leave them as
   they are in the design. Re-read resume.md right before: the user edits it in Sprout. Put its text in exactly, word
   for word; don't rewrite, shorten or add anything.
   The exported CV must be in the language resume.md is written in. If the template's own section headings or
   labels (e.g. "Expérience" / "Experience") are in another language, translate just those words into resume.md's
   language, keeping each run's style, and list what you translated in the summary. Never change Fixed boxes
   (e.g. Education): they stay word for word as in the template, whatever the language.
   In the same transaction, set the design's title with an edit-design operation
   {{"type": "update_title", "title": "{title}"}} (also when updating an existing copy whose title differs,
   e.g. still the template's "CSM general - base").
3. Keep the template's look. Canva can only style a whole text element, so don't restyle: change text in a way that
   keeps each run's existing style.
   - Tools ("Label: tool, tool"): the label stays bold and the tools stay normal. For each line, use
     find_and_replace_text on the part after the label (and on the label only if it changed), so the bold run and
     the normal run each keep their own style. Don't replace the whole element.
   - Experience: role title lines, date lines and bullets have different styles. Change them line by line with
     find_and_replace_text inside the existing element(s) so each line keeps its style. If a role has more or fewer
     lines than the design, fit them as well as you can and say so in the summary.
   - Other boxes (Name & title, Contact, Profile, Key skills): replace_text is fine when the element has one style;
     otherwise go line by line with find_and_replace_text.
   - Lines in resume.md have no "- " markers; the design's bullet formatting stays as it is.
4. Read the copy again with thumbnails (same transaction), check the title is "{title}" and check every box: text matches resume.md, nothing overflows
   or overlaps, no leftover template text. Fix what you can, then commit the transaction.
5. Write {folder}/{CANVA_FILE} as JSON: {{"design_id": "...", "edit_url": "<the copy's edit link>",
   "updated": ""}} (Sprout fills in the time). Also put the edit link in {folder}/notes.md under a "Canva:" line (replace an older
   one). Don't change resume.md, cover-letter.md, review.md, the tracker or any other file.
The cover letter has no measured Canva template yet: leave it out.

End with 3 short lines: the Canva link, what was updated, and anything the user must fix by hand (e.g. a line
that overflows or a style that couldn't be kept)."""


def archive_prompt(row):
    """Move a finished job's Canva copy into the archive folder (queued by "Archive finished CVs" in the Tracker)."""
    folder, link = row["Folder"], read_canva_link(job_folder(row))
    home, archive = canva_folders()
    return f"""You were started in the background by Sprout's "Archive finished CVs" button. Nobody can answer you: never
ask questions, decide sensibly. Only move the design below; don't edit it or anything else in Canva.

Job: tracker row ID {row['ID']}, {row.get('Company') or '?'} - {row.get('Role') or '?'} (Status {row.get('Status')}), folder {folder}.
Its Canva copy is design {link['design_id'] if link else '?'} ({link['edit_url'] if link else '?'}).

Use your Canva tools (Canva connector / MCP server). If they're deferred, load them first (in Claude Code: ToolSearch
with the query "canva", max_results 40). If you have no Canva tools at all, change nothing and end with the line
"NO CANVA TOOLS: connect Canva to this AI's command-line tool".
1. Find the folder named exactly "{archive}"{f' inside the folder "{home}"' if home else ''}: use search-folders (query
   "{archive}", ownership any){f', and if several match, list-folder-items on "{home}" to pick the one inside it' if home else ''}.
   If it doesn't exist, change nothing and end with the line "FOLDER NOT FOUND: {archive}".
2. Move the design there with move-item-to-folder. If the design no longer exists, end with "DESIGN NOT FOUND".
3. Then, in {folder}/{CANVA_FILE}, set "archived" to "yes" (keep the other fields). Change no other file.

End with one line: what was moved where."""


def ats_report(folder):
    """Run scripts/ats_check.py on the job's PDFs and save the report for the AI. Returns the report text."""
    parts = []
    for doc, pdf in (("resume", "resume.pdf"), ("cover-letter", "cover-letter.pdf")):
        if not (folder / pdf).exists():
            continue
        try:
            p = subprocess.run([sys.executable, str(ROOT / "scripts" / "ats_check.py"), str(folder), "--doc", doc],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                               cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            parts.append(p.stdout.strip() or p.stderr.strip() or f"ats_check.py gave no output (exit {p.returncode}).")
        except (OSError, subprocess.TimeoutExpired) as e:
            parts.append(f"## PDF / ATS check: {pdf}\nCouldn't run scripts/ats_check.py: {e}")
    text = "\n\n".join(parts)
    (folder / ATS_REPORT).write_text(text + "\n", encoding="utf-8", newline="\n")
    return text


def ai_command(tool, exe, canva):
    if tool == "claude":
        # Canva's tools are deferred in background runs: ToolSearch is needed to load them.
        tools = "Read,Edit,Write,Glob,Grep,WebFetch" + (",ToolSearch,mcp__claude_ai_Canva" if canva else "")
        return [exe, "-p", "--permission-mode", "acceptEdits", "--allowedTools", tools,
                "--no-session-persistence", "--output-format", "text"]
    # Codex: a Canva connector is a ChatGPT "app"; editing a design asks for approval, which a background run
    # can't answer (the call is cancelled). For Canva runs only, pre-approve app tools for this one run (-c overrides
    # don't touch the user's config.toml). The sandbox stays on: files can still only change under the repo.
    # "approve" unquoted isn't valid TOML, so Codex takes it as the string: no quotes to lose on Windows
    approve = ["-c", "apps._default.default_tools_approval_mode=approve",
               "-c", "apps._default.destructive_enabled=true"] if canva else []
    return [exe, "exec", *approve, "--sandbox", "workspace-write", "--skip-git-repo-check", "-"]  # prompt from stdin (--full-auto is gone in new versions)


def _boxes_filled(folder):
    layout = read_layout()
    doc = read_doc(folder / DOC_FILES["resume"], layout["resume"])
    return any(b["body"].strip() for b in doc["boxes"])


def _ai_env():
    """Sprout's environment minus Claude Code's own session markers: if Sprout was started from inside a
    Claude Code terminal, the child would otherwise refuse to run ("nested session")."""
    session = {"CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SSE_PORT", "CLAUDE_CODE_SESSION_ID"}
    return {k: v for k, v in os.environ.items() if k not in session}


def _ai_run(row_id):
    st = read_settings()
    tool = st["ai_tool"]
    run = AI_RUNS[row_id]
    run.update(state="running", started=datetime.now().isoformat(timespec="seconds"))
    row = next((r for r in read_apps() if r["ID"] == row_id), None)
    if not row:
        return run.update(state="error", message="This job is no longer in the Tracker.")
    exe = find_cli(tool, st["ai_path"])
    if not exe:
        return run.update(state="error", message=f"{AI_TOOLS[tool]} isn't installed on this computer (or Sprout can't find it). "
                                                  "See Settings > AI assistant.")
    folder = job_folder(row)
    if not folder or not folder.is_dir():
        rows = read_apps()
        row = next(r for r in rows if r["ID"] == row_id)
        row["Folder"] = create_job_folder(row)
        write_apps(rows)
        folder = job_folder(row)
    mode = run.get("mode", "tailor")
    canva = (st["ai_canva"] and mode == "tailor") or mode in ("canva", "archive")  # Codex gets its Canva tools from its own config
    note = run.get("note", "")
    review_before = (folder / REVIEW_FILE).stat().st_mtime if (folder / REVIEW_FILE).exists() else 0
    canva_before = (folder / CANVA_FILE).stat().st_mtime if (folder / CANVA_FILE).exists() else 0
    if mode == "review":
        if not (folder / PDF_FILES["resume"]).exists():
            return run.update(state="error", message="Drop the CV's PDF in the CV Review tab first.")
        ats_report(folder)
        prompt = review_prompt(row, note)
    elif mode == "canva":
        if not _boxes_filled(folder):
            return run.update(state="error", message="The CV boxes are empty: tailor the CV first.")
        prompt = canva_prompt(row, note)
    elif mode == "archive":
        if not read_canva_link(folder):
            return run.update(state="error", message="This job has no Canva copy to archive.")
        if not canva_folders()[1]:
            return run.update(state="error", message="No archive folder set: name it in Settings > AI assistant.")
        prompt = archive_prompt(row)
    elif mode == "apply":
        if not review_before:
            return run.update(state="error", message="There's no review to apply yet.")
        prompt = apply_prompt(row, note, run.get("pick"))
    else:
        note_file = folder / AI_NOTE_FILE
        if note:  # kept so the next run starts with the same note
            note_file.write_text(note + "\n", encoding="utf-8", newline="\n")
        elif note_file.exists():
            note_file.unlink()
        _ensure_alternatives(folder)
        prompt = ai_prompt(row, canva, note)
    log = folder / ".ai-log.txt"
    try:
        p = subprocess.run(ai_command(tool, exe, canva), input=prompt, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", cwd=ROOT, timeout=AI_TIMEOUT, env=_ai_env(),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = (p.stdout or "") + ("\n--- errors ---\n" + p.stderr if p.stderr.strip() else "")
        code = p.returncode
    except subprocess.TimeoutExpired as e:
        out, code = f"Stopped after {AI_TIMEOUT // 60} minutes.\n{e.stdout or ''}", -1
    except OSError as e:
        out, code = f"Couldn't start {exe}: {e}", -1
    log.write_text(f"{datetime.now():%Y-%m-%d %H:%M} {AI_TOOLS[tool]} {mode} (exit {code})\n\n{out}", encoding="utf-8")
    tail = "\n".join(l for l in out.strip().splitlines()[-6:])
    run["finished"] = datetime.now().isoformat(timespec="seconds")
    review_now = (folder / REVIEW_FILE).stat().st_mtime if (folder / REVIEW_FILE).exists() else 0
    if mode in ("canva", "archive"):
        canva_now = (folder / CANVA_FILE).stat().st_mtime if (folder / CANVA_FILE).exists() else 0
        link = read_canva_link(folder) if code == 0 and canva_now > canva_before else None
        if mode == "archive" and link and not link["archived"]:
            link = None
        if link:  # the AI doesn't know the time reliably: Sprout stamps it
            stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
            link["archived" if mode == "archive" else "updated"] = stamp
            (folder / CANVA_FILE).write_text(json.dumps(link, ensure_ascii=False) + "\n", encoding="utf-8")
            run.update(state="done", message=tail)
        elif code == 0:
            hint = (f"{AI_TOOLS[tool]} has no Canva tools in background runs. Connect Canva to its command-line tool "
                    "(for Codex: an MCP server in ~/.codex/config.toml), or switch to Claude Code in Settings.\n"
                    if "NO CANVA TOOLS" in out else
                    (f"{AI_TOOLS[tool]} cancelled a Canva edit that needed approval (background runs can't ask). "
                     "See \"Codex and Canva approvals\" in docs/SDS.md.\n")
                    if re.search(r"cancel+ed (?:mcp|app|tool)|approval", out, re.I) and tool == "codex" else
                    next((f"{w.title()}: check the name in Settings > AI assistant and in Canva.\n"
                          for w in ("FOLDER NOT FOUND", "DESIGN NOT FOUND") if w in out),
                         f"The AI finished but didn't record the Canva result ({CANVA_FILE}).\n"))
            run.update(state="error", message=hint + tail)
        else:
            run.update(state="error", message=tail or f"{AI_TOOLS[tool]} stopped with exit code {code}.")
    elif mode in ("review", "apply"):
        if code == 0 and review_now > review_before:
            run.update(state="done", message=tail)
        elif code == 0:
            run.update(state="error", message=f"The AI finished but didn't update {REVIEW_FILE}.\n" + tail)
        else:
            run.update(state="error", message=tail or f"{AI_TOOLS[tool]} stopped with exit code {code}.")
    elif code == 0 and _boxes_filled(folder):
        run.update(state="done", message=tail)
    elif code == 0:
        run.update(state="error", message="The AI finished but left the CV boxes empty.\n" + tail)
    else:
        run.update(state="error", message=tail or f"{AI_TOOLS[tool]} stopped with exit code {code}.")


def _ai_loop():
    global _ai_worker
    while True:
        with _ai_lock:
            if not _ai_queue:
                _ai_worker = None
                return
            row_id = _ai_queue.pop(0)
        try:
            _ai_run(row_id)
        except Exception as e:  # never leave a run stuck on "running"
            AI_RUNS[row_id].update(state="error", message=f"Sprout error: {e}")


AI_MODES = ("tailor", "review", "apply", "canva", "archive")  # Begin/Tailor with AI, CV Review's Review, its Make these changes, Build in Canva


def ai_start(row_id, note="", mode="tailor", pick=None):
    global _ai_worker
    with _ai_lock:
        if AI_RUNS.get(row_id, {}).get("state") in ("queued", "running"):
            return AI_RUNS[row_id]
        tool = read_settings()["ai_tool"]
        AI_RUNS[row_id] = {"state": "queued", "tool": AI_TOOLS[tool], "queued": datetime.now().isoformat(timespec="seconds"),
                           "note": note, "mode": mode, "pick": pick or []}
        _ai_queue.append(row_id)
        if _ai_worker is None:
            _ai_worker = threading.Thread(target=_ai_loop, daemon=True)
            _ai_worker.start()
        return AI_RUNS[row_id]


def ai_test(tool, path):
    exe = find_cli(tool, path)
    if not exe:
        return {"ok": False, "message": f"{AI_TOOLS[tool]} not found."}
    try:
        p = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return {"ok": p.returncode == 0, "message": (p.stdout or p.stderr).strip()[:200], "path": exe}
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "message": str(e), "path": exe}


# ---------- AI check of Search matches ----------
# The keyword match is instant but blind to context, so the AI picked above gives a second opinion on each new
# or kept ad (collector/ai_check.py), 15 ads per call, in the background. Results are stored per ad in jobs.db
# and merged into the match; until then (or without an AI) the card shows the keyword match alone.

AI_CHECK = {"running": False, "done": 0, "error": "", "error_at": 0.0, "started": ""}
_check_lock = threading.Lock()
AI_CHECK_TIMEOUT = 10 * 60
AI_CHECK_RETRY = 30 * 60  # after a failed call, wait this long before trying again
AI_CHECK_PARALLEL = 3     # calls at the same time: ~3x faster, same total usage
_check_db_lock = threading.Lock()  # the parallel calls save one at a time


def ai_check_cmd(tool, exe, out_file):
    if tool == "claude":  # no tools: everything it needs is in the prompt
        return [exe, "-p", "--model", "sonnet", "--disallowedTools", "Bash,Edit,Write,Read,Glob,Grep,WebFetch,WebSearch",
                "--no-session-persistence", "--output-format", "text"]
    return [exe, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--output-last-message", str(out_file), "-"]


def _ai_check_todo(cfg, db, skills):
    """Jobs the person still looks at (New, Kept) with no current check: French ones first, then remote, newest
    first, so a busy day of remote ads can't use up the daily cap before the French ones are checked."""
    ai_check.ensure_table(db)
    done = {r["id"]: (r["stamp"], r["result"], r["tries"]) for r in db.execute("SELECT id, stamp, result, tries FROM ai_checks")}
    todo = []
    for r in db.execute("SELECT id, title, description FROM jobs WHERE status IN ('new', 'kept') "
                        "ORDER BY COALESCE(feed, 'french') = 'remote', fetched DESC"):
        st = ai_check.stamp(r["title"], r["description"], skills)
        old = done.get(r["id"])
        if old and old[0] == st and (old[1] or old[2] >= ai_check.MAX_TRIES):
            continue
        todo.append({"id": r["id"], "title": r["title"], "description": r["description"] or "", "stamp": st,
                     "tries": old[2] if old and old[0] == st else 0})
    return todo


def _checked_today(db):
    day, n = (jobsearch.kv_get(db, "ai_check_day") or ":0").split(":")
    return int(n) if day == date.today().isoformat() else 0


def ai_check_status():
    if not ai_check:
        return {"on": False, "found": False, "running": False, "done": 0, "pending": 0, "capped": False, "error": AI_CHECK_IMPORT_ERROR}
    st = read_settings()
    out = {"on": st["ai_match"], "tool": AI_TOOLS[st["ai_tool"]], "found": bool(find_cli(st["ai_tool"], st["ai_path"])),
           "running": AI_CHECK["running"], "done": AI_CHECK["done"], "error": AI_CHECK["error"], "pending": 0, "capped": False}
    if jobsearch:
        cfg = search_cfg()
        db = jobsearch.connect(cfg)
        out["pending"] = len(_ai_check_todo(cfg, db, ai_check.skills_text()))
        out["capped"] = _checked_today(db) >= ai_check.DAILY_CAP
        db.close()
    return out


def _ai_check_batch(cfg, tool, exe, batch, skills_json, have):
    names = set(have)
    jobs = []
    for j in batch:
        m = cfg["_matcher"].match(j["title"], j["description"])
        jobs.append({**j, "candidates": ai_check.candidates(m, names)})
    prompt = ai_check.build_prompt(jobs, skills_json)
    tmp = Path(os.environ.get("TEMP") or "/tmp") / "sprout-ai-check"
    tmp.mkdir(exist_ok=True)  # an empty folder: no AGENTS.md or project files for the AI to pick up
    out_file = tmp / f"answer-{batch[0]['id']}.txt"  # one per call: they run side by side
    out_file.unlink(missing_ok=True)
    p = subprocess.run(ai_check_cmd(tool, exe, out_file), input=prompt, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", cwd=tmp, timeout=AI_CHECK_TIMEOUT, env=_ai_env(),
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    text = out_file.read_text(encoding="utf-8", errors="replace") if out_file.exists() else p.stdout
    answers = ai_check.parse_answer(text)
    if p.returncode != 0 or answers is None:
        tail = " ".join(((p.stderr or "") + " " + (p.stdout or "")).split())[-300:]
        raise RuntimeError(f"{AI_TOOLS[tool]} didn't give a usable answer (exit {p.returncode}). {tail}")
    out_file.unlink(missing_ok=True)
    by_id = {str(a["id"]): a for a in answers}
    with _check_db_lock:
        _save_checks(cfg, jobs, by_id, names)
        AI_CHECK["done"] += sum(j["id"] in by_id for j in jobs)


def _save_checks(cfg, jobs, by_id, names):
    db = jobsearch.connect(cfg)
    now = datetime.now().isoformat(timespec="seconds")
    for j in jobs:
        a = by_id.get(j["id"])
        result = json.dumps(ai_check.validate(a, j["title"], j["description"], j["candidates"], names)) if a else None
        db.execute("INSERT OR REPLACE INTO ai_checks (id, stamp, result, tries, at) VALUES (?, ?, ?, ?, ?)",
                   (j["id"], j["stamp"], result, j["tries"] + 1, now))
    day_n = _checked_today(db) + len(jobs)
    jobsearch.kv_set(db, "ai_check_day", f"{date.today().isoformat()}:{day_n}")
    db.commit()
    db.close()


def _ai_check_loop():
    try:
        while True:
            st = read_settings()
            exe = find_cli(st["ai_tool"], st["ai_path"])
            if not st["ai_match"] or not exe:
                return
            cfg = search_cfg()
            skills_raw = ai_check.skills_text()
            db = jobsearch.connect(cfg)
            todo = _ai_check_todo(cfg, db, skills_raw)
            room = ai_check.DAILY_CAP - _checked_today(db)
            db.close()
            if not todo or room <= 0:
                return
            todo = todo[:room]
            batches = [todo[i:i + ai_check.BATCH] for i in range(0, len(todo), ai_check.BATCH)][:AI_CHECK_PARALLEL]
            skills, have, errors = json.loads(skills_raw)["skills"], cfg["_matcher"].skill_have(), []

            def one(batch):
                try:
                    _ai_check_batch(cfg, st["ai_tool"], exe, batch, skills, have)
                except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as e:
                    errors.append(str(e)[:400])

            threads = [threading.Thread(target=one, args=(b,), daemon=True) for b in batches]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            if errors:
                AI_CHECK.update(error=errors[0], error_at=time.time())
                return
            AI_CHECK["error"] = ""
    finally:
        AI_CHECK["running"] = False


def ai_check_start(force=False):
    """Start the background check if it's on, an AI is installed, and there's work. Cheap to call often."""
    if not jobsearch or not ai_check:
        return
    with _check_lock:
        if AI_CHECK["running"]:
            return
        if AI_CHECK["error"] and not force and time.time() - AI_CHECK["error_at"] < AI_CHECK_RETRY:
            return
        st = read_settings()
        if not st["ai_match"] or not find_cli(st["ai_tool"], st["ai_path"]):
            return
        AI_CHECK.update(running=True, started=datetime.now().isoformat(timespec="seconds"))
    threading.Thread(target=_ai_check_loop, daemon=True).start()


def apply_ai_checks(cfg, jobs):
    """Merge stored AI checks into each job's match (j["match"] from the keyword matcher). Never breaks the list."""
    if not jobs or not ai_check:
        return
    try:
        _apply_ai_checks(cfg, jobs)
    except Exception as e:  # a bad stored check, a locked database...: show the keyword match
        print(f"AI check results not applied: {type(e).__name__}: {e}", file=sys.stderr)


def _apply_ai_checks(cfg, jobs):
    have = cfg["_matcher"].skill_have()
    skills_raw = ai_check.skills_text()
    db = jobsearch.connect(cfg)
    ai_check.ensure_table(db)
    stored = {r["id"]: (r["stamp"], r["result"]) for r in db.execute("SELECT id, stamp, result FROM ai_checks WHERE result IS NOT NULL")}
    db.close()
    for j in jobs:
        s = stored.get(j["id"])
        if s and s[0] == ai_check.stamp(j["title"], j["description"], skills_raw):
            ai_check.apply(j["match"], json.loads(s[1]), have)


# ---------- settings (Settings tab) ----------
SETTINGS_PATH = DATA / "settings.json"  # personal: backup choices for this computer
SETTINGS_DEFAULTS = {"backup_enabled": True, "backup_dir": "", "backup_keep": 30, "linkedin_url": "",
                     "ai_tool": "claude", "ai_path": "", "ai_canva": False, "ai_match": True,
                     "canva_folder": "", "canva_archive": "", "canva_template": ""}
LINKEDIN_PDF = DATA / "linkedin.pdf"  # her profile, saved with LinkedIn's More > Save to PDF


def linkedin_view():
    pdf = LINKEDIN_PDF.stat().st_mtime if LINKEDIN_PDF.exists() else None
    return {"url": read_settings()["linkedin_url"],
            "pdf_updated": date.fromtimestamp(pdf).isoformat() if pdf else None}


def save_linkedin_url(url):
    url = str(url or "").strip()
    if url and not re.match(r"^https?://", url):
        url = "https://" + url
    if url and "linkedin." not in url.lower():
        raise ValueError("That doesn't look like a LinkedIn link (e.g. https://www.linkedin.com/in/your-name).")
    st = read_settings()
    st["linkedin_url"] = url
    write_settings(st)
    return linkedin_view()


def read_settings():
    try:
        saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {**SETTINGS_DEFAULTS, **{k: v for k, v in saved.items() if k in SETTINGS_DEFAULTS}}


def write_settings(new):
    SETTINGS_PATH.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")


def secrets_path():
    return jobsearch.SECRETS_PATH if jobsearch else DATA / "search" / "secrets.json"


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
    credits = techmap = pi = None
    on = {"theirstack": True, "techmap": True}
    if jobsearch:
        try:
            cfg = search_cfg()
            pi = pi_meta(cfg)
            on = {n: source_on(cfg, n) for n in on}
            db = jobsearch.connect(cfg)
            credits = jobsearch.kv_get(db, "theirstack_credits_left")
            techmap = techmap_meta(cfg, db)
            db.close()
        except Exception:
            pass
    return {
        "backup": {**st, "auto_dir": str(auto_backup_dir()), "dir_in_use": str(base), "dates": dates[:60],
                   "last": dates[0] if dates else None},
        "theirstack": {"has_key": bool(read_secrets().get("THEIRSTACK_API_KEY")), "credits_left": credits,
                       "on": on["theirstack"]},
        "techmap": {"has_key": bool(read_secrets().get("TECHMAP_RAPIDAPI_KEY")), **(techmap or {}), "on": on["techmap"]},
        "pi": pi or {"url": "", "has_key": False, "on": False, "ready": False},
        "ai": {"tool": st["ai_tool"], "path": st["ai_path"], "canva": st["ai_canva"], "match": st["ai_match"],
               "canva_folder": st["canva_folder"], "canva_archive": st["canva_archive"],
               "canva_template": st["canva_template"], "canva_template_id": canva_template(),
               "found": {t: find_cli(t, st["ai_path"] if st["ai_tool"] == t else "") for t in AI_TOOLS}},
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
    if data.get("ai_tool") in AI_TOOLS:
        st["ai_tool"] = data["ai_tool"]
    if "ai_path" in data:
        st["ai_path"] = str(data["ai_path"] or "").strip().strip('"')
    if "ai_canva" in data:
        st["ai_canva"] = bool(data["ai_canva"])
    if "ai_match" in data:
        st["ai_match"] = bool(data["ai_match"])
    if "canva_template" in data:  # the template's link (or ID): empty = the one in canva-layout.md
        t = str(data["canva_template"] or "").strip()
        if t and not canva_design_id(t):
            raise ValueError("That isn't a Canva design link. Open the template in Canva and copy the address "
                             "from the browser (it looks like https://www.canva.com/design/DA…/edit). "
                             "Short links (canva.com/d/…) don't show the design.")
        st["canva_template"] = t
    for k in ("canva_folder", "canva_archive"):  # Canva folder names, as the user typed them in Settings
        if k in data:
            st[k] = re.sub(r"\s+", " ", str(data[k] or "")).strip()[:100]
    write_settings(st)
    for field, name in (("theirstack", "THEIRSTACK_API_KEY"), ("techmap", "TECHMAP_RAPIDAPI_KEY")):
        key = str(data.get(f"{field}_api_key") or "").strip()
        if key or data.get(f"remove_{field}_key"):
            sec = read_secrets()
            if key:
                sec[name] = key
            else:
                sec.pop(name, None)
            secrets_path().write_text(json.dumps(sec, indent=2) + "\n", encoding="utf-8")
    if any(k in data for k in ("pi_url", "pi_key", "remove_pi")):
        sec = read_secrets()
        if data.get("remove_pi"):
            sec.pop("PI_JOBS_URL", None)
            sec.pop("PI_JOBS_KEY", None)
        url = str(data.get("pi_url") or "").strip().rstrip("/")
        if url:
            if not re.fullmatch(r"(https?://)?[\w.\-\[\]:]+(:\d+)?", url):
                raise ValueError("Give the Pi's address like https://your-pi.your-tailnet.ts.net:10000")
            sec["PI_JOBS_URL"] = url if "://" in url else "http://" + url
        key = str(data.get("pi_key") or "").strip()
        if key:
            sec["PI_JOBS_KEY"] = key
        secrets_path().parent.mkdir(parents=True, exist_ok=True)
        secrets_path().write_text(json.dumps(sec, indent=2) + "\n", encoding="utf-8")
    for name in ("theirstack", "techmap", "pi"):
        if f"{name}_enabled" in data and jobsearch:
            jobsearch.set_source_enabled(name, bool(data[f"{name}_enabled"]))
    return settings_view()


# ---------- daily backups ----------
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


def copy_data(dest, ignore=()):
    """Copy my-data/ to dest (which must not exist yet). jobs.db goes through SQLite's own backup,
    which is safe while it's in use. ignore: extra file-name patterns to leave out."""
    dest.mkdir(parents=True)
    if DATA.is_dir():
        shutil.copytree(DATA, dest, ignore=shutil.ignore_patterns("jobs.db", "jobs.db-*", *ignore), dirs_exist_ok=True)
    db = DATA / "search" / "jobs.db"
    if db.exists():
        (dest / "search").mkdir(parents=True, exist_ok=True)
        src, out = sqlite3.connect(db), sqlite3.connect(dest / "search" / "jobs.db")
        try:
            src.backup(out)
        finally:
            src.close()
            out.close()


def backup_today(force=False):
    """Once a day (or now, when forced): copy all of my-data/ (tracker, inbox, CV, job folders, settings,
    search data) into <backup dir>/<date>/my-data/. Keeps the newest backup_keep days."""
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
        copy_data(dest / "my-data")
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


# ---------- export / import (Settings > Move your data) ----------
# Export: all of my-data/ as one zip, without secrets.json (API keys stay on this computer).
# Import: replaces my-data/ with an export, after a full backup of the current data in its own
# "before-import-..." folder (the daily date folders would be overwritten by a second import that day).
# This computer's API keys and its own settings (backup folder, AI tool) are kept.
EXPORT_MARKER = "sprout-export.json"
IMPORT_MAX = 1024 * 1024 * 1024        # 1 GB upload, and at most that much unpacked
KEEP_ON_IMPORT = ("backup_enabled", "backup_dir", "backup_keep", "ai_tool", "ai_path")  # this computer's, not the person's
_import_lock = threading.Lock()


def export_zip():
    """(file name, zip bytes) of my-data/, without secrets.json."""
    import tempfile
    import zipfile
    today = date.today().isoformat()
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp:
        copy_data(Path(tmp) / "my-data", ignore=("secrets.json",))
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(EXPORT_MARKER, json.dumps({"app": "Sprout", "exported": today}) + "\n")
            for f in sorted((Path(tmp) / "my-data").rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(tmp).as_posix())
    return f"sprout-data-{today}.zip", buf.getvalue()


def import_zip(body):
    """Replace my-data/ with the export in body. Returns the folder the old data was backed up to.
    ValueError for a file that isn't a Sprout export, RuntimeError when it can't run right now."""
    import zipfile
    if any(r.get("state") in ("queued", "running") for r in AI_RUNS.values()):
        raise RuntimeError("An AI run is still working on a job. Wait for it to finish, then import.")
    try:
        z = zipfile.ZipFile(io.BytesIO(body))
    except zipfile.BadZipFile:
        raise ValueError("That file isn't a zip. Pick a sprout-data-….zip made with Export my data.")
    members, total = [], 0
    for info in z.infolist():
        name = info.filename.replace("\\", "/")
        if info.is_dir() or name == EXPORT_MARKER:
            continue
        parts = name.split("/")
        if parts[0] != "my-data" or len(parts) < 2 or ".." in parts or ":" in name or name.startswith("/"):
            raise ValueError("That zip isn't a Sprout export (it has files outside my-data).")
        if parts[-1] in ("secrets.json", "jobs.db-wal", "jobs.db-shm"):
            continue  # API keys never come in; a half-written database journal is useless
        total += info.file_size
        members.append((info, parts[1:]))
    names = {"/".join(p) for _, p in members}
    if not names & {"master-resume.md", "applications.csv"}:
        raise ValueError("That zip has no CV or tracker in it, so it isn't a Sprout export.")
    if total > IMPORT_MAX:
        raise ValueError("That export is too big to import (over 1 GB unpacked).")

    with _import_lock:
        tmp, old = ROOT / ".import-tmp", ROOT / ".my-data-old"
        for d in (tmp, old):
            shutil.rmtree(d, ignore_errors=True)
        new = tmp / "my-data"
        try:
            for info, parts in members:
                target = new.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
            # This computer's settings and API keys stay
            current = read_settings()
            try:
                incoming = json.loads((new / "settings.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                incoming = {}
            incoming.update({k: current[k] for k in KEEP_ON_IMPORT})
            (new / "settings.json").write_text(json.dumps(incoming, indent=2) + "\n", encoding="utf-8")
            keys = secrets_path()
            if keys.exists():
                (new / "search").mkdir(exist_ok=True)
                shutil.copy2(keys, new / "search" / "secrets.json")
            # Back up what's here now, then swap the folders
            stamp, n = datetime.now().strftime('%Y-%m-%d-%H%M%S'), 1
            saved = backup_dir() / f"before-import-{stamp}"
            while saved.exists():  # two imports in the same second
                n += 1
                saved = backup_dir() / f"before-import-{stamp}-{n}"
            copy_data(saved / "my-data")
            try:
                DATA.rename(old)
            except OSError as e:
                raise RuntimeError(f"Couldn't move the current data aside (is a file in my-data open in another program?): {e.strerror or e}")
            try:
                new.rename(DATA)
            except OSError:
                old.rename(DATA)
                raise
            AI_RUNS.clear()  # finished runs belonged to the old tracker's rows
            print(f"Imported data; the previous data is backed up in {saved}")
            return str(saved)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            shutil.rmtree(old, ignore_errors=True)


# ---------- updates (Settings > Updates) ----------
# The Update button runs update.ps1 as its own hidden process: it downloads the latest code from
# GitHub (never the person's files), then restarts Sprout. It must outlive this server, which the
# restart stops. update.ps1 reports progress in .update-status.json and records the installed
# version in version.json.
REPO = "Carycorser/Sprout"
VERSION_PATH = ROOT / "version.json"
UPDATE_STATUS = ROOT / ".update-status.json"
BOOT_ID = secrets.token_hex(4)  # changes on every start, so the page can tell the restart happened
_remote = {"at": 0, "data": None}


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def local_version():
    v = _read_json(VERSION_PATH)
    if v and v.get("sha"):
        return {"sha": v["sha"], "date": v.get("date")}
    if (ROOT / ".git").exists():  # a developer's checkout
        try:
            out = subprocess.run(["git", "log", "-1", "--format=%H %cs"], cwd=ROOT, capture_output=True, text=True,
                                 timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.split()
            if len(out) == 2:
                return {"sha": out[0], "date": out[1]}
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None


def remote_version(refresh=False):
    """The newest version on GitHub, asked at most once an hour unless refresh."""
    if _remote["data"] and not refresh and time.time() - _remote["at"] < 3600:
        return _remote["data"]
    import urllib.request
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/commits/main",
                                     headers={"User-Agent": "Sprout", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            c = json.loads(r.read().decode("utf-8"))
        first = (c["commit"]["message"] or "").splitlines()[0]
        _remote.update(at=time.time(), data={"sha": c["sha"], "date": c["commit"]["committer"]["date"][:10], "message": first})
        return _remote["data"]
    except Exception as e:
        return {"error": f"Couldn't check GitHub (no internet?): {getattr(e, 'reason', e)}"}


def update_status():
    st = _read_json(UPDATE_STATUS)
    if st and st.get("state") == "running":
        try:
            if time.time() - datetime.fromisoformat(st.get("started", "")).timestamp() > 600:
                st = {**st, "state": "error", "message": "The update didn't finish. Try again, or run update-sprout.bat."}
        except ValueError:
            pass
    return st


def version_view(refresh=False):
    local, remote = local_version(), remote_version(refresh)
    return {"local": local, "remote": remote, "boot": BOOT_ID, "status": update_status(),
            "git": (ROOT / ".git").exists(),
            "available": bool(remote.get("sha")) and (not local or local["sha"] != remote["sha"])}


def start_update():
    if (ROOT / ".git").exists():
        raise RuntimeError("This copy of Sprout is a git checkout: update it with git pull instead.")
    if (update_status() or {}).get("state") == "running":
        raise RuntimeError("An update is already running.")
    if any(r.get("state") in ("queued", "running") for r in AI_RUNS.values()):
        raise RuntimeError("The AI is still working on a job. Update when it's done.")
    try:  # a safety copy of her files first; a failed backup doesn't block the update
        backup_today(force=True)
    except OSError as e:
        print(f"Backup before update failed: {e}")
    now = datetime.now().isoformat(timespec="seconds")
    UPDATE_STATUS.write_text(json.dumps({"state": "running", "started": now, "message": "Starting..."}), encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / "update.ps1"), "-NoOpen"],
                         cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags, close_fds=True)
    except OSError as e:
        UPDATE_STATUS.write_text(json.dumps({"state": "error", "started": now, "message": f"Couldn't start the update: {e}"}), encoding="utf-8")
        raise RuntimeError(f"Couldn't start the update: {e}")
    return {"ok": True, "boot": BOOT_ID}


# ---------- one-time move into my-data/ ----------
# Before my-data/ existed, the personal files sat next to server.py and in collector/. Move them once.
# Never overwrites: a file already in my-data/ wins and the old one is left where it is.
OLD_DATA = ["inbox.md", "applications.csv", "master-resume.md", "canva-layout.md", "learnings.md",
            "linkedin.pdf", "settings.json", "jobs"]
OLD_SEARCH_DATA = ["config.json", "secrets.json", "skills.local.json",
                   "jobs.db", "jobs.db-wal", "jobs.db-shm", "jobs.db-journal"]


def _move(src, dest, moved):
    if not src.exists():
        return
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
        moved.append(str(dest.relative_to(ROOT)))
    elif src.is_dir() and dest.is_dir():  # e.g. jobs/ in both: bring over the job folders my-data lacks
        for child in src.iterdir():
            _move(child, dest / child.name, moved)
        try:
            src.rmdir()  # only if it's empty now
        except OSError:
            pass
    else:
        print(f"[my-data] kept both: {src} (old) and {dest} (in use)")


def migrate_to_my_data():
    moved = []
    try:
        for name in OLD_DATA:
            _move(ROOT / name, DATA / name, moved)
        for name in OLD_SEARCH_DATA:
            _move(ROOT / "collector" / name, DATA / "search" / name, moved)
    except OSError as e:  # stop here; what's left is moved at the next start
        print(f"[my-data] move stopped: {e}")
    if CSV_PATH.exists():  # Folder column: jobs/<name> -> my-data/jobs/<name>
        rows = read_apps()
        changed = False
        for r in rows:
            f = (r.get("Folder") or "").strip().replace("\\", "/")
            if f.startswith("jobs/"):
                r["Folder"], changed = "my-data/" + f, True
        if changed:
            write_apps(rows)
            moved.append("applications.csv Folder column")
    if moved:
        print("[my-data] moved: " + ", ".join(moved))
    return moved


OLD_SCRIPTS = ["install-sprout.ps1", "restart.ps1", "uninstall-sprout.ps1", "update.ps1"]


def remove_old_scripts():
    """The .ps1 scripts moved into scripts/. update.ps1 never deletes files, so installs updated from
    before the move still have the old copies next to server.py: remove them once the new ones are there.
    Runs a little after start, as the old update.ps1 may still be finishing."""
    for name in OLD_SCRIPTS:
        old, new = ROOT / name, ROOT / "scripts" / name
        if old.is_file() and new.is_file():
            try:
                old.unlink()
            except OSError:
                pass  # tried again at the next start


if __name__ == "__main__":
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"Sprout is already running at http://127.0.0.1:{PORT}")
        raise SystemExit(0)
    migrate_to_my_data()  # first: nothing may create a file in my-data/ before the old one is moved
    DATA.mkdir(exist_ok=True)
    ensure_profile_guide()
    write_apps(read_apps())  # migrate the CSV to the current column set
    backup_today()
    threading.Timer(30, remove_old_scripts).start()  # non-daemon is fine: it ends within 30 s
    print(f"Sprout running at http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    server.serve_forever()
