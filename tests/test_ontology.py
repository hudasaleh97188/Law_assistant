"""Checks the rules of the ontology on small made-up laws.   python tests/test_ontology.py --db "..."
Everything happens in a temporary schema that is rolled back, so a built database is not touched."""
import argparse, sys
from pathlib import Path
import psycopg
ROOT = Path(__file__).resolve().parent.parent
p = argparse.ArgumentParser(); p.add_argument("--db", required=True); a = p.parse_args()
con = psycopg.connect(a.db); cur = con.cursor(); bad = 0
def check(name, got, want):
    global bad; ok = got == want; bad += not ok
    print("ok  " if ok else "FAIL", name, "" if ok else f"\n       got {got}\n       want {want}")
rows = lambda q, *v: cur.execute(q, v).fetchall()
col = lambda q, *v: [r[0] for r in rows(q, *v)]

cur.execute("CREATE EXTENSION IF NOT EXISTS vector; CREATE SCHEMA t; SET search_path = t, public")
cur.execute((ROOT / "ontology.sql").read_text(encoding="utf-8"))
cur.execute("""
INSERT INTO law(law_id,title_en,effective) VALUES (1,'Old law','2000-01-01'),(2,'New law','2020-01-01'),(3,'Amending decree','2024-01-01'),(4,'Regulation','2020-06-01'),(5,'Suspending decision','2023-01-01');
INSERT INTO article(item_id,law_id,position,scope,number,heading,body) VALUES
 (10,1,1,'law','1','الإجازات','إجازة العامل عشرون يوما'),
 (-21,2,1,'issuing_decree','1','مادة الإصدار','يعمل بالقانون المرافق'),(-22,2,2,'issuing_decree','2','إلغاء','يلغى القانون السابق'),
 (21,2,3,'law','1','الإجازة السنوية','إجازة العامل ثلاثون يوما'),(22,2,4,'law','2','الغرامة','غرامة لا تزيد على ألف درهم'),
 (23,2,5,'law','15','الراحة','يوم راحة. تحدد اللائحة التنفيذية المواعيد'),(24,2,6,'law','15 bis','الراحة الإضافية','نصف يوم راحة'),
 (25,2,7,'law','16','التفتيش','تفتيش العمل'),(41,4,1,'law','1','تنظيم الإجازات','مواعيد الإجازات');
-- the 2024 decree replaces article 2 and adds article 15 bis; the old law was repealed; article 16 is suspended for a year
INSERT INTO article(item_id,law_id,position,number,heading,body,valid_from,replaces) VALUES (32,2,4,'2','الغرامة','غرامة لا تزيد على خمسة آلاف درهم','2024-01-01',22);
UPDATE article SET valid_to='2024-01-01' WHERE item_id=22; UPDATE article SET valid_from='2024-01-01' WHERE item_id=24;
UPDATE law SET repealed_on='2020-01-01' WHERE law_id=1;
INSERT INTO article_change(by_law,action,old_item,new_item,effective,ends) VALUES (3,'replaces',22,32,'2024-01-01',NULL),(3,'adds',NULL,24,'2024-01-01',NULL),(5,'suspends',25,NULL,'2023-01-01','2024-01-01');
INSERT INTO law_link(from_law,relation,to_law,effective) VALUES (2,'repeals',1,'2020-01-01'),(4,'implements',2,'2020-06-01'),(3,'amends',2,'2024-01-01');
INSERT INTO topic VALUES ('time_off',NULL,'الراحة والإجازات','Time off','{}','x'),('leave','time_off','الإجازات','Leave','{}','x'),('fines',NULL,'الغرامات','Fines','{penalty}','x');
INSERT INTO article_topic(item_id,topic,is_main,quote) VALUES (10,'leave',true,NULL),(21,'leave',true,NULL),(41,'leave',true,NULL),(23,'time_off',true,NULL),(24,'time_off',true,NULL),(25,'leave',false,'x'),(22,'fines',true,NULL),(32,'fines',true,NULL);
UPDATE article SET topics_checked = (item_id <> -21);
INSERT INTO penalty(item_id,kind,max_aed,quote) VALUES (22,'fine',1000,'x'),(32,'fine',5000,'x');
""")
check("two Article 1s in one law stay separate", rows("SELECT scope,item_id FROM articles_on() WHERE law_id=2 AND number='1' ORDER BY 2"), [("issuing_decree", -21), ("law", 21)])
check("the count separates the decree from the law", rows("SELECT law_articles,decree_articles FROM law_totals WHERE law_id=2"), [(5, 2)])
check("before the amendment: old text, no 15 bis", col("SELECT item_id FROM articles_on('2021-01-01') WHERE law_id=2 AND scope='law' AND number IN ('2','15','15 bis') ORDER BY position"), [22, 23])
check("after the amendment: new text and 15 bis", col("SELECT item_id FROM articles_on('2025-01-01') WHERE law_id=2 AND scope='law' AND number IN ('2','15','15 bis') ORDER BY position"), [32, 23, 24])
check("the highest fine depends on the date", [col("SELECT max(max_aed)::int FROM penalty JOIN articles_on(%s::date) USING(item_id)", d)[0] for d in ("2021-01-01", "2025-01-01")], [1000, 5000])
check("the repealed law is gone after its repeal", [col("SELECT count(*) FROM articles_on(%s::date) WHERE law_id=1", d)[0] for d in ("2019-06-01", "2020-06-01")], [1, 0])
check("a suspended article leaves and comes back", [col("SELECT count(*) FROM articles_on(%s::date) WHERE item_id=25", d)[0] for d in ("2022-06-01", "2023-06-01", "2024-06-01")], [1, 0, 1])
check("a broad topic includes the narrower ones", col("SELECT item_id FROM articles_about('time_off','2025-01-01')"), [21, 23, 24, 25, 41])
check("the count: main, touching, laws, checked, total", rows("SELECT main_articles,touching_articles,laws,articles_checked,articles_by_chapter,articles_total FROM count_about('time_off','2025-01-01')"), [(4, 1, 2, 7, 0, 8)])
check("search never returns repealed text", 10 in col("SELECT item_id FROM search_articles('إجازة العامل')"), False)
check("search ignores ال, endings and question words", col("SELECT item_id FROM search_articles('كم عدد أيام الإجازات؟')")[:1] in ([21], [41]), True)
cur.execute("UPDATE article SET meaning = (SELECT array_agg(CASE WHEN i = abs(article.item_id) THEN 1 ELSE 0.001 END) FROM generate_series(1,1024) i)::vector")
v = "[" + ",".join("1" if i == 25 else "0.001" for i in range(1, 1025)) + "]"
check("meaning finds what words cannot", col("SELECT item_id FROM search_articles('كلمة غريبة', %s::vector, 1)", v), [25])
check("meaning also skips repealed text", 10 in col("SELECT item_id FROM search_articles('كلمة', %s::vector, 50)", v), False)
check("articles that need the regulation are marked", col("SELECT number FROM article WHERE see_regulation"), ["15"])
check("links and dates agree", rows("SELECT * FROM link_problems"), [])
cur.execute("UPDATE article SET valid_to=NULL WHERE item_id=22; UPDATE article SET amended=true WHERE item_id=23")
check("a forgotten end date and an undated amendment are reported", len(rows("SELECT * FROM link_problems")), 2)
for i, r in enumerate(("amends", "repeals", "partially_repeals", "supersedes", "implements", "suspends", "refers_to")): cur.execute("INSERT INTO law_link(from_law,relation,to_law) VALUES (5,%s,3)", (r,))
for r in ("replaces", "adds", "deletes", "renumbers", "suspends"): cur.execute("INSERT INTO article_change(by_law,action,old_item,effective) VALUES (5,%s,21,'2030-01-01')", (r,))
check("all the kinds of link can be stored", rows("SELECT count(DISTINCT relation) FROM law_link")[0][0] + rows("SELECT count(DISTINCT action) FROM article_change")[0][0], 12)
con.rollback()
if cur.execute("SELECT to_regclass('public.article')").fetchone()[0]:
    cur.execute("SET ROLE law_agent"); n = cur.execute("SELECT count(*) FROM public.article").fetchone()[0]
    try: cur.execute("DELETE FROM public.article"); refused = False
    except psycopg.errors.InsufficientPrivilege: refused = True
    con.rollback(); check(f"the agent can read ({n} articles) but not change", n > 0 and refused, True)
print("\nAll passed." if not bad else f"\n{bad} FAILED"); sys.exit(bool(bad))
