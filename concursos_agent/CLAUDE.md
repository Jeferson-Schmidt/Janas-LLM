# Projeto: Agente diário de editais de concursos

> Este arquivo é o contexto do projeto para o Claude Code. Coloque-o na raiz da pasta do projeto, com o nome `CLAUDE.md`, e o Claude Code o lê sozinho a cada sessão.
> Origem: conversa de planejamento de 01/12/2026. Itens marcados com **[CONFIRMAR]** são decisões ainda abertas.
> **Estado (01/12/2026): primeira versão implementada e testada** (28 testes; execução real com 3 editais). Uso e arquitetura em [README.md](README.md); decisões na seção 10 e desvios do plano na seção 11. Telegram configurado e testado (bot @Janas_edital_bot). Falta: definir filtros, primeira execução com envio, agendar.
> Local: `D:\Janas LLM\concursos_agent` (fora do git do Janas, pelo `.gitignore`). Usa o janas-server do projeto pai, mas é independente dele: não altere arquivos fora desta pasta. As regras de segurança do `D:\Janas LLM\infra.md` valem aqui (nada de deleção recursiva sem confirmação).

## 1. Objetivo

Um agente que roda **uma vez por dia**, busca editais de concursos públicos de todo o Brasil e entrega uma lista filtrada por **salário** e **órgão**.

## 2. Regras obrigatórias da lista (requisitos do usuário)

1. **Só editais ativos:** a data final de inscrição (`prazo_fim`) não pode ter passado. Edital com prazo vencido nunca entra na lista.
2. **Sem repetição entre dias:** um edital que já apareceu em uma lista anterior não aparece de novo em execuções seguintes.
3. **Sem duplicação dentro da mesma lista:** o mesmo concurso vindo de fontes diferentes (PCI, DOU, banca) vira um único item.
4. **Respeitar os filtros** de salário e de órgão definidos em `config` (ver seção 7).
5. Inscrição ainda não aberta **entra na lista, com o aviso "abrem em dd/mm"** (decidido em 01/12).

### Interpretação de datas
- Fuso: `America/Sao_Paulo`.
- O prazo final é **inclusivo até 23:59 da data final**; se o texto disser o horário (ex.: 14h), vale o horário (implementado; o horário também precisa aparecer no texto).

### Prazo desconhecido
- Se o modelo não conseguir extrair `prazo_fim` com confiança, o edital **não entra na lista**; vai para `revisao_manual` (arquivo ou tabela) para o usuário conferir.

### Retificação e prorrogação
- Retificação ou prorrogação do mesmo concurso **atualiza o registro existente** (mesma chave de deduplicação); não cria item novo.
- Se um edital já listado ganhou prorrogação, **não reaparece** como novo (regra 2), mas sai **uma vez numa seção separada "Prazos prorrogados"** da lista do dia (decidido em 01/12; controle pela coluna `prazo_notificado`).
- Se um edital estava vencido, nunca foi listado e uma prorrogação o reabre, ele pode entrar na lista uma vez.

## 3. Fluxo diário

1. **Descoberta:** coletar editais novos nas fontes (seção 4).
2. **Pré-filtro barato:** descartar por título o que já não atende ao salário ou ao órgão (títulos de agregadores trazem "salários de até R$ X").
3. **Normalizar e deduplicar** pela chave (seção 5) contra o banco local.
4. **Extração** com LLM (seção 6): ler só as seções de cargos, vagas, remuneração e inscrições do edital.
5. **Validar** o JSON extraído (a data e os valores devem existir literalmente no texto-fonte).
6. **Aplicar regras da seção 2 e filtros da seção 7.**
7. **Gravar no banco** o estado do edital e **entregar a lista** (Telegram ou e-mail).
8. **Marcar como `notificado`** apenas depois de a entrega dar certo (se a entrega falhar, o edital continua pendente e sai na próxima execução).

## 4. Fontes de dados

