# Binding adaptativo sensível ao contexto e à incerteza: proposta (não aprovada)

Artigo: *Context and Uncertainty-Aware Service Binding in the IoT Computing Continuum*.

Status: **proposta para revisão científica.** Nenhuma campanha foi iniciada, e a proposta não interfere na E0.6b (coleta em andamento, protocolo próprio) nem altera experimentos anteriores. Depende do resultado da E0.6b: se P1 reprovar, a componente "incerteza" sai do mecanismo, e o restante (atualização seletiva, LLM) continua testável.

## 1. Pergunta e tese

Quando vale a pena **decidir já** com uma política leve, **pagar por informação nova** (atualização seletiva da telemetria) ou **delegar a decisão a um LLM contextual**, considerando a incerteza da telemetria, os requisitos temporais da requisição, o custo da informação, o custo de inferência do LLM e o envelhecimento do estado durante a decisão?

A tese é que **nenhum mecanismo fixo domina**, e que uma seleção explícita, baseada em valor esperado da informação e em folga temporal, reduz o regret e as violações de deadline com menos overhead. **Não se assume que o LLM seja superior.** O LLM é tratado como uma ação cara, cuja vantagem precisa ser demonstrada contra regras determinísticas que recebem a mesma informação.

### Evidência exploratória que motiva a proposta

São dados de desenvolvimento, não evidência confirmatória (`analysis/adaptive/feasibility_voi_probe*.json`). Na simulação offline com traços físicos da E0.5 (3 nós, T = 30 s, tempo isolado de 16 ms), o tempo médio de conclusão foi:

- Last Value: 41,2 ms;
- incerteza imediata (TE-B): 35,6 ms;
- monitoramento sob demanda com sonda de 5 ms: 28,5 ms, mas **43,5 ms** com sonda de 20 ms;
- atualização seletiva por valor da informação: 29,8 ms sondando 35% das decisões (sonda de 5 ms), e **33,0 ms** sondando 11% (sonda de 20 ms).

O mecanismo ótimo muda com o custo da informação, o que justifica a adaptação. A hipótese de que a sonda devolve o valor exato é otimista, e o testbed vai medir o caso real.

Smoke dos decisores LLM (21/12):

| Modelo | Onde | Tempo por decisão |
|---|---|---:|
| qwen2.5 1,5B | GPU do LuffyUB | 91 ms |
| qwen3.6 35B | GPU do LuffyUB | 253 ms |
| qwen2.5 1,5B | Jetson | 74,6 s |

A 10 req/s, o decisor de 35B saturou (56% de fallbacks).

## 2. Mecanismo proposto

```text
inputs per request q: demand w_q (calibrated work), deadline D_q, arrival t0
state per node i:   last value x_i, age a_i, interval T_i, local descriptor (D(tau) curve),
                    reconstructed state c_i (CPU-GB), uncertainty r_i(a) (TE-B), calibrated
                    us_per_point_i, rtt_i, in-flight n_i
measured online:    probe RTT p_i (EWMA of probe latencies), LLM latency L (p95 of recent
                    wall time incl. queue), LLM throughput budget B_llm (calls/s), probe budget B_probe (B/s)

function BIND(q):
    t = now()
    # 1. light decision (microseconds), state aged to the application instant
    for i in nodes:
        mu_i  <- c_i adjusted by in-flight load
        s_i   <- r_i(a_i + d_light)                       # uncertainty at the application instant
        J_i   <- rtt_i + w_q * E[cost(mu_i + s_i Z)]      # decision rule v2 (monotone)
    (b1, b2) <- two lowest J
    slack   <- D_q - (t - t0) - J_b1                      # time left if we commit to b1 now
    gap     <- J_b2 - J_b1

    # 2. value of information of a selective refresh of the top-2 candidates
    VoI_probe <- w_q * (min(E c_b1, E c_b2) - E[min(c_b1, c_b2)])        # Laplace beliefs, closed grid
    cost_probe <- max(p_b1, p_b2) + lambda_bytes * probe_bytes
    if VoI_probe > g * cost_probe and slack > max(p_b1, p_b2) and probe_budget_ok():
        refresh(b1, b2) in parallel (monitoring channel)
        recompute J for b1, b2 with fresh values (r = small measurement noise)
        return argmin J                                   # mode = REFRESH

    # 3. contextual LLM, only when it can matter and the deadline allows it
    ambiguous   <- gap < kappa * w_q * (s_b1 + s_b2) / 100          # beliefs overlap
    has_context <- request carries information outside the rule
                   (e.g. semantic class, co-location / data-locality hint, energy policy)
    if (ambiguous or has_context) and slack > L_p95 + margin and llm_budget_ok():
        ask LLM with context set S (conventional | temporal | temporal+uncertainty | +app context)
        if valid answer within timeout and chosen node is still feasible:
            return LLM choice                             # mode = LLM
        else: record fallback                             # never wait past the deadline

    return b1                                             # mode = IMMEDIATE
```

