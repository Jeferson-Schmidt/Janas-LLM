# Agente de editais de concursos

Roda uma vez por dia, busca os concursos abertos no Brasil (PCI Concursos), lê cada edital novo com o modelo local do Janas, aplica os seus filtros e manda a lista do dia pelo Telegram. Tudo roda neste PC, sem API paga.

O plano completo, as regras e os critérios de aceite estão no [CLAUDE.md](CLAUDE.md).

## Instalação (uma vez)

```powershell
cd "D:\Janas LLM\concursos_agent"
.\setup.ps1
```

Depois, preencha o `.env` (criado pelo setup):

1. No Telegram, fale com o **@BotFather**, mande `/newbot` e copie o token para `TELEGRAM_BOT_TOKEN`.
2. Mande qualquer mensagem para o seu bot novo. Abra `https://api.telegram.org/bot<TOKEN>/getUpdates` no navegador e copie o número em `"chat":{"id":...}` para `TELEGRAM_CHAT_ID`.
3. Na interface web, aba **Executar**, use **Testar Telegram**.

## Uso

| O quê | Comando |
|---|---|
| Interface web (http://127.0.0.1:8091) | `.\run-web.ps1`: o endereço com o token aparece no início |
| Uma execução agora | `.\run-daily.ps1` (liga o janas-server se ele estiver desligado e desliga no fim) |
| Execução de teste, sem enviar nada | `.\run-daily.ps1 -SemEnvio -Max 5` |
| Reler os editais cuja extração falhou (não envia) | `.\run-daily.ps1 -RelerFalhas` (ou o botão "Reler falhas") |
| Agendar todo dia | `.\registrar-tarefa.ps1 -Horario 03:00` (remover: `-Remover`) |
| Testes | `.\.venv\Scripts\python.exe -m pytest -q` |

Na interface:

- **Editais:** tudo o que já foi lido, com busca e filtro por status. Dá para descartar um edital, e ele nunca será enviado.
- **Revisão manual:** editais sem prazo confirmado no texto. Confira no link e informe o prazo, ou descarte.
- **Filtros:** salário mínimo, UFs, níveis e órgãos a incluir ou excluir (com `*`). Grava no `config.yaml`.
- **Executar:** roda agora, com ou sem envio, e mostra o andamento. Embaixo ficam as execuções anteriores.
- **Listas enviadas:** cópia de cada lista.

## Como funciona

1. **Listagem:** baixa `pciconcursos.com.br/concursos/` (uma requisição; cerca de 470 concursos abertos).
2. **Pré-filtro, sem modelo:** descarta vencidos, suspensos e o que não atende aos filtros de UF, órgão, salário ("até R$ X" da listagem) e nível.
3. **Já visto?** Cada notícia é lida uma vez só. Se a listagem marcar "Prorrogado até" num edital já lido, o prazo é estendido sem reler.
4. **Extração:** a notícia do edital vai ao janas-server, que devolve um JSON (órgão, banca, número, período de inscrição, total de cargos e **até 15 cargos dentro dos seus filtros**, com vagas e salário). Os filtros vão no prompt: prefeituras com 40 cargos estouravam o limite de tokens e o JSON vinha cortado. São no máximo `max_extracoes_por_execucao` por dia, os de prazo mais curto primeiro. Se o JSON falhar mesmo assim, a resposta bruta fica em `data\logs\falhas\`.
5. **Validação:** datas e salários precisam aparecer escritos no texto. O que não aparecer é descartado e anotado como aviso. Sem prazo confirmado, vale o da listagem; sem nenhum, o edital vai para revisão manual. Num teste real, o modelo inventou salários que a notícia não tinha, e a validação os removeu.
6. **Deduplicação:** a chave é órgão (normalizado) + UF + ano + número do edital, ou os cargos principais se não houver número. Uma retificação atualiza o mesmo registro.
7. **Lista do dia:** editais ainda não enviados, com inscrição aberta (até 23:59 do último dia, ou o horário do edital) e dentro dos filtros. Salário: passa se algum cargo conhecido paga o mínimo; se algum cargo não tem salário no texto, vale o "até R$ X" da listagem. Fica fora: edital com cargos mas nenhum dentro dos filtros, e bolsas/estágios/pós-graduação (`termos_excluir`). UF: passa se as vagas forem nas suas UFs, se for nacional com `incluir_nacionais`, ou se houver **prova** numa das suas UFs com `incluir_provas_nas_ufs` (o modelo lista os estados de prova, e cada um precisa aparecer no texto; a mensagem mostra "Provas em: ..."). No Telegram aparecem primeiro os cargos que pagam o mínimo. Inscrição que ainda não abriu entra com "abrem em dd/mm". Editais já enviados cujo prazo foi prorrogado aparecem numa seção separada, uma vez.
8. **Limpeza (no início de cada execução):** apaga os editais vencidos há mais de `limpar_vencidos_apos_dias` dias (padrão 7) e as revisões manuais paradas há mais de `limpar_revisao_apos_dias` (padrão 30), junto com as notícias lidas deles. A folga de 7 dias existe para que uma prorrogação anunciada logo depois do prazo vire aviso de prorrogação, e não um edital "novo" repetido. A interface mostra só editais com inscrição aberta; a opção "vencidos" mostra os que a limpeza ainda não apagou.
9. **Entrega:** pelo Telegram. Os editais só são marcados como enviados se a entrega der certo; se falhar, saem na próxima execução.

## Códigos de saída do `run_daily`

| Código | Significado |
|---|---|
| 0 | ok |
| 1 | erro inesperado (detalhes no log) |
| 2 | janas-server fora do ar: nada foi marcado como enviado |
| 3 | a entrega falhou: os editais continuam pendentes |
| 4 | já havia outra execução em andamento |
| 5 | o PCI recusou a listagem (403/429): não insistir; o agente tenta no dia seguinte |

## Arquivos

- `config.yaml`: filtros (`config.yaml.example` tem os comentários).
- `.env`: segredos do Telegram e token da interface. **Nunca vai para o git.**
- `data\editais.db`: banco SQLite (editais, notícias já lidas, execuções).
- `data\listas\`: cópia de cada lista.
- `data\logs\`: um log por execução.
- `data\.token`: token da interface, se `CONCURSOS_WEB_TOKEN` estiver vazio.

## Fontes e regras de acesso

**Regras para todas as fontes:**

- **`robots.txt`:** é conferido pelo próprio agente antes de cada página (`src/robots.py`, com suporte a `*` e `$`). Se o site proibir, a página não é lida. Se o site responder 401 ou 403 ao `robots.txt`, nada dele é lido.
- **Identificação e ritmo:** o User-Agent identifica o agente, e há 3 s de pausa entre requisições ao mesmo site.
- **Bloqueios:** um 403 ou 429 faz o agente parar aquela fonte até o dia seguinte, sem contornar. Uma fonte com problema não derruba as outras.
- **Fontes ligadas:** escolha em `fontes` no `config.yaml` ou na aba Filtros.

| Fonte | O que traz | Acesso (conferido em 01/12/2026) |
|---|---|---|
| **PCI Concursos** (`pci`) | Lista nacional (~470 abertos) + notícia de cada concurso | `/concursos/` e `/noticias/` permitidos; PDFs proibidos |
| **Legalle** (`legalle`) | Editais de RS/SC com número, período e horário; página com cargos e remuneração | Sem `robots.txt` (sem restrição) |
| **Objetiva** (`objetiva`) | Concursos de RS com período e horário; salário no PDF do edital | `/admin/`, `/painel/` e `/uploads/` proibidos; o resto permitido |
| **FEPESE** (`fepese`) | Concursos de SC (um subdomínio por concurso); dados no PDF do edital e no cronograma | Só `/wp-admin/` proibido; subdomínios sem `robots.txt` |
| **DOU, Seção 3** (`dou`) | Editais federais no dia da publicação | Pelo **INLABS**, canal oficial com login. O site público recusa robôs. |

**Ficaram de fora:**

- **Fundatec:** desafio anti-robô da AWS. Passar por ele seria contornar o bloqueio.
- **FCC:** `robots.txt` proíbe `/concursos/` e PDFs.
- **Vunesp e IBFC:** respondem 403.
- **AOCP, Cebraspe e Quadrix:** listas montadas por JavaScript. A Quadrix ainda declara `ai-train=no`.
- **FGV:** a lista mistura todas as fases, e o período está só no PDF.
- **Diários estaduais (DOE-SC e DOE-RS):** aplicações em JavaScript sem API pública documentada.
- **MCP oficial do PCI:** no máximo 30 concursos por consulta.

**Para ligar o DOU:**

1. Cadastre-se em https://inlabs.in.gov.br ("Cadastre-se"; é gratuito).
2. Preencha `INLABS_EMAIL` e `INLABS_SENHA` no `.env`.

O agente baixa o ZIP da Seção 3 dos últimos 3 dias e o guarda por 7 dias em `data\dou\`. Antes de usar o modelo, ele separa só os editais de abertura de concurso ou processo seletivo.

**Mesmo concurso em várias fontes:** vira um item só. A chave unifica "Prefeitura de X", "Município de X" e "PM X". Se ainda assim os nomes não baterem, o agente procura um edital da mesma UF com o mesmo número e órgão parecido, ou com o mesmo prazo final, desde que os números não sejam diferentes. O link enviado passa a ser o da banca ou do diário oficial.
