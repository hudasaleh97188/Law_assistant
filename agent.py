"""Ask the law assistant.

  python agent.py --db "host=localhost user=law_agent password=read-only dbname=postgres" "كم يوم إجازتي السنوية؟"
  python agent.py --db "..." --exam answers.jsonl        answers every exam question, for evals/score_answers.py

One LLM, four tools, one database. It works with any service that speaks the OpenAI chat format. Set three variables first:
  LLM_BASE_URL   for example https://api.anthropic.com/v1/ or https://openrouter.ai/api/v1
  LLM_API_KEY    your key
  LLM_MODEL      a model that can call tools

The model never has the last word: before an answer is shown, plain code checks that every cited article exists, is in force
and really contains the quoted words. An answer that fails goes back to the model, and is withheld if it cannot be fixed.
"""
import argparse, json, os, re, sys
from datetime import date
from pathlib import Path
from build import HERE, one_line, ref

STEPS, FIXES, ROWS = 8, 2, 100
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROMPT = """You answer questions about UAE federal law, only from the database behind your tools. Today is {today}.
Laws loaded: {laws}

HOW TO WORK
- How many articles, or which articles, are about a subject: use `articles_about` with a topic from the list below. It gives the count and the complete list.
- Penalties, dates, totals, definitions, links between laws: use `query`. Never count or add up yourself, and never count a subject with LIKE.
- A situation described in everyday words: `search` in all laws first. If the results do not answer it, search again with the words a law would use, or inside one law, or look under a topic.
- Before you say that the law does not contain something: use `check_every_article`.
- When you have what you need, call `answer`. Cite the item_id of every article the answer rests on, with a quote copied word for word from its text.
  For a count or a complete list, put the item_ids in `counted` instead; they need no quotes.
- A question about an earlier day: give that day as `date` to the tools and to `answer`, and in SQL use articles_on('YYYY-MM-DD'). Amended articles have one row per version.
- If the law does not say, or leaves it to a regulation that is not loaded: found = false, and say why. Never fill a gap from your own knowledge.
- Answer in the language of the question, short, with numbers as digits.

DATABASE (PostgreSQL, read only)
law(law_id, type, number, year, title_ar, title_en, issued, effective, repealed_on, in_corpus)
article(item_id, law_id, scope 'law'|'issuing_decree', number text, section_path, heading, body, valid_from, valid_to, amended, see_regulation)
penalty(item_id, clause, punishes, kind 'fine'|'prison'|'closure'|'total_cap'|'other', min_aed, max_aed, min_months, max_months, per_worker, quote)
   A fine is for one violation. total_cap is the most that several violations can add up to.
definition(item_id, term, meaning)
law_link(from_law, relation 'amends'|'repeals'|'partially_repeals'|'supersedes'|'implements'|'suspends'|'refers_to', to_law, from_item, effective, quote)
article_change(by_law, action, old_item, new_item, effective)      article_cites(from_item, to_item)
law_totals(law_id, title, law_articles, decree_articles)           link_problems(what, problem): texts whose history is not complete
articles_on(date)            the articles in force on a date. Use it instead of `article` for anything about the law as it stands.

TOPICS (key: Arabic / English). A topic includes the ones indented under it.
{topics}"""

def tool(name, about, **props):
    return {"type": "function", "function": {"name": name, "description": about, "parameters": {"type": "object", "properties": props, "required": [k for k in props if k != "date" and not (name == "search" and k == "law_id")]}}}
TEXT = {"type": "string"}
DAY = {"type": "string", "description": "YYYY-MM-DD, only if the question is about the law on an earlier day. Leave it out for today."}
TOOLS = [
    tool("query", "Run one read-only SQL SELECT on the database.", sql=TEXT),
    tool("articles_about", "The complete list and the count of articles under a topic, with their item_ids. The topic must be a key from the list of topics.", topic=TEXT, date=DAY),
    tool("search", "Find articles by meaning. Returns the best few with their text. Not a complete list, so never count with it. Leave law_id out at first: a wrong law hides the right article. Give it when the question names the law, or when the first results point to it.", text=TEXT, law_id={"type": "integer", "description": "search inside this law only"}, date=DAY),
    tool("check_every_article", "Read every article in force, one by one, for a subject. Slow. Use it before saying that something is not in the law.", subject=TEXT, law_id={"type": "integer", "description": "the law to read"}),
    tool("answer", "Give the final answer.", found={"type": "boolean", "description": "false if the law does not say or the text is not here"}, answer=TEXT,
         citations={"type": "array", "items": {"type": "object", "properties": {"item_id": {"type": "integer"}, "quote": TEXT}, "required": ["item_id", "quote"]}},
         counted={"type": "array", "items": {"type": "integer"}, "description": "item_ids of the articles in a count or a complete list, otherwise empty"}, date=DAY)]

