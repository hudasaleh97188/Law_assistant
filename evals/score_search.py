"""How often does search find the right article?   python evals/score_search.py --db "..." [--vectors bge-m3]

Side by side: words only and meaning only (found = the right article is in the first 5), what the agent's search returns, and the topic list
(found = the right article is somewhere under the topic; this assumes the AI picks the topic written in questions.yaml).
"""
import argparse, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent)); sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import psycopg, yaml
from build import HERE, fingerprint, full_ref, ref

p = argparse.ArgumentParser(); p.add_argument("--db", required=True); p.add_argument("--vectors")
p.add_argument("--picks", help="a file with the law and topic an AI chose for each question, to use instead of the ones in questions.yaml"); a = p.parse_args()
picks = {}
for l in Path(a.picks).read_text(encoding="utf-8").splitlines() if a.picks else []:
    if "|" in l: k, law_, t = (x.strip() for x in l.split("|")); picks[k] = (int(law_), t.split(", ")[0])
con = psycopg.connect(a.db); vec, name = {}, None
files = sorted((HERE / "vectors").glob((a.vectors or "*") + ".npz"))
if len(files) > 1: sys.exit("more than one file in vectors/: choose one with --vectors")
if files:
    import numpy as np
    name = files[0].stem
    with np.load(files[0]) as z: vec = dict(zip(z["keys"].tolist(), z["vectors"]))
print("vectors:", name or "none, so only word search is scored", "(TEST ONLY: compares spelling, not meaning)" if name == "letters" else "")
ways = {"words": "SELECT a.law_id, a.scope, a.number FROM search_words(%(q)s, 5) s JOIN article a USING(item_id) ORDER BY s.score DESC, item_id"}
if vec:
    ways["meaning"] = "SELECT law_id, scope, number FROM articles_on() WHERE meaning IS NOT NULL ORDER BY meaning <=> %(v)s::vector LIMIT 5"
    ways["in law"] = "SELECT a.law_id, a.scope, a.number FROM search_articles(%(q)s, %(v)s::vector, 5, current_date, %(l)s) s JOIN article a USING(item_id) ORDER BY s.place"      # the agent named the right law
    ways["agent"] = "SELECT a.law_id, a.scope, a.number FROM search_articles(%(q)s, %(v)s::vector, 5) s JOIN article a USING(item_id) ORDER BY s.place"      # what the agent gets: 5 by meaning, plus up to 3 by words
ways["topic"] = "SELECT a.law_id, a.scope, a.number FROM articles_about(%(t)s) JOIN article a USING(item_id)"      # the whole list under the topic, not a first 5
both = {"easy": 0, "hard": 0}; hits = {w: {"easy": 0, "hard": 0} for w in ways}; total = {"easy": 0, "hard": 0}
exam = yaml.safe_load((HERE / "evals/questions.yaml").read_text(encoding="utf-8"))
# Search is judged only where one article (or a pair) holds the answer. Counts, lists and penalties are the database's job.
for q in [q for q in exam["questions"] if q["type"] in ("fact", "everyday", "combined")]:
    level = q.get("words", "easy"); total[level] += 1; line = []
    v = vec.get("q:" + fingerprint(q["ask"])); v = None if v is None else "[" + ",".join(f"{n:.5f}" for n in v) + "]"
    if vec and v is None: sys.exit("this question has no vector yet, run embed.py again: " + q["ask"])
    in_law, topic = picks.get(q["id"]) or (int(full_ref(q["articles"][0]).split(":")[0]), q.get("topic")); either = False
    for w, sql in ways.items():
        if w == "topic" and not topic: line.append("topic: ·"); continue      # only the Labour Law has topics so far
        found = con.execute(sql, {"q": q["ask"], "v": v, "t": topic, "l": in_law}).fetchall()
        rank = next((i for i, x in enumerate(found, 1) if ref(*x) in [full_ref(n) for n in q["articles"]]), None)
        either |= rank is not None and w in ("in law", "topic"); hits[w][level] += rank is not None; line.append(f"{w}: {rank or '-'}")
    both[level] += either
    print(f"  {'  '.join(line):58} article {'/'.join(map(str, q['articles'])):7} {q['ask']}")
print("law and topic chosen by:", a.picks or "the author of the questions")
for w in ways: print(f"{w:8} uses the law's words: {hits[w]['easy']}/{total['easy']}   everyday words: {hits[w]['hard']}/{total['hard']}")
print(f"in law or topic: {both['easy']}/{total['easy']}   everyday words: {both['hard']}/{total['hard']}")
