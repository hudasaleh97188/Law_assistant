"""Collect UAE federal laws from uaelegislation.gov.ae into files + a SQLite database.

  pip install playwright
  python get/get_laws.py --limit 1      # try one law first
  python get/get_laws.py                # all laws in texts/laws_30.csv

Everything goes into texts/laws.db: one row per article, plus a copy of each page, so that nothing has to be
downloaded twice. texts/<law>/ar.txt is the same text for reading.
PDFs are left out unless you add --pdf. Laws already marked ok are skipped on a re-run.
It opens one page at a time, waits 6 s between pages, and stops if the site blocks it.
"""
import argparse, csv, gzip, hashlib, re, sqlite3, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")      # Arabic on a Windows console

TEXTS = Path(__file__).resolve().parent.parent / "texts"

class Blocked(Exception):
    """The site refused us. Stop, do not keep trying."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS law(
  law_id INTEGER PRIMARY KEY, cluster TEXT, type TEXT, number TEXT, year INTEGER, title_en TEXT);
CREATE TABLE IF NOT EXISTS fetch(
  law_id INTEGER, lang TEXT, title TEXT, facts TEXT, fetched_at TEXT,
  index_articles INTEGER, stored_articles INTEGER, pdf_sha256 TEXT, status TEXT, note TEXT,
  PRIMARY KEY(law_id, lang));
CREATE TABLE IF NOT EXISTS provision(
  law_id INTEGER, lang TEXT, item_id INTEGER, position INTEGER, kind TEXT, article_no TEXT,
  heading TEXT, body TEXT, has_previous_text INTEGER, sha256 TEXT,
  scope TEXT, item_from_site INTEGER, PRIMARY KEY(law_id, lang, position));
CREATE TABLE IF NOT EXISTS page(
  law_id INTEGER, lang TEXT, name TEXT, url TEXT, html_gz BLOB, fetched_at TEXT, PRIMARY KEY(law_id, lang, name));
CREATE TABLE IF NOT EXISTS relation(
  law_id INTEGER, related_id INTEGER, title TEXT, PRIMARY KEY(law_id, related_id));
"""
ARTICLE = re.compile(r"^\s*(?:المادة|مادة|Article)\s*[\(\[]?\s*([0-9٠-٩]+)\s*(مكرر\S*|bis)?\s*[\)\]]?\s*(مكرر[اًا]*(?=\s|$)|bis\b)?", re.I)
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

def article_no(m):
    """'8', or '8 bis' for an inserted article (مكرر)."""
    return m.group(1).translate(DIGITS) + (" bis" if m.group(2) or m.group(3) else "")

# Reads the page from top to bottom: the introduction, the part and chapter headings, and every article.
# An issuing decree's own articles (المادة الأولى, الثانية ...) sit in the introduction and are NOT in the site's index.
EXTRACT = r"""() => {
  const clean = s => (s || '').replace(/[\u200c\u200e\u200f\u00ad]/g, '').replace(/[ \t\u00a0]+/g, ' ').trim();
  const key = s => clean(s).replace(/\s+/g, ' ');
  const main = document.querySelector('main');
  const labels = new Map();
  for (const a of document.querySelectorAll('a[href*="#item"]')) {
    const m = a.getAttribute('href').match(/#item(\d+)/);
    if (m && !labels.has(m[1])) labels.set(m[1], key(a.textContent));
  }
  const boxes = [...labels.keys()].map(id => document.getElementById('item' + id));
  const out = [], firstBox = boxes.find(Boolean);
  for (const el of main.querySelectorAll('h3,h4,[id^="item"]')) {
    const m = (el.id || '').match(/^item(\d+)$/);
    if (m && labels.has(m[1])) {
      const t = el.querySelector('.text_area');
      out.push({item: +m[1], label: labels.get(m[1]), body: t ? clean(t.innerText) : '',
                prev: /النصوص السابقة|Previous/i.test(el.textContent), kind: 'article'});
      labels.delete(m[1]);
    } else if (!el.closest('[id^="item"]')) {
      const h = key(el.innerText);
      if (/^(الكتاب|الباب|الفصل|الفرع|القسم|المبحث|Book|Part|Title|Chapter|Section|Preliminary)/i.test(h))
        out.push({item: null, label: h, body: '', prev: false, kind: 'part'});
    }
  }
  for (const [id, label] of labels) out.push({item: +id, label, body: '', prev: false, kind: 'article'});
  let intro = '';
  if (firstBox) { const r = document.createRange(); r.setStart(main, 0); r.setEndBefore(firstBox);
    const d = document.createElement('div'); d.append(r.cloneContents());
    d.querySelectorAll('br').forEach(b => b.replaceWith('\n')); d.querySelectorAll('p,h1,h2,h3,h4,h5,div').forEach(p => p.append('\n'));
    intro = clean(d.textContent); }
  return {items: out, intro};
}"""

