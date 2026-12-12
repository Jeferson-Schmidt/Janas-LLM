# Bateria dificil: 13 perguntas com correcao automatica (mesmo formato de questions.py).
import re

from questions import FIM, code_block, eq, final, run_code


def frac(s):
    return lambda t: final(t).replace(" ", "") == s


EXPR_TESTS = """
f = evaluate
assert abs(f('1 + 2 * 3') - 7) < 1e-9
assert abs(f('(1 + 2) * 3') - 9) < 1e-9
assert abs(f('10 / 4') - 2.5) < 1e-9
assert abs(f('2 * (3 + 4) - 5 / (1 + 1)') - 11.5) < 1e-9
assert abs(f('-3 + 5') - 2) < 1e-9
assert abs(f('2 * -3') - (-6)) < 1e-9
assert abs(f('((2))') - 2) < 1e-9
assert abs(f('8 - 3 - 2') - 3) < 1e-9
assert abs(f('16 / 4 / 2') - 2) < 1e-9
"""

ISLAND_TESTS = """
f = count_islands
assert f([]) == 0
assert f([[0]]) == 0
assert f([[1]]) == 1
assert f([[1,1,0,0],[1,0,0,1],[0,0,1,1],[1,0,0,0]]) == 3
assert f([[1,0,1],[0,1,0],[1,0,1]]) == 5
assert f([[1]*50 for _ in range(50)]) == 1
"""

def knights(t):
    f = final(t)
    w = re.findall(r"cavaleiro|patife", f)
    seq = "".join("c" if x == "cavaleiro" else "p" for x in w) if len(w) == 3 else re.sub(r"[^cp]", "", f)
    return seq == "pcp"


Q = [
    ("h1", "matematica", "Quantos inteiros positivos menores que 1000 tem a soma dos algarismos igual a 10?" + FIM, eq(63)),
    ("h2", "matematica", "Com quantos zeros termina o numero 2026! (fatorial de 2026)?" + FIM, eq(505)),
    ("h3", "probabilidade", "Tiram-se 2 cartas, sem reposicao, de um baralho comum de 52 cartas. Qual a probabilidade de sair pelo menos um As? De a fracao irredutivel no formato a/b." + FIM, frac("33/221")),
    ("h4", "probabilidade", "Qual o numero esperado de lancamentos de um dado comum ate que todas as seis faces tenham aparecido pelo menos uma vez? De o valor decimal exato." + FIM, eq(14.7)),
    ("h5", "matematica", "Qual o menor inteiro positivo n tal que n! e divisivel por 1000?" + FIM, eq(15)),
    ("h6", "matematica", "Resolva o sistema: x + y + z = 6; x - y + 2z = 5; 2x + y - z = 1. Responda com os algarismos de x, y e z juntos, nessa ordem (por exemplo, x=4, y=5, z=6 vira 456)." + FIM, eq(123)),
    ("h7", "matematica", "Quais sao os dois ultimos algarismos de 3^2026? Responda com o numero de dois algarismos." + FIM, lambda t: final(t).strip().endswith("29")),
    ("h8", "matematica", "De quantas maneiras se pode subir uma escada de 12 degraus subindo 1, 2 ou 3 degraus por vez?" + FIM, eq(927)),
    ("h9", "matematica", "Qual a area de um triangulo de lados 7, 8 e 9? Arredonde para duas casas decimais." + FIM, eq(26.83)),
    ("h10", "probabilidade", "Uma familia tem dois filhos. Sabe-se que pelo menos um deles e um menino que nasceu numa terca-feira. Supondo sexos e dias da semana equiprovaveis e independentes, qual a probabilidade de os dois filhos serem meninos? De a fracao irredutivel a/b." + FIM, frac("13/27")),
    ("h11", "logica", "Numa ilha, cavaleiros sempre dizem a verdade e patifes sempre mentem. A diz: 'Todos nos tres somos patifes.' B diz: 'Exatamente um de nos tres e cavaleiro.' C nao diz nada. Responda com tres letras (C para cavaleiro, P para patife), para A, B e C nessa ordem, por exemplo CPC." + FIM, knights),
    ("c4", "codigo", "Escreva em Python a funcao evaluate(expr: str) -> float que calcula expressoes com numeros, +, -, *, /, parenteses e menos unario, respeitando precedencia e associatividade a esquerda. Nao use eval nem exec. Responda com um unico bloco de codigo ```python```.", lambda t: "eval(" not in code_block(t) and "exec(" not in code_block(t) and run_code(t, EXPR_TESTS)),
    ("c5", "codigo", "Escreva em Python a funcao count_islands(grid: list[list[int]]) -> int que conta as ilhas de 1s numa matriz, considerando vizinhos apenas na horizontal e vertical. Deve funcionar para matrizes de ate 50x50 sem estourar a recursao. Responda com um unico bloco de codigo ```python```.", lambda t: run_code(t, ISLAND_TESTS)),
]
