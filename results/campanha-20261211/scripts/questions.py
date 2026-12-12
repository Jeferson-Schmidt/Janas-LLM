# Bateria de qualidade: 20 perguntas com correcao automatica.
# Cada item: id, categoria, prompt, e um corretor (funcao que recebe o texto
# da resposta final e devolve True/False).
import json
import re

FIM = "\n\nNa ultima linha escreva somente: RESPOSTA: <valor>"


def final(text):
    m = [x for x in re.findall(r"RESPOSTA[ \t]*:[ \t]*(.*)", text, flags=re.I) if x.strip().strip("*#` ")]
    return m[-1].strip().strip("*`. ").lower() if m else ""


def num(text):
    f = final(text).replace(",", ".")
    m = re.search(r"-?\d+(?:\.\d+)?", f)
    return float(m.group()) if m else None


def eq(v):
    return lambda t: num(t) is not None and abs(num(t) - v) < 1e-6


def has(*words):
    return lambda t: any(w in final(t) for w in words)


def code_block(text):
    blocks = re.findall(r"```(?:python)?\s*\n(.*?)```", text, flags=re.S)
    return max(blocks, key=len) if blocks else text


def run_code(text, tests):
    src = code_block(text)
    ns = {}
    try:
        exec(compile(src, "<resposta>", "exec"), ns)
        exec(tests, ns)
        return True
    except Exception:
        return False


CPF_TESTS = """
f = is_valid_cpf
assert f('529.982.247-25') is True
assert f('52998224725') is True
assert f('529.982.247-24') is False
assert f('111.111.111-11') is False
assert f('123') is False
assert f('000.000.000-00') is False
assert f('390.533.447-05') is True
"""

MERGE_TESTS = """
f = merge_intervals
assert f([[1,3],[2,6],[8,10],[15,18]]) == [[1,6],[8,10],[15,18]]
assert f([[1,4],[4,5]]) == [[1,5]]
assert f([]) == []
assert f([[5,7],[1,2],[2,4]]) == [[1,4],[5,7]]
assert f([[1,10],[2,3],[4,5]]) == [[1,10]]
"""

ROMAN_TESTS = """
f = roman_to_int
assert f('III') == 3
assert f('LVIII') == 58
assert f('MCMXCIV') == 1994
assert f('XLIX') == 49
assert f('MMMCMXCIX') == 3999
"""

EDITAL = (
    "PREFEITURA MUNICIPAL DE SANTA LUZIA DO NORTE - EDITAL N. 03/2026. "
    "Ficam abertas as inscricoes do concurso publico para provimento de 12 (doze) "
    "vagas de Agente Administrativo, com vencimento inicial de R$ 2.850,40, jornada "
    "de 40 horas semanais. As inscricoes poderao ser feitas de 05/01/2027 ate "
    "02/02/2027, exclusivamente pela internet. Ha tambem 3 vagas de Motorista, "
    "com vencimento de R$ 2.100,00, cujas inscricoes seguem o mesmo prazo."
)


def check_json(text):
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return False
    try:
        d = json.loads(m.group())
        cargos = {c["cargo"].lower(): c for c in d["cargos"]}
        aa = next(v for k, v in cargos.items() if "agente" in k)
        mo = next(v for k, v in cargos.items() if "motorista" in k)
        return (int(aa["vagas"]) == 12 and abs(float(aa["salario"]) - 2850.40) < 0.01
                and int(mo["vagas"]) == 3 and abs(float(mo["salario"]) - 2100) < 0.01
                and d["inscricoes_ate"] == "2027-02-02" and "santa luzia" in d["orgao"].lower())
    except Exception:
        return False


def check_three_sentences(text):
    t = text.strip()
    if "z" in t.lower():
        return False
    sents = [s for s in re.split(r"(?<=[.!?])\s+", t) if s.strip()]
    return len(sents) == 3 and all(s.strip().endswith(".") for s in sents)


def check_list(text):
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    if len(lines) != 5:
        return False
    if not all(re.match(r"^[1-5]\.\s", l) for l in lines):
        return False
    words = [re.sub(r"^[1-5]\.\s*", "", l).strip().rstrip(".").lower() for l in lines]
    return all(len(w.split()) == 1 for w in words) and words == sorted(words)


