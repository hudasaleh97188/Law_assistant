"""Runs get/get_laws.py against a small copy of the site's page layout on this computer. The real site is not touched.
   python tests/test_download.py"""
import gzip, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path
T = Path(__file__).resolve().parent; bad = 0
def check(name, got, want):
    global bad; ok = got == want; bad += not ok
    print("ok  " if ok else "FAIL", name, "" if ok else f"\n       got {got}\n       want {want}")
site = subprocess.Popen([sys.executable, str(T / "mock_site.py")]); time.sleep(1)
try:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as out:
        run = lambda: subprocess.run([sys.executable, str(T.parent / "get/get_laws.py"), "--list", str(T / "mock_laws.csv"), "--out", out, "--base", "http://127.0.0.1:8099", "--pause", "0.1"],
                                     capture_output=True, text=True, encoding="utf-8")
        r = run(); print(r.stdout); check("a refusal by the site stops the run", (r.returncode, "answered 403" in r.stdout), (2, True))
        db = sqlite3.connect(Path(out) / "laws.db"); q = lambda s: db.execute(s).fetchall()
        check("the good law is ok, the one with an empty article is flagged", q("SELECT law_id,status,stored_articles,index_articles FROM fetch ORDER BY 1"), [(1541, "ok", 8, 8), (1547, "check", 7, 8)])
        check("the issuing decree's own articles are kept apart", q("SELECT article_no,item_id FROM provision WHERE law_id=1541 AND scope='issuing_decree'"), [("1", None), ("2", None)])
        check("مكرر becomes bis", q("SELECT count(*) FROM provision WHERE law_id=1541 AND article_no='3 bis'"), [(1,)])
        check("chapter headings are kept", q("SELECT count(*) FROM provision WHERE law_id=1541 AND kind='part'"), [(2,)])
        check("an earlier text is noticed", q("SELECT count(*) FROM provision WHERE law_id=1541 AND has_previous_text=1"), [(1,)])
        check("each page is kept", [n for n, in q("SELECT name FROM page WHERE law_id=1541 ORDER BY 1")], ["law", "modifications", "related"])
        check("the kept page can be read again", "نص المادة 1" in gzip.decompress(q("SELECT html_gz FROM page WHERE law_id=1541 AND name='law'")[0][0]).decode(), True)
        sys.path.insert(0, str(T.parent)); import build                      # does build.py understand what was downloaded?
        build.HERE = Path(out); (Path(out) / "texts").mkdir(); (Path(out) / "texts/laws.db").write_bytes((Path(out) / "laws.db").read_bytes())
        laws = build.read_laws(); arts = list(build.articles(laws)); by = {(x["scope"], x["no"]): x for x in arts}
        check("build.py takes only the laws marked ok", list(laws), [1541])
        check("decree articles get their own negative IDs", [by["issuing_decree", n]["item"] for n in "12"], [-154101, -154102])
        check("an article knows its part and chapter", by["law", "7"]["path"], "الباب الأول: أحكام عامة > الفصل الثاني: الدعوى")
        check("the dates are read", (build.find_date(laws[1541]["facts"], "تاريخ إصدار التشريع"), build.find_date(laws[1541]["facts"], "تاريخ نفاذ التشريع")), ("2021-09-20", "2022-02-02"))
        db.close(); check("a second run skips the finished law", "Good law" in run().stdout, False)
finally: site.kill()
print("\nAll passed." if not bad else f"\n{bad} FAILED"); sys.exit(bool(bad))
