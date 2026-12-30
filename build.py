"""Build the ontology from the files in this folder. Run it again after any change: it starts from zero each time.

  python build.py --db "host=localhost dbname=law"

Reads   texts/       the law texts
        knowledge/   what each article is about, its penalties and its links
        vectors/     the vectors, if embed.py has been run
Writes  the PostgreSQL database, and knowledge/review/<law>.md for a person to check.

It stops if a quote is not in the article word for word, if a topic is not on the approved list,
or if an amount is not in the sentence it is said to come from.
"""
import argparse, csv, hashlib, json, re, sqlite3, sys, unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8", errors="replace")     # Arabic on a Windows console
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
MONTHS = dict(zip("يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر".split(), range(1, 13)))
ARTICLE = re.compile(r"^\s*(?:المادة|مادة)\s*[\(\[]?\s*([0-9]+)\s*(مكرر\S*)?\s*[\)\]]?\s*(مكرر[اًا]*(?=\s|$))?")
OWN = r"(?:هذا المرسوم بقانون|هذا القانون|هذا القرار|هذا المرسوم)"
CITES = re.compile(r"(?:المادة|المادتين|المواد)\s*((?:\(\s*[0-9]+\s*\)\s*(?:،|,|و|أو)?\s*)+)\s*من\s+" + OWN)
LAW_NAME = r"(المرسوم بقانون (?:ال)?اتحادي|مرسوم بقانون اتحادي|القانون الاتحادي|قانون اتحادي|قرار مجلس الوزراء)\s+رقم\s*\(\s*([0-9]+)\s*\)\s*لسنة\s*([0-9]{4})"
OTHER_LAW = re.compile(LAW_NAME)
REPEALS = re.compile(r"(?:يلغى|تلغى|يلغي)\s+(?:ال)?(?=المرسوم|مرسوم|القانون|قانون|قرار)" + LAW_NAME)
AND_LAW = re.compile(r"،\s*و(?=المرسوم|مرسوم|القانون|قانون|قرار)" + LAW_NAME)
IMPLEMENTS = re.compile(r"اللائحة التنفيذية\s+(?:ل|لل)(مرسوم بقانون (?:ال)?اتحادي|قانون (?:ال)?اتحادي)\s+رقم\s*\(\s*([0-9]+)\s*\)\s*لسنة\s*([0-9]{4})")
LEVEL = {"الكتاب": 0, "الباب": 1, "الفصل": 2, "الفرع": 3, "القسم": 3, "المبحث": 4, "المطلب": 5}

def fail(message): sys.exit("STOPPED: " + message)
def one_line(t): return unicodedata.normalize("NFC", re.sub(r"\s+", " ", t or "").strip())     # NFC: one fixed order for vowel marks
def law_type(ar): return "Cabinet Resolution" if ar.startswith("قرار") else "Federal Decree-Law" if "مرسوم" in ar else "Federal Law"

def find_date(facts, name):
    m = re.search(name + r"\s+(\d{1,2})\s+(\S+)\s+(\d{4})", facts.translate(DIGITS))
    return f"{m[3]}-{MONTHS[m[2]]:02d}-{int(m[1]):02d}" if m and m[2] in MONTHS else None

def article_no(label):
    label = label.replace("\u0640", "").translate(DIGITS)
    label = re.sub(r"^\s*(?:الماد|المحاكم)\s*(?=\()", "المادة ", label)        # two typing mistakes on the site
    m = ARTICLE.match(label)
    return m and m[1] + (" bis" if m[2] or m[3] else "")

