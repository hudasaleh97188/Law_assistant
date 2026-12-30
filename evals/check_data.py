"""Is the data right? No AI is used here.   python evals/check_data.py --db "..." [--second facts_by_someone_else.yaml]

1. The exam:  every expected answer is proved by a sentence of the law, and the database gives the expected result.
2. The tags:  articles that use a topic's own words but do not carry the topic. Each one is a possible missing tag.
3. --second:  a second reader (a person or another AI) tags the same law without seeing ours, in the format of knowledge/facts/<law>.yaml.
              Where the two agree we can relax. Where they differ, a person decides.
"""
import argparse, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import psycopg, yaml
from build import HERE, full_ref, numbers, one_line, ref

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--db", required=True); p.add_argument("--second"); a = p.parse_args()
con = psycopg.connect(a.db); exam = yaml.safe_load((HERE / "evals/questions.yaml").read_text(encoding="utf-8")); law = exam["law"]
body = {int(n.split()[0]): one_line(b) for n, b in con.execute("SELECT number, body FROM articles_on() WHERE law_id=%s AND scope='law'", (law,))}
texts = {}
def on(day):
    """{reference: text} of every article in force on a day."""
    if day not in texts: texts[day] = {ref(l, sc, n): one_line(b) for l, sc, n, b in con.execute("SELECT law_id, scope, number, body FROM articles_on(coalesce(%s::date, current_date))", (day,))}
    return texts[day]
bad = 0
def wrong(q, why):
    global bad; bad += 1; print(f"  WRONG  {q['id']}: {why}")

print("1. The exam"); proved = queried = 0
for q in exam["questions"]:
    for no in q["articles"] + q.get("also_ok", []):
        if full_ref(no) not in on(q.get("date")): wrong(q, f"there is no article {no}")
    for no, quote in q.get("quote", {}).items():
        proved += 1
        if one_line(quote) not in on(q.get("date")).get(full_ref(no), ""): wrong(q, f"the proof is not in article {no}: {quote}")
        if no not in q["articles"]: wrong(q, f"article {no} proves the answer but is not required")
    if q.get("quote") and not q.get("words_as_number"):
        have = set().union(*(numbers(x) for x in q["quote"].values())); text = " ".join(q["quote"].values())
        for s in q.get("say", []):
            if not any((o.isdigit() and int(o) in have) or o in text for o in s.split("|")): wrong(q, f"the expected {s} is not in the proof")
    if "sql" in q:
        queried += 1; got = [v for r in con.execute(q["sql"]).fetchall() for v in r]
        if got != q["expect"]: wrong(q, f"the database returns {got}, expected {q['expect']}")
print(f"   {len(exam['questions'])} questions, {proved} proofs checked in the law, {queried} answers checked in the database, {bad} wrong")

print("2. Topic words in an article that does not carry the topic")
plain = lambda t: re.sub(r"[\u064B-\u065F\u0670\u0640]", "", t)
# Definitions, and articles that only list things, name many topics without ruling on them.
seen = {(r[0], int(r[1].split()[0])) for r in con.execute("""WITH RECURSIVE up AS (SELECT topic, topic AS over FROM topic UNION SELECT u.topic, t.parent FROM up u JOIN topic t ON t.topic=u.over WHERE t.parent IS NOT NULL)
        SELECT DISTINCT over, number FROM article_topic JOIN up USING(topic) JOIN articles_on() USING(item_id) WHERE law_id=%s""", (law,))}
skip = {n for t, n in seen if t in ("definitions", "objectives")}; maybe = 0
for topic, ar, also in con.execute("SELECT topic, name_ar, also_called FROM topic t WHERE NOT EXISTS (SELECT 1 FROM topic c WHERE c.parent=t.topic) ORDER BY topic").fetchall():
    words = [plain(w) for w in [ar, *also] if len(w.split()) > 1]                        # single words are too common to mean anything
    hits = {n: w for n, b in body.items() for w in words if w in plain(b) and n not in skip and (topic, n) not in seen}
    for n, w in sorted(hits.items()):
        maybe += 1; b = plain(body[n]); i = b.find(w); print(f"   {topic:22} article {n:3}  …{b[max(0, i - 45):i + len(w) + 30]}…")
print(f"   {maybe} to look at")

if a.second:
    print("3. The second reader")
    ours = {(int(n.split()[0]), t) for n, t in con.execute("SELECT number, topic FROM article_topic JOIN articles_on() USING(item_id) WHERE law_id=%s AND is_main", (law,))}
    second = yaml.safe_load(Path(a.second).read_text(encoding="utf-8"))["articles"]; theirs = {(int(n), t) for n, e in second.items() for t in e["about"]}
    ours = {x for x in ours if x[0] in second}; both = ours & theirs
    print(f"   {len(second)} articles read by both. Same main topic: {len(both)}, only ours: {len(ours - theirs)}, only theirs: {len(theirs - ours)}")
    for n in sorted({x[0] for x in ours ^ theirs}): print(f"   article {n}: ours {sorted(t for m, t in ours if m == n)}, theirs {sorted(t for m, t in theirs if m == n)}")
sys.exit(bool(bad))
