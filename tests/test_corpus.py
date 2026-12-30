"""Is the downloaded corpus complete and in order?   python tests/test_corpus.py      (needs corpus/laws.db, no database)"""
import collections, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); import build
laws = build.read_laws(); every = list(build.articles(laws)); now = [x for x in every if x["now"]]; bad = 0
def check(name, wrong):
    global bad; bad += bool(wrong); print("ok  " if not wrong else "FAIL", name, wrong or "")
check("every article has text", [(x["law"], x["no"]) for x in now if not x["body"]])
check("every article has a number", [(x["law"], x["heading"][:40]) for x in now if not x["no"]])
check("no number appears twice in one law", [k for k, v in collections.Counter((x["law"], x["scope"], x["no"]) for x in now).items() if v > 1])
check("every law has a start date", [k for k, v in laws.items() if not build.find_date(v["facts"], "تاريخ نفاذ التشريع")])
gaps = {}
for l in laws:
    n = [int(x["no"]) for x in now if x["law"] == l and x["scope"] == "law" and x["no"] and x["no"].isdigit()]; missing = sorted(set(range(1, max(n) + 1)) - set(n))
    if missing or n != sorted(n): gaps[l] = missing or "out of order"
check("each law counts 1, 2, 3 ... without a gap", gaps)
check("each earlier text ends where the next one starts", [x["item"] for x in every if x["end"] and not any(y["replaces"] == x["item"] and y["start"] == x["end"] for y in every)])
undated = [(x["law"], x["no"]) for x in now if x["amended"] and not x["start"]]
print(f"{len(laws)} laws, {len(now)} articles, {len(every) - len(now)} earlier texts; amended but without a date on the site: {undated or 'none'}")
sys.exit(bool(bad))
