# Arquitetura experimental continuum-v2 • 22/12/2026

**Estado:** proposta implementada em código e testada localmente (unidade, integração e mocks). A VM em nuvem e a API remota **não estão provisionadas**. Nenhuma campanha física nova foi executada.

## 1. Princípio

Na bancada histórica, quatro coisas estavam fundidas num único rótulo, "cloud-luffyub": onde o serviço executa, onde a decisão é tomada, onde está o monitoramento e qual é o caminho de rede, que era um `sleep` de 80 ms. A auditoria (`CONTINUUM_V2_AUDIT.md`, A1) mostrou que a oportunidade de decisão vinha desse sleep. A arquitetura nova declara cada eixo separadamente, e o runner recusa execuções que os misturem.

## 2. Os quatro eixos

### a) Local de execução do serviço (`service_sites`)

| Site | Camada | Hardware | Transporte até o controlador | Estado |
|---|---|---|---|---|
| `mist` | Mist | Raspberry Pi 4 Model B (4× A72, `ondemand`) | **Wi-Fi** (RTT ICMP 4–17 ms) | disponível |
| `fog` | Fog | Jetson Nano, modo 5 W (2 núcleos, 921,6 MHz) | Ethernet 1 Gb/s (0,7 ms) | disponível |
| `cloud` | Cloud | VM real (provedor, tipo, região e ID com hash documentados) | WAN real (Internet ou backbone acadêmico) | **pendente de aprovação** (`CLOUD_DEPLOYMENT_OPTIONS.md`) |

Regras aplicadas por `freshbind/continuum/roles.py`:

- Nenhum site de serviço no host do controlador. O nome `cloud-luffyub` está aposentado.
- O site `cloud` só é aceito com `provider`, `instance_type`, `region` e `transport: "wan"`.
- O mesmo código (`apps.py` com o mesmo hash) e as mesmas saídas de referência em todos os sites (equivalência funcional).

**O LuffyUB não é destino de serviço no cenário principal.** Se uma comparação "servidor de borda x86" for desejada, ela entra como site separado (`edge-server`), em outra máquina, com rótulo próprio, nunca como nuvem.

### b) Local da inteligência de decisão (`deciders`)

| Decisor | Onde executa | Modelo | Estado |
|---|---|---|---|
| Heurísticas (RR, LV, EWMA, AoI, predição, TE-A, TE-B, predição + incerteza) | CPU do controlador (µs) | — | implementado (`strategies.py` para replay, `policies.py` ao vivo) |
| `llm_v2` local | Radeon AI PRO R9700 32 GB, via Ollama no LuffyUB | qwen3.6:35b (Q4_K_M), qwen2.5:1.5b (Q4_1) | implementado e caracterizado (exploratório) |
| `llm_v2` remoto | API pública (OpenAI ou Anthropic) | a definir | adaptador implementado e testado **só com mocks**. Bloqueado por tripla confirmação |
| Oracle | Referência privilegiada (estado oculto/verdade) | — | só referência |

**Confundimento modelo × local.** O qwen3.6:35b local e um modelo proprietário de API diferem ao mesmo tempo em pesos, quantização, runtime, hardware e rede. A comparação "local × remoto" com modelos diferentes mede **o pacote completo**, e assim será relatada. Para isolar a localização, há duas opções: (i) servir o **mesmo** qwen3.6:35b (mesmo digest e quantização) em Ollama numa VM remota com GPU, o que é caro (ver custos); ou (ii) chamar via API um modelo aberto do mesmo tamanho e comparar com o mesmo modelo local, aceitando a diferença de runtime. A recomendação é relatar o confundimento e usar (ii) apenas se o orçamento permitir.

### c) Monitoramento

- Agentes de telemetria em cada site de serviço (intervalo T, fase escalonada) e armazenamento no controlador. O controlador registra a idade na chegada (`age_at_decision_start_s`) e no despacho (`age_at_application_s`). Para decisores lentos, esta última inclui o tempo de inferência.
- **Lacuna identificada:** os agentes reportam CPU, mas não o **tamanho da fila do worker**. Sem filas não há oportunidade (A1), então essa é a variável de estado mais relevante. Por isso, reportar a fila no agente é pré-requisito da campanha (protocolo §11, D1).
- O monitoramento de relógio (`clock_monitor.py`) segue obrigatório. Meta: |offset| ≤ 1 ms com o Jetson. No Pi em Wi-Fi, o jitter de 1 ms impede a meta. Corrige-se na análise e se registra o desvio.

