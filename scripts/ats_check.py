"""ATS check of an exported resume (or cover letter) PDF.

Reads the PDF's text layer the way a simple applicant tracking system does, and compares it with the
job folder's resume.md (or cover-letter.md) and keywords. Prints a Markdown report; the AI copies it
into the job's review.md (see AGENTS.md, step 6, and docs/resume-standard.md, section 7).

Usage:
    python scripts/ats_check.py my-data/jobs/<folder>                 # resume.pdf vs resume.md
    python scripts/ats_check.py my-data/jobs/<folder> --doc cover-letter
    python scripts/ats_check.py <folder> --pdf other.pdf --keywords "onboarding, churn, HubSpot"

Text extraction uses pypdf if it is installed (pip install pypdf), else pdftotext (Poppler/Xpdf,
also shipped with Git for Windows). The extracted text is saved next to the PDF as <name>.ats.txt.
Exit code: 0 report printed, 2 no PDF or no way to read it.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADINGS = {
    "profile": ["profil", "profile", "summary", "a propos", "resume professionnel"],
    "experience": ["experience", "experiences", "parcours professionnel", "work history"],
    "education": ["formation", "formations", "education", "diplomes", "certifications"],
    "skills": ["competences", "skills", "savoir-faire"],
    "tools": ["outils", "tools", "logiciels", "informatique"],
    "languages": ["langues", "languages"],
}
BAD_CHARS = {"\ufffd": "replacement character �", "\ufb01": "ligature ﬁ", "\ufb02": "ligature ﬂ",
             "\ufb00": "ligature ﬀ", "\ufb03": "ligature ﬃ", "\ufb04": "ligature ﬄ"}


def norm(s):
    """Lower case, no accents, straight quotes and dashes, single spaces: for matching only."""
    s = s.replace("\u00ad", "")                       # soft hyphen
    s = unicodedata.normalize("NFKD", s)               # also splits ligatures fi -> f i
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    s = re.sub("[\u2010-\u2015\u2212]", "-", s)
    s = re.sub(r"[\u2022\u25cf\u25aa\u2023\u2043\u00b7]", " ", s)  # bullet glyphs
    s = re.sub(r"\s+", " ", s.lower())
    return s.strip()


def find_pdftotext():
    exe = shutil.which("pdftotext")
    if exe:
        return exe
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 os.path.expandvars(r"%LOCALAPPDATA%\Programs")):
        for sub in (r"Git\ucrt64\bin", r"Git\mingw64\bin", r"Git\usr\bin", r"poppler\Library\bin"):
            p = Path(base) / sub / "pdftotext.exe"
            if p.exists():
                return str(p)
    return None


def extract(pdf):
    """Returns (text, pages, tool). Pages are separated by form feeds in text."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(pdf))
        pages = [p.extract_text() or "" for p in reader.pages]
        return "\f".join(pages), len(pages), "pypdf"
    except ImportError:
        pass
    exe = find_pdftotext()
    if not exe:
        return None, 0, None
    out = subprocess.run([exe, "-enc", "UTF-8", str(pdf), "-"], capture_output=True)
    if out.returncode != 0:
        raise SystemExit(f"pdftotext failed: {out.stderr.decode('utf-8', 'replace').strip()}")
    text = out.stdout.decode("utf-8", "replace").rstrip("\f")
    return text, text.count("\f") + 1, "pdftotext"


def read_boxes(md):
    """{box name: [lines]} from a resume.md / cover-letter.md, skipping Alternatives."""
    boxes, cur = {}, None
    for line in md.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            cur = line[3:].strip()
            if cur.lower() == "alternatives":
                cur = None
            else:
                boxes[cur] = []
        elif cur and line.strip():
            boxes[cur].append(re.sub(r"^\s*(?:[-•*]\s+)", "", line).replace("**", "").strip())
    return boxes


