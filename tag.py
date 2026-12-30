"""Draft knowledge/facts/<law>.yaml: an AI reads each article and fills a fixed form. Code checks the form, and a person reviews the result.

  python tag.py 1547 1559            these laws
  python tag.py all --limit 200      every law that has no topics yet, at most 200 articles in this run

Uses the same three variables as agent.py: LLM_BASE_URL, LLM_API_KEY, LLM_MODEL. It saves after every batch, so it can be stopped and run again.
The AI may only use topics from topics.yaml. Where none fits, it says so in knowledge/facts/<law>.missing.txt instead of inventing one.
"""
import argparse, json, os, sys
from pathlib import Path
import yaml
from build import HERE, articles, numbers, one_line, read_laws, topic_rows

KINDS = ["fine", "prison", "closure", "total_cap", "other"]
LINKS = ["repeals", "partially_repeals", "supersedes", "implements", "suspends", "amends"]
RULES = """You read articles of a UAE law (Arabic) and fill a form for each one. Use only topic keys from this list:

{topics}

For every article:
- about: the topics that MOST of its rules are on. Usually one, at most three. Take the narrowest topic that covers it.
- touches: other topics on which one clause sets a real rule, each with that clause. Leave out topics that are only mentioned, and leave out a topic that is already above or below one in `about`.
- penalties: each punishment it sets. fine = for one violation. total_cap = the most that several violations can add up to. Amounts in AED, prison in months. Leave out a number the article does not state.
- links: only laws that this article itself repeals, amends, suspends, replaces or implements. Not laws it merely mentions.
- no_topic: if no topic on the list fits, a short name for the topic that is missing. Then leave about empty.
Every quote is copied from the article word for word, 5 to 30 words, without changing a letter."""
Q = {"type": "string", "description": "copied word for word"}
def obj(req, **p): return {"type": "object", "properties": p, "required": req}
FORM = {"type": "function", "function": {"name": "save", "description": "Save the form for all the articles you were given.", "parameters": obj(["articles"], articles={"type": "array", "items": obj(
    ["n", "about", "touches", "penalties", "links"], n={"type": "integer", "description": "the number in square brackets"}, about={"type": "array", "items": {"type": "string"}}, no_topic={"type": "string"},
    touches={"type": "array", "items": obj(["topic", "quote"], topic={"type": "string"}, quote=Q)},
    penalties={"type": "array", "items": obj(["kind", "quote"], kind={"type": "string", "enum": KINDS}, clause={"type": "string"}, min_aed={"type": "number"}, max_aed={"type": "number"}, min_months={"type": "number"}, max_months={"type": "number"},
                                             per_worker={"type": "boolean"}, or_other={"type": "boolean", "description": "the court may give this or another punishment"}, **{"for": {"type": "string", "description": "what is punished, short, in Arabic"}}, quote=Q)},
    links={"type": "array", "items": obj(["relation", "type", "number", "year", "quote"], relation={"type": "string", "enum": LINKS}, type={"type": "string", "enum": ["Federal Law", "Federal Decree-Law", "Cabinet Resolution"]}, number={"type": "integer"}, year={"type": "integer"}, quote=Q)})})}}

