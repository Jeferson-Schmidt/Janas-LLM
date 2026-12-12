import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import questions as q

REF = {
    "c1": '''```python
def is_valid_cpf(cpf: str) -> bool:
    d = [int(x) for x in cpf if x.isdigit()]
    if len(d) != 11 or len(set(d)) == 1:
        return False
    for n in (9, 10):
        s = sum(d[i] * (n + 1 - i) for i in range(n))
        if (s * 10) % 11 % 10 != d[n]:
            return False
    return True
```''',
    "c2": '''```python
def merge_intervals(intervals):
    out = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out
```''',
    "c3": '''```python
def roman_to_int(s):
    v = {'I':1,'V':5,'X':10,'L':50,'C':100,'D':500,'M':1000}
    t = 0
    for i, c in enumerate(s):
        t += -v[c] if i + 1 < len(s) and v[s[i+1]] > v[c] else v[c]
    return t
```''',
    "e1": '{"orgao": "Prefeitura Municipal de Santa Luzia do Norte", "inscricoes_ate": "2027-02-02", "cargos": [{"cargo": "Agente Administrativo", "vagas": 12, "salario": 2850.40}, {"cargo": "Motorista", "vagas": 3, "salario": 2100.00}]}',
    "i1": "A fotossintese e o processo pelo qual as plantas producem alimento. Ela usa a luc do sol, a agua e o gas carbonico. O resultado e glicose e oxigenio.".replace("producem", "fabricam").replace("luc", "energia"),
    "i2": "1. Banana\n2. Caju\n3. Kiwi\n4. Manga\n5. Uva",
}
ANS = {"m1": "126", "m2": "0,05", "m3": "60", "m4": "5/36", "m5": "17h", "m6": "4", "m7": "401",
       "m8": "1", "m9": "3333", "l1": "Patife", "l2": "Mistas", "l3": "Sexta-feira", "l4": "42",
       "k1": "Tungstenio"}
bad = 0
for qid, cat, prompt, check in q.Q:
    text = REF.get(qid) or ("raciocinio...\nRESPOSTA: " + ANS[qid])
    ok = check(text)
    wrong = check("RESPOSTA: 999999") if qid in ANS else False
    print(qid, ok, "falso-positivo" if wrong else "")
    bad += (not ok) + wrong
print("total", len(q.Q), "problemas", bad)