ORDINALS = "الأولى الثانية الثالثة الرابعة الخامسة السادسة السابعة الثامنة التاسعة العاشرة".split()
ENGLISH = "One Two Three Four Five Six Seven Eight Nine Ten".split()

def decree_articles(intro):
    """[(number, text)] for the issuing decree's own articles, which the site leaves out of its index."""
    start = re.search(r"^\s*(نحن\s|مجلس الوزراء\s*:|We,)", intro, re.M)      # before this comes the page's own table of contents
    if start: intro = intro[start.start():]
    intro = intro.replace("\u0640", "")                                      # المـــادة is المادة with stretched letters
    names = {w: i for words in (ORDINALS, ENGLISH) for i, w in enumerate(words, 1)}
    head = re.compile(r"^[ \t]*(?:المادة|Article)[ \t]*\(?[ \t]*(" + "|".join(names) + r"|[0-9]+)[ \t]*\)?[ \t]*:?[ \t]*$", re.M | re.I)
    marks = [(m, names.get(m.group(1)) or names.get(m.group(1).title()) or int(m.group(1))) for m in head.finditer(intro)]
    out = []
    for i, (m, n) in enumerate(marks):
        text = intro[m.end():marks[i + 1][0].start() if i + 1 < len(marks) else len(intro)]
        text = re.split(r"^[ \t]*(?:الباب|باب|الكتاب|الفصل|Part|Book|Chapter|Preliminary)\b", text, flags=re.M)[0]
        out.append((str(n), re.sub(r"\n\s*\n+", "\n", text).strip()))
    return out

HEADING = re.compile(r"(الكتاب|الباب|الفصل|الفرع|القسم|المبحث|المطلب|(أولا|ثانيا|ثالثا|رابعا|خامسا|سادسا|سابعا|ثامنا|تاسعا|عاشرا)\b|[0-9٠-٩]+\s*[.\-]|[أ-ي]\s*[.\-])")

def tidy(items):
    """Drop the table of contents, which lists every heading a second time, and put headings that only the index has where they belong."""
    parts = [i["label"] for i in items if i["kind"] == "part"]; half = len(parts) // 2
    if half and parts[:half] == parts[half:]:
        drop = half; kept = []
        for i in items:
            if i["kind"] == "part" and drop: drop -= 1
            else: kept.append(i)
        items = kept
    plain = lambda s: re.sub(r"[\u064B-\u0652]", "", s)
    split = []                                                     # "Chapter one: Bribery: Article (275)" is a chapter and an article
    for i in items:
        m = re.match(r"^(?!\s*الم\u0640*ادة)(.+?)\s*:\s*(الم\u0640*ادة\s*\(.*)$", i["label"]) if i["kind"] == "article" else None
        if m: split += [i | {"kind": "part", "item": None, "label": h.strip(), "body": "", "prev": None} for h in m[1].split(" / ")] + [i | {"label": m[2]}]
        elif split and i["kind"] == "article" and split[-1]["kind"] == "article" and (split[-1]["label"], split[-1]["body"]) == (i["label"], i["body"]): pass   # listed twice
        else: split.append(i)
    items = split
    loose = [i for i in items if i["kind"] == "article" and not i["body"] and HEADING.match(plain(i["label"]))]
    items = [i for i in items if not any(i is x for x in loose)]
    for h in sorted(loose, key=lambda i: i["item"]):               # the site numbers headings and articles in reading order
        at = next((n for n, i in enumerate(items) if i["kind"] == "article" and i["item"] > h["item"]), len(items))
        items.insert(at, h | {"kind": "part", "item": None})
    return items

