"""Does tag.py refuse a bad form?   python tests/test_tag.py      (a scripted fake model, no key, no database)
The fake first sends a wrong quote and an unknown topic, then a correct form for one article and a missing topic for another."""
import json, os, shutil, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import yaml
ROOT = Path(__file__).resolve().parent.parent; seen = []; bad = 0
form = lambda *a: {"articles": list(a)}
wrong = form({"n": 0, "about": ["safety"], "touches": [{"topic": "penalties", "quote": "كلام ليس في القانون"}], "penalties": [], "links": []}, {"n": 1, "about": ["no_such_topic"], "touches": [], "penalties": [], "links": []})
right = form({"n": 0, "about": ["safety"], "touches": [], "penalties": [{"kind": "fine", "min_aed": 1000, "quote": "غرامة لا تقل عن (1.000) ألف درهم"}], "links": []}, {"n": 1, "about": [], "no_topic": "Beekeeping", "touches": [], "penalties": [], "links": []})
class Fake(BaseHTTPRequestHandler):
    def log_message(self, *_): pass
    def do_POST(self):
        r = json.loads(self.rfile.read(int(self.headers["content-length"]))); seen.append(r["messages"][-1]["content"])
        m = {"role": "assistant", "content": None, "tool_calls": [{"id": "c", "type": "function", "function": {"name": "save", "arguments": json.dumps(wrong if len(seen) == 1 else right, ensure_ascii=False)}}]}
        out = json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": "fake", "choices": [{"index": 0, "finish_reason": "stop", "message": m}], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
        self.send_response(200); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(out)
server = HTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=server.serve_forever, daemon=True).start()
def check(name, ok, got=""):
    global bad; bad += not ok; print("ok  " if ok else "FAIL", name, "" if ok else f"\n       got {got}")
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
    d = Path(d); (d / "texts").mkdir(); (d / "knowledge/facts").mkdir(parents=True); [shutil.copy(ROOT / f, d / f) for f in ("tag.py", "build.py", "knowledge/topics.yaml")]
    (d / "texts/9.json").write_text(json.dumps({"law_id": 9, "title": "قانون تجريبي", "facts": [], "items": [
        {"item": 1, "label": "المادة (1) السلامة", "body": "يعاقب بغرامة لا تقل عن (1.000) ألف درهم من خالف السلامة.", "prev": False}, {"item": 2, "label": "المادة (2) النحل", "body": "تربية النحل مسموحة.", "prev": False}]}, ensure_ascii=False), encoding="utf-8")
    env = os.environ | {"LLM_BASE_URL": f"http://127.0.0.1:{server.server_port}", "LLM_API_KEY": "x", "LLM_MODEL": "fake", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    run = subprocess.run([sys.executable, str(d / "tag.py"), "9"], capture_output=True, text=True, encoding="utf-8", env=env)
    f = yaml.safe_load((d / "knowledge/facts/9.yaml").read_text(encoding="utf-8")) if (d / "knowledge/facts/9.yaml").exists() else {}
    check("a wrong quote and an unknown topic are sent back", len(seen) == 2 and "word for word" in seen[1] and "no_such_topic" in seen[1], (run.stderr[-300:], seen[1:]))
    check("the corrected article is saved, not reviewed", f.get("articles") == {1: {"about": ["safety"]}} and f.get("reviewed") is False, f)
    check("the fine is saved with its number", f.get("penalties") == [{"article": 1, "kind": "fine", "min_aed": 1000, "quote": "غرامة لا تقل عن (1.000) ألف درهم"}], f)
    check("a missing topic is written down, not invented", "Beekeeping" in (d / "knowledge/facts/9.missing.txt").read_text(encoding="utf-8") if (d / "knowledge/facts/9.missing.txt").exists() else False)
print("\nAll passed." if not bad else f"\n{bad} FAILED"); sys.exit(bool(bad))
