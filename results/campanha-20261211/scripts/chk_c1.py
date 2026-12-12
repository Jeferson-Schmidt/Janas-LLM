import json,sys
sys.path.insert(0, r"E:\Temp\claude\s\326664203971\scratchpad\quality")
import questions as q
j=json.load(open(r"E:\Temp\claude\s\326664203971\scratchpad\quality\out\server_qwen4-35b-a3b_b1024_c14.quality.json",encoding="utf-8"))
t=[r for r in j["results"] if r["id"]=="c1"][0]["content"]
ns={}; exec(q.code_block(t), ns); f=ns["is_valid_cpf"]
for c in ['529.982.247-25','52998224725','529.982.247-24','111.111.111-11','123','000.000.000-00','390.533.447-05']: print(c, f(c))
