"""Turn the file saved by browser_get.js into texts/laws.db.   python get/from_browser.py uae_laws.json.gz

browser_get.js reads the laws in a normal browser, for computers where get_laws.py cannot run. It also keeps the earlier texts of
amended articles and the list of amending decrees, which get_laws.py does not.
"""
import gzip, hashlib, json, re, sqlite3, sys
from pathlib import Path
from bs4 import BeautifulSoup
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build, get_laws
from build import DIGITS, MONTHS, one_line

EXTRA = """
CREATE TABLE IF NOT EXISTS amendment(          -- one row per article that a decree changed
  law_id INTEGER, mod_id INTEGER, issued TEXT, title TEXT, label TEXT, body TEXT, old_texts INTEGER);
CREATE TABLE IF NOT EXISTS old_text(           -- earlier texts of an article, 1 = the one just before today's
  law_id INTEGER, item_id INTEGER, back INTEGER, heading TEXT, body TEXT, PRIMARY KEY(law_id, item_id, back));
CREATE TABLE IF NOT EXISTS preamble(law_id INTEGER PRIMARY KEY, body TEXT);   -- the full name of the law and the laws it is based on"""

def text_of(el):
    for b in el.find_all("br"): b.replace_with("\n")
    return re.sub(r"[ \t\u00a0]+", " ", "\n".join(p.get_text() for p in el.find_all("p")) or el.get_text()).strip()

def main():
    raw = Path(sys.argv[1]).read_bytes(); laws = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
    out = build.HERE / "texts"; out.mkdir(exist_ok=True)
    db = sqlite3.connect(out / "laws.db"); db.executescript(get_laws.SCHEMA); db.executescript(EXTRA)
    for x in laws:
        lid = x["law_id"]
        for t in ("provision", "fetch", "amendment", "old_text", "relation"): db.execute(f"DELETE FROM {t} WHERE law_id=?", (lid,))
        pos = 0
        def save(item, kind, no, heading, body, prev, scope):
            nonlocal pos; pos += 1
            db.execute("INSERT INTO provision VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (lid, "ar", item, pos, kind, no, heading, body, int(prev), hashlib.sha256(body.encode()).hexdigest(), scope, int(item is not None)))
        # The preamble starts at the full name of the law ("... no. (33) of 2021 ...") and ends where the articles begin.
        name = list(re.finditer(r"^[ \t]*(?:مرسوم بقانون|قانون|قرار|مرسوم)[^\n]*رقم\s*\([^\n]*$", x["intro"], re.M)); start = name[0].start() if name else 0
        db.execute("INSERT OR REPLACE INTO preamble VALUES(?,?)", (lid, re.sub(r"\n\s*\n+", "\n", re.split(r"^[ \t]*الم\u0640*ادة", x["intro"][start:], flags=re.M)[0]).strip()))
        decree = get_laws.decree_articles(x["intro"]); arts = stored = 0
        for no, text in decree: save(None, "article", no, f"المادة ({no})", text, False, "issuing_decree")
        x["items"] = get_laws.tidy(x["items"])
        for i in x["items"]:
            if i["kind"] == "article": arts += 1; stored += bool(i["body"])
            save(i["item"], i["kind"], build.article_no(i["label"]) if i["kind"] == "article" else None, i["label"], i["body"], bool(i["prev"]), "law")
        for item, olds in x["previous"].items():
            for k, o in enumerate(olds, 1): db.execute("INSERT INTO old_text VALUES(?,?,?,?,?)", (lid, int(item), k, o["head"], o["body"]))
        seen, notes = set(), [f"plus {len(decree)} articles of the issuing decree"] if decree else []
        for m in x["mods"]:
            for it in BeautifulSoup(m["html"], "html.parser").select(".law_modification_item"):
                a = it.select_one('a[href*="/modifications/"]'); mod = int(re.search(r"/modifications/(\d+)", a["href"])[1]) if a else None
                if mod in seen: continue
                seen.add(mod); d = one_line(it.select_one(".date_").get_text(" ")).translate(DIGITS).split()
                issued = f"{d[2]}-{MONTHS[d[1]]:02d}-{int(d[0]):02d}" if len(d) == 3 and d[1] in MONTHS else None
                title = one_line(it.select_one(".name_").get_text()); areas = it.select(".item_area")
                for area in areas:
                    t = area.select_one(".text_area"); h = t and t.find("h4"); label = one_line(h.get_text()) if h else ""
                    if h: h.extract()
                    db.execute("INSERT INTO amendment VALUES(?,?,?,?,?,?,?)", (lid, mod, issued, title, label, text_of(t) if t else "", len(area.select(".i_m_item"))))
                if not areas: db.execute("INSERT INTO amendment VALUES(?,?,?,?,NULL,NULL,0)", (lid, mod, issued, title))
        for rid, text in x["related"]: db.execute("INSERT OR REPLACE INTO relation VALUES(?,?,?)", (lid, int(rid), text))
        status = "ok" if arts and arts == stored else "check"
        missing = [i["label"] for i in x["items"] if i["kind"] == "article" and not i["body"]]
        if missing: notes.append(f"no text for {len(missing)}: " + "; ".join(missing[:5]))
        db.execute("INSERT OR REPLACE INTO fetch VALUES(?,?,?,?,?,?,?,?,?,?)", (lid, "ar", x["title"], " | ".join(x["facts"]), x["at"], arts, stored, None, status, "; ".join(notes)))
        print(lid, status, f"{stored}/{arts}", "|", len(seen), "amending decrees,", len(x["previous"]), "articles with earlier texts", "|", "; ".join(notes))
    db.commit(); db.execute("VACUUM"); db.close(); print("saved texts/laws.db", f"{(out / 'laws.db').stat().st_size / 1e6:.1f} MB")

if __name__ == "__main__":
    main()