- **Parâmetros** (g, kappa, margin, lambda_bytes): fixados por calibração offline em dados de desenvolvimento, e congelados antes da validação. Não há ajuste nos dados confirmatórios.
- **Envelhecimento durante a decisão**: r_i é avaliado na idade de aplicação (idade + latência do modo escolhido), e o modo LLM usa a idade acrescida de L.
- **Controle de saturação**: os orçamentos de chamadas ao LLM e de bytes de sonda são *token buckets*. Quando estão esgotados, o mecanismo cai para o modo imediato, em vez de enfileirar. É a lição do ensaio de saturação.

### Implementação necessária no testbed (ainda não feita)

1. **Canal de sonda**: o agente atende `PROBE` no canal de monitoramento (TCP ou UDP com id) e devolve a amostra mais recente e o descritor. O controlador mede o RTT da sonda.
2. **Política `adaptive`** com os três modos, contadores por modo e token buckets.
3. **Política `on_demand`**: sonda todos os nós em toda requisição (referência de monitoramento sob demanda) e `selective_refresh` (o mecanismo sem LLM).
4. **`llm_equivalent_rule`**: regra determinística que recebe exatamente o conjunto de informação dado ao LLM. Para "conventional", a escolha é o mínimo de c(último valor); para "temporal", último valor mais idade; para "temporal+uncertainty", é a regra v2.
5. **Contexto de aplicação** opcional na requisição, como classe semântica ou dica de localidade dos dados, que só o LLM ou uma regra que o declare podem usar.

## 3. Hipóteses

- **H1 (predição).** `cpu_gb` reduz o regret frente ao `last_value` com o mesmo orçamento de monitoramento.
- **H2 (incerteza).** `cpu_unc_te_b` reduz o regret ou as violações de deadline frente ao `cpu_gb`, condicionada à E0.6b.
- **H3 (atualização seletiva).** `selective_refresh` reduz o p95 e as violações de deadline frente ao imediato, e **com o mesmo orçamento de comunicação** supera o monitoramento periódico mais frequente e o `on_demand`.
- **H4 (adaptação).** `adaptive` atinge regret e violações de deadline menores ou iguais aos do melhor mecanismo fixo em cada condição (dominância de Pareto em latência × bytes × chamadas ao LLM), sem conhecer a condição.
- **H5 (LLM).**
  - **H5a:** sem contexto de aplicação, o LLM **não supera** a regra determinística equivalente.
  - **H5b:** com contexto de aplicação relevante, o LLM só supera a regra equivalente se a regra não codificar esse contexto.
  - **H5c:** uma regra determinística que codifica o mesmo contexto reproduz o ganho do LLM.

  As três vêm formuladas para que um resultado nulo seja informativo.
- **H6 (saturação).** Sob taxa acima da vazão do decisor, o `adaptive` com orçamento mantém as violações de deadline próximas às do modo imediato, enquanto o `llm_always` degrada.

## 4. Comparações e ablações

| Arma | Predição | Incerteza | Atualização | LLM | Seleção adaptativa | Isola |
|---|:-:|:-:|:-:|:-:|:-:|---|
| `round_robin`, `last_value`, `ewma` | – | – | periódica | – | – | baselines |
| `cpu_gb` | ✓ | – | periódica | – | – | predição |
| `unc_te_b` | – | ✓ | periódica | – | – | incerteza |
| `cpu_unc_te_b` | ✓ | ✓ | periódica | – | – | incerteza além da predição |
| `on_demand` | – | – | sempre | – | – | referência de monitoramento sob demanda |
| `selective_refresh` | ✓ | ✓ | por VoI | – | – | atualização seletiva |
| `llm_always` (× 3 conjuntos de informação) | conforme o conjunto | conforme o conjunto | periódica | sempre | – | valor do LLM |
| `llm_equivalent_rule` (× 3) | idem | idem | periódica | – | – | LLM contra regra equivalente |
| `adaptive_no_llm` | ✓ | ✓ | por VoI | – | ✓ | seleção sem LLM |
| `adaptive` | ✓ | ✓ | por VoI | por gatilho | ✓ | mecanismo completo |
| `adaptive_llm_shuffled` | ✓ | ✓ | por VoI | contexto embaralhado | ✓ | controle placebo do contexto |
| `oracle` | — | — | — | — | — | limite superior |

