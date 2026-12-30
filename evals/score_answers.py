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
from build import DIGITS, HERE, full_ref, numbers, one_line, ref

RULES = """Answer each question from the UAE Labour Law only (Federal Decree-Law 33/2021, 74 articles, Arabic text supplied).
Return one line of JSON for each question, and nothing else:

{"id": "the question's id", "found": true, "answer": "short answer in the language of the question", "articles": [7], "quotes": {"7": "the clause, word for word"}}

- Write numbers as digits.
- `articles`: every article the answer rests on. `quotes`: the exact words from the law, copied, not rewritten.
- If the law does not say, or you do not have the text, put `"found": false` and say so. Do not guess.
"""
p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("answers", nargs="?"); p.add_argument("--db"); p.add_argument("--make-exam", action="store_true"); p.add_argument("--labour", action="store_true", help="mark only the questions of exam.md"); a = p.parse_args()
exam = yaml.safe_load((HERE / "evals/questions.yaml").read_text(encoding="utf-8")); questions = exam["questions"]
labour = [q for q in questions if not q.get("date") and not any(":" in str(x) for x in q["articles"]) and "law_id=4011" not in q.get("sql", "") and "to_law=1161" not in q.get("sql", "")]     # can be answered from the Labour Law alone
if a.labour: questions = labour
if a.make_exam:
    (HERE / "evals/exam.md").write_text("# Exam: UAE Labour Law\n\n" + RULES + "\n## Questions\n\n" + "\n".join(f"- `{q['id']}`: {q['ask']}" for q in labour) + "\n", encoding="utf-8")
    sys.exit(print("wrote evals/exam.md"))
if not (a.answers and a.db): p.error("give an answers file and --db, or --make-exam")
import psycopg
con = psycopg.connect(a.db)
texts = {}
def on(day):
    if day not in texts: texts[day] = {ref(l, sc, n): one_line(t) for l, sc, n, t in con.execute("SELECT law_id, scope, number, heading||' '||body FROM articles_on(coalesce(%s::date, current_date))", (day,))}
    return texts[day]
answers = {}
for i, line in enumerate(Path(a.answers).read_text(encoding="utf-8").splitlines(), 1):
    if line.strip().startswith("{"):
        try: x = json.loads(line); answers[x["id"]] = x
        except (ValueError, KeyError) as e: print(f"line {i} is not a valid answer: {e}")

def mark(q, x):
    """(serious mistakes, other mistakes). Serious = it would mislead the person asking."""
    if x is None: return [], ["not answered"]
    serious, other = [], []
    body = on(q.get("date")); need = [full_ref(n) for n in q["articles"]]; fine = need + [full_ref(n) for n in q.get("also_ok", [])]
    cited = [full_ref(n) for n in x.get("articles", [])]; quoted = {full_ref(k): v for k, v in x.get("quotes", {}).items()}; text = one_line(x.get("answer")).translate(DIGITS); have = numbers(text)
    for n in cited:
        if n not in body: serious.append(f"article {n} does not exist")
    for n, quote in quoted.items():
        if one_line(quote) not in body.get(n, ""): serious.append(f"invented quote for article {n}")
    should, did = q.get("found", True), x.get("found", True)
    if did and not should: serious.append("gave an answer that the law does not contain")
    if should and not did: serious.append("said it is not there, but it is")
    serious += [f"says: {w}" for w in q.get("never", []) if w in text]
    missing = [n for n in need if n not in cited]
    if missing: other.append("did not cite article " + ", ".join(missing))
    extra = [n for n in cited if n in body and n not in fine]
    if extra and q.get("exact"): other.append("listed too many: " + ", ".join(extra))
    for s in q.get("say", []):
        if not any((o.isdigit() and int(o) in have) or (not o.isdigit() and o in text) for o in s.split("|")): other.append(f"does not say {s}")
    if [n for n in need if n in cited and n not in quoted] and q["type"] not in ("count", "list"): other.append("no quote as proof")
    return serious, other

right, total, grave = collections.Counter(), collections.Counter(), 0
for q in questions:
    serious, other = mark(q, answers.get(q["id"])); total[q["type"]] += 1; right[q["type"]] += not (serious or other); grave += bool(serious)
    if serious or other: print(f"  {'SERIOUS' if serious else 'wrong  '}  {q['id']:18} {'; '.join(serious + other)}")
print()
for t in total: print(f"  {t:10} {right[t]}/{total[t]}")
n = sum(right.values()); print(f"\n{n} of {len(questions)} right ({100 * n / len(questions):.0f}%), {grave} serious mistakes")
sys.exit(n < len(questions))