Q = [
    ("m1", "matematica", "Uma loja vende canetas a R$ 3,00 cada ou em pacotes de 12 por R$ 30,00. Qual o menor custo, em reais, para comprar exatamente 50 canetas?" + FIM, eq(126)),
    ("m2", "matematica", "Um taco e uma bola custam juntos R$ 1,10. O taco custa R$ 1,00 a mais que a bola. Quanto custa a bola, em reais?" + FIM, eq(0.05)),
    ("m3", "matematica", "De quantas maneiras distintas podemos ordenar as letras da palavra BANANA?" + FIM, eq(60)),
    ("m4", "matematica", "Lancando dois dados comuns de seis faces, qual a probabilidade de a soma ser 8? De a resposta como fracao irredutivel no formato a/b." + FIM, lambda t: final(t).replace(" ", "") == "5/36"),
    ("m5", "matematica", "Um trem parte as 14h a 80 km/h. Outro parte da mesma estacao, no mesmo sentido, as 15h a 120 km/h. A que horas o segundo alcanca o primeiro? Responda no formato HHh." + FIM, lambda t: "17" in final(t)),
    ("m6", "matematica", "Uma torneira A enche um tanque em 6 horas, uma torneira B enche em 3 horas e um ralo esvazia o tanque cheio em 4 horas. Com o tanque vazio e tudo aberto ao mesmo tempo, em quantas horas o tanque enche?" + FIM, eq(4)),
    ("m7", "matematica", "Quantos inteiros de 1 a 1000 sao divisiveis por 3 ou por 5, mas nao por 15?" + FIM, eq(401)),
    ("m8", "matematica", "Qual o resto da divisao de 7^100 por 5?" + FIM, eq(1)),
    ("m9", "matematica", "Qual a soma de todos os inteiros positivos n <= 100 tais que n^2 + n e divisivel por 6?" + FIM, eq(3333)),
    ("l1", "logica", "Numa ilha, cavaleiros sempre dizem a verdade e patifes sempre mentem. A diz: 'B e patife.' B diz: 'A e C sao do mesmo tipo.' O que C e: cavaleiro ou patife?" + FIM, lambda t: "patife" in final(t) and "cavaleiro" not in final(t)),
    ("l2", "logica", "Ha tres caixas com rotulos 'Macas', 'Laranjas' e 'Mistas', e todos os rotulos estao errados. Voce pode tirar uma unica fruta de uma unica caixa, sem olhar dentro. De qual caixa (pelo rotulo) voce deve tirar para conseguir corrigir todos os rotulos?" + FIM, has("mista")),
    ("l3", "logica", "Hoje e quarta-feira. Que dia da semana sera daqui a 100 dias?" + FIM, has("sexta")),
    ("l4", "logica", "Qual o proximo numero da sequencia: 2, 6, 12, 20, 30, ...?" + FIM, eq(42)),
    ("c1", "codigo", "Escreva em Python a funcao is_valid_cpf(cpf: str) -> bool que valida um CPF brasileiro (aceite com ou sem pontuacao; rejeite tamanhos errados e sequencias com todos os digitos iguais). Responda com um unico bloco de codigo ```python```.", lambda t: run_code(t, CPF_TESTS)),
    ("c2", "codigo", "Escreva em Python a funcao merge_intervals(intervals: list[list[int]]) -> list[list[int]] que une intervalos sobrepostos ou que se tocam e devolve a lista ordenada pelo inicio. Responda com um unico bloco de codigo ```python```.", lambda t: run_code(t, MERGE_TESTS)),
    ("c3", "codigo", "Escreva em Python a funcao roman_to_int(s: str) -> int que converte um numeral romano valido (1 a 3999) em inteiro. Responda com um unico bloco de codigo ```python```.", lambda t: run_code(t, ROMAN_TESTS)),
    ("e1", "extracao", "Extraia do texto abaixo um JSON com as chaves: orgao (string), inscricoes_ate (data AAAA-MM-DD) e cargos (lista de objetos com cargo, vagas (inteiro) e salario (numero)). Responda somente com o JSON.\n\n" + EDITAL, check_json),
    ("i1", "instrucoes", "Explique o que e fotossintese em exatamente 3 frases, cada uma terminando com ponto final, sem usar a letra z em nenhuma palavra. Responda apenas com as 3 frases.", check_three_sentences),
    ("i2", "instrucoes", "Liste 5 frutas, uma por linha, numeradas no formato '1. ', cada uma com uma unica palavra, em ordem alfabetica. Responda apenas com a lista, sem mais nada.", check_list),
    ("k1", "conhecimento", "Qual elemento quimico tem numero atomico 74? Responda com o nome em portugues." + FIM, has("tungst", "volfr")),
]