def read_laws():
    """{law_id: {title, facts, rows, olds, changes}}; a row is (item_id, kind, number, heading, body, amended, scope). laws.db wins over a JSON file.
    olds = {item_id: [(heading, body), ...]}, newest first.  changes = [(decree, day it was issued, its title, article number)]."""
    laws = {}
    for path in sorted((HERE / "texts").glob("*.json")):
        d = json.loads(path.read_text(encoding="utf-8"))
        laws[d["law_id"]] = {"title": d["title"], "facts": " | ".join(d["facts"]), "olds": {}, "changes": [], "rows": [
            (i["item"], "article" if article_no(i["label"]) else "part", article_no(i["label"]), i["label"], i["body"], i["prev"], "law") for i in d["items"]]}
    if (HERE / "texts/laws.db").exists():
        db = sqlite3.connect(HERE / "texts/laws.db"); history = db.execute("SELECT 1 FROM sqlite_master WHERE name='old_text'").fetchone()
        for lid, title, facts in db.execute("SELECT law_id,title,facts FROM fetch WHERE lang='ar' AND status='ok'").fetchall():
            laws[lid] = {"title": title, "facts": facts, "olds": {}, "changes": [], "rows": db.execute(
                "SELECT item_id,kind,article_no,heading,body,has_previous_text,scope FROM provision WHERE law_id=? AND lang='ar' ORDER BY position", (lid,)).fetchall()}
            if history:
                for item, h, t in db.execute("SELECT item_id,heading,body FROM old_text WHERE law_id=? ORDER BY item_id,back", (lid,)): laws[lid]["olds"].setdefault(item, []).append((h, t))
                laws[lid]["changes"] = [(m, d, t, article_no(l or "")) for m, d, t, l in db.execute("SELECT mod_id,issued,title,label FROM amendment WHERE law_id=? AND issued IS NOT NULL ORDER BY issued", (lid,))]
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='preamble'").fetchone():
                laws[lid]["preamble"] = (db.execute("SELECT body FROM preamble WHERE law_id=?", (lid,)).fetchone() or [""])[0]
    return laws

def articles(laws):
    """Every version of every article as a dict. Today's texts come first, in order, each with its place in the law (book > part > chapter)."""
    old = []
    for lid, law in laws.items():
        path, decree = {}, 0
        changed = {}
        for mod, day, _, no in law["changes"]:
            if no and (mod, day) not in changed.setdefault(no, []): changed[no].append((mod, day))
        decrees = sorted({(mod, day) for mod, day, _, _ in law["changes"]}, key=lambda x: x[1])
        for pos, (item, kind, no, heading, body, amended, scope) in enumerate(law["rows"], 1):
            if kind == "part":
                level = LEVEL.get(heading.split()[0], 6 if not re.match(r"[0-9٠-٩]|.\s*[.\-]", heading) else 7)
                path = {k: v for k, v in path.items() if k < level} | {level: one_line(heading)}
                continue
            olds = law["olds"].get(item, []); days = changed.get(no, []) if scope == "law" else []
            if len(olds) == 1 and not days and len(decrees) == 1: days = decrees          # the site forgot to list it, but only one decree ever amended this law
            if item is None: decree += 1; item = -(lid * 100 + decree)       # a decree's own article: no ID on the site
            a = dict(item=item, law=lid, pos=pos, scope=scope, no=no, path=" > ".join(path[k] for k in sorted(path)) or None,
                     heading=one_line(heading), body=body.strip(), amended=bool(amended or days), law_name=law["title"], now=True, start=None, end=None, by=None, action=None, replaces=None)
            # k earlier texts need k decrees. One decree more means that the first decree added the article.
            if days and len(days) in (len(olds), len(olds) + 1):
                texts = [t for _, t in reversed(olds)]; added = len(days) == len(olds) + 1; versions = []
                for k, t in enumerate(texts): versions.append(a | dict(item=-(1_000_000_000 + item * 10 + k), body=t.strip(), now=False))
                versions.append(a)
                for k, v in enumerate(versions):
                    d = k if added else k - 1
                    if d >= 0: v.update(by=days[d][0], start=days[d][1], action="replaces" if k else "adds", replaces=versions[k - 1]["item"] if k else None)
                    if d + 1 < len(days) : v["end"] = days[d + 1][1]
                old += versions[:-1]
            yield a
    yield from old