| Fonte | Cobre | Acesso |
|---|---|---|
| DOU, Seção 3 (Imprensa Nacional) | Federal e quem publica no DOU | INLABS, XML/PDF, com cadastro gratuito |
| PCI Concursos | Federal, estadual e municipal | Conector MCP (buscar_por_cargo, buscar_por_cidade, listar_concursos, pesquisar_concursos, filtra inscrições abertas); ou leitura do site |
| Sites das bancas (FGV, FCC, Cebraspe, Vunesp, FEPESE, AOCP, IBFC, Quadrix...) | Edital oficial em PDF | Raspagem por banca (conferir termos de uso) |
| Diários oficiais estaduais | Governos estaduais | Um site por estado |
| Querido Diário (Open Knowledge Brasil) | Diários municipais (cobertura parcial) | API pública; ~60 req/min como referência |
| Outros agregadores (Concursos no Brasil, JC, Folha Dirigida) | Notícias de editais | Sem API; conferir termos de uso |

Começar por **PCI Concursos + DOU/INLABS**; adicionar bancas e Querido Diário depois.

## 5. Deduplicação

- **Chave de dedupe:** hash de `orgao_normalizado + banca + ano + numero_edital` (se o número do edital existir); senão, `orgao_normalizado + banca + ano + cargos_principais`.
- Guardar também `url_edital` e todas as `urls_fonte` vistas.
- Normalizar nome do órgão: minúsculas, sem acentos, sem sufixos de UF, tabela de apelidos (ex.: "TRT4", "TRT 4ª Região", "TRT-RS").
- Retificações usam a mesma chave e atualizam campos (prazo, vagas, salário).

### Esquema SQLite sugerido

```sql
CREATE TABLE editais (
  id INTEGER PRIMARY KEY,
  chave TEXT UNIQUE NOT NULL,
  orgao TEXT, uf TEXT, banca TEXT, ano INTEGER, numero TEXT,
  titulo TEXT,
  prazo_inicio TEXT,          -- ISO 8601
  prazo_fim TEXT,             -- ISO 8601
  salario_max REAL,
  cargos_json TEXT,           -- lista com cargo, vagas, salario, escolaridade
  url_edital TEXT,
  fontes_json TEXT,
  status TEXT,                -- novo | pendente | notificado | descartado | revisao_manual
  primeira_vez TEXT, atualizado_em TEXT, notificado_em TEXT
);
```

Consulta da lista do dia: `status IN ('novo','pendente') AND date(prazo_fim) >= date('now','localtime')` mais os filtros de salário e órgão.

## 6. Extração com LLM

Campos por edital (JSON): `orgao`, `uf`, `banca`, `numero_edital`, `ano`, `prazo_inicio`, `prazo_fim`, `cargos[] {nome, vagas, cadastro_reserva, salario, escolaridade}`, `url_edital`.

- Usar **saída estruturada** (JSON schema ou gramática) e validar.
- Verificar que salário e datas extraídos aparecem literalmente no texto-fonte.
- **Só modelo local** (decisão do usuário, 01/12): Qwen 35B pelo janas-server, com API compatível com OpenAI. Sem modelo em nuvem, sem chave de API paga. Medido neste PC com `janas-bench` em 01/12/2026 (CPU, 12 threads): leitura do prompt ~96 tok/s, geração ~28 tok/s com MTP (17 sem). Com a GPU (padrão desde 03/12): leitura 214–256 tok/s, geração 31–67 tok/s. A leitura dos editais é o gargalo.
- Cortar o texto antes do modelo: extrair com `pypdf` (sem programa externo; o `pdftotext` exigiria instalar o Poppler no Windows, fica como alternativa se algum PDF extrair mal) e regex nas seções "cargo", "vaga", "remuneração" e "inscrições" (reduz 30k tokens para 5–8k).
- Cada edital numa conversa nova e curta (sistema + texto cortado). O modelo tem estado recorrente: mudar mensagens anteriores faz o servidor reler tudo.
- Saída estruturada: o janas-server aceita `response_format` com `json_schema` (exemplo em `D:\Janas LLM\AgenteV2\debate.py`, função `_falar`). Se o JSON vier cortado (`finish_reason == "length"`) ou inválido, tentar de novo uma vez com mais `max_tokens`; persistindo, `revisao_manual`.

