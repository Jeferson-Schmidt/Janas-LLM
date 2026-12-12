# Janas LLM Hardware Test Bench

Workspace independente para instalar e avaliar o projeto upstream [prabanta-dev/janas](https://github.com/prabanta-dev/janas) neste PC.

## Hardware registrado

- AMD Ryzen 9 7900X, 12 núcleos / 24 threads
- 32 GB DDR5 (2 x 16 GB), atualmente a 4800 MHz por estabilidade. DDR5-6000 causou travamento; não reative EXPO/6000 sem uma decisão explícita.
- NVIDIA GeForce RTX 5070, 12 GB de VRAM, driver 621.47 (em 03/12/2026); o Janas a usa por Vulkan
- NVMe de 4 TB; cerca de 599 GB livres no momento da coleta
- Windows 11 Pro, build 26200

## Estrutura

- `bin/`: pacote oficial do Janas para Windows
- `downloads/`: arquivo ZIP de release
- `models/`: modelos; mantidos no NVMe D:
- `results/`: relatórios do `janas-bench`
- `scripts/`: instalação, diagnóstico e benchmark
- `spec.md`: o que já foi feito e o que falta neste projeto
- `infra.md`: planejamento de infraestrutura e regras de segurança

Os diretórios de modelos e resultados são criados/ignorados localmente; pesos e relatórios não devem ser adicionados ao controle de versão.

## Preparação

Abra este diretório como workspace no VS Code e, em PowerShell:

```powershell
.\scripts\install-janas.ps1
.\scripts\check-hardware.ps1
```

O instalador baixa o ZIP oficial mais recente do projeto para `downloads/` e o extrai em `bin/`. Ele não baixa modelos. O diagnóstico é somente leitura e exibe `vulkaninfo --summary` quando disponível.

## Benchmark

O benchmark padrão é o Qwen3-4B Q4_K_M, uma primeira verificação menor (cerca de 2,5 GB para baixar):

```powershell
.\scripts\run-benchmark.ps1
```

O script configura `JANAS_MODELS` para `D:\Janas LLM\models` e grava o relatório em `results/`. Se o modelo não estiver instalado, o Janas poderá pedir confirmação para baixá-lo. O benchmark testa as configurações disponíveis e ajusta o perfil da máquina; deixe o PC ocioso e feche overlays antes de medir.

O script passa `--reserve 6`, deixando 6 GiB fora do orçamento do cache de especialistas para o Windows e os demais programas. Essa reserva dimensiona o cache do Janas; não é um limite rígido de memória imposto pelo Windows. Evite executar outros programas pesados durante os testes.

Para abrir o chat com a mesma reserva:

```powershell
.\scripts\run-chat.ps1
```

Para o smoke test inicial sem usar a RTX:

```powershell
.\scripts\run-chat.ps1 -CpuOnly
```

Se o TUI mostrar símbolos corrompidos ou linhas rolando no terminal integrado do VS Code, abra o chat em uma janela dedicada do Windows Terminal:

```powershell
wt.exe -w new -d "D:\Janas LLM" cmd.exe /k "D:\Janas LLM\scripts\run-chat-window.cmd"
```

Esse lançador usa UTF-8 apenas na nova janela e inicia o Qwen3.6-35B-A3B com a GPU (padrão desde 03/12/2026) e a reserva de 6 GiB. Para só a CPU, descomente `set "JANAS_GPU=0"` no `run-chat-window.cmd`.

Para baixar o Qwen3-Next-80B-A3B convertido (cerca de 49,4 GB) para o NVMe, execute em PowerShell na pasta `D:\Janas LLM`:

```powershell
.\bin\janas\janas-get.exe qwen3-next-80b-a3b --dir .\models
```

O download é verificado por SHA-256. Depois, para usar a página web com o 80B (com a GPU, como o 35B):

```powershell
.\scripts\run-chat-web.ps1 -Model qwen3-next-80b-a3b-q
```

No `run-chat-web.ps1` o nome do 80B termina em `-q` de propósito: ele seleciona o arquivo do modelo (`qwen3-next-80b-a3b-q4km.jns`) e não o bloco de predição MTP que fica ao lado (`qwen3-next-80b-a3b-mtp-q4k.jns`). O janas-server carrega esse bloco sozinho, o que acelera a geração.

**Os dois modelos grandes foram testados e funcionam neste PC: Qwen3.6-35B-A3B e Qwen3-Next-80B-A3B.** Desde 11/12/2026 o script também abre o Qwen4-35B-A3B: `-Model qwen4-35b-a3b-gsq` (GSQ-RCO de 3,25 bits, o melhor em raciocínio nos testes, cabe inteiro na RAM) e `-Model qwen4-35b-a3b-q4` (Q4_K_M). Baixe-os com `janas-get qwen4-35b-a3b-gsq` e `janas-get qwen4-35b-a3b`. O Qwen4 é ~3x mais lento por token (o Janas ainda não o roda inteiro na GPU dedicada); para limitar o raciocínio quando o cliente não diz (o Cline não diz), use `-ReasoningBudget 4096`. Medições e comparação de qualidade: `results\campanha-20261211\REPORT.md`. O contexto padrão do `run-chat-web.ps1` é 65.536 tokens; use `-Context 8192` (ou 4096/16384) para reduzi-lo.

Desde 03/12/2026 o `run-chat-web.ps1` usa a RTX 5070 **por padrão**: com a GPU, o 35B lê prompts e gera respostas **cerca de 2 a 2,5 vezes mais rápido** neste PC (veja "GPU e limitações"). Para forçar só a CPU (`--no-gpu`), passe `-CpuOnly` (ou `-Gpu:$false`). O `-Gpu` continua aceito, mas não muda nada:

```powershell
.\scripts\run-chat-web.ps1             # GPU (padrão)
.\scripts\run-chat-web.ps1 -CpuOnly    # só a CPU
```

### Cache de especialistas (`-Cache`)

Por padrão, o janas-server escolhe sozinho o tamanho do cache de especialistas, a parte do modelo mantida na RAM, pela memória livre **no momento em que inicia**, deixando 6 GiB (`--reserve 6`) para os outros programas. Com o VS Code, o navegador e o Chromium abertos, ele pode escolher pouco: já foi visto "expert cache 1.0 GiB" no 80B, e então quase todo especialista é lido do SSD a cada token. O tamanho escolhido aparece na descrição do modelo, no início do servidor.

Para fixar o tamanho:

```powershell
.\scripts\run-chat-web.ps1 -Model qwen3-next-80b-a3b-q -Cache 10
.\scripts\run-chat-web.ps1 -Cache 12 -DryRun   # só mostra os limites e o comando, sem iniciar
```

Com `-Cache`, o Janas **não aplica o `--reserve`**, então o script valida o valor antes de iniciar e recusa, com mensagem, o que não couber no menor de dois limites:

- **Teto fixo: 50% da RAM** (15,5 GiB numa máquina de 32 GB). O autor do Janas mede o 80B com 12-16 GiB de cache em 32 GB. Acima disso o ganho é pequeno, porque os especialistas mais usados já cabem, e sobra menos RAM para o cache de arquivos do Windows, que também acelera a leitura do SSD.
- **Limite do momento: RAM disponível agora menos 6 GiB.** A margem cobre o que o servidor usa além do cache (~4 GiB: pesos fora dos especialistas, estado do contexto, conversas mantidas) e uma folga para os programas abertos crescerem (~2 GiB).

Exemplo: com 16,7 GiB disponíveis, o máximo é 10,6 GiB. Para poder usar mais, feche programas pesados antes de iniciar. Os dois limites (`$CacheMaxFractionOfRam`, `$CacheSafetyMarginGiB`) ficam no início de [scripts/run-chat-web.ps1](scripts/run-chat-web.ps1). Sem `-Cache` (ou com `-Cache 0`), tudo funciona como antes. Valores decimais são aceitos (`-Cache 10.5`, com ponto).

Os limites tornam um travamento muito improvável, mas não impossível: se outro programa crescer muito depois que o servidor iniciou, o Windows passa a usar o arquivo de paginação e tudo fica lento. Nesse caso, reinicie o janas-server com um `-Cache` menor.

O modelo roda na GPU, na CPU, na RAM e no SSD, com os pesos em três níveis. Todos os pesos ficam no NVMe. Os especialistas mais usados ficam em cache na RAM (`-Cache`). Com a GPU (padrão), os mais usados de todos ficam também na VRAM. Os detalhes estão em "GPU e limitações". O script não baixa modelos por conta própria.

O chat pula a calibração automática por padrão para começar diretamente; passe `-Tune` para solicitar essa medição explicitamente.

Use esses wrappers para iniciar benchmark ou chat: executar os binários diretamente não aplica a reserva de 6 GiB.

Se o TUI do terminal integrado repetir linhas ou exibir caracteres corrompidos, use a página de chat local em vez do desenho de terminal:

```powershell
.\scripts\run-chat-web.ps1
```

Abra `http://127.0.0.1:8080/test`. O servidor escuta apenas neste PC, reserva 6 GiB, não salva conversas (`--no-store`) e não inicia ferramentas MCP. Seleciona a GPU discreta, que executa o modelo; com `-CpuOnly`, usa só a CPU. Em `Settings`, selecione `off` em `Reasoning` para respostas diretas. Para encerrar, pressione Ctrl+C no terminal onde o servidor está rodando.

Para uma comparação explicitamente sem GPU:

```powershell
.\scripts\run-benchmark.ps1 -CpuOnly
```

Depois, modelos maiores podem ser selecionados, um por execução:

```powershell
.\scripts\run-benchmark.ps1 -Model qwen3.6-35b-a3b
.\scripts\run-benchmark.ps1 -Model qwen3-next-80b-a3b
.\scripts\run-benchmark.ps1 -Model qwen3-30b-a3b
```

O 35B e o 80B já foram validados no chat; o benchmark mede a velocidade de cada um. O 80B lê os especialistas pelo NVMe, então é maior, mas não necessariamente mais lento por token. O Janas é experimental; acompanhe o sistema e não comece por uma sessão longa com o PC ocupado.

### Monitor do motor (`-Monitor`)

Com `-Monitor`, o janas-server também serve `http://127.0.0.1:8080/monitor`, uma página que se atualiza a cada segundo e mostra o motor trabalhando (detalhes em `bin\janas\docs\monitor.md`):

- a velocidade das últimas respostas, a leitura do prompt, o 1º token e os rascunhos do MTP aceitos;
- o cache de especialistas, incluindo os que a GPU achou na VRAM, os que leu e os que deixou para a CPU;
- a memória, as threads, os gráficos dos últimos 5 minutos e as últimas 16 respostas.

A página mostra só contadores e tempos, nunca o texto dos prompts ou das respostas. O custo é desprezível. A opção "Look inside the layers" custa ~2% só enquanto está aberta e não enxerga as etapas que rodam inteiras na GPU. A página fica só neste PC: o Tailscale publica a 8090, não a 8080.

```powershell
.\scripts\run-chat-web.ps1 -Monitor
.\radar_ia\run-daily.ps1 -Monitor          # vale só se o script iniciar o servidor
.\concursos_agent\run-daily.ps1 -Monitor
```

No chat do terminal (`run-chat.ps1`), o comando `/monitor` mostra o mesmo, sem nenhuma opção; ESC fecha.

## GPU e limitações

Versão em uso: **Janas v2026.11.28**. O Janas usa a GPU por **Vulkan**, não CUDA. O `run-chat-web.ps1`, o `run-chat.ps1`, o `run-benchmark.ps1`, o `run-chat-window.cmd` e os `run-daily.ps1` do `concursos_agent` e do `radar_ia` usam a GPU por padrão. Com `-CpuOnly`, o script passa `--no-gpu` e tudo roda na CPU. Exceção: o `test-mcp.ps1` da raiz passa `--no-gpu` sempre.

### O que a RTX 5070 faz

Desde a versão de 24/10/2026 ("*a card with memory of its own runs the whole model*", no `bin/janas/ChangeLog.md`), uma GPU com memória própria executa o modelo, e não só a leitura do prompt:

- **Cada etapa roda inteira na placa,** uma submissão por etapa: a leitura do prompt em blocos, a conferência dos tokens adivinhados pelo bloco MTP e a geração de cada token. A descrição do modelo, no início do servidor, diz "*GPU present (active: every pass whole on the card, once the first one runs there)*". "*Once the first one runs there*" quer dizer que isso é uma previsão até a primeira etapa de fato rodar na placa.
- **Na VRAM ficam o estado da conversa** (as chaves e valores da atenção e os estados das camadas recorrentes do Qwen3-Next e do Qwen3.6), os buffers de trabalho **e uma faixa ("tier") dos especialistas mais usados**. O tamanho da faixa é o que sobra de cerca de 85% da VRAM, tirando o que o Janas já ocupou e 1 GiB de folga.
- **Os especialistas que não cabem na faixa** são calculados pela CPU, entre uma camada e outra. Eles vêm do cache na RAM, ou do SSD quando não estão no cache, e a GPU soma os resultados.
- **Os pesos ficam, portanto, em três níveis:** VRAM (os mais usados de todos), RAM (o cache de especialistas, `-Cache`) e NVMe (todos). A CPU e o SSD continuam trabalhando: num prompt de 1.286 tokens, foram ~58 s de CPU em 6 s de leitura e 6,7 GB lidos do disco.

### Medido neste PC (Qwen3.6-35B-A3B, contexto 65.536)

| | Só CPU (`janas-bench`, 01/12/2026) | Com a GPU (logs do janas-server, 03/12/2026) |
|---|---|---|
| Leitura do prompt | 89-96 tok/s | **214-256 tok/s** (prompts de 1.000 a 2.500 tokens) |
| Geração | ~28 tok/s (com MTP) | **31-67 tok/s**, a maioria entre 55 e 67 |
| 1º token de um prompt de ~1.300 tokens | ~14 s | **~6 s** |

A geração varia mais com a GPU, porque depende de quantos especialistas de cada token estão na faixa da VRAM e de quantos ficam com a CPU. O 80B ainda não foi medido com a GPU. Para uma medição de referência, rode o `janas-bench` com a GPU e com o PC ocioso (`.\scripts\run-benchmark.ps1 -Model qwen3.6-35b-a3b`). O primeiro `janas-bench` com GPU, feito numa versão antiga, terminou sem métricas e não vale como resultado.

### Cuidados

- **A resposta não é idêntica à do modo só CPU:** a GPU soma as normas e a atenção em outra ordem, então o texto pode divergir depois de alguns tokens. Isso é esperado e não é erro.
- **Uso de memória:** a VRAM fica ocupada enquanto o servidor roda, e jogos ou outros programas de GPU disputam essa memória. Com `-Embeddings`, o modelo de embeddings ocupa a RAM.
- **Ajustes, se algo der errado:**
  - `JANAS_GPU_WHOLE=0`: volta ao modo antigo, em que a GPU divide cada produto com a CPU;
  - `JANAS_GPU_TIER=0`: desliga a faixa de especialistas na VRAM;
  - `JANAS_GPU_TIER_MB=<n>`: fixa o tamanho da faixa;
  - `JANAS_GPU_FAST_PROMPT=0`: desliga o caminho rápido do prompt.
- **Validação:** o `vkcheck` e o `gpu_check` do pacote (`bin/janas`) conferem se a placa calcula o mesmo que a CPU. Pelo `bin/janas/docs/hardware.md`, placas discretas ainda são pouco testadas pelo projeto; a RTX 5070 não aparece nos relatórios publicados.
- **Tudo roda nativo no Windows, sem Docker,** com acesso direto ao NVMe e ao driver Vulkan.

## Agente com pesquisa na internet (AgenteV2)

`AgenteV2/` é um agente que conversa com o janas-server e pesquisa na internet quando precisa de informação atual: busca, lê 3 páginas (estáticas e dinâmicas, via Chromium), resume no próprio modelo e responde com as fontes. Tem interface web com o uso de tokens sobre o contexto e acesso externo protegido por token. Instruções em [AgenteV2/README.md](AgenteV2/README.md).

Também funciona no VS Code, com o Cline e o modelo local, sem custo: o agente vira um servidor MCP que dá ao Cline as ferramentas de pesquisa e de abrir links (veja "No VS Code, com o Cline" no README do agente).

A versão anterior continua em `Agente/` (e na tag git `agente-v1`).

## Trabalhando em projetos com o modelo local

Quando o contexto enche, o modelo perde o que estava fazendo e pode errar feio. Em 31/10/2026, o 80B perdeu o contexto no meio de um trabalho e rodou uma deleção geral no diretório errado, o que apagou modelos, ambientes virtuais e outros arquivos deste repositório. Um contexto maior ajuda, mas não resolve. Para qualquer projeto feito com o modelo, siga as três práticas abaixo.

### 1. Divida o trabalho em etapas

Peça uma parte do projeto por vez, em vez de "faça o sistema inteiro". Cada prompt deve ter:

- uma única tarefa, com o resultado esperado;
- os arquivos ou a pasta em que o modelo pode mexer;
- como conferir que a etapa terminou.

Ao concluir uma etapa, comece uma tarefa nova no Cline. Assim, cada etapa parte de um contexto limpo, e a memória do projeto fica nos arquivos abaixo.

### 2. Mantenha um `spec.md`

Fica na raiz do projeto e registra o que já foi feito e o que falta. Se o contexto se perder, a próxima ação retoma de onde parou. Deve conter:

- objetivo do projeto;
- onde o trabalho parou e qual é a próxima etapa;
- lista de feito e de falta fazer;
- decisões tomadas e decisões em aberto.

O modelo atualiza esse arquivo ao terminar cada etapa, não só no fim do projeto.

### 3. Mantenha um `infra.md` em cada projeto

Fica na raiz e descreve toda a infraestrutura planejada, para o modelo avaliar qualquer mudança sem depender do que lembra da conversa. Deve conter:

- regras de segurança: o que nunca apagar e o que exige confirmação;
- pastas, serviços, portas e como iniciar cada um;
- dependências, versões e configurações;
- o que está no git e como recuperar o que não está.

Este repositório tem os dois arquivos como exemplo: [spec.md](spec.md) e [infra.md](infra.md).

### Prompt de início de etapa

Use algo assim no começo de cada tarefa:

```text
Leia spec.md e infra.md antes de qualquer ação.
Faça somente esta etapa: <tarefa>.
Mexa apenas em: <pasta ou arquivos>.
Terminou quando: <como conferir>.
Não rode deleção recursiva sem me pedir confirmação.
Se não souber em que pasta ou etapa está, pare e pergunte.
Ao terminar, atualize o spec.md.
```

Para não precisar repetir, coloque essas regras no arquivo `.clinerules` na raiz do projeto, que o Cline lê em toda tarefa. Essas instruções reduzem o risco, mas o modelo ainda pode ignorá-las. A proteção real é deixar desligada a aprovação automática de comandos no Cline.

## Acesso externo (Tailscale)

O [Tailscale](https://tailscale.com/download/windows) publica o **agente** (porta 8090), que exige token, num endereço fixo: `https://<nome-do-pc>.<sua-tailnet>.ts.net`.

### Preparação (uma vez)

1. Instale e entre na sua conta: `winget install --id Tailscale.Tailscale`.
2. No [painel de DNS](https://login.tailscale.com/admin/dns), deixe ligados o **MagicDNS** e o **HTTPS Certificates**.
3. Opcional: em [Machines](https://login.tailscale.com/admin/machines), renomeie este PC (por exemplo, `janas`) para um endereço mais curto. O fim `.ts.net` não pode ser trocado por um domínio próprio.

### Publicar

Na raiz do projeto:

```powershell
.\scripts\tunnel-tailscale.ps1            # privado: só aparelhos da sua conta do Tailscale
.\scripts\tunnel-tailscale.ps1 -Publico   # público: qualquer pessoa na internet alcança o endereço
.\scripts\tunnel-tailscale.ps1 -Status    # mostra o que está publicado
.\scripts\tunnel-tailscale.ps1 -Parar     # desliga
```

O script mostra o endereço. No primeiro acesso de cada aparelho, abra-o com `?token=SEU_TOKEN` no fim.

- **Privado (recomendado):** instale o Tailscale no celular ou no outro PC e entre na mesma conta. Quem não está na sua conta não alcança o endereço, e o agente ainda pede o token.
- **Público (`-Publico`):** usa o Funnel. O endereço fica aberto na internet, e o token passa a ser a única proteção. Na primeira vez, o Tailscale pode pedir que você libere o Funnel no painel.

A configuração fica gravada no Tailscale e volta sozinha depois de reiniciar o PC, sem janela aberta. O endereço só responde com o agente rodando.

**Não publique a porta 8080.** O janas-server não pede senha: qualquer pessoa com o endereço usaria o modelo e a API inteira. O script recusa essa porta.