**Orçamento de comunicação equivalente.** Para cada arma com sondas, mede-se o total de bytes/s (telemetria periódica + sondas, com cabeçalhos). O mesmo orçamento é dado a um monitoramento periódico de intervalo T* mais curto, com T* escolhido para igualar os bytes. Os contrastes de H3 e H4 são feitos contra esse T*, além do T nominal.

## 5. Fatores e níveis

| Fator | Níveis |
|---|---|
| Arma | as 12 acima, com subconjuntos por bloco |
| Intervalo periódico | 5 s, 30 s |
| Custo da sonda | nativo (~3–6 ms na LAN) e +20 ms emulado |
| Deadline | apertado (1,5× o tempo isolado no nó mais rápido da borda + RTT) e folgado (5×), em mistura por requisição |
| Taxa de chegada | ρ = 0,3; ρ = 0,6; saturação do decisor (10 req/s nas armas com LLM) |
| Dinâmica de fundo | rajadas, troca de regime (geradores da E0.6b) |
| Contexto de aplicação | ausente; presente (uma fração das requisições com dica de localidade que altera o nó ótimo, conhecida pelo LLM e pela regra que a declara) |
| Modelo LLM | qwen3.6:35b (principal), qwen2.5:1.5b (sensibilidade) |

## 6. Métricas

- Latência fim a fim (p50, p95, p99) e violações de deadline.
- Regret decisional pelo ground truth independente.
- Overhead de monitoramento (bytes/s reais, com cabeçalhos) e número de sondas por requisição.
- Chamadas ao LLM, com tempo de decisão decomposto em inferência e fila, taxa de fallback e custo de decisão (ms e núcleo × s).
- Distribuição dos modos do `adaptive`.
- Desempenho sob saturação.
- Taxonomia de falhas: infraestrutura × resultado da estratégia, como na v5.

## 7. Desenho e tempo estimado

Execuções de 300 s de medição (~7,5 min com aquecimento e preparação), 3 réplicas com traços exógenos distintos e blocos pareados.

| Bloco | Desenho | Execuções | Tempo |
|---|---|---:|---:|
| **A. Offline** (sem testbed) | VoI e gatilhos em traços físicos da E0.6b; **replay offline do LLM** em ~2.000 estados gravados × 3 conjuntos × 2 modelos, contra regras equivalentes (H5 sem confundimento de fila) | — | ~2 h de GPU |
| B. Núcleo | {LV, `ewma`, `cpu_unc_te_b`, `on_demand`, `selective_refresh`, `adaptive_no_llm`, `adaptive`, Oracle} × T{5, 30} × sonda{nativa, +20 ms} × dinâmica{rajadas, regime} × 3 réplicas | 192 | 24 h |
| C. LLM contra regra | {`llm_always`, `llm_equivalent_rule`} × 3 conjuntos de informação × contexto{ausente, presente} × 3 réplicas, a 2 req/s, mais `adaptive_llm_shuffled` × contexto × 3 | 42 | 5,3 h |
| D. Saturação | {`llm_always`, `adaptive`, `adaptive_no_llm`} × {2, 10 req/s} × 3 réplicas | 18 | 2,3 h |
| E. Orçamento equivalente | LV periódico a T* (calibrado pelos bytes do bloco B) × 2 condições × 3 réplicas | 12 | 1,5 h |
| **Total no testbed** | | **264** | **~33 h** |

**Variante mínima (~16 h):** B com uma única dinâmica (rajadas), mais C e D completos.

## 8. Análise

- A unidade é a execução. Os contrastes são pareados por bloco (mesmos traços exógenos), com IC por bootstrap sobre blocos e Holm sobre a família {H1…H6}.
- H5a é testada como **equivalência**: |Δ p95| < 5% entre `llm_always` e `llm_equivalent_rule`, com IC dentro da margem.
- O "ganho do LLM" só é atribuído à interpretação contextual se ele superar a regra equivalente **e** o placebo de contexto embaralhado.
- A dominância de Pareto (H4) é avaliada pelo indicador de hipervolume por condição.

## 9. Riscos

- **Sondas** competem com o tráfego da aplicação e o perturbam. Por isso o custo da sonda é fator do desenho, e os bytes são medidos.
- **Gatilhos** calibrados em dados de desenvolvimento podem não transferir. Por isso são congelados e validados no bloco B.
- **Proveniência do LLM** (versões, quantização): registrada por execução, conforme a v5.
- **Regras equivalentes** podem herdar a informação de incerteza da E0.6b. Se a E0.6b reprovar P1, os conjuntos de informação com incerteza passam a controle.