def load_everything(page):
    """The site loads articles in batches behind a 'Load more' link."""
    page.wait_for_selector('a[href*="#item"]', state="attached", timeout=45000)
    last = -1
    for _ in range(200):
        n = page.evaluate("document.querySelectorAll('main h4').length")
        more = page.locator('main a:visible', has_text=re.compile("Load more|حمل أكثر"))
        page.mouse.wheel(0, 20000)
        if more.count():
            try: more.first.click(timeout=3000)
            except Exception: pass
        elif n == last:
            return
        last = n
        page.wait_for_timeout(700)

def keep(page, db, law_id, lang, name):
    """A compressed copy of the page as the browser shows it."""
    db.execute("INSERT OR REPLACE INTO page VALUES(?,?,?,?,?,datetime('now'))",
               (law_id, lang, name, page.url, gzip.compress(page.content().encode())))

def collect(page, db, base, law_id, lang, out, pause, want_pdf):
    folder = out / str(law_id); folder.mkdir(parents=True, exist_ok=True)
    url = f"{base}/{lang}/legislations/{law_id}"
    resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
    if resp and resp.status in (403, 429):
        raise Blocked(f"the site answered {resp.status} for {url}")
    if not resp or resp.status != 200:
        raise RuntimeError(f"page answered {resp.status if resp else 'nothing'}")
    load_everything(page)
    title = page.locator("main h2").first.inner_text().strip()
    facts = page.evaluate("""() => [...document.querySelectorAll('main h4')].slice(0, 6)
        .map(h => (h.parentElement.innerText || '').replace(/\\s+/g, ' ').trim()).join(' | ')""")
    keep(page, db, law_id, lang, "law")
    got = page.evaluate(EXTRACT); items = tidy(got["items"])
    decree = decree_articles(got["intro"])

    digest, notes = None, []
    if want_pdf:
        time.sleep(pause)
        pdf = page.request.get(f"{url}/download", timeout=90000)
        raw = pdf.body()
        if pdf.ok and raw[:4] == b"%PDF":
            (folder / f"{lang}.pdf").write_bytes(raw); digest = hashlib.sha256(raw).hexdigest()
        else:
            notes.append(f"no PDF ({pdf.status})")
    (folder / f"{lang}.txt").write_text(
        "\n\n".join([title, got["intro"]] + [f"{i['label']}\n{i['body']}".strip() for i in items]) + "\n", encoding="utf-8")

    db.execute("DELETE FROM provision WHERE law_id=? AND lang=?", (law_id, lang))
    arts = stored = pos = 0
    def save(item, kind, no, heading, body, prev, scope):
        nonlocal pos
        pos += 1
        db.execute("INSERT INTO provision VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (law_id, lang, item, pos, kind, no, heading, body,
                   int(prev), hashlib.sha256(body.encode()).hexdigest(), scope, int(item is not None)))
    for no, text in decree:
        save(None, "article", no, f"المادة ({no})" if lang == "ar" else f"Article ({no})", text, False, "issuing_decree")
    for it in items:
        m = ARTICLE.match(it["label"])
        if it["kind"] == "article": arts += 1; stored += bool(it["body"])
        save(it["item"], it["kind"], article_no(m) if m else None, it["label"], it["body"], it["prev"], "law")
    if decree: notes.append(f"plus {len(decree)} articles of the issuing decree")
    missing = [i["label"] for i in items if i["kind"] == "article" and not i["body"]]
    if missing: notes.append("no text for: " + "; ".join(missing[:5]))
    status = "ok" if arts and arts == stored else "check"

    if lang == "ar":
        time.sleep(pause)
        page.goto(f"{url}/related-legislations", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(1500)
        keep(page, db, law_id, lang, "related")
        links = page.evaluate(r"""() => [...document.querySelectorAll('main a[href]')].map(a =>
            [((a.getAttribute('href') || '').match(/\/legislations\/(\d+)$/) || [])[1], a.textContent.trim()])""")
        for rid, text in links:
            if rid and int(rid) != law_id and text:
                db.execute("INSERT OR REPLACE INTO relation VALUES(?,?,?)", (law_id, int(rid), text))
        time.sleep(pause)                                   # the page that lists which decrees amended this law, and when
        resp = page.goto(f"{url}/modifications", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(1500)
        if resp and resp.status in (403, 429): raise Blocked(f"the site answered {resp.status} for {page.url}")
        if resp and resp.ok: keep(page, db, law_id, lang, "modifications")
        else: notes.append("no page of amendments")
    db.execute("INSERT OR REPLACE INTO fetch VALUES(?,?,?,?,datetime('now'),?,?,?,?,?)",
               (law_id, lang, title, facts, arts, stored, digest, status, "; ".join(notes)))
    db.commit()
    return status, arts, stored, "; ".join(notes)

def open_browser(pw, path, show):
    """Playwright's own browser if it is installed, otherwise the computer's Edge or Chrome."""
    tries = [{"executable_path": path}] if path else [{}, {"channel": "msedge"}, {"channel": "chrome"}]
    for t in tries:
        try: return pw.chromium.launch(headless=not show, **t)
        except Exception as e: last = e
    sys.exit(f"No browser could be started. Run:  python -m playwright install chromium\n{str(last).splitlines()[0]}")

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--list", default=TEXTS / "laws_30.csv"); p.add_argument("--out", default=TEXTS)
    p.add_argument("--langs", default="ar");      p.add_argument("--limit", type=int)
    p.add_argument("--pause", type=float, default=6); p.add_argument("--redo", action="store_true")
    p.add_argument("--pdf", action="store_true", help="also keep the PDFs")
    p.add_argument("--base", default="https://uaelegislation.gov.ae")
    p.add_argument("--browser", help="path to a browser, if the normal ones are not found")
    p.add_argument("--show", action="store_true", help="show the browser window while it works")
    a = p.parse_args()
    out = Path(a.out); out.mkdir(exist_ok=True)
    db = sqlite3.connect(out / "laws.db"); db.executescript(SCHEMA)
    laws = list(csv.DictReader(open(a.list, encoding="utf-8")))[:a.limit]
    bad = 0
    with sync_playwright() as pw:
        browser = open_browser(pw, a.browser, a.show)
        page = browser.new_page()
        for law in laws:
            lid = int(law["law_id"])
            db.execute("INSERT OR REPLACE INTO law VALUES(?,?,?,?,?,?)", (
                lid, law["cluster"], law["type"], law["number"], int(law["year"]), law["title_en"])); db.commit()
            for lang in a.langs.split(","):
                done = db.execute("SELECT 1 FROM fetch WHERE law_id=? AND lang=? AND status='ok'", (lid, lang)).fetchone()
                if done and not a.redo: continue
                try:
                    status, arts, stored, note = collect(page, db, a.base, lid, lang, out, a.pause, a.pdf)
                except Blocked as e:
                    db.rollback()
                    print(f"\nStopped: {e}\nOpen the site in your normal browser. If it works there, wait and re-run later; "
                          "if not, ask the site owner for access.")
                    return 2
                except Exception as e:
                    status, arts, stored, note = "failed", 0, 0, str(e).splitlines()[0]
                    db.rollback()
                    db.execute("INSERT OR REPLACE INTO fetch VALUES(?,?,NULL,NULL,datetime('now'),0,0,NULL,'failed',?)", (lid, lang, note))
                    db.commit()
                bad += status != "ok"
                print(f"{lid} {lang}  {status:6} {stored}/{arts} articles  {law['title_en']}  {note}", flush=True)
                time.sleep(a.pause)
        browser.close()
    print(f"\nDone. {bad} need a look." if bad else "\nDone. All ok.")
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())
