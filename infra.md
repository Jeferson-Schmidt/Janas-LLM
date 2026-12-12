# Infra: Janas LLM

Planejamento de infraestrutura deste projeto. Leia antes de instalar, mover, apagar ou reconfigurar qualquer coisa. O andamento do trabalho está em [spec.md](spec.md).

Última atualização: 2026-11-30

## Regras de segurança

- **Nunca rode deleção recursiva** (`rm -rf`, `Remove-Item -Recurse`, `rmdir /s`, `git clean`) sem confirmação do usuário.
- Antes de qualquer deleção, confirme o diretório atual e liste o que será apagado.
- Se não souber em que pasta ou etapa está, pare e releia este arquivo e o `spec.md`.
- Não mexa em `models/`: são cerca de 72 GB, e baixar de novo leva horas.

## Máquina

| Item | Valor |
|---|---|
| CPU | AMD Ryzen 9 7900X, 12 núcleos / 24 threads |
| RAM | 32 GB DDR5 a 4800 MHz. Não reativar EXPO/6000: causou travamento |
| GPU | NVIDIA RTX 5070, 12 GB de VRAM. O Janas usa Vulkan, não CUDA |
| Disco | NVMe de 4 TB em `D:` |
| Sistema | Windows 11 Pro |
| Arquivo de paginação | Fixo em 4,3 GB, limite de commit de ~35 GB. Com o servidor rodando, sobram de 1 a 4 GB de commit |

## Serviços

| Serviço | Endereço | Como iniciar |
|---|---|---|
| janas-server | `http://127.0.0.1:8080` (API em `/v1`, chat em `/test`) | `.\scripts\run-chat-web.ps1` (GPU por padrão; `-CpuOnly` para só a CPU; `-Monitor` liga `/monitor`) |
| AgenteV2 web | `http://127.0.0.1:8090` | `.\AgenteV2\run-agent-web.ps1` |
| AgenteV2 terminal | sem porta | `.\AgenteV2\run-agent.ps1` |
| Servidor MCP | iniciado pelo Cline | `AgenteV2\mcp_server.py` |
| Agente de editais (`concursos_agent/`, fora do git) | `http://127.0.0.1:8091` (interface, com token) | `.\concursos_agent\run-web.ps1`; execução diária `.\concursos_agent\run-daily.ps1` (liga e desliga o janas-server se ele estiver desligado) |
| Radar de IA (`radar_ia/`, fora do git) | `http://127.0.0.1:8092` (interface, com token) | `.\radar_ia\run-web.ps1`; execução diária `.\radar_ia\run-daily.ps1` (liga o janas-server com `-Embeddings` se ele estiver desligado) |
| Acesso externo | `https://<nome-do-pc>.<tailnet>.ts.net`, apontando para a 8090 | `.\scripts\tunnel-tailscale.ps1` (privado) ou `-Publico` (Funnel), uma vez |

O janas-server precisa estar rodando antes dos outros. Inicie-o em uma janela própria do Windows Terminal, porque trocar de workspace no VS Code encerra os terminais integrados:

```powershell
wt.exe -w new -d "D:\Janas LLM" powershell.exe -NoExit -ExecutionPolicy Bypass -File "D:\Janas LLM\scripts\run-chat-web.ps1" -Model qwen3-next-80b-a3b-q
```

## Modelos

Ficam em `D:\Janas LLM\models`, o mesmo valor de `JANAS_MODELS`.

| Arquivo | Tamanho | Uso |
|---|---|---|
| `qwen3-next-80b-a3b-q4km.jns` | 48,4 GB | Modelo 80B (`-Model qwen3-next-80b-a3b-q`) |
| `qwen3-next-80b-a3b-mtp-q4k.jns` | 0,9 GB | Bloco MTP do 80B, carregado sozinho pelo servidor |
| `qwen3.6-35b-a3b-q4km.jns` | 22,3 GB | Modelo 35B, padrão do script, MTP embutido |
| `qwen3-embedding-0.6b-q8.jns` | 0,6 GB | Embeddings do RAG (`-Embeddings`), ~2 GiB de memória |

## RAG (documentos do usuário)

- Índice Chroma em `AgenteV2\.rag` (fora do git). **Não se recupera** sem indexar de novo os arquivos de origem.
- Precisa do servidor com `-Embeddings`. Indexação: `.\AgenteV2\rag.ps1 indexar <pasta>`; uso pela ferramenta `buscar_documentos` (agente e MCP).
- Ao indexar uma pasta acima delas (ex.: o projeto inteiro), `downloads/` e `models/` são puladas. Indicar diretamente uma pasta dentro delas (ex.: `downloads\rag`) indexa normalmente.
- O id do modelo de embeddings no servidor é `D:\Janas LLM\models\qwen3-embedding-0.6b-q8`; o `rag.py` o acha pelo "embed" no nome.

