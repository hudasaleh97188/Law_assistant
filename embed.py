"""Turn every article into a vector (a list of 1,024 numbers that stands for its meaning).

  pip install sentence-transformers
  python embed.py                                        # BAAI/bge-m3
  python embed.py --model Qwen/Qwen3-Embedding-0.6B      # a second model, to compare

It needs no database. It reads the law texts in this folder and writes vectors/<model>.npz.
Only new or changed articles are done again, and it can be stopped and started again. The model is downloaded once, from huggingface.co.
The test questions in evals/questions.yaml get a vector too, so search can be scored on a computer without the model.
"""
import argparse, sys, zlib
from pathlib import Path
import numpy as np
from build import HERE, articles, fingerprint, read_laws, text_to_embed

SIZE = 1024
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

class Letters:
    """For testing the plumbing only. It compares spelling, not meaning. Never use it for real answers."""
    def encode_document(self, texts, **_):
        out = np.zeros((len(texts), SIZE), dtype="float32")
        for row, t in zip(out, texts):
            for i in range(len(t) - 2): row[zlib.crc32(t[i:i + 3].encode()) % SIZE] += 1
        return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)
    encode_query = encode_document

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", default="BAAI/bge-m3", help="or 'letters' for a test without a real model")
    p.add_argument("--batch", type=int, default=8); p.add_argument("--fast", action="store_true", help="half the memory and about twice the speed, almost the same numbers")
    a = p.parse_args()
    if a.model == "letters": model = Letters()
    else:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer(a.model, model_kwargs={"dtype": "bfloat16"} if a.fast else None)
        model.max_seq_length = min(model.max_seq_length or 8192, 8192)      # room for the longest articles
    file = HERE / "vectors" / (Path(a.model).name.lower() + ".npz"); file.parent.mkdir(exist_ok=True)
    old = {}
    if file.exists():
        with np.load(file) as z: old = dict(zip(z["keys"].tolist(), z["vectors"]))

    arts = {fingerprint(t): t for t in map(text_to_embed, articles(read_laws()))}
    import yaml
    asked = {"q:" + fingerprint(q["ask"]): q["ask"] for q in yaml.safe_load((HERE / "evals/questions.yaml").read_text(encoding="utf-8"))["questions"]}
    new = {k: old[k] for k in [*arts, *asked] if k in old}
    for what, texts, encode in (("articles", arts, model.encode_document), ("questions", asked, model.encode_query)):
        todo = [k for k in texts if k not in new]
        print(f"{what}: {len(texts)}, to do: {len(todo)}")
        todo.sort(key=lambda k: len(texts[k]))                              # similar lengths together is much faster
        for i in range(0, len(todo), 128):
            part = todo[i:i + 128]
            v = encode([texts[k] for k in part], batch_size=a.batch, normalize_embeddings=True, show_progress_bar=False, **({} if a.model == "letters" else {"convert_to_tensor": True}))
            v = v if isinstance(v, np.ndarray) else v.float().cpu().numpy()
            if v.shape[1] != SIZE: sys.exit(f"{a.model} gives {v.shape[1]} numbers, but the database expects {SIZE}")
            new.update(zip(part, v)); print(f"  {min(i + 128, len(todo))} of {len(todo)}", flush=True)
            np.savez_compressed(file, keys=np.array(list(new)), vectors=np.stack(list(new.values())).astype("float16"))      # saved after each part, so it can be stopped
    print("saved", file.relative_to(HERE), f"{file.stat().st_size / 1e6:.1f} MB")

if __name__ == "__main__":
    main()
