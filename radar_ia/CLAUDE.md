# Projeto: Radar de IA

> Contexto para o Claude Code. Local: `D:\Janas LLM\radar_ia` (fora do git do Janas, pelo `.gitignore`). Usa o janas-server do projeto pai, mas é independente: não altere arquivos fora desta pasta. As regras de segurança do `D:\Janas LLM\infra.md` valem aqui (nada de deleção recursiva sem confirmação). Uso e arquitetura no [README.md](README.md).

## Objetivo
Uma vez por dia, achar os artigos e as novidades de IA mais relevantes e inovadores para os temas do usuário e avisar pelo Telegram, com um resumo em português. Pedido de 03/12/2026, no molde do `concursos_agent`.

## Decisões (03/12/2026)
- **Fontes:** as quatro escolhidas pelo usuário: arXiv e HF Daily Papers, blogs dos laboratórios, revistas e conferências, e notícias.
- **Frequência:** diária.
- **Temas:** LLMs e agentes, RAG e busca, modelos locais e eficiência, multimodal e visão. São editáveis na interface e no `config.yaml`.
- **Interface web** na porta 8092, com token, como a do agente de editais.
- **Telegram:** o mesmo bot do agente de editais (`TELEGRAM_*` copiado do `.env` dele), ou um bot próprio com `RADAR_TELEGRAM_*`.
- **Só o modelo local.** Os embeddings vêm do Qwen3-Embedding no janas-server, que precisa estar com `-Embeddings`. O `run-daily.ps1` liga o servidor assim quando ele está desligado.

## Regras de acesso (conferidas por código em `src/robots.py`, como no agente de editais)
- **arXiv:** só o RSS. O `export.arxiv.org` tem `Disallow: /`.
- **OpenAlex:** paginação por `page=N`. A paginação por cursor respondeu 401 sem chave, e isso não se contorna.
- **Semantic Scholar:** fora, porque sem chave a cota compartilhada responde 429.
- **Anthropic e Meta:** pela página de notícias, que o robots permite. Elas não têm RSS.
- **Pausa e bloqueios:** 3 s entre requisições ao mesmo site. Um 403 ou 429 para a fonte até o dia seguinte.

## Ajustes dos testes reais (03/12/2026)
- **Volume:** 803 itens em 82 s (729 artigos, 57 de laboratórios, 15 notícias). 95 artigos tinham votos do HF e foram juntados ao item do arXiv.
- **OpenAlex:** a subárea de IA tem cerca de 1.800 trabalhos por semana, de qualidade variada, então só entram veículos da lista confiável. Uma página só trazia 2 artigos; com 5 páginas, vieram 26.
- **Nomes de veículos:** "Science" sozinho pegava "Science Research and Development". Agora são nomes exatos ("=Science", "Science Advances", "Science Robotics").
- **Palavras-chave:** com 3 acertos para a nota cheia, metade do arXiv do dia chegava a 1,0. Passou a exigir 5.
- **RSS:** um Element do XML sem filhos é falso numa expressão `or`, e a descrição se perdia. Foi corrigido em `_primeiro()`, com teste.
