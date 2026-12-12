# Radar de IA

Uma vez por dia, busca artigos científicos, posts dos laboratórios de IA e notícias. Escolhe os mais relevantes para os seus temas e inovadores, com o modelo local do Janas, e manda os destaques pelo Telegram, com um resumo em português. Tudo roda neste PC, sem API paga.

## Instalação (uma vez)

```powershell
cd "D:\Janas LLM\radar_ia"
.\setup.ps1
```

O `.env` foi criado com o mesmo bot do Telegram do agente de editais (`TELEGRAM_*`). Para usar um bot só do radar, preencha `RADAR_TELEGRAM_BOT_TOKEN` e `RADAR_TELEGRAM_CHAT_ID`, que têm prioridade. Desde 03/12/2026 o radar usa um bot próprio (`definir-bot.ps1` grava o token).

**Vários destinatários:** `RADAR_TELEGRAM_CHAT_ID` aceita ids separados por vírgula (`111,222,333`). Cada pessoa precisa mandar `/start` ao bot antes; o id dela aparece em `https://api.telegram.org/bot<TOKEN>/getUpdates`. Se a entrega falhar para alguém (ex.: bloqueou o bot), os outros recebem, o log registra um AVISO e o resumo conta como enviado; só se todos falharem os destaques ficam pendentes.

## Uso

| O quê | Comando |
|---|---|
| Interface web (http://127.0.0.1:8092) | `.\run-web.ps1`: o endereço com o token aparece no início |
| Uma execução agora | `.\run-daily.ps1` (liga o janas-server **com embeddings** se ele estiver desligado, e desliga no fim) |
| Execução de teste, sem enviar | `.\run-daily.ps1 -SemEnvio` |
| Agendar todo dia | `.\registrar-tarefa.ps1 -Horario 07:00` (o arXiv anuncia por volta das 21h de Brasília; de manhã está tudo publicado) |
| Testes | `.\.venv\Scripts\python.exe -m pytest -q` |

Na interface:

- **Avaliados:** tudo o que o modelo leu, com nota, tema, resumo e "por que importa". Filtra por tipo e busca por texto.
- **Temas e fontes:** os temas, as fontes, as categorias do arXiv, as cotas de avaliação, a nota mínima e os veículos confiáveis.
- **Executar:** roda agora, com ou sem envio, e mostra o andamento.
- **Resumos enviados:** cópia de cada resumo.

## Como funciona

1. **Coleta**, por feeds e APIs oficiais:

   | Fonte | O que traz | Acesso (conferido em 03/12/2026) |
   |---|---|---|
   | **arXiv** (RSS diário: cs.AI, cs.CL, cs.LG, cs.CV, cs.IR) | ~600-700 preprints novos por dia, com o abstract | RSS sem robots.txt. A API `export.arxiv.org` proíbe robôs e não é usada |
   | **Hugging Face Daily Papers** | Os destacados pela comunidade, com votos | API JSON; robots permite |
   | **OpenAlex** (subárea "Artificial Intelligence") | Artigos **publicados** em veículos confiáveis (Nature, Science, PNAS, JMLR, TMLR, TPAMI, NeurIPS, ICML, ICLR, ACL, CVPR…) | API pública, paginação por número. A paginação por cursor pede chave e não é usada |
   | **Laboratórios** | OpenAI, Google DeepMind, Google Research, Microsoft Research, Hugging Face e BAIR (por RSS); Anthropic e Meta AI (pela página de notícias) | robots permite |
   | **Notícias** | MIT Technology Review, Ars Technica e The Verge (seções de IA) | RSS |

2. **Junção:** o mesmo artigo no arXiv e no HF vira um item só, e os votos do HF viram sinal. Nada se repete entre dias, pela chave de cada item (ID do arXiv, DOI ou título).
3. **Pré-nota, sem o modelo de chat:** afinidade com os temas pelos **embeddings** (Qwen3-Embedding no janas-server, se ele estiver com `-Embeddings`), mais palavras-chave, votos no HF e veículo confiável. Sem embeddings, usa só as palavras-chave, e a pré-seleção fica pior.
4. **Avaliação pelo modelo:** só os de maior pré-nota de cada tipo (cotas: 30 artigos, 10 publicados, 12 de laboratórios e 10 notícias). Cada item leva até ~10 s no 35B (menos com a GPU, que o `run-chat-web.ps1` usa por padrão desde 03/12/2026). O modelo dá notas de relevância e de inovação (0 a 10), escolhe o tema e escreve um resumo e um "por que importa", em português, só com o que está no texto.
5. **Destaques:** os de nota ≥ `nota_minima` (7), até `max_destaques` (8) por dia, agrupados em artigos, publicados, laboratórios e notícias, com o link oficial. Só são marcados como enviados se a entrega der certo.
6. **Páginas sem data** (Anthropic e Meta): na primeira execução, os posts que já existem viram **linha de base** e não são enviados. Depois disso, só entram os posts novos.
7. **Limpeza:** os itens não enviados somem depois de 21 dias, e os enviados depois de 120.

## Códigos de saída do `run_daily`

0 ok · 1 erro inesperado · 2 janas-server fora do ar · 3 a entrega falhou (os destaques ficam pendentes) · 4 já havia outra execução · 5 nenhuma fonte respondeu.

## Arquivos

- `config.yaml`: temas, fontes e limites (`config.yaml.example` tem os padrões).
- `.env`: Telegram e token da interface. **Nunca vai para o git.**
- `data\radar.db`, `data\listas\`, `data\logs\`, `data\.token`.