### d) Transporte e comunicação

- **Cenário físico principal: nenhum atraso, perda ou shaping artificial.** Isso é verificado em três camadas: varredura recursiva da configuração (`guards.scan_injection`), `tc qdisc` no controlador e em cada worker (netem, tbf, htb etc. são recusados) e identidade ao vivo do worker a cada execução.
- O RTT de aplicação é **medido** por sessão (sondas `echo` antes e durante a execução) e entra como medida, nunca como parâmetro.
- O meio de cada enlace é declarado: Wi-Fi no Pi, Ethernet no Jetson, WAN na VM. Uma eventual análise de sensibilidade com emulação de rede é **outro braço**, rotulado e analisado em separado, e nunca entra no cenário principal.

## 3. Caminho de uma requisição

```
reqgen (LuffyUB) ──TCP──► controlador (LuffyUB, CPU)
                              │ snapshot sob lock: CPU, fila, idade, histórico
                              │ decisão fora do lock (decisores lentos):
                              │    heurística (µs) │ llm_v2 → Ollama/R9700 │ llm_v2 → API │ paired_delay
                              ▼
                      despacho TCP ──► mist (Wi-Fi) │ fog (Ethernet) │ cloud (WAN)
telemetria UDP ◄── agentes nos sites;  clock_monitor ◄─► sites
```

O tempo ponta a ponta inclui a decisão. Assim, um decisor lento paga seu tempo duas vezes: a requisição espera e a informação envelhece.

## 4. Verificações integradas (`experiments/continuum_v2/runner.py`)

1. Inventário v2 válido para o braço físico.
2. Matriz e cada execução expandida sem injeção.
3. Nonce de sessão e recibos de cada site com hash de boot_id e machine-id, modelo de hardware, hash do código, saídas de referência e `tc`. Kernels e instalações devem ser distintos e as saídas idênticas.
4. GPU ociosa e nenhum modelo de outro projeto carregado, se houver decisor Ollama.
5. Em cada bloco, a execução LLM vem antes da execução `paired_delay` (`explicit_order`).
6. Durante cada execução, o `info` do worker vivo precisa ter o mesmo boot e machine-id do recibo.
7. A execução só ocorre com `"status": "approved"` na matriz e `--confirm`. `--dry-run` executa todas as verificações e só escreve os planos.

**Pendência operacional:** os dispositivos executam uma cópia implantada (`~/freshbind-tb`) sem `freshbind/continuum/`. A coleta de recibos falhará, de propósito, até a implantação do código desta branch. Copiar o código para os dispositivos não foi feito nesta etapa, por ser alteração de estado fora do diagnóstico autorizado.

## 5. Arquivos

| Arquivo | Função |
|---|---|
| `freshbind/continuum/roles.py` | inventário v2, separação de papéis, conversão para o runner histórico |
| `freshbind/continuum/guards.py` | injeção, `tc`, identidade, equivalência funcional |
| `freshbind/continuum/receipt_cli.py` | recibo de sessão (Python ≥ 3.6) |
| `freshbind/continuum/snapshot.py` | snapshots causais anonimizados, trajetória oculta, pontuação com atraso |
| `freshbind/continuum/strategies.py` | famílias de estratégias para replay |
| `freshbind/continuum/deciders.py` | Ollama, OpenAI, Anthropic (bloqueados) e mock |
| `freshbind/continuum/live.py` | `paired_delay` e `llm_v2` no controlador |
| `freshbind/testbed/{worker,controller,campaign,policies}.py` | mudanças mínimas e retrocompatíveis: identidade no `info`, `--policy-args` e registro das políticas novas |
| `experiments/continuum_v2/*` | runner, benchmark, análises e testes |
| `configs/continuum_v2/*` | inventário de exemplo e matrizes A/B (rascunho, `status: draft`) |