def ref(law, scope, no):
    """How the exam names an article: 1547:15, or 4011:D2 for Article 2 of the decree that issued law 4011."""
    return f"{law}:{'D' if scope == 'issuing_decree' else ''}{no}"

def full_ref(x, law=1541):
    return str(x) if ":" in str(x) else f"{law}:{x}"

def text_to_embed(a):
    """What the vector is made from. embed.py uses this same function, so a vector always matches its article."""
    return "\n".join(x for x in (a["law_name"], a["path"], a["heading"], a["body"]) if x)

def fingerprint(text): return hashlib.sha256(text.encode()).hexdigest()[:16]

def topic_rows(tree, parent=None):
    for key, t in tree.items():
        extra = set(t) - {"ar", "en", "also", "means", "under"}
        if extra: fail(f"topics.yaml, {key}: put quotes around text that has a comma or a colon in it: {extra}")
        yield key, parent, t["ar"], t["en"], t.get("also", []), t.get("means", "")
        yield from topic_rows(t.get("under", {}), key)

def numbers(text):
    """Every number in the text. In these laws (20.000) and (100,000) both use the mark for thousands."""
    return {int(re.sub(r"[.,٬]", "", n)) for n in re.findall(r"\d{1,3}(?:[.,٬]\d{3})+|\d+", text.translate(DIGITS))}

