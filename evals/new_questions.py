"""Make a fresh, independent test. The questions must not come from whoever made the topics.

  python evals/new_questions.py --seed 7 > task.txt                        150 random articles, with the task for another AI
  python evals/new_questions.py --seed 7 --reply reply.txt > new.txt       joins the AI's lines ("0 | question") to the right articles

evals/independent.txt was made this way with seed 20261230. The AI saw each article, but not our topics.
"""
import argparse, random, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from build import articles, one_line, read_laws, ref

TASK = """You are given articles of UAE laws in Arabic. For each article, write ONE question that an ordinary person in the UAE would ask when they have the problem that this article answers.

Rules
1. Everyday Arabic, the way people talk or write on WhatsApp. Gulf dialect is welcome.
2. Describe a situation, not a legal question.
3. Use everyday words instead of the article's legal terms wherever they exist. Never mention an article number, the name of a law, or the word for "article".
4. Put in enough detail that this article is the best answer to the question.
5. One or two short sentences, at most 30 words.

Reply with one line per article and nothing else, in this form:
number | question

ARTICLES
"""
p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--n", type=int, default=150); p.add_argument("--seed", type=int, default=20261230); p.add_argument("--reply"); a = p.parse_args()
# Left out: definitions, publication, repeals and other articles that nobody has a problem with, and very short or very long ones.
dull = re.compile("تعريف|تعاريف|نشر |النشر|النفاذ|الإلغاء|إلغاءات|اللائحة التنفيذية|القرارات التنفيذية|توفيق الأوضاع")
dull_body = re.compile("الجريدة الرسمية|(^|\\s)ي(ُ)?لغى كل حكم|تُ?صدر .{0,40}اللائحة التنفيذية")
fit = [x for x in articles(read_laws()) if x["now"] and x["scope"] == "law" and 25 <= len(x["body"].split()) <= 300 and not dull.search(x["heading"]) and not dull_body.search(x["body"])]
random.seed(a.seed); chosen = random.sample(fit, a.n)
if a.reply:
    said = dict(l.split(" | ", 1) for l in Path(a.reply).read_text(encoding="utf-8").splitlines() if re.match(r"\d+ \| ", l))
    for i, x in enumerate(chosen): print(f"{ref(x['law'], x['scope'], x['no'])} | {said[str(i)].strip()}")
else:
    print(TASK)
    for i, x in enumerate(chosen): print(f"[{i}] {x['law_name']}{' > ' + x['path'].split(' > ')[-1] if x['path'] else ''}\n{one_line(x['body'])}\n")
