"""Which way of searching finds the right article?   python evals/score_search.py --db "..." [--show]

Every way gets the same number of results. An earlier version of this test did not do that: the ontology could return whole lists,
plain search only five articles, and the ontology looked better than it is.

  words            PostgreSQL's own word search
  vectors          by meaning, in all laws together (plain RAG)
  hybrid (RRF)     the two lists above, 60 places deep, blended by reciprocal rank fusion with the usual constant of 60
  AI picks a law   an AI chose one law from the list of names, then vectors inside that law
  AI picks topics  the same, inside the one or two topics it chose
  right law        vectors inside the right law: the most that choosing a law could give
"""
import argparse, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import numpy as np, psycopg
import asked
from build import HERE, fingerprint, ref

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--db", required=True); p.add_argument("--vectors", default="bge-m3"); p.add_argument("--show", action="store_true", help="the place of the right article for each question"); a = p.parse_args()
con = psycopg.connect(a.db)
with np.load(HERE / f"vectors/{a.vectors}.npz") as z: vec = dict(zip(z["keys"].tolist(), z["vectors"]))
def vector(q):
    v = vec.get("q:" + fingerprint(q))
    if v is None: sys.exit("this question has no vector yet, run embed.py again: " + q)
    return "[" + ",".join(f"{n:.6f}" for n in v) + "]"
NEAR = "SELECT law_id, scope, number FROM articles_on() a WHERE meaning IS NOT NULL AND {} ORDER BY meaning <=> %(v)s::vector LIMIT 20"
WAYS = {"words": "SELECT a.law_id, a.scope, a.number FROM search_words(%(q)s, 20) s JOIN article a USING(item_id) ORDER BY s.score DESC, item_id",
        "vectors": NEAR.format("true"), "AI picks a law": NEAR.format("law_id = %(law)s"),
        "AI picks topics": NEAR.format("item_id IN (SELECT x.item_id FROM unnest(%(topics)s::text[]) t, LATERAL articles_about(t) x)"), "right law": NEAR.format("law_id = %(right)s")}
for name, title in (("independent", "150 questions written by another AI from random articles"), ("exam", "36 exam questions written by the author of the topics")):
    questions, picks = getattr(asked, name)(), asked.picks(name); places = {w: [] for w in [*list(WAYS)[:2], "hybrid (RRF)", *list(WAYS)[2:]]}; law_ok = 0
    for i, q, right in questions:
        law, topics = picks[i]; own = int(min(right).split(":")[0]); law_ok += law == own
        both = {}
        for w in ("words", "vectors"):
            for n, x in enumerate(con.execute(WAYS[w].replace(" 20", " 60"), {"q": q, "v": vector(q)}).fetchall(), 1): both[ref(*x)] = both.get(ref(*x), 0) + 1 / (60 + n)
        places["hybrid (RRF)"].append(next((n for n, x in enumerate(sorted(both, key=lambda x: -both[x])[:20], 1) if x in right), 99))
        for w, sql in WAYS.items():
            found = [ref(*x) for x in con.execute(sql, {"q": q, "v": vector(q), "law": law, "topics": topics, "right": own}).fetchall()]
            places[w].append(next((n for n, x in enumerate(found, 1) if x in right), 99))
        if a.show: print("  ".join(f"{w}: {places[w][-1] if places[w][-1] < 99 else '-':>2}" for w in places), "|", "/".join(sorted(right)), q)
    n = len(questions); print(f"\n{title}\n{'':16}" + "".join(f"first {k:<6}" for k in (5, 10, 20)))
    for w in places: print(f"{w:16}" + "".join(f"{sum(x <= k for x in places[w]):<4}{100 * sum(x <= k for x in places[w]) / n:3.0f}%    " for k in (5, 10, 20)))
    print(f"the AI chose the right law {law_ok} times out of {n}")
    if name == "exam":
        labour = [n for n, (_, _, right) in enumerate(questions) if all(r.startswith("1541:") for r in right)]
        print(f"the {len(labour)} questions about the Labour Law, first 5 by vectors: {sum(places['right law'][n] <= 5 for n in labour)} with only that law loaded, {sum(places['vectors'][n] <= 5 for n in labour)} with all 30")
    for k in (5, 10):
        v, l = places["vectors"], places["AI picks a law"]
        print(f"first {k}: choosing a law first won {sum(y <= k < x for x, y in zip(v, l))} questions that plain vectors missed, and lost {sum(x <= k < y for x, y in zip(v, l))} that they had found")
