# Uso: python -I probe.py <rotulo> <metrics.jsonl> <n>
# Mede a velocidade real no janas-server: n pedidos com um prompt de ~2000
# tokens (comeco unico em cada um, para nao reaproveitar o contexto) e
# resposta de ate 300 tokens sem raciocinio. Le as velocidades do --metrics.
import json
import random
import sys
import time
import urllib.request

label, metrics, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
URL = "http://127.0.0.1:8080/v1/chat/completions"

PARAGRAFOS = [
    "O municipio publicou o relatorio anual de saneamento com indicadores de agua tratada, coleta de esgoto e perdas na distribuicao.",
    "A rede de abastecimento atende {a} mil domicilios, e as perdas fisicas foram estimadas em {b} por cento do volume produzido.",
    "Foram concluidas {a} obras de ampliacao, com investimento de {b} milhoes de reais e prazo medio de execucao de {c} meses.",
    "A pesquisa de satisfacao ouviu {a} moradores; {b} por cento avaliaram o servico como bom ou otimo e {c} por cento como ruim.",
    "O plano diretor preve universalizar a coleta de esgoto ate {a}, com prioridade para os bairros de maior densidade populacional.",
    "O consumo medio por habitante ficou em {a} litros por dia, abaixo da media estadual de {b} litros registrada no mesmo periodo.",
]


def prompt(seed):
    r = random.Random(seed)
    parts = [f"Documento {seed} - versao {r.randint(1000, 9999)}."]
    while len(" ".join(parts)) < 8200:  # ~2000 tokens
        p = r.choice(PARAGRAFOS).format(a=r.randint(2, 90), b=r.randint(3, 60), c=r.randint(4, 30))
        parts.append(p)
    parts.append("Resuma o documento acima em 10 topicos curtos, em portugues.")
    return " ".join(parts)


def last_reply_events(path, k):
    ev = []
    for line in open(path, encoding="utf-8"):
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("event") == "reply" or "output_tokens_per_second" in d:
            ev.append(d)
    return ev[-k:]


rows = []
for i in range(n):
    body = {"model": "x", "messages": [{"role": "user", "content": prompt(int(time.time() * 1000) + i)}],
            "max_tokens": 300, "reasoning_effort": "none", "stream": False}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=1800) as r:
        d = json.loads(r.read())
    rows.append({"wall": round(time.time() - t0, 1), "usage": d.get("usage")})
time.sleep(1)
ev = last_reply_events(metrics, n)
out = []
for e in ev:
    out.append({k: e.get(k) for k in ("input_tokens_per_second", "output_tokens_per_second",
                                      "first_token_seconds", "bytes_read", "drafted", "accepted",
                                      "input_threads", "output_threads")})
    out[-1]["input_tokens"] = (e.get("input_tokens") or e.get("prompt_tokens"))
print(json.dumps({"label": label, "requests": rows, "metrics": out}, ensure_ascii=False))
