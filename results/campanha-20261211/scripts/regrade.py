# Recorrige todos os *.quality.json com os corretores atuais.
import glob
import importlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
for f in sorted(glob.glob(os.path.join(out, (sys.argv[1] if len(sys.argv) > 1 else "*") + ".quality.json"))):
    d = json.load(open(f, encoding="utf-8"))
    mod = importlib.import_module("questions_hard" if os.path.basename(f).startswith("hard_") else "questions")
    checks = {qid: chk for qid, _, _, chk in mod.Q}
    changed = []
    for r in d["results"]:
        new = bool(r["content"]) and checks[r["id"]](r["content"])
        if new != r["ok"]:
            changed.append(f"{r['id']}:{r['ok']}->{new}")
        r["ok"] = new
    json.dump(d, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    n = sum(r["ok"] for r in d["results"])
    print(f"{os.path.basename(f)}: {n}/{len(d['results'])} {' '.join(changed)}")