def locate(line, text_n):
    """Where a line is in the normalized PDF text: (status, position).

    status: 'ok', 'cut' (start found, end not), 'changed' (end found, start not), 'missing'.
    """
    n = norm(line)
    pos = text_n.find(n)
    if pos >= 0:
        return "ok", pos
    k = min(35, max(12, len(n) // 3))
    head, tail = text_n.find(n[:k]), text_n.find(n[-k:])
    if head >= 0:
        return "cut", head
    if tail >= 0:
        return "changed", tail
    return "missing", -1


def keywords_from(folder, given):
    if given:
        return [k.strip() for k in re.split(r"[,;\n]", given) if k.strip()]
    notes = folder / "notes.md"
    if notes.exists():
        m = re.search(r"^\**Matched keywords\**\s*:\**\s*(.+)$", notes.read_text(encoding="utf-8"),
                      re.M | re.I)
        if m:
            # split on commas outside parentheses, then keep the part before any " (" note
            parts = re.split(r",\s*(?![^()]*\))", m.group(1).rstrip("."))
            return [re.sub(r"\s*\(.*?\)\s*", " ", p).strip(" .") for p in parts if p.strip()]
    return []


def short(s, n=70):
    return s if len(s) <= n else s[: n - 1] + "…"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="job folder, e.g. my-data/jobs/2026-12-12-acme-csm")
    ap.add_argument("--doc", choices=["resume", "cover-letter"], default="resume")
    ap.add_argument("--pdf", help="PDF file name or path (default: <doc>.pdf, or the only matching PDF)")
    ap.add_argument("--keywords", help="comma-separated keywords (default: 'Matched keywords' in notes.md)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    folder = Path(a.folder)
    if not folder.is_absolute() and not folder.exists():
        folder = ROOT / folder
    if a.pdf:
        pdf = Path(a.pdf) if Path(a.pdf).is_absolute() or Path(a.pdf).exists() else folder / a.pdf
    else:
        pdf = folder / f"{a.doc}.pdf"
        if not pdf.exists():
            want = ("cover", "lettre", "letter") if a.doc == "cover-letter" else ("resume", "cv")
            cands = [p for p in folder.glob("*.pdf") if any(w in p.name.lower() for w in want)]
            pdf = cands[0] if len(cands) == 1 else pdf
    if not pdf.exists():
        print(f"No PDF found: export the {a.doc} from Canva as PDF and save it as {folder / (a.doc + '.pdf')}")
        return 2

    text, pages, tool = extract(pdf)
    if tool is None:
        print("Can't read PDFs here: install pypdf (pip install pypdf) or Git for Windows (has pdftotext).")
        return 2
    pdf.with_suffix(".ats.txt").write_text(text, encoding="utf-8")
    text_n = norm(text)
    flat = re.sub(r"\s+", " ", text)
    out, problems = [], 0

    out.append(f"## PDF / ATS check: {pdf.name}")
    out.append(f"Read with {tool}; extracted text saved as `{pdf.with_suffix('.ats.txt').name}`.\n")

    # 1. text layer, size, pages
    size_kb = pdf.stat().st_size / 1024
    chars = len(flat.strip())
    rows = []
    rows.append(("Text layer", "pass" if chars > 300 else "FAIL",
                 f"{chars} characters extracted" + ("" if chars > 300 else ": the PDF is mostly images or outlined text, an ATS sees almost nothing")))
    rows.append(("Pages", "pass" if pages == 1 else ("check" if pages == 2 else "FAIL"), f"{pages}"))
    rows.append(("File size", "pass" if size_kb < 2048 else "FAIL", f"{size_kb:.0f} KB"))

    # 2. characters
    bad = []
    for ch, label in BAD_CHARS.items():
        if ch in text:
            bad.append(f"{label} ×{text.count(ch)}")
    pua = [c for c in text if 0xE000 <= ord(c) <= 0xF8FF]
    if pua:
        bad.append(f"private-use glyphs ×{len(pua)} (icon fonts or broken font)")
    cid = re.findall(r"\(cid:\d+\)", text)
    if cid:
        bad.append(f"(cid:…) codes ×{len(cid)} (font has no text mapping)")
    rows.append(("Characters", "pass" if not bad else "FAIL", "clean" if not bad else "; ".join(bad)))

    # 3. contact
    top = flat[: max(400, len(flat) // 3)]
    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", flat)
    phone = re.search(r"(?:\+\d{1,3}[\s.]?)?(?:\(?\d{1,4}\)?[\s.-]?){3,6}\d{2,4}", flat)
    linkedin = re.search(r"(?:linkedin\.com/)?in/[\w-]+", flat, re.I)
    found = [n for n, m in (("email", email), ("phone", phone), ("LinkedIn", linkedin)) if m]
    missing = [n for n in ("email", "phone", "LinkedIn") if n not in found]
    late = [n for n, m in (("email", email), ("phone", phone)) if m and m.group(0) not in top]
    status = "pass" if not missing and not late else ("FAIL" if "email" in missing else "check")
    detail = ", ".join(found) + " found" + (f"; missing: {', '.join(missing)}" if missing else "")
    if late:
        detail += f"; not near the top: {', '.join(late)}"
    rows.append(("Contact", status, detail))

    # 4. section headings
    if a.doc == "resume":
        lines_n = "\n".join(norm(l) for l in text.splitlines())
        have = [k for k, words in HEADINGS.items()
                # a heading line may add up to two words ("Expérience professionnelle", "Compétences clés")
                if any(re.search(rf"(^|\n)\s*{re.escape(w)}(\s+[^\s:]+){{0,2}}\s*(:|\n|$)", lines_n) for w in words)]
        need = ["experience", "education", "skills"]
        miss = [k for k in need if k not in have]
        rows.append(("Section headings", "pass" if not miss else "check",
                     ("found: " + ", ".join(have) if have else "none found as text")
                     + (f"; missing as text: {', '.join(miss)} (an ATS may not split the sections)" if miss else "")))

    out.append("| Check | Result | Detail |\n|---|---|---|")
    for name, res, det in rows:
        out.append(f"| {name} | {res} | {det} |")
        problems += res == "FAIL"

    # 5. content vs the .md, and reading order
    md = folder / f"{a.doc}.md"
    if md.exists():
        boxes = read_boxes(md)
        lost, spans = [], {}
        total = ok = 0
        for box, lines in boxes.items():
            for line in lines:
                if len(norm(line)) < 4:
                    continue
                total += 1
                st, pos = locate(line, text_n)
                if st == "ok":
                    ok += 1
                else:
                    lost.append((box, st, line))
                if pos >= 0 and len(norm(line)) >= 15:
                    spans.setdefault(box, []).append(pos)
        out.append(f"\n**Content vs `{md.name}`:** {ok} of {total} lines found word for word in the PDF.")
        if lost:
            label = {"cut": "cut off (start found, end not: box overflow?)",
                     "changed": "changed (end found, start not: edited in Canva?)",
                     "missing": "missing (not pasted, hidden, or rewritten)"}
            out.append("\n| Box | Problem | Line |\n|---|---|---|")
            for box, st, line in lost:
                out.append(f"| {box} | {label[st]} | {short(line)} |")
            problems += len(lost)

        # reading order: boxes whose spans overlap came out interleaved
        rng = {b: (min(p), max(p)) for b, p in spans.items() if p}
        order = sorted(rng, key=lambda b: rng[b][0])
        mixed = []
        for i, b in enumerate(order):
            for c in order[i + 1:]:
                if rng[c][0] < rng[b][1]:
                    mixed.append(f"{b} / {c}")
        out.append(f"\n**Reading order (as an ATS reads it):** {' → '.join(order) if order else 'n/a'}")
        if mixed:
            out.append(f"Interleaved boxes: {', '.join(mixed)}. Their lines are mixed in the text layer, "
                       "so an ATS may attach skills or dates to the wrong job.")
            problems += len(mixed)
        else:
            out.append("Each box comes out in one piece.")
    else:
        out.append(f"\n`{md.name}` not found: content and reading order not checked.")

    # 6. keywords
    kws = keywords_from(folder, a.keywords)
    if kws:
        # "a / b" means either wording counts
        hit = [k for k in kws if any(norm(alt) in text_n for alt in re.split(r"\s+/\s+", k) if alt.strip())]
        miss = [k for k in kws if k not in hit]
        out.append(f"\n**Keywords:** {len(hit)} of {len(kws)} found literally in the PDF text.")
        if miss:
            out.append("Not found literally (fine if the idea is there in other words; check the important ones): "
                       + "; ".join(miss))
    else:
        out.append("\n**Keywords:** none given (no 'Matched keywords' line in notes.md; use --keywords).")

    out.append(f"\n**Problems found:** {problems}")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