class Assistant:
    def __init__(self, db, show=False):
        import psycopg, yaml
        from openai import OpenAI
        self.con = psycopg.connect(db, autocommit=True); self.show = show
        can_write, boss = self.con.execute("SELECT has_table_privilege('article','INSERT,UPDATE,DELETE'), (SELECT rolsuper FROM pg_roles WHERE rolname=current_user)").fetchone()
        if can_write or boss: sys.exit("Log in as law_agent. This user can change the database, and the model must not be able to.")
        self.llm = OpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.environ.get("LLM_API_KEY", "none"), timeout=1800); self.model = os.environ["LLM_MODEL"]
        laws = self.con.execute("SELECT law_id, type, number, year, coalesce(title_ar,''), coalesce(title_en,'') FROM law WHERE in_corpus ORDER BY 1").fetchall()
        def tree(t, depth=0):
            for key, v in t.items(): yield f"{'  ' * depth}{key}: {v['ar']} / {v['en']}"; yield from tree(v.get("under", {}), depth + 1)
        self.system = PROMPT.format(today=date.today(), laws="; ".join(f"{t} {n}/{y} {ar} {en} (law_id {i})" for i, t, n, y, ar, en in laws),
                                    topics="\n".join(tree(yaml.safe_load((HERE / "knowledge/topics.yaml").read_text(encoding="utf-8")))))
        self.encoder = None

    # ── The tools ──
    def query(self, sql):
        sql = sql.strip().rstrip(";")
        if not re.match(r"(?is)^(select|with)\b", sql): return "Only one SELECT is allowed."
        cur = self.con.execute(f"SELECT * FROM ({sql}\n) AS q LIMIT {ROWS + 1}", prepare=True)          # prepared: PostgreSQL then refuses a second statement
        rows, names = cur.fetchall(), [c.name for c in cur.description]
        out = "\n".join([" | ".join(names)] + [" | ".join("" if v is None else str(v) for v in r) for r in rows[:ROWS]])
        if re.search(r"(?i)\blike\b|~", sql): out += "\n(LIKE finds one spelling only. For a subject, use articles_about or search.)"
        return out + (f"\n(more than {ROWS} rows: only the first {ROWS} are shown, so count with SQL)" if len(rows) > ROWS else "" if rows else "\n(no rows)")

    def articles_about(self, topic, date=None, **_):
        if not self.con.execute("SELECT 1 FROM topic WHERE topic=%s", (topic,)).fetchone():
            near = self.con.execute("SELECT topic FROM find_topic(%s)", (topic,)).fetchall()
            return f"'{topic}' is not a topic key." + (f" Did you mean {', '.join(t for t, in near)}?" if near else " Choose a key from the list of topics.")
        rows = self.con.execute("SELECT item_id, law_id, number, heading, is_main, quote FROM articles_about(%s, coalesce(%s::date, current_date))", (topic, date)).fetchall()
        main, touch = [r for r in rows if r[4]], [r for r in rows if not r[4]]
        checked, chapter, total = self.con.execute("SELECT articles_checked, articles_by_chapter, articles_total FROM count_about(%s, coalesce(%s::date, current_date))", (topic, date)).fetchone()
        laws = {l for _, l, *_ in rows}; names = "; ".join(f"law_id {i} = {t} {n}/{y}" for i, t, n, y in self.con.execute("SELECT law_id, type, number, year FROM law WHERE law_id = ANY(%s)", (list(laws),)))
        return "\n".join([f"{len(main)} articles are about this topic:"] + [f"item_id {i} | law_id {l} | {h}" for i, l, n, h, *_ in main] +
                         [f"{len(touch)} more only touch it, in one clause:"] + [f"item_id {i} | law_id {l} | {h} | {q}" for i, l, n, h, _, q in touch] + [names, f"(Coverage: {checked} articles were read clause by clause, {chapter} have a main topic from the law's own chapters, {total - checked - chapter} have no topic yet. Say so if the question is about all laws.)"])

    def search(self, text, law_id=None, date=None, **_):
        if self.encoder is None:
            from sentence_transformers import SentenceTransformer
            self.encoder = SentenceTransformer(os.environ.get("EMBED_MODEL", "BAAI/bge-m3"), model_kwargs={"dtype": "float16"})   # must be the model that made the stored vectors; half precision needs half the memory
        v = "[" + ",".join(f"{x:.6f}" for x in self.encoder.encode_query([text], normalize_embeddings=True)[0]) + "]"
        rows = self.con.execute("""SELECT s.item_id, s.law_id, a.heading, a.body FROM search_articles(%s, %s::vector, 10, coalesce(%s::date, current_date), %s::int) s JOIN article a USING(item_id) ORDER BY s.place""", (text, v, date, law_id)).fetchall()
        return "\n\n".join(f"item_id {i} | law_id {l} | {one_line(h)}\n{one_line(b)[:1500]}{' … (cut: read the rest with query)' if len(one_line(b)) > 1500 else ''}" for i, l, h, b in rows) or "Nothing found."

    def check_every_article(self, subject, law_id, **_):
        rows = self.con.execute("SELECT item_id, heading, body FROM articles_on() WHERE law_id=%s ORDER BY position", (law_id,)).fetchall(); hits = []
        if not rows: return f"There is no law_id {law_id} in force here."
        batch, size, batches = [], 0, []
        for r in rows:
            if batch and size + len(r[2]) > 9000: batches.append(batch); batch, size = [], 0
            batch.append(r); size += len(r[2])
        for b in batches + [batch]:
            text = "\n\n".join(f"[{i}] {one_line(h)}\n{one_line(t)}" for i, h, t in b)
            r = self.llm.chat.completions.create(model=self.model, messages=[{"role": "user", "content":
                f"{text}\n\nWhich of these articles say something about: {subject}\nReply with their numbers in square brackets only, or NONE."}])
            said = re.sub(r"(?s)<think>.*?</think>", "", r.choices[0].message.content or ""); hits += [x for x in b if str(x[0]) in re.findall(r"\d+", said)]
        found = "\n\n".join(f"item_id {i} | {one_line(h)}\n{one_line(t)[:800]}" for i, h, t in hits) or "None of them."
        return f"All {len(rows)} articles of law_id {law_id} in force were read. About this subject:\n{found}"

    # ── The check that no model can skip ──
    def problems(self, a, used):
        out = []
        if not a.get("found") and not set(used) & {"query", "search", "articles_about", "check_every_article"}: out.append("You said it is not there without looking. Use a tool first.")
        for c in a.get("citations") or []:
            row = self.con.execute("SELECT heading||' '||body FROM articles_on(coalesce(%s::date, current_date)) WHERE item_id=%s", (a.get("date"), c.get("item_id"))).fetchone()
            if not row: out.append(f"item_id {c.get('item_id')} is not an article in force on that day. Use the item_id from a tool result, not the article number.")
            elif not one_line(c.get("quote")) or one_line(c["quote"]) not in one_line(row[0]): out.append(f"The quote for item_id {c['item_id']} is not in that article. Copy the words exactly.")
        for i in a.get("counted") or []:
            if not self.con.execute("SELECT 1 FROM articles_on(coalesce(%s::date, current_date)) WHERE item_id=%s", (a.get("date"), i)).fetchone(): out.append(f"item_id {i} in `counted` is not an article in force.")
        if a.get("found") and not (a.get("citations") or a.get("counted")) and "query" not in used: out.append("An answer needs a citation, or the item_ids in `counted`.")
        return out

    def ask(self, question):
        messages, fixes, used = [{"role": "system", "content": self.system}, {"role": "user", "content": question}], 0, []
        for step in range(STEPS):
            last = step == STEPS - 1
            r = self.llm.chat.completions.create(model=self.model, messages=messages, tools=TOOLS,
                                                 tool_choice={"type": "function", "function": {"name": "answer"}} if last else "auto")
            m = r.choices[0].message; messages.append(m.model_dump(exclude_none=True))
            if not m.tool_calls: messages.append({"role": "user", "content": "Use the tools. Give the final answer with the `answer` tool."}); continue
            for call in m.tool_calls:
                name = call.function.name
                try:
                    args = json.loads(call.function.arguments)
                    if name == "answer":
                        bad = self.problems(args, used)
                        if not bad: return self.finish(args, used)
                        fixes += 1; result = "Not accepted:\n" + "\n".join(bad)
                        if fixes > FIXES: return self.withheld(used, bad)
                    else: result = getattr(self, name)(**args) if name in ("query", "search", "articles_about", "check_every_article") else f"There is no tool {name}."
                except Exception as e: result = f"Error: {str(e).splitlines()[0]}"
                used.append(name)
                if self.show: print(f"  [{step + 1}] {name}: {call.function.arguments[:300]}\n      -> {one_line(result)[:200]}", file=sys.stderr)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
        return self.withheld(used, ["no answer within the step limit"])

    def withheld(self, used, why):
        return {"found": False, "withheld": why, "answer": "I could not give an answer that passes the check against the law text.", "articles": [], "quotes": {}, "used": used}

    def finish(self, a, used):
        out = {"found": bool(a.get("found")), "answer": a.get("answer", ""), "articles": [], "quotes": {}, "sources": [], "notes": [], "used": used}
        for c in a.get("citations") or []:
            no, scope, law, reg, lid = self.con.execute("""SELECT a.number, a.scope, concat_ws(' ', l.type, l.number||'/'||l.year), a.see_regulation, l.law_id FROM article a JOIN law l USING(law_id) WHERE item_id=%s""", (c["item_id"],)).fetchone()
            out["articles"].append(ref(lid, scope, no)); out["quotes"][ref(lid, scope, no)] = c["quote"]; out["sources"].append(f"{law}, Article {no}: {one_line(c['quote'])}")
            start, end, known = self.con.execute("SELECT valid_from, valid_to, start_known FROM article WHERE item_id=%s", (c["item_id"],)).fetchone()
            if start and not known: out["notes"].append(f"Article {no}: this text comes from a decree issued on {start}. The site does not give the day it started to apply.")
            if end: out["notes"].append(f"Article {no}: this is an earlier text. A decree issued on {end} replaced it.")
            if reg:
                r = self.con.execute("SELECT concat_ws(' ', type, number||'/'||year) FROM law_link JOIN law ON law_id=from_law WHERE relation='implements' AND to_law=%s", (lid,)).fetchone()
                out["notes"].append(f"Article {no} leaves details to the executive regulation" + (f" ({r[0]})." if r else ", which is not loaded yet."))
        for i in a.get("counted") or []:
            r = ref(*self.con.execute("SELECT law_id, scope, number FROM article WHERE item_id=%s", (i,)).fetchone())
            if r not in out["articles"]: out["articles"].append(r)
        if a.get("counted"): out["sources"].append("Counted: articles " + ", ".join(map(str, out["articles"])))
        return out

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("question", nargs="?"); p.add_argument("--db", required=True); p.add_argument("--exam", help="answer the whole exam and save it to this file")
    p.add_argument("--only", help="with --exam: only these question ids, separated by commas"); p.add_argument("--show", action="store_true", help="show each step"); a = p.parse_args()
    me = Assistant(a.db, a.show)
    if a.exam:
        import yaml
        errors = 0
        for q in yaml.safe_load((HERE / "evals/questions.yaml").read_text(encoding="utf-8"))["questions"]:
            if a.only and q["id"] not in a.only.split(","): continue
            try: x = me.ask(q["ask"])
            except Exception as e:
                errors += 1; print(q["id"], "-> ERROR", str(e)[:200])
                if errors == 3: sys.exit("Stopped after three errors. Check the key, the model name and the credit.")
                continue
            print(q["id"], "->", "withheld: " + x["withheld"][0] if "withheld" in x else x["answer"][:120])
            with open(a.exam, "a", encoding="utf-8") as f: f.write(json.dumps({"id": q["id"], **x}, ensure_ascii=False) + "\n")
        return
    if not a.question: p.error("write a question, or use --exam")
    x = me.ask(a.question); print("\n" + x["answer"] + "\n")
    for s in x.get("sources", []): print("  •", s)
    for n in dict.fromkeys(x.get("notes", [])): print("  Note:", n)
    print("\nThis is information from the law text, not legal advice.")

if __name__ == "__main__":
    main()