def main():
    import psycopg, psycopg.sql, yaml
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", required=True); p.add_argument("--agent-password", default="read-only", help="for the agent's read-only login, law_agent")
    p.add_argument("--vectors", help="which file in vectors/ to load, e.g. bge-m3")
    a = p.parse_args()
    names = {int(r["law_id"]): r for r in csv.DictReader(open(HERE / "texts/laws_30.csv", encoding="utf-8"))}
    laws = read_laws(); arts = list(articles(laws))
    if not arts: fail("no law texts found")

    con = psycopg.connect(a.db); cur = con.cursor()                         # everything below is one transaction: all of it, or nothing
    tables = {r[0] for r in cur.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
    if tables and "article_topic" not in tables: fail(f"this database already holds something else ({', '.join(sorted(tables)[:3])}). Give build.py an empty one.")
    cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    cur.execute((HERE / "ontology.sql").read_text(encoding="utf-8"))

    cur.execute(psycopg.sql.SQL("ALTER ROLE law_agent PASSWORD {}").format(psycopg.sql.Literal(a.agent_password)))

    # 1. Laws, articles and definitions: plain code, no AI.
    for lid, law in laws.items():
        n = names.get(lid, {})
        cur.execute("INSERT INTO law(law_id,type,number,year,title_ar,title_en,issued,effective) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)", (
            lid, n.get("type"), n.get("number") or None, n.get("year") or None, law["title"], n.get("title_en"),
            find_date(law["facts"], "تاريخ إصدار التشريع"), find_date(law["facts"], "تاريخ نفاذ التشريع")))
    by_no = {}
    for x in arts:
        cur.execute("INSERT INTO article(item_id,law_id,position,scope,number,section_path,heading,body,amended,valid_from,valid_to,start_known) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    [x[k] for k in ("item", "law", "pos", "scope", "no", "path", "heading", "body", "amended", "start", "end")] + [x["start"] is None])
        if not x["now"]: continue
        by_no.setdefault((x["law"], x["scope"], x["no"]), x)
        if "التعريفات" in x["heading"] or "تعريفات" in x["heading"]:
            for line in x["body"].splitlines():
                m = re.match(r"^\s*(?:\d+[.\-]\s*)?([^:.،]{2,60}?)\s*:\s*(\S.{3,})$", line)
                if m: cur.execute("INSERT INTO definition VALUES(%s,%s,%s) ON CONFLICT DO NOTHING", (x["item"], m[1], m[2].strip()))

    # Which decree changed which article. The site gives the day the decree was issued, not the day it started, so start_known is false.
    for lid, law in laws.items():
        for mod, day, title, _ in law["changes"]:
            cur.execute("INSERT INTO law(law_id,type,year,title_ar,issued,in_corpus) VALUES(%s,%s,%s,%s,%s,false) ON CONFLICT DO NOTHING", (-mod, law_type(title), int(day[:4]), title, day))
            cur.execute("INSERT INTO law_link(from_law,relation,to_law,effective,quote) VALUES(%s,'amends',%s,%s,%s) ON CONFLICT DO NOTHING", (-mod, lid, day, title))
    for x in arts:
        if x["replaces"]: cur.execute("UPDATE article SET replaces=%s WHERE item_id=%s", (x["replaces"], x["item"]))
        if x["by"]: cur.execute("INSERT INTO article_change(by_law,action,old_item,new_item,effective,start_known) VALUES(%s,%s,%s,%s,%s,false)", (-x["by"], x["action"], x["replaces"], x["item"], x["start"]))

    # 2. Links that are written out plainly: "Article (39) of this law", "Federal Law no. (8) of 1980".
    def law_id_for(type_, number, year):
        row = cur.execute("SELECT law_id FROM law WHERE type=%s AND number=%s AND year=%s", (type_, str(number), year)).fetchone()
        if row: return row[0]
        new = -(int(year) * 10000 + int(number) * 10 + ["Federal Law", "Federal Decree-Law", "Cabinet Resolution"].index(type_))
        cur.execute("INSERT INTO law(law_id,type,number,year,title_en,in_corpus) VALUES(%s,%s,%s,%s,%s,false)", (new, type_, str(number), year, f"{type_} {number}/{year}"))
        return new
    for x in (x for x in arts if x["now"]):
        body = x["body"].translate(DIGITS)
        for c in CITES.finditer(body):
            for n in re.findall(r"\d+", c[1]):
                t = by_no.get((x["law"], x["scope"], n))
                if t and t is not x: cur.execute("INSERT INTO article_cites VALUES(%s,%s) ON CONFLICT DO NOTHING", (x["item"], t["item"]))
        for m in OTHER_LAW.finditer(body):
            to = law_id_for(law_type(m[1]), m[2], int(m[3]))
            if to != x["law"]: cur.execute("INSERT INTO law_link(from_law,relation,to_law,from_item,quote,reviewed) VALUES(%s,'refers_to',%s,%s,%s,false) ON CONFLICT DO NOTHING", (x["law"], to, x["item"], one_line(m[0])))

        plain = re.sub(r"[\u064B-\u0652]", "", body); found = list(REPEALS.finditer(plain))      # "Federal Law no. (8) of 1980 is repealed"
        for m in list(found): found += AND_LAW.finditer(plain[m.end():].split("\n")[0].split(". ")[0])     # "... , and Federal Law no. ..."
        for m in found:
            to = law_id_for(law_type(m[1]), m[2], int(m[3])); day = cur.execute("SELECT effective FROM law WHERE law_id=%s", (x["law"],)).fetchone()[0]
            if to == x["law"]: continue
            cur.execute("INSERT INTO law_link(from_law,relation,to_law,from_item,effective,quote) VALUES(%s,'repeals',%s,%s,%s,%s) ON CONFLICT DO NOTHING", (x["law"], to, x["item"], day, one_line(m[0])))
            cur.execute("UPDATE law SET repealed_on=%s WHERE law_id=%s AND repealed_on IS NULL", (day, to))
    for lid, law in laws.items():
        text = (law.get("preamble") or "").translate(DIGITS); day = cur.execute("SELECT effective FROM law WHERE law_id=%s", (lid,)).fetchone()[0]
        m = IMPLEMENTS.search(text.splitlines()[0] if text else "")
        if m: cur.execute("INSERT INTO law_link(from_law,relation,to_law,effective,quote) VALUES(%s,'implements',%s,%s,%s) ON CONFLICT DO NOTHING", (lid, law_id_for(law_type(m[1]), m[2], int(m[3])), day, one_line(m[0])))
        for m in OTHER_LAW.finditer("\n".join(text.splitlines()[1:])):
            to = law_id_for(law_type(m[1]), m[2], int(m[3]))
            if to != lid: cur.execute("INSERT INTO law_link(from_law,relation,to_law,quote) VALUES(%s,'refers_to',%s,%s) ON CONFLICT DO NOTHING", (lid, to, one_line(m[0])))

    # 3. The approved topics.
    topics = list(topic_rows(yaml.safe_load((HERE / "knowledge/topics.yaml").read_text(encoding="utf-8")))); known = {t[0] for t in topics}
    for t in topics: cur.execute("INSERT INTO topic VALUES(%s,%s,%s,%s,%s,%s)", t)

    # 4. What each article is about, penalties and links: drafted by AI, checked here against the article text.
    used, by_item = set(), {x["item"]: x for x in arts}
    for path in sorted((HERE / "knowledge/facts").glob("*.yaml")):
        f = yaml.safe_load(path.read_text(encoding="utf-8")); lid = f["law"]; ok = bool(f.get("reviewed"))
        if lid not in laws: print(f"{path.name}: the text of law {lid} is not here yet, skipped"); continue
        def art(no):
            return by_no.get((lid, "law", str(no))) or fail(f"{path.name}: law {lid} has no article {no}")
        def check(no, quote):
            if one_line(quote) not in one_line(art(no)["body"]): fail(f"{path.name}, article {no}: this quote is not in the article: {quote}")
            return one_line(quote)
        for no, e in f["articles"].items():
            item, rev = art(no)["item"], bool(e.get("reviewed", ok))
            for t, quote in [(t, None) for t in e["about"]] + list(e.get("touches", {}).items()):
                if t not in known: fail(f"{path.name}, article {no}: '{t}' is not in topics.yaml")
                cur.execute("INSERT INTO article_topic VALUES(%s,%s,%s,%s,%s)", (item, t, quote is None, quote and check(no, quote), rev)); used.add(t)
            cur.execute("UPDATE article SET topics_checked = true WHERE item_id=%s", (item,))
        for e in f.get("penalties", []):
            x = art(e["article"])
            for _ in range(e.get("back", 0)): x = by_item.get(x["replaces"]) or fail(f"{path.name}, article {e['article']}: there is no earlier text number {e['back']}")
            quote = one_line(e["quote"])
            if quote not in one_line(x["body"]): fail(f"{path.name}, article {e['article']}: this quote is not in the article: {quote}")
            for k in ("min_aed", "max_aed"):
                if k in e and e[k] not in numbers(quote): fail(f"{path.name}, article {e['article']}: {e[k]} is not in its quote")
            cur.execute("""INSERT INTO penalty(item_id,clause,punishes,kind,min_aed,max_aed,min_months,max_months,per_worker,or_other,quote,reviewed)
                           VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", (x["item"], e.get("clause"), e.get("for"), e["kind"], e.get("min_aed"), e.get("max_aed"),
                           e.get("min_months"), e.get("max_months"), e.get("per_worker", False), e.get("or_other", False), quote, bool(e.get("reviewed", ok))))
        for e in f.get("links", []):
            quote, to = check(e["article"], e["quote"]), e["to"]
            if not {int(to["number"]), to["year"]} <= numbers(quote): fail(f"{path.name}: law {to['number']}/{to['year']} is not in its quote")
            tid = law_id_for(to["type"], to["number"], to["year"])
            cur.execute("INSERT INTO law_link(from_law,relation,to_law,from_item,effective,quote,reviewed) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (from_law,relation,to_law) DO UPDATE SET quote=excluded.quote, reviewed=excluded.reviewed",
                        (lid, e["relation"], tid, art(e["article"])["item"], e.get("effective"), quote, bool(e.get("reviewed", ok))))
            if e["relation"] in ("repeals", "supersedes"): cur.execute("UPDATE law SET repealed_on=%s WHERE law_id=%s", (e["effective"], tid))

    # The big codes: their own chapter headings give the main topic. The heading is kept as the reason.
    for lid, plan in yaml.safe_load((HERE / "knowledge/chapters.yaml").read_text(encoding="utf-8")).items():
        if lid not in laws: continue
        own = {}
        for t, ranges in plan.items():
            if t not in known: fail(f"chapters.yaml, law {lid}: '{t}' is not in topics.yaml")
            used.add(t)
            for lo, hi in (map(int, r.split("-")) for r in ranges):
                for n in range(lo, hi + 1):
                    if n in own: fail(f"chapters.yaml: article {n} of law {lid} is in both {own[n]} and {t}")
                    own[n] = t
        for x in arts:
            t = own.get(int(x["no"].split()[0])) if x["now"] and x["law"] == lid and x["scope"] == "law" else None
            if t: cur.execute("INSERT INTO article_topic VALUES(%s,%s,true,%s,false) ON CONFLICT DO NOTHING", (x["item"], t, (x["path"] or "").split(" > ")[-1] or None)); cur.execute("UPDATE article SET by_chapter=true WHERE item_id=%s", (x["item"],))

    # An earlier text is about the same topic as today's. A clause is only copied if the earlier text has it too.
    cur.execute("""WITH RECURSIVE v AS (SELECT item_id AS now, replaces AS old FROM article WHERE replaces IS NOT NULL AND valid_to IS NULL
                     UNION ALL SELECT v.now, a.replaces FROM v JOIN article a ON a.item_id=v.old WHERE a.replaces IS NOT NULL)
                   INSERT INTO article_topic SELECT v.old, t.topic, t.is_main, t.quote, false FROM v JOIN article_topic t ON t.item_id=v.now JOIN article o ON o.item_id=v.old
                   WHERE t.is_main OR position(t.quote IN regexp_replace(o.body, '\\s+', ' ', 'g')) > 0""")
    cur.execute("""WITH RECURSIVE v AS (SELECT item_id AS now, replaces AS old FROM article WHERE replaces IS NOT NULL AND valid_to IS NULL
                     UNION ALL SELECT v.now, a.replaces FROM v JOIN article a ON a.item_id=v.old WHERE a.replaces IS NOT NULL)
                   UPDATE article o SET topics_checked = n.topics_checked, by_chapter = n.by_chapter FROM v JOIN article n ON n.item_id=v.now WHERE o.item_id=v.old""")

    # 5. Vectors, only where the text is still the one that was embedded.
    files = sorted((HERE / "vectors").glob((a.vectors or "*") + ".npz")); loaded = 0
    if len(files) > 1: fail("more than one file in vectors/: choose one with --vectors")
    if files:
        import numpy as np
        with np.load(files[0]) as z: vec = dict(zip(z["keys"].tolist(), z["vectors"]))
        for x in arts:
            v = vec.get(fingerprint(text_to_embed(x)))
            if v is not None: cur.execute("UPDATE article SET meaning=%s::vector WHERE item_id=%s", ("[" + ",".join(f"{n:.6f}" for n in v) + "]", x["item"])); loaded += 1
    write_reviews(cur)
    con.commit()

    # Report.
    long = [x for x in arts if len(x["body"].split()) > 500]
    one = lambda q: cur.execute(q).fetchone()[0]
    print(f"{len(laws)} laws, {sum(x['now'] for x in arts)} articles, {sum(not x['now'] for x in arts)} earlier texts, {one('SELECT count(*) FROM definition')} definitions, {one('SELECT count(*) FROM article_cites')} links between articles, "
          f"{one('SELECT count(*) FROM law_link')} links between laws, {one('SELECT count(*) FROM penalty')} penalties")
    print(f"topics: {len(topics)}; read for topics: {one('SELECT count(*) FROM article WHERE topics_checked')} of {len(arts)} articles, plus {one('SELECT count(*) FROM article WHERE by_chapter')} by the law's own chapters; checked by a person: {one('SELECT count(DISTINCT item_id) FROM article_topic WHERE reviewed')}")
    print(f"vectors: {loaded} of {len(arts)}" + (f" ({files[0].stem})" if files else " (run embed.py)"))
    nodate = [str(r[0]) for r in cur.execute("SELECT law_id FROM law WHERE in_corpus AND effective IS NULL").fetchall()]
    if nodate: print("NO START DATE, so these laws will not appear in any answer:", ", ".join(nodate))
    empty = [x for x in arts if not x["body"]]
    if empty: print("no text:", ", ".join(f"law {x['law']} article {x['no']}" for x in empty))
    if long: print("over 500 words:", ", ".join(f"law {x['law']} article {x['no']} ({len(x['body'].split())})" for x in long))
    parents = {t[1] for t in topics}; unused = [t[0] for t in topics if t[0] not in used and t[0] not in parents]
    if unused: print("topics with no article yet:", ", ".join(unused))
    for what, problem in cur.execute("SELECT * FROM link_problems").fetchall(): print("to fix before answering about past dates:", what, "-", problem)

def write_reviews(cur):
    """One table per law that a person can read on GitHub and correct in knowledge/facts/<law>.yaml."""
    (HERE / "knowledge/review").mkdir(exist_ok=True); cell = lambda t: one_line(t).replace("|", "/")
    for lid, title in cur.execute("SELECT DISTINCT law_id, coalesce(title_en, title_ar) FROM law JOIN article USING(law_id) WHERE topics_checked").fetchall():
        out = [f"# {title} ({lid}): check these tags", "", f"Generated by `build.py`. To correct a line, edit `knowledge/facts/{lid}.yaml`, not this file.", "",
               "| Article | Heading | About | Also touches, with the clause |", "|---|---|---|---|"]
        for no, heading, about, touches in cur.execute("""
              SELECT a.number, a.heading, string_agg(t.name_en, ', ' ORDER BY t.name_en) FILTER (WHERE is_main),
                     string_agg('**'||t.name_en||'**: '||x.quote, '<br>' ORDER BY t.name_en) FILTER (WHERE NOT is_main)
              FROM article a LEFT JOIN article_topic x USING(item_id) LEFT JOIN topic t USING(topic) WHERE a.law_id=%s AND a.valid_to IS NULL GROUP BY a.item_id ORDER BY a.position""", (lid,)).fetchall():
            title_only = re.sub(r"^\S+\s*\(\s*\d+\s*\)\s*\S*?\s*(?=\S|$)", "", heading).strip() or "—"
            out.append(f"| {no} | {cell(title_only)} | {about or '**not tagged**'} | {cell(touches or '')} |")
        out += ["", "## Penalties", "", "| Article | Kind | From | To | For | Clause |", "|---|---|---|---|---|---|"]
        for no, clause, kind, lo, hi, months, what, quote in cur.execute("""
              SELECT a.number, clause, kind, min_aed, max_aed, min_months, punishes, quote FROM penalty JOIN article a USING(item_id) WHERE law_id=%s ORDER BY position, penalty_id""", (lid,)).fetchall():
            money = lambda n: f"{int(n):,} AED" if n is not None else ""
            out.append(f"| {no}{f' ({clause})' if clause else ''} | {kind} | {money(lo) or (f'{int(months)} months' if months else '')} | {money(hi)} | {cell(what or '')} | {cell(quote)} |")
        (HERE / "knowledge/review" / f"{lid}.md").write_text("\n".join(out) + "\n", encoding="utf-8")

if __name__ == "__main__":
    main()
