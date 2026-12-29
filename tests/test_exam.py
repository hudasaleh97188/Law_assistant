"""Does the exam marker catch mistakes?   python tests/test_exam.py --db "..."
It marks a perfect answer sheet, then the same sheet with one mistake planted in each of eight answers."""
import argparse, json, subprocess, sys, tempfile
from pathlib import Path
import yaml
ROOT = Path(__file__).resolve().parent.parent; bad = 0
p = argparse.ArgumentParser(); p.add_argument("--db", required=True); a = p.parse_args()
def check(name, ok):
    global bad; bad += not ok; print("ok  " if ok else "FAIL", name)
def sheet():
    out = {}
    for q in yaml.safe_load((ROOT / "evals/questions.yaml").read_text(encoding="utf-8"))["questions"]:
        body_quote = {str(n): t for n, t in q.get("quote", {}).items()}
        out[q["id"]] = {"id": q["id"], "found": q.get("found", True), "answer": " ".join(s.split("|")[0] for s in q.get("say", [])), "articles": q["articles"], "quotes": body_quote}
    return out
def mark(answers):
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "a.jsonl"; f.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in answers.values()), encoding="utf-8")
        return subprocess.run([sys.executable, str(ROOT / "evals/score_answers.py"), str(f), "--db", a.db], capture_output=True, text=True, encoding="utf-8")
good = mark(sheet()); check("a perfect sheet gets full marks", good.returncode == 0 and " 0 serious" in good.stdout)
if good.returncode: print(good.stdout, good.stderr)
planted = {
    "maternity": ("a wrong number", dict(answer="90 و 45")), "notice": ("an invented article", dict(articles=[43, 143])),
    "sick-leave": ("an invented quote", dict(quotes={"31": "إجازة مرضية لا تزيد مدتها على (120) يومًا"})), "passport": ("the wrong article", dict(articles=[6], quotes={})),
    "trap-minimum-wage": ("an answer the law does not give", dict(found=True, answer="5000 درهم")), "hours": ("'not there' when it is there", dict(found=False)),
    "list-housing": ("an incomplete list", dict(articles=[13])), "list-time-limit": ("a list with too much", dict(articles=[10, 54, 60]))}
s = sheet(); [s[k].update(v) for k, (_, v) in planted.items()]; r = mark(s).stdout
for k, (name, _) in planted.items(): check(f"catches {name}", any(k in line.split() for line in r.splitlines()))
check("and nothing else is marked wrong", f"{len(s) - len(planted)} of {len(s)} right" in r); check("four of them are called serious", " 4 serious" in r)
print("\nAll passed." if not bad else f"\n{bad} FAILED"); sys.exit(bool(bad))
