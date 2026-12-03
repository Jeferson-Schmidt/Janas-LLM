# Spec: Janas LLM

Memória do trabalho neste projeto. Leia antes de agir e atualize ao terminar cada etapa. A infraestrutura está em [infra.md](infra.md).

Última atualização: 2026-12-03

## Objetivo

Rodar modelos grandes localmente com o Janas neste PC, medir o desempenho e usá-los por meio do AgenteV2 e do Cline, sem custo de API.

## Onde estamos

Ambiente restaurado depois da perda de arquivos de 31/10. Os dois modelos e o AgenteV2 funcionam em CPU com o Janas v2026.11.04. Próxima etapa: decidir o contexto padrão.

## Feito

- [x] Janas atualizado para a v2026.11.04 (pacote completo em `bin/janas/`).
- [x] Modelo 80B com bloco MTP em `models/`: ~20 tok/s de geração em CPU, contra ~16 sem o bloco.
- [x] Modelo 35B baixado de novo: ~16 tok/s de geração em CPU.
- [x] `janas-bench` do 35B em CPU (01/12, Janas v2026.11.28, ctx 65536): leitura 96,1 tok/s, geração 17,3 tok/s sem MTP e 27,9-29,7 com MTP; melhor com 12 threads. Relatório em `results\janas-bench-20261201-121752.txt`. Confirmado pelo `medir_velocidade` do MCP com `ampliar_leitura` (~1.236 tokens): leitura 89-94,5 tok/s, escrita 12-32 tok/s em janelas de 1 s, 1º token 13-14 s.
- [ ] `medir_velocidade`: a nota "cache ainda enchendo" depende do texto "loading in the background" da descrição do servidor, que parece fixo desde a partida (mesmo número de especialistas em medições com 4 min de intervalo). Ver se o Janas informa o estado atual do cache em outro campo.
- [x] `AgenteV2/.venv` recriado, com Chromium.
- [x] AgenteV2 testado pelo terminal: pergunta simples e pesquisa na web.
- [x] `run-chat-web.ps1` grava a saída do servidor em `logs/`.
- [x] Exceções do Avast para `huggingface.co` e `pypi.org`.
- [x] RAG no AgenteV2 (`rag.py`, `rag.ps1`, ferramenta `buscar_documentos` no agente e no MCP), com Chroma local e Qwen3-Embedding-0.6B. Testado com embeddings falsos: PDF, Word, Markdown, código, reindexação incremental, remoção.

## Falta fazer