def check(entry, body, known):
    """What is wrong with one form. The same rules as build.py."""
    out, text = [], one_line(body)
    for t in entry.get("about", []) + [x["topic"] for x in entry.get("touches", [])]:
        if t not in known: out.append(f"'{t}' is not on the list of topics")
    if not entry.get("about") and not entry.get("no_topic"): out.append("about is empty: choose a topic or fill no_topic")
    for x in entry.get("touches", []) + entry.get("penalties", []) + entry.get("links", []):
        if one_line(x["quote"]) not in text: out.append("this quote is not in the article word for word: " + x["quote"])
    for x in entry.get("penalties", []):
        for k in ("min_aed", "max_aed"):
            if k in x and int(x[k]) not in numbers(x["quote"]): out.append(f"{k} {x[k]} is not written as a number in its quote: leave it out or quote the words that hold it")
    for x in entry.get("links", []):
        if not {x["number"], x["year"]} <= numbers(x["quote"]): out.append(f"the quote does not name law {x['number']}/{x['year']}")
    return out

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("laws", nargs="+"); p.add_argument("--limit", type=int, default=10**9); p.add_argument("--size", type=int, default=9000, help="characters per request"); a = p.parse_args()
    from openai import OpenAI
    llm = OpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.environ.get("LLM_API_KEY", "none"), timeout=600, max_retries=4)
    topics = list(topic_rows(yaml.safe_load((HERE / "knowledge/topics.yaml").read_text(encoding="utf-8")))); known = {t[0] for t in topics}
    rules = RULES.format(topics="\n".join(f"{k}: {en} / {ar}. {m}" + (f" (under {parent})" if parent else "") for k, parent, ar, en, _, m in topics))
    laws = read_laws(); all_ = [x for x in articles(laws) if x["now"] and x["scope"] == "law" and x["body"]]
    chapters = yaml.safe_load((HERE / "knowledge/chapters.yaml").read_text(encoding="utf-8")) if (HERE / "knowledge/chapters.yaml").exists() else {}      # the big codes have their topics already
    ids = sorted({x["law"] for x in all_ if x["law"] not in chapters and not (f := HERE / f"knowledge/facts/{x['law']}.yaml").exists() or "tag.py" in f.read_text(encoding="utf-8")[:200]}) if a.laws == ["all"] else [int(x) for x in a.laws]
    left, tokens = a.limit, 0
    for lid in ids:
        file = HERE / f"knowledge/facts/{lid}.yaml"
        data = yaml.safe_load(file.read_text(encoding="utf-8")) if file.exists() else {"law": lid, "reviewed": False, "articles": {}, "penalties": [], "links": []}
        if data.get("reviewed"): print(lid, "is already reviewed, not touched"); continue
        todo = [x for x in all_ if x["law"] == lid and x["no"] not in {str(k) for k in data["articles"]}][:left]; batch, size, batches = [], 0, []
        for x in todo:
            if batch and size + len(x["body"]) > a.size: batches.append(batch); batch, size = [], 0
            batch.append(x); size += len(x["body"])
        if batch: batches.append(batch)
        for b in batches:
            messages = [{"role": "system", "content": rules}, {"role": "user", "content": f"Law: {laws[lid]['title']}\n\n" + "\n\n".join(f"[{i}] {x['path'] or ''} | {x['heading']}\n{x['body']}" for i, x in enumerate(b))}]
            good, waiting = {}, set(range(len(b)))
            for attempt in range(3):                                       # an entry that fails the check goes back to the AI twice, then is left out
                r = llm.chat.completions.create(model=os.environ["LLM_MODEL"], messages=messages, tools=[FORM], tool_choice={"type": "function", "function": {"name": "save"}})
                tokens += r.usage.total_tokens if r.usage else 0; m = r.choices[0].message; errors = []
                call = (m.tool_calls or [None])[0]
                try: got = {e["n"]: e for e in json.loads(call.function.arguments)["articles"]} if call else {}
                except (ValueError, KeyError, TypeError): got = {}
                for i in sorted(waiting):
                    bad = check(got[i], b[i]["body"], known) if i in got else ["no form for this article"]
                    if bad: errors += [f"[{i}] {e}" for e in bad]
                    else: good[i] = got[i]
                waiting -= set(good)
                if not waiting or not call: break
                messages += [m.model_dump(exclude_none=True), {"role": "tool", "tool_call_id": call.id, "content": "Not accepted. Send these articles again, corrected:\n" + "\n".join(errors)}]
            for i, e in sorted(good.items()):
                no = b[i]["no"]; key = int(no) if no and no.isdigit() else no
                if e.get("no_topic") and not e["about"]:
                    with open(HERE / f"knowledge/facts/{lid}.missing.txt", "a", encoding="utf-8") as f: f.write(f"{no}\t{e['no_topic']}\t{b[i]['heading']}\n")
                    continue
                data["articles"][key] = {"about": e["about"]} | ({"touches": {x["topic"]: one_line(x["quote"]) for x in e["touches"]}} if e["touches"] else {})
                data["penalties"] += [{"article": key} | {k: (int(v) if isinstance(v, float) else v) for k, v in x.items()} for x in e["penalties"]]
                data["links"] += [{"relation": x["relation"], "to": {"type": x["type"], "number": str(x["number"]), "year": x["year"]}, "article": key, "quote": x["quote"]} for x in e["links"]]
            file.write_text(f"# Drafted by tag.py with {os.environ['LLM_MODEL']}. Nobody has checked it yet: set reviewed to true when you have.\n" + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8")
            left -= len(b); print(f"{lid}: {len(data['articles'])} tagged" + (f", left out: {', '.join(str(b[i]['no']) for i in sorted(waiting))}" if waiting else ""), f"| {tokens:,} tokens so far", flush=True)
        if left <= 0: break

if __name__ == "__main__":
    main()