### Ambiente do modelo local (Janas, sem Docker)
- **Sem Docker.** O projeto roda direto no Windows, com Python em `venv`. Não criar `Dockerfile` nem `docker-compose`.
- O modelo é servido pelo **janas-server**, iniciado manualmente (ex.: `D:\Janas LLM\scripts\run-chat-web.ps1 -Model qwen3.6-35b-a3b`), com API compatível com OpenAI em `http://127.0.0.1:8080/v1`.
- Variáveis de ambiente (as mesmas do AgenteV2, ver `D:\Janas LLM\AgenteV2\janas_client.py` e `config.py`): `JANAS_BASE_URL` (padrão `http://127.0.0.1:8080/v1`), `JANAS_MODEL` (padrão **vazio** = descobrir pelo `GET /v1/models`) e `JANAS_API_KEY` (padrão `not-needed`). O cliente é o pacote `openai` apontado para essa URL.
- Descoberta do modelo: o servidor informa o id como caminho (`D:\Janas LLM\models\qwen3.6-35b-a3b-q4km`) e, se iniciado com `-Embeddings`, lista também o modelo de embeddings. Escolher o primeiro id **sem "embed" no nome** (como `JanasClient.discover_model`). Assim funciona com o 35B ou o 80B sem mudar nada.
- O agente só conversa com o servidor, não carrega modelo. A execução diária **precisa verificar se o servidor está no ar** (ex.: `GET /v1/models`); se não estiver, registrar o erro e **não marcar nada como notificado**.
- **O servidor atende um pedido por vez** e é compartilhado com o Cline e o agente web. Rodar quando o PC não estiver em uso.
- Agendamento: **Agendador de Tarefas do Windows**, chamando um `run-daily.ps1` que:
  1. se já houver janas-server respondendo em 8080, usa esse e **não o encerra** no fim;
  2. senão, inicia o servidor com `D:\Janas LLM\scripts\run-chat-web.ps1 -Model qwen3.6-35b-a3b` (processo separado), espera o `/v1/models` responder, e no fim encerra **só esse processo, pelo PID que ele mesmo iniciou** (nunca por nome);
  3. roda `python -m src.run_daily` dentro do venv **deste** projeto.
- Venv próprio em `concursos_agent\.venv`, com `setup.ps1` próprio (modelo: `setup-agent.ps1` do AgenteV2). Não usar nem alterar o venv do AgenteV2.
- Raciocínio do modelo: ligado ou desligado por requisição, com o mesmo corpo do `reasoning_body` do `janas_client.py` (`reasoning_effort` e `chat_template_kwargs.enable_thinking`). Para extração de JSON, deixar **desligado** (mais rápido); ligar só para casos ambíguos.

### Estimativa de tempo (local, Qwen 35B, GPU por padrão desde 03/12)
**Com a GPU** (padrão do `run-chat-web.ps1` desde 03/12/2026; logs do janas-server de 03/12: leitura 214–256 tok/s, geração 31–67 tok/s, a maioria 55–67; ~500 tokens de JSON por edital, ~9 s):
- Notícia do PCI (~1.500 tokens, o caso atual): ~10–20 s por edital.
- Só as seções (5–8k tokens): ~35–45 s por edital. **20 editais/dia: ~12–15 min. 100/dia: ~1–1,2 h.**
- Edital inteiro (~30k tokens): ~2,5–3 min por edital (prompts longos leem mais devagar). Ainda caro para volume; usar só em casos de `revisao_manual`.
- Ainda falta medir com `janas-bench` e a GPU com o PC ocioso; cronometrar as primeiras execuções e refazer a conta.

