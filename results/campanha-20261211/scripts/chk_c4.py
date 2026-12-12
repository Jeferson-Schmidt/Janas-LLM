import json,sys
sys.path.insert(0, r"E:\Temp\claude\s\326664203971\scratchpad\quality")
import questions as q
j=json.load(open(r"E:\Temp\claude\s\326664203971\scratchpad\quality\out\hard_low_qwen3.6-35b-a3b_b1024_c14.quality.json",encoding="utf-8"))
t=[r for r in j["results"] if r["id"]=="c4"][0]["content"]
src=q.code_block(t); print("eval(" in src, "exec(" in src)
ns={}; exec(src, ns); f=ns["evaluate"]
for e,v in [('1 + 2 * 3',7),('(1 + 2) * 3',9),('10 / 4',2.5),('2 * (3 + 4) - 5 / (1 + 1)',11.5),('-3 + 5',2),('2 * -3',-6),('((2))',2),('8 - 3 - 2',3),('16 / 4 / 2',2)]:
    try: r=f(e); print(e, r, abs(r-v)<1e-9)
    except Exception as x: print(e, 'EXC', x)
