# Uso: python -I run_quality.py <rotulo> <saida.json> [esforco]
# Faz as 20 perguntas ao janas-server em 127.0.0.1:8080 e corrige.
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib

q = importlib.import_module(os.environ.get("QSET", "questions"))
MAXTOK = int(os.environ.get("QMAXTOK", "8192"))

URL = "http://127.0.0.1:8080/v1/chat/completions"
label, out = sys.argv[1], sys.argv[2]
effort = sys.argv[3] if len(sys.argv) > 3 else "low"

results = []
for qid, cat, prompt, check in q.Q:
    body = {"model": "x", "messages": [{"role": "user", "content": prompt}],
            "max_tokens": MAXTOK, "reasoning_effort": effort, "stream": False}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=1800) as r:
            d = json.loads(r.read())
        err = ""
    except Exception as e:
        d, err = {}, repr(e)
    dt = time.time() - t0
    msg = (d.get("choices") or [{}])[0].get("message", {})
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or ""
    finish = (d.get("choices") or [{}])[0].get("finish_reason")
    usage = d.get("usage", {})
    ok = bool(content) and check(content)
    results.append({"id": qid, "cat": cat, "ok": ok, "seconds": round(dt, 1),
                    "finish": finish, "usage": usage, "error": err,
                    "content": content, "reasoning_chars": len(reasoning)})
    print(f"{label} {qid:3s} {'OK ' if ok else 'ERR'} {dt:6.1f}s "
          f"tok={usage.get('completion_tokens')} fim={finish} {err}", flush=True)
    json.dump({"label": label, "effort": effort, "results": results},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

n = sum(r["ok"] for r in results)
tot = sum(r["seconds"] for r in results)
toks = sum((r["usage"] or {}).get("completion_tokens", 0) or 0 for r in results)
print(f"== {label}: {n}/{len(results)} certas, {tot:.0f} s, {toks} tokens gerados", flush=True)
