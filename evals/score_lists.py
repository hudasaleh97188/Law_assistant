"""What similarity search cannot do, measured.   python evals/score_lists.py --db "..."

1. Complete lists. "Which articles regulate X?" for every chapter of the five big codes with 5 to 60 articles. The search may return exactly
   as many articles as the chapter has. The answer key is the law's own chapter, which is also where the ontology's topics come from, so the
   ontology has these lists by design. This is not a race: it shows how much a search leaves out. An article of another law counts as wrong here.
2. Old and new text. Every text that was replaced by an amendment, next to the text in force today, in one pile. Which one comes first?
"""
import argparse, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import numpy as np, psycopg
import asked
from build import HERE, articles, fingerprint, read_laws, ref

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--db", required=True); p.add_argument("--vectors", default="bge-m3"); p.add_argument("--save", help="write the share of each chapter to this file"); a = p.parse_args()
con = psycopg.connect(a.db); arts = list(articles(read_laws()))
with np.load(HERE / f"vectors/{a.vectors}.npz") as z: vec = dict(zip(z["keys"].tolist(), z["vectors"]))
vector = lambda q: "[" + ",".join(f"{n:.6f}" for n in vec["q:" + fingerprint(q)]) + "]"

chapters = asked.chapters(arts); print(f"1. {len(chapters)} chapters, {sum(len(s) for *_, s in chapters)} articles")
for times in (1, 3):
    share = []
    for _, q, right in chapters:
        found = {ref(*x) for x in con.execute("SELECT law_id, scope, number FROM articles_on() WHERE meaning IS NOT NULL ORDER BY meaning <=> %s::vector LIMIT %s", (vector(q), times * len(right))).fetchall()}
        share.append(len(found & right) / len(right))
    print(f"   {'as many results as the chapter has articles' if times == 1 else 'three times as many results':44} found on average {100 * np.mean(share):.0f}% of a chapter; complete: {sum(x == 1 for x in share)} of {len(share)}")
    if times == 1:
        tens = np.bincount([min(int(x * 10 + 1e-9), 10) for x in share], minlength=11); print("   chapters by share found, 0-9%, 10-19% ... 90-99%, 100%:", tens.tolist())
        if a.save: Path(a.save).write_text("topic,articles,share_found\n" + "".join(f"{t},{len(s)},{x:.3f}\n" for (t, _, s), x in zip(chapters, share)), encoding="utf-8")

pairs = asked.amended(arts); like = lambda x, y: con.execute("SELECT 1 - (x.meaning <=> y.meaning) FROM article x, article y WHERE x.item_id=%s AND y.item_id=%s", (x, y)).fetchone()[0]
same = [like(old, new) for old, new, _ in pairs]; first = 0
for old, new, q in pairs:
    x, y = (con.execute("SELECT 1 - (meaning <=> %s::vector) FROM article WHERE item_id=%s", (vector(q), i)).fetchone()[0] for i in (old, new)); first += x > y
now = [x["item"] for x in arts if x["now"]]; rng = np.random.default_rng(1); other = [like(int(x), int(y)) for x, y in rng.choice(now, (1000, 2))]
print(f"2. {len(pairs)} earlier texts. Similarity to today's text, middle value: {np.median(same):.2f}. Two random articles: {np.median(other):.2f}")
print(f"   searching by the article's heading, the earlier text comes before today's text {first} times out of {len(pairs)}")
