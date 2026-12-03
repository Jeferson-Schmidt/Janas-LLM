"""Caminhos, .env e config.yaml do Radar de IA."""

from __future__ import annotations

import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DB_PATH = DATA / "radar.db"
LISTAS_DIR = DATA / "listas"
LOGS_DIR = DATA / "logs"
CONFIG_PATH = ROOT / "config.yaml"
TOKEN_PATH = DATA / ".token"

FUSO = "America/Sao_Paulo"
USER_AGENT = "radar_ia/0.1 (uso pessoal; resumo diario de artigos de IA)"

TEMAS_PADRAO = {
    "LLMs e agentes": "modelos de linguagem grandes, raciocínio, agentes autônomos, uso de ferramentas, "
                      "planejamento, multiagentes, debate entre agentes, alinhamento e avaliação de LLMs. "
                      "palavras: llm, language model, reasoning, agent, agentic, tool use, chain-of-thought, "
                      "multi-agent, instruction tuning, rlhf, alignment",
    "RAG e busca": "geração aumentada por recuperação, busca semântica, embeddings, bancos vetoriais, "
                   "reranking, memória de longo prazo. palavras: retrieval, rag, retrieval-augmented, embedding, "
                   "vector database, reranker, dense retrieval, search",
    "Modelos locais e eficiência": "inferência eficiente, quantização, mistura de especialistas, decodificação "
                                   "especulativa, modelos pequenos, execução em CPU/GPU doméstica. palavras: "
                                   "quantization, mixture of experts, moe, speculative decoding, distillation, "
                                   "efficient inference, kv cache, small language model, on-device, pruning",
    "Multimodal e visão": "modelos multimodais, visão computacional, vídeo, áudio, geração de imagens. "
                          "palavras: multimodal, vision-language, vlm, image, video, diffusion, speech, audio",
}

FONTES = ["arxiv", "hf_papers", "openalex", "laboratorios", "noticias"]

DEFAULTS: dict = {
    "fontes": list(FONTES),
    "temas": dict(TEMAS_PADRAO),
    # arXiv: categorias do RSS diário.
    "arxiv_categorias": ["cs.AI", "cs.CL", "cs.LG", "cs.CV", "cs.IR"],
    # OpenAlex (artigos publicados): só destas revistas/conferências (trecho do nome).
    "veiculos_confiaveis": [
        # "Science" sozinho pegava "Science Research and Development" (teste de 03/12): nomes exatos.
        "Nature", "=Science", "Science Advances", "Science Robotics",
        "Proceedings of the National Academy of Sciences", "Journal of Machine Learning Research",
        "Transactions on Machine Learning Research", "Transactions on Pattern Analysis and Machine Intelligence",
        "ACM Computing Surveys", "=Artificial Intelligence", "Neural Information Processing Systems", "NeurIPS",
        "International Conference on Machine Learning", "International Conference on Learning Representations",
        "Association for Computational Linguistics", "Empirical Methods in Natural Language Processing",
        "Computer Vision and Pattern Recognition", "International Conference on Computer Vision",
        "AAAI Conference", "International Joint Conference on Artificial Intelligence",
        "Transactions of the Association for Computational Linguistics", "=Computational Linguistics",
    ],
    # Quantos itens de cada tipo o modelo avalia por dia (os de maior pré-nota).
    "avaliar_por_tipo": {"artigo": 30, "publicado": 10, "laboratorio": 12, "noticia": 10},
    # Destaques enviados no Telegram por dia, e a nota mínima (0-10) para entrar.
    "max_destaques": 8,
    "nota_minima": 7.0,
    "intervalo_requisicoes": 3,
    "avisar_lista_vazia": False,
    # Limpeza: itens não enviados somem depois de N dias; enviados, depois de M.
    "guardar_nao_enviados_dias": 21,
    "guardar_enviados_dias": 120,
}


def load_env(path: Path | None = None) -> None:
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for linha in path.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


def normalize_config(bruto: dict | None) -> dict:
    cfg = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    for chave, valor in (bruto or {}).items():
        if chave in DEFAULTS:
            cfg[chave] = valor
    cfg["fontes"] = [f for f in (str(x).strip().lower() for x in cfg["fontes"] or []) if f in FONTES]
    cfg["temas"] = {str(k).strip(): str(v).strip() for k, v in (cfg["temas"] or {}).items() if str(k).strip()}
    cfg["arxiv_categorias"] = [str(c).strip() for c in cfg["arxiv_categorias"] or [] if str(c).strip()]
    cfg["veiculos_confiaveis"] = [str(v).strip() for v in cfg["veiculos_confiaveis"] or [] if str(v).strip()]
    cotas = dict(DEFAULTS["avaliar_por_tipo"])
    cotas.update({str(k): max(0, int(v)) for k, v in (cfg["avaliar_por_tipo"] or {}).items() if str(k) in cotas})
    cfg["avaliar_por_tipo"] = cotas
    cfg["max_destaques"] = max(1, int(cfg["max_destaques"]))
    cfg["nota_minima"] = max(0.0, min(10.0, float(cfg["nota_minima"])))
    cfg["intervalo_requisicoes"] = max(1.0, float(cfg["intervalo_requisicoes"]))
    cfg["avisar_lista_vazia"] = bool(cfg["avisar_lista_vazia"])
    cfg["guardar_nao_enviados_dias"] = max(1, int(cfg["guardar_nao_enviados_dias"]))
    cfg["guardar_enviados_dias"] = max(1, int(cfg["guardar_enviados_dias"]))
    return cfg


def load_config(path: Path | None = None) -> dict:
    path = path or CONFIG_PATH
    bruto = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    return normalize_config(bruto)


def save_config(cfg: dict, path: Path | None = None) -> dict:
    path = path or CONFIG_PATH
    cfg = normalize_config(cfg)
    cabecalho = "# Configuração do Radar de IA (gravada pela interface web; comentários em config.yaml.example).\n"
    path.write_text(cabecalho + yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
    return cfg