## Memória

- O KV cache do contexto inteiro é alocado na partida. No modo automático, um contexto maior tira memória do cache de especialistas.
- KV do 80B, em estimativa: ~0,8 GB em 65k e ~2,5 GB em 200k.
- `--reserve 6` deixa 6 GiB para os outros programas (era 8 até 11/12/2026). Com `-Cache`, quem valida o limite é o script.

## Cache do Janas

- O `run-chat-web.ps1` e o `run-benchmark.ps1` definem `JANAS_CACHE_DIR=D:\Janas LLM\cache\janas` (variável própria do Janas desde 09/12/2026; antes era `XDG_CACHE_HOME=D:\Janas LLM\cache`, que o Janas ainda aceita) só para o processo que iniciam. O cache fica em `D:\Janas LLM\cache\janas`, e não em `%LOCALAPPDATA%\janas` no C:, que tem pouco espaço.
- **O que é:** conversas guardadas pelo `--keep-disk` (pastas `keep-<modelo>`, até 8 GiB por modelo; servem para não reler prompts longos depois de reiniciar), perfil dos especialistas (`experts-*.bin`), drafts e escolhas de desempenho (`tuning.txt`).
- **Migração (01/12/2026):** 14,8 GB movidos do C: para cá, com o servidor parado.
- **Confirmado no mesmo dia:** com o servidor iniciado pelo script, 10 conversas de ~1.760 tokens geraram 8 arquivos `.jkv` (996 MB, ~125 MB cada) em `D:\Janas LLM\cache\janas\keep-16f55fdb59393ae4`, e nenhum em `C:`.
- **Pode apagar:** o conteúdo é recriado com o uso. A primeira leitura de cada prompt longo volta a ser lenta uma vez, e o tuning é refeito.
- **Fora do script:** o `janas-bench` e o `janas-chat` rodados à mão continuam usando o `%LOCALAPPDATA%\janas`, a não ser que se defina `JANAS_CACHE_DIR` (ou se passe `--cache-dir`) antes.
- **Ainda fica no C:**, em `%LOCALAPPDATA%\janas`: `mcp`, `models` (vazia, os modelos estão em `models\`) e `chat_history`.

## Logs

- `logs\janas-server-*.log`: saída do servidor com `--verbose` (uma linha por pedido, andamento de prompts longos) e a linha `Fim:` com código de saída e memória livre.
- `logs\janas-metrics-*.jsonl`: uma linha JSON por evento de cada pedido (`prompt`, `progress`, `first_token`, `reply`, `refused`), com tokens e tempos, sem o texto das conversas.
- Se um cliente reclamar de conexão fechada ("other side closed"), veja nesses dois arquivos o último pedido: tamanho do prompt, se foi recusado e onde parou.

## Contexto

- `run-chat-web.ps1`: padrão 65536; aceita 4096, 8192, 16384, 65536 e 200000.
- AgenteV2: limite de 65535 (`CONTEXT_WINDOW` em `AgenteV2/config.py`).
- Cline: o campo Context Window precisa ter o mesmo valor do `-Context` do servidor.

## O que está no git e o que se recupera

| Item | No git | Como recuperar |
|---|---|---|
| Código, scripts, documentação | Sim | `git` |
| `bin/`, `downloads/` | Não | `.\scripts\install-janas.ps1 -Force` |
| `models/` | Não | `janas-get <modelo> --dir .\models` (horas) |
| `AgenteV2/.venv` | Não | Apagar a pasta e rodar `.\AgenteV2\setup-agent.ps1` |
| `AgenteV2/.token` | Não | Recriado sozinho, mas o token muda e links salvos deixam de valer |
| `AgenteV2/.stats.json` | Não | **Não se recupera** |
| `AgenteV2/.rag` | Não | `.\AgenteV2\rag.ps1 indexar` nas pastas de origem |
| `logs/`, `results/*.txt` | Não | **Não se recupera** |

## Rede

- **Tailscale:** publica só a porta 8090 (agente, com token). Nunca a 8080, que não tem senha. O modo privado (Serve) só aceita aparelhos da conta do usuário. O público (Funnel) abre na internet. A configuração fica gravada no Tailscale e sobrevive a reinícios. Para desligar: `.\scripts\tunnel-tailscale.ps1 -Parar`.
- Atrás do túnel, o agente usa o último IP do `X-Forwarded-For` para o bloqueio por tentativas erradas, e só quando a conexão vem do próprio PC.
- O Avast inspeciona HTTPS. O `janas-get` e o pip falham quando um site não está nas exceções.
- Exceções em uso: `https://huggingface.co/*` e `https://pypi.org/*`.
- Se um download der erro de certificado, veja primeiro se o host é novo. Não desligue a verificação TLS.
