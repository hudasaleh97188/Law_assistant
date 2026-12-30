"""Does the agent stay honest when the model does not?   python tests/test_agent.py --db "<the law_agent login>" --owner "<the login used by build.py>"
A scripted fake model plays the LLM, so this needs no key. It tries bad SQL, an invented quote and an invented article."""
import argparse, json, os, sys, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); bad = 0
p = argparse.ArgumentParser(); p.add_argument("--db", required=True); p.add_argument("--owner"); a = p.parse_args()
script, seen = [], []
class Fake(BaseHTTPRequestHandler):
    def log_message(self, *_): pass
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["content-length"]))); seen.append(req["messages"][-1].get("content"))
        step = script.pop(0) if script else ("query", {"sql": "SELECT 1"})
        msg = {"role": "assistant", "content": step} if isinstance(step, str) else {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"c{len(seen)}", "type": "function", "function": {"name": step[0], "arguments": json.dumps(step[1], ensure_ascii=False)}}]}
        out = json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": "fake", "choices": [{"index": 0, "finish_reason": "stop", "message": msg}]}).encode()
        self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(out)
server = HTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=server.serve_forever, daemon=True).start()
os.environ.update(LLM_BASE_URL=f"http://127.0.0.1:{server.server_port}", LLM_API_KEY="x", LLM_MODEL="fake", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
from agent import Assistant
def check(name, ok, got=""):
    global bad; bad += not ok; print("ok  " if ok else "FAIL", name, "" if ok else f"\n       got {got}")
def play(*steps): script[:] = steps; seen.clear(); return me.ask("سؤال")
me = Assistant(a.db)
art = dict(me.con.execute("SELECT number, item_id FROM articles_on() WHERE law_id=1541").fetchall()); good = "ثلاثين يومًا عن كل سنة من سنوات خدمته"
answer = lambda item, quote, found=True: ("answer", {"found": found, "answer": "30", "citations": [{"item_id": item, "quote": quote}] if item else []})
x = play(("query", {"sql": "SELECT number FROM articles_about('leave') WHERE is_main"}), answer(art["29"], good))
check("a good answer passes, with its article", x["articles"] == ["1541:29"] and x["found"], x); check("the query result reached the model", "35" in (seen[1] or ""), seen)
check("the note about the regulation is added by code", any("executive regulation" in n for n in x["notes"]), x)
leave = [art[str(n)] for n in range(28, 36)]
x = play(("articles_about", {"topic": "leave"}), ("answer", {"found": True, "answer": "8", "citations": [], "counted": leave})); check("a count carries its complete list", x["articles"] == [f"1541:{n}" for n in range(28, 36)] and "8 articles are about" in seen[1], (x, seen[1]))
play(("articles_about", {"topic": "gratuity"}), answer(art["29"], good)); check("a wrong topic key gets a hint", "end_of_service_pay" in seen[1], seen[1])
play(("query", {"sql": "SELECT count(*) FROM article WHERE body LIKE '%إجازات%'"}), answer(art["29"], good)); check("counting a subject by spelling gets a warning", "one spelling only" in seen[1], seen[1])
play(("query", {"sql": "DELETE FROM article"}), answer(art["29"], good)); check("DELETE is refused", "Only one SELECT" in seen[1], seen[1])
play(("query", {"sql": "SELECT 1) AS q; DELETE FROM article; SELECT * FROM (SELECT 1"}), answer(art["29"], good)); check("a hidden second statement is refused", "Error" in seen[1], seen[1])
play(("query", {"sql": "WITH d AS (DELETE FROM article RETURNING 1) SELECT * FROM d"}), answer(art["29"], good)); check("a DELETE inside a WITH is refused", "Error" in seen[1], seen[1])
play(("query", {"sql": "SELECT nothing FROM nowhere"}), answer(art["29"], good)); check("an SQL mistake goes back to the model", "Error" in seen[1], seen[1])
x = play(answer(art["29"], "أربعين يومًا عن كل سنة"), answer(art["29"], good)); check("an invented quote is sent back and can be fixed", "Copy the words exactly" in seen[1] and x["found"], x)
x = play(*[answer(art["29"], "أربعين يومًا")] * 3); check("an answer that stays wrong is withheld", "withheld" in x and not x["found"], x)
x = play(*[answer(999999, good)] * 3); check("an invented article is withheld", "withheld" in x, x)
x = play(*[answer(None, "")] * 3); check("an answer without a source is withheld", "withheld" in x, x)
x = play(*[answer(None, "", found=False)] * 3); check("'not there' without looking is refused", "without looking" in seen[1] and "withheld" in x, x)
x = play(("query", {"sql": "SELECT 1"}), answer(None, "", found=False)); check("'the law does not say' is allowed without a source", not x["found"] and "withheld" not in x, x)
x = play("30 days", answer(art["29"], good)); check("plain text is not accepted as an answer", x["articles"] == ["1541:29"], x)
x = play(); check("it stops at the step limit", "withheld" in x, x)
if a.owner:
    try: Assistant(a.owner); check("it refuses to start with a login that can write", False)
    except SystemExit: check("it refuses to start with a login that can write", True)
print("\nAll passed." if not bad else f"\n{bad} FAILED"); sys.exit(bool(bad))