**Só CPU** (`-CpuOnly`; `janas-bench` de 01/12/2026: ~96 tok/s de leitura e ~28 tok/s de geração com MTP, ~20 s para o JSON):
- Só as seções (5–8k tokens): ~1–1,5 min por edital. 20 editais/dia: ~25–35 min. 100/dia: ~2–2,5 h.
- Edital inteiro (~30k tokens): ~5–6 min por edital.
- Confirmado com a ferramenta `medir_velocidade` do MCP (`ampliar_leitura`, ~1.236 tokens): leitura de 89–94 tok/s e 1º token em ~14 s. Com 5–8k tokens a leitura ainda pode cair um pouco (atenção): cronometrar os primeiros editais e refazer a conta.
- O pré-filtro por título (etapa 2 do fluxo) continua essencial. Um edital por vez; rodar de madrugada pelo Agendador de Tarefas.

## 7. Configuração (arquivo `config.yaml`, **[CONFIRMAR]** valores)

```yaml
salario_minimo: null          # ex.: 8000
orgaos_incluir: []            # lista ou padrões (ex.: "TRT*", "Receita*", "TCE-*")
orgaos_excluir: []
ufs: []                       # vazio = Brasil todo
niveis: []                    # superior, médio... (opcional)
```

Regra do salário: o edital passa se **algum cargo** tiver `salario >= salario_minimo` (o "até R$ X" do título é só pré-filtro; o valor por cargo vem da extração).

## 8. Critérios de aceite (testes)

1. Edital com `prazo_fim` de ontem **não** aparece.
2. Edital com `prazo_fim` de hoje aparece (conforme regra de horário).
3. Rodar duas vezes seguidas no mesmo dia: segunda lista **vazia**.
4. Rodar no dia seguinte: edital já notificado **não** reaparece, mesmo se vier por outra fonte.
5. Mesmo concurso em PCI + DOU gera **um único** item.
6. Retificação com prazo novo atualiza o registro e **não** gera item duplicado.
7. Edital sem prazo extraído vai para `revisao_manual`, não para a lista.
8. Falha no envio da lista: nada é marcado como `notificado`; no dia seguinte sai de novo.
9. Edital fora do filtro de salário ou de órgão não aparece.

## 9. Estrutura de projeto sugerida

```
concursos_agent/
  CLAUDE.md
  config.yaml
  requirements.txt
  src/
    sources/      pci.py  dou_inlabs.py  bancas/  querido_diario.py
    extract.py    # corte de seções + chamada do LLM + validação
    dedupe.py     # normalização e chave
    store.py      # SQLite
    rules.py      # prazo, filtros, estado
    notify.py     # Telegram/e-mail
    run_daily.py
  tests/          # um teste por critério da seção 8
  data/           # banco e PDFs baixados (no .gitignore)
  setup.ps1       # cria o .venv e instala requirements.txt
  run-daily.ps1   # garante o janas-server no ar e roda src.run_daily
```

A limpeza de PDFs antigos em `data/` apaga arquivos específicos por data, nunca a pasta inteira.

## 10. Decisões (atualizado em 01/12/2026)

1. **Filtros:** configuráveis no `config.yaml` e pela interface web (aba Filtros); começam vazios. Valores ainda a definir pelo usuário.
2. **Entrega:** Telegram, bot @Janas_edital_bot; token e chat_id no `.env`, testado em 01/12. ✔
3. **Horário:** em aberto; `registrar-tarefa.ps1 -Horario HH:mm` (padrão 03:00).
4. **Inscrição ainda não aberta:** entra, com "abrem em dd/mm". ✔
5. **Prorrogação de edital já enviado:** aviso separado, uma vez. ✔
6. **Conector MCP do PCI:** existe (`https://mcp.pciconcursos.com.br/mcp`, gratuito, sem login), mas devolve no máximo 30 concursos por consulta. A fonte principal ficou a listagem `/concursos/` (permitida pelo robots.txt, tudo numa requisição); o MCP fica como fonte complementar futura.
7. **Modelo:** só local (Qwen 35B pelo janas-server). ✔
8. **Interface web:** pedida pelo usuário; FastAPI em 127.0.0.1:8091 com token. ✔

