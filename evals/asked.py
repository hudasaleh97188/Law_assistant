"""Every question the search tests ask, in one place. embed.py makes a vector for each, so the tests run without the model.

  exam          36 exam questions where one article (or a pair) holds the answer, written by the author of the topics
  independent   150 questions, each written by another AI from an article picked at random (new_questions.py)
  chapters      "Which articles regulate X?" for every chapter of the five big codes with 5 to 60 articles
  amended       the heading of every article that has an earlier text
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import yaml
from build import HERE, articles, full_ref, read_laws, ref, topic_rows

read = lambda name: (HERE / name).read_text(encoding="utf-8")

def exam():
    """[(id, question, {right articles})]"""
    return [(q["id"], q["ask"], {full_ref(n) for n in q["articles"]}) for q in yaml.safe_load(read("evals/questions.yaml"))["questions"] if q["type"] in ("fact", "everyday", "combined")]

def independent():
    lines = [l.split(" | ", 1) for l in read("evals/independent.txt").splitlines() if l and l[0] != "#"]
    return [(str(i), ask, {article}) for i, (article, ask) in enumerate(lines)]

def picks(name):
    """{id: (law, [topics])}: what an AI chose for each question. It saw the names of the laws and topics, and no article."""
    lines = [[x.strip() for x in l.split("|")] for l in read(f"evals/picks/{name}.txt").splitlines() if l and l[0] != "#"]
    return {i: (int(law), [t.strip() for t in topics.split(",")]) for i, law, topics in lines}

def chapters(arts):
    """[(topic, question, {all its articles})]. The answer key is the law's own chapter (knowledge/chapters.yaml)."""
    plan = yaml.safe_load(read("knowledge/chapters.yaml")); name = {k: ar for k, _, ar, *_ in topic_rows(yaml.safe_load(read("knowledge/topics.yaml")))}; found = {}
    for law, topics in plan.items():
        for topic, ranges in topics.items():
            numbers = {n for r in ranges for n in range(int(str(r).split("-")[0]), int(str(r).split("-")[-1]) + 1)}
            found.setdefault(topic, []).append({ref(law, "law", x["no"]) for x in arts if x["now"] and x["law"] == law and x["scope"] == "law" and int(x["no"].split()[0]) in numbers})
    return [(t, f"ما هي المواد التي تنظم {name[t]}؟", s[0]) for t, s in found.items() if len(s) == 1 and 5 <= len(s[0]) <= 60]      # a topic found in two codes has no single chapter

def amended(arts):
    """[(earlier text, today's text, question)], as item_ids."""
    by = {x["item"]: x for x in arts}; out = []
    for x in (x for x in arts if x["now"] and x["replaces"]):
        old = x["replaces"]
        while old: out.append((old, x["item"], f"{x['heading']} في {x['law_name']}")); old = by[old]["replaces"]
    return out

def everything():
    arts = list(articles(read_laws()))
    return dict.fromkeys([q["ask"] for q in yaml.safe_load(read("evals/questions.yaml"))["questions"]] + [q for _, q, _ in independent()] + [q for _, q, _ in chapters(arts)] + [q for *_, q in amended(arts)])
