"""LATER STEP, not part of the first run: read PDFs with Granite Docling V2 2B.

  pip install -U "docling[vlm]>=2.155.0"        (GPU strongly recommended)
  python get/get_laws.py --pdf                  # fetch the PDFs first
  python get/pdf_text.py --law 1161             # read one PDF and score it against the page text
  python get/pdf_text.py --all

Writes texts/<law>/pdf/<lang>.md and .json, then compares with the clean page text already in laws.db.
It never overwrites the page text. Use the output only for tables, schedules and PDF-only laws.
"""
import argparse, re, shutil, sqlite3, subprocess, sys, unicodedata
from difflib import SequenceMatcher
from pathlib import Path

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

def plain(text):
    """Same letters, whatever the vowel marks, spacing, markdown or digit style."""
    text = unicodedata.normalize("NFKC", text).translate(DIGITS)
    text = re.sub(r"[\u064B-\u065F\u0670\u0640\u200b-\u200f]", "", text)
    return re.sub(r"\s+", " ", re.sub(r"[#*|_>`\-–—‒−]+", " ", text)).strip()

def score(page_text, pdf_text):
    a, b = plain(page_text), plain(pdf_text)
    same = sum(m.size for m in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    numbers = lambda t: sorted(re.findall(r"\d+", t))
    na, nb = numbers(a), numbers(b)
    lost = list(na)
    for n in nb:
        if n in lost: lost.remove(n)
    return 100 * (1 - same / max(len(a), 1)), lost

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--texts", default=Path(__file__).resolve().parent.parent / "texts"); p.add_argument("--lang", default="ar")
    p.add_argument("--model", default="granite_docling_v2_2b")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--law", type=int); g.add_argument("--all", action="store_true")
    a = p.parse_args()
    if not shutil.which("docling"): sys.exit('Docling is not installed: pip install -U "docling[vlm]>=2.155.0"')
    root = Path(a.texts); db = sqlite3.connect(root / "laws.db")
    pdfs = [root / str(a.law) / f"{a.lang}.pdf"] if a.law else sorted(root.glob(f"*/{a.lang}.pdf"))
    for pdf in pdfs:
        if not pdf.exists(): print(f"{pdf}: missing, run get/get_laws.py --pdf"); continue
        out = pdf.parent / "pdf"; md = out / f"{a.lang}.md"
        if not md.exists():
            subprocess.run(["docling", "convert", str(pdf), "--pipeline", "vlm", "--vlm-model", a.model,
                            "--to", "md", "--to", "json", "--output", str(out)], check=True)
        rows = db.execute("SELECT heading, body FROM provision WHERE law_id=? AND lang=? ORDER BY position",
                          (int(pdf.parent.name), a.lang)).fetchall()
        if not rows: print(f"{pdf.parent.name}: no page text to compare, review by hand"); continue
        missing, lost = score("\n".join(f"{h}\n{b}" for h, b in rows), md.read_text(encoding="utf-8"))
        print(f"{pdf.parent.name}: {missing:.2f}% of the page text not matched; numbers missing: {lost[:10] or 'none'}")

if __name__ == "__main__":
    main()