- [ ] Decidir o contexto padrão (ver "Decisões em aberto").
- [x] Janas atualizado pelo usuário para a **v2026.11.28** (30/11). Com `-Gpu`, a RTX 5070 roda cada passo inteiro, com uma faixa de especialistas na VRAM (desde a versão de 24/10). Medido nos logs do servidor em 03/12: 35B lê 214-256 tok/s e gera 31-67 tok/s, contra 89-96 e ~28 só na CPU. README atualizado (seção "GPU e limitações").
- [ ] Rodar `janas-bench` com a GPU (35B e 80B) para ter uma medição de referência com o PC ocioso; o 80B com GPU ainda não foi medido.
- [x] GPU por padrão (decisão do usuário, 03/12: "sempre que puder coloque para rodar com a gpu"). `run-chat-web.ps1` usa a GPU sem flag (`-CpuOnly` ou `-Gpu:$false` forçam a CPU; `-Gpu` segue aceito); `run-chat-window.cmd` não define mais `JANAS_GPU=0`. Os `run-daily.ps1` do `concursos_agent` e do `radar_ia` herdam a GPU. `run-chat.ps1` e `run-benchmark.ps1` já usavam. Exceção: `test-mcp.ps1` (raiz) passa `--no-gpu` sempre.
- [ ] Testar a interface web do AgenteV2 e o servidor MCP pelo Cline (até aqui só foi verificado que carregam).
- [ ] Testar uma pesquisa que abra uma página dinâmica no Chromium.
- [ ] Testar o 35B pelo AgenteV2.
- [ ] Conferir se os acentos saem certos na interface web (no teste por PowerShell apareceu `Ã©`).
- [x] Tailscale instalado (v1.104.7), MagicDNS e HTTPS Certificates ligados. Modo privado testado em 01/12/2026: `https://desktop-21ecr1s.tail5c13d1.ts.net` -> agente na 8090, acesso confirmado pelo usuário.
- [x] Modo público (Funnel) autorizado e ligado em 01/12/2026. Testado pelo caminho de fora (IPs públicos 209.177.145.x via DNS-over-HTTPS): `/login` 200, `/api/state` sem token 401. Na primeira vez o `tailscale funnel` espera a autorização no painel (link `login.tailscale.com/f/funnel?...`); o `tunnel-tailscale.ps1` faz `serve reset` antes, então interrompê-lo nesse ponto deixa o PC sem publicação.
- [ ] Trocar o token do agente (`AgenteV2\.token`): o atual apareceu numa conversa e o endereço agora é público.
- [x] RAG com embeddings reais (35B + `-Embeddings`): 5 arquivos de teste indexados em 8,8 s; buscas certas com similaridade 0,78-0,81. Corrigido o `rag.ps1`, que tomava `indexar` como `-BaseUrl`.
- [x] RAG com mais contexto: trechos vizinhos costurados, seções do Markdown/Word, corte de resultados fracos e comando `perguntar` (busca + resposta do modelo). Testado com o 35B.
- [ ] Testar o RAG pelas conversas do agente web e do Cline (ferramenta `buscar_documentos`).
- [x] Ferramenta MCP `debater` (`debate.py`): proponente, crítico e juiz (JSON) em rodadas até o acordo. Timeout do Cline sugerido passou de 300 para 1800 s.
  Testes com o 35B (4 debates, 3 rodadas, ~5 min cada): mecânica ok, sem acordo (nota 6/10). Corrigidos: JSON do juiz cortado (2ª tentativa), proposta/crítica cortadas, proponente desfazendo correções (lista acumulada), juiz exigindo porte corporativo (escopo), juiz incoerente (críticas rejeitadas acumuladas).
- [ ] Testar o `debater` pelo Cline (mudar o `timeout` do `cline_mcp_settings.json` para 1800 antes) e com o 80B.
- [ ] Aumentar o arquivo de paginação, hoje fixo em 4,3 GB (depende do usuário: exige administrador e reinício).

## Projetos que usam o Janas

- **`concursos_agent/`** (agente diário de editais de concursos): primeira versão implementada em 01/12 (PCI Concursos + extração no 35B + validação + SQLite + Telegram + interface web na 8091 + 28 testes). Plano e decisões em `concursos_agent\CLAUDE.md`, uso no `README.md` dele. Fora do git (`.gitignore`). Venv, banco e scripts próprios; compartilha só o janas-server, que atende um pedido por vez. Pendente: Telegram no `.env`, filtros, agendamento.

- **`radar_ia/`** (Radar de IA, 03/12): artigos do arXiv e do HF Daily Papers, publicados (OpenAlex, veículos confiáveis), blogs dos laboratórios e notícias, avaliados pelo 35B (pré-seleção com embeddings) e enviados diariamente pelo Telegram (o mesmo bot do agente de editais). Interface na 8092. Fora do git. Detalhes em `radar_ia\CLAUDE.md` e no `README.md` dele.

## Decisões em aberto

- **Contexto padrão de `run-chat-web.ps1`:** hoje é 65536. O usuário subiu para 200000 depois da perda de arquivos, e esse valor foi reduzido depois. Para usar 200k no Cline, é preciso rodar com `-Context 200000` e mudar o Context Window do Cline para 200000. Não alterar sem perguntar.

## Decisões tomadas

- Servidor em janela própria do Windows Terminal, fora do VS Code: trocar de workspace encerra os terminais integrados e o servidor junto.
- Cada projeto mantém `spec.md` e `infra.md`, e o trabalho é feito em etapas (ver README).
- Acesso externo pelo Tailscale, com endereço fixo `*.ts.net`, no lugar do túnel rápido do cloudflared, cujo endereço mudava a cada vez. Padrão privado (Serve), com público (Funnel) opcional.

## Histórico de incidentes

- **2026-10-31, ~20:00:** o modelo 80B, trabalhando como agente, perdeu o contexto e executou uma deleção geral no diretório errado. Foram perdidos os arquivos ignorados pelo git: modelos, venvs, downloads, `.token`, `.stats.json` e `results/`. Por isso as regras de segurança em [infra.md](infra.md) existem.