## 11. Como foi implementado (desvios do plano)

- **Texto do edital = página de notícia do PCI**, não o PDF: o robots.txt do PCI proíbe `/*.pdf`, e o link da banca na notícia é montado por JavaScript. A notícia (~1.500 tokens) traz cargos, vagas, remuneração e período; ~30 s por edital no 35B só na CPU (medido em 01/12: 17-38 s); com a GPU (padrão desde 03/12), estimado em ~10-20 s. O `url_edital` enviado é o da notícia.
- **Chave de dedupe sem a banca:** órgão normalizado (da listagem, estável) + UF + ano + número do edital (ou 3 cargos principais). O nome da banca vem do modelo e varia. A UF entra para separar prefeituras homônimas.
- **Prazo:** o do texto, se aparecer literalmente; se a listagem disser "Prorrogado/Reaberto até" uma data maior, vale a da listagem; sem texto, vale a da listagem (`fonte_prazo`); sem nenhum, `revisao_manual`. Prorrogação vista só na listagem estende o prazo sem reler a notícia.
- **Limite diário de extrações** (`max_extracoes_por_execucao`, padrão 60), prazo mais curto primeiro. A primeira execução sem filtros tem ~450 editais para ler (~4 h): defina os filtros antes ou deixe acumular em alguns dias.
- **Primeira execução real (01/12, RS+SC, ≥ R$ 10 mil, superior):** 466 anúncios → 41 lidos → 39 enviados, 26 min. Problemas corrigidos depois: (1) 16 de 41 JSON cortados (prefeituras com 30-40 cargos passavam de 1.200/2.400 tokens) → filtros no prompt, no máximo 15 cargos (`maxItems`), `cargos_total`, 1.500/4.000 tokens, resposta bruta em `data\logs\falhas\`; (2) filtro de salário excluía edital com salário só de parte dos cargos → cargo sem salário usa o "até R$ X" da listagem (`salario_listagem`); (3) Telegram mostrava os 6 primeiros cargos → primeiro os do filtro, com aviso quando não há salário por cargo; (4) bolsas de mestrado/doutorado da UNESC entraram → `termos_excluir`; (5) `--reler-falhas` relê só os que falharam, sem reenviar.
- **Novas fontes (01/12):** Legalle, Objetiva, FEPESE (PDF via `pypdf` cortado em `src/pdf.py`) e DOU pelo INLABS (`src/sources/dou.py`, exige `INLABS_EMAIL`/`INLABS_SENHA`; não testado contra o INLABS até o usuário se cadastrar). `robots.txt` conferido por código antes de cada página (`src/robots.py`). Bancas sem UF/salário na lista: a página é lida e passa por um pré-filtro (UF e maior salário por regex) antes do modelo; descartadas ficam em `vistos` sem edital e não são relidas. Deduplicação entre fontes: prefixos de prefeitura/município/PM unificados (`CHAVE_VERSAO = 2`, chaves antigas recalculadas na abertura do banco) e busca por UF + número com órgão parecido, ou UF + prazo final. Link oficial (banca/DOU) tem prioridade (`url_oficial`). Fora: Fundatec (WAF), FCC (robots), Vunesp/IBFC (403), AOCP/Cebraspe/Quadrix (JavaScript), FGV (lista mista), DOEs estaduais (SPA sem API).
- **Ajustes da primeira execução com bancas (01/12):** Legalle "abertos" mistura editais em andamento (só 8 de 168 têm período): só os com período entram. Filtro de órgão compara também a forma canônica ("Prefeitura*" exclui "Município de X" e "PM X", não câmaras/fundações). Prompt: `orgao` nunca é a banca (a FEPESE virou órgão). Dedupe entre fontes também por mesma UF + mesmo **início** das inscrições (prorrogação vista só na banca: Liberato PCI 08/12 x Legalle 18/12). DOU: órgão = primeiro nível institucional da hierarquia (não "Reitoria"/"Campus"); UF da sede de federais pelo conhecimento do modelo (único campo com essa exceção). INLABS testado com as credenciais do usuário: login ok, ~3 MB/dia, 35 aberturas em 3 dias.
- **UF e interface (01/12, segunda execução com DOU):** `uf` = onde ficam as vagas; vagas em vários estados/nacional = "BR" (MGI Edital 99 saiu "DF", virou "BR"). UF deduzida por regex (`uf_inferida`) perde para a do modelo; no DOU o descarte por UF espera o modelo (um edital nacional cita "Brasília - DF"). A interface (Editais e Revisão manual) e a contagem do topo mostram só o que passa nos filtros; caixa "fora dos filtros" mostra o resto (ex.: DOU de outros estados). Nada é apagado por estar fora dos filtros.
- **Filtro de abertura do DOU (01/12, terceira execução):** o INLABS divide matérias grandes em vários XMLs com o mesmo `idMateria` (os pedaços do meio não têm título): `materias_do_zip` junta os pedaços. Descartes (resultado, notas, aprovados, classificação, homologação, retificação, prorrogação, convocação...) e seleção de alunos (vestibular, ingresso em curso, mestrado/doutorado, pós-graduação) procurados no título + primeiros 400 caracteres do texto. Conferido com os ZIPs reais: CNU Edital 99 era lista de aprovados; TRT2 Edital 32 era candidata sub judice no resultado; UFFS era seleção de alunos; TRF6 eram notas finais. 15 registros antigos do DOU marcados `descartado` (não apagados).
- **Provas nas UFs do filtro (pedido do usuário, 01/12):** campo `ufs_provas` (estados com prova, validados no texto pela sigla ou pelo nome do estado), coluna `ufs_provas_json`. Opção `incluir_provas_nas_ufs` (padrão true): passa no filtro de UF quem tem prova numa UF do filtro, qualquer que seja a UF das vagas; concursos "BR" não são descartados antes da leitura. Testado com o modelo real na notícia do Ministério da Saúde: 7 UFs de prova certas. Editais já lidos antes disso não têm o campo (não são relidos).
- **Limpeza automática (pedido do usuário, 01/12):** a cada execução, apaga editais vencidos há mais de `limpar_vencidos_apos_dias` (padrão 7) e revisões manuais paradas há mais de `limpar_revisao_apos_dias` (30), com as linhas de `vistos`. A folga de 7 dias preserva a detecção de prorrogação logo após o prazo. A interface lista só editais com inscrição aberta.
- **Validação literal comprovada:** no teste real o modelo inventou salários (R$ 1.623,29) que a notícia não tinha; foram descartados.
- **`run-daily.ps1`** liga o janas-server se estiver desligado e encerra só o processo que iniciou (PID); se já estava ligado, mantém.
- **Certificados:** `truststore` (repositório do Windows, por causa do Avast). TLS nunca desligado.
- **Estrutura real:** `src/{settings,net,llm,extract,dedupe,store,rules,notify,pipeline,run_daily,web}.py`, `src/sources/pci.py`, `src/static/index.html`, `tests/` (critérios da seção 8 em `test_criterios.py`).

## 12. Cuidados

- Conferir os termos de uso antes de raspar sites; preferir INLABS, Querido Diário e o conector MCP do PCI.
- Não gravar dados pessoais desnecessários.
- Todo edital listado deve levar o **link oficial** para o usuário conferir antes de se inscrever.
- Fontes de agregadores podem errar datas; na dúvida, usar a data do edital oficial.
