import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import questions_hard as q

REF = {
    "c4": '''```python
def evaluate(expr: str) -> float:
    toks, i = [], 0
    while i < len(expr):
        c = expr[i]
        if c.isspace():
            i += 1
        elif c.isdigit() or c == '.':
            j = i
            while j < len(expr) and (expr[j].isdigit() or expr[j] == '.'):
                j += 1
            toks.append(float(expr[i:j])); i = j
        else:
            toks.append(c); i += 1
    pos = 0
    def peek():
        return toks[pos] if pos < len(toks) else None
    def take():
        nonlocal pos
        pos += 1
        return toks[pos - 1]
    def expr_():
        v = term()
        while peek() in ('+', '-'):
            v = v + term() if take() == '+' else v - term()
        return v
    def term():
        v = factor()
        while peek() in ('*', '/'):
            v = v * factor() if take() == '*' else v / factor()
        return v
    def factor():
        t = take()
        if t == '-':
            return -factor()
        if t == '(':
            v = expr_(); take(); return v
        return t
    return expr_()
```''',
    "c5": '''```python
def count_islands(grid):
    if not grid:
        return 0
    h, w = len(grid), len(grid[0])
    seen = set(); n = 0
    for r in range(h):
        for c in range(w):
            if grid[r][c] == 1 and (r, c) not in seen:
                n += 1; st = [(r, c)]; seen.add((r, c))
                while st:
                    a, b = st.pop()
                    for x, y in ((a+1,b),(a-1,b),(a,b+1),(a,b-1)):
                        if 0 <= x < h and 0 <= y < w and grid[x][y] == 1 and (x, y) not in seen:
                            seen.add((x, y)); st.append((x, y))
    return n
```''',
}
ANS = {"h1": "63", "h2": "505", "h3": "33/221", "h4": "14,7", "h5": "15", "h6": "123", "h7": "29",
       "h8": "927", "h9": "26,83", "h10": "13/27", "h11": "PCP"}
bad = 0
for qid, cat, prompt, check in q.Q:
    text = REF.get(qid) or ("...\nRESPOSTA: " + ANS[qid])
    ok = check(text)
    wrong = check("RESPOSTA: 999") if qid in ANS else check("```python\ndef evaluate(e): return eval(e)\ndef count_islands(g):\n    def d(r,c):\n        if 0<=r<len(g) and 0<=c<len(g[0]) and g[r][c]==1:\n            g[r][c]=0; d(r+1,c); d(r-1,c); d(r,c+1); d(r,c-1)\n    n=0\n    for r in range(len(g)):\n        for c in range(len(g[0])):\n            if g[r][c]==1: n+=1; d(r,c)\n    return n\n```")
    print(qid, ok, "falso-positivo" if wrong else "")
    bad += (not ok) + wrong
print("knights palavras:", q.knights("RESPOSTA: patife, cavaleiro, patife"))
print("total", len(q.Q), "problemas", bad)
