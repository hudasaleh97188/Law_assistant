"""Mark the exam of any system: our agent, ChatGPT, plain RAG.

  python evals/score_answers.py --make-exam                      writes evals/exam.md: the questions, without the answers
  python evals/score_answers.py answers.jsonl --db "..."         marks the answers

Give the AI only exam.md and the law text. Do not give it this repository: the right answers are in questions.yaml.
Marking uses plain rules, no AI. It cannot judge style, or a wrong sentence next to a right number: a person reads a sample for that.
"""
import argparse, collections, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import yaml
from build import DIGITS, HERE, numbers, one_line

RULES = """Answer each question from the UAE Labour Law only (Federal Decree-Law 33/2021, 74 articles, Arabic text supplied).
Return one line of JSON for each question, and nothing else:

{"id": "the question's id", "found": true, "answer": "short answer in the language of the question", "articles": [7], "quotes": {"7": "the clause, word for word"}}

- Write numbers as digits.
- `articles`: every article the answer rests on. `quotes`: the exact words from the law, copied, not rewritten.
- If the law does not say, or you do not have the text, put `"found": false` and say so. Do not guess.
"""
p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("answers", nargs="?"); p.add_argument("--db"); p.add_argument("--make-exam", action="store_true"); a = p.parse_args()
exam = yaml.safe_load((HERE / "evals/questions.yaml").read_text(encoding="utf-8")); questions = exam["questions"]
if a.make_exam:
    (HERE / "evals/exam.md").write_text("# Exam: UAE Labour Law\n\n" + RULES + "\n## Questions\n\n" + "\n".join(f"- `{q['id']}`: {q['ask']}" for q in questions) + "\n", encoding="utf-8")
    sys.exit(print("wrote evals/exam.md"))
if not (a.answers and a.db): p.error("give an answers file and --db, or --make-exam")
import psycopg
con = psycopg.connect(a.db)
body = {int(n.split()[0]): one_line(b) for n, b in con.execute("SELECT number, heading||' '||body FROM articles_on() WHERE law_id=%s AND scope='law'", (exam["law"],))}
answers = {}
for i, line in enumerate(Path(a.answers).read_text(encoding="utf-8").splitlines(), 1):
    if line.strip().startswith("{"):
        try: x = json.loads(line); answers[x["id"]] = x
        except (ValueError, KeyError) as e: print(f"line {i} is not a valid answer: {e}")

def mark(q, x):
    """(serious mistakes, other mistakes). Serious = it would mislead the person asking."""
    if x is None: return [], ["not answered"]
    serious, other = [], []
    cited = [int(n) for n in x.get("articles", [])]; text = one_line(x.get("answer")).translate(DIGITS); have = numbers(text)
    for n in cited:
        if n not in body: serious.append(f"article {n} does not exist")
    for n, quote in x.get("quotes", {}).items():
        if one_line(quote) not in body.get(int(n), ""): serious.append(f"invented quote for article {n}")
    should, did = q.get("found", True), x.get("found", True)
    if did and not should: serious.append("gave an answer that the law does not contain")
    if should and not did: serious.append("said it is not there, but it is")
    serious += [f"says: {w}" for w in q.get("never", []) if w in text]
    missing = [n for n in q["articles"] if n not in cited]
    if missing: other.append("did not cite article " + ", ".join(map(str, missing)))
    extra = [n for n in cited if n in body and n not in q["articles"] + q.get("also_ok", [])]
    if extra and q.get("exact"): other.append("listed too many: " + ", ".join(map(str, extra)))
    for s in q.get("say", []):
        if not any((o.isdigit() and int(o) in have) or (not o.isdigit() and o in text) for o in s.split("|")): other.append(f"does not say {s}")
    if [n for n in q["articles"] if n in cited and str(n) not in {str(k) for k in x.get("quotes", {})}] and q["type"] not in ("count", "list"): other.append("no quote as proof")
    return serious, other

right, total, grave = collections.Counter(), collections.Counter(), 0
for q in questions:
    serious, other = mark(q, answers.get(q["id"])); total[q["type"]] += 1; right[q["type"]] += not (serious or other); grave += bool(serious)
    if serious or other: print(f"  {'SERIOUS' if serious else 'wrong  '}  {q['id']:18} {'; '.join(serious + other)}")
print()
for t in total: print(f"  {t:10} {right[t]}/{total[t]}")
n = sum(right.values()); print(f"\n{n} of {len(questions)} right ({100 * n / len(questions):.0f}%), {grave} serious mistakes")
sys.exit(n < len(questions))
