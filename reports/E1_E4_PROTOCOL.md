# FreshBind — protocolo E1–E4

Artigo: *Context and Uncertainty-Aware Service Binding in the IoT Computing Continuum*. FreshBind é o identificador interno.

## Revisão v5 (21/12/2026, após a revisão da Aira): rascunho, condicionado à análise da E0.6b

Status: **rascunho**. Não será executado antes da análise da E0.6b e da revisão final. Matrizes: `configs/testbed/matrix.E{1P,1,2,3,4}.v5.draft.json`. Título: *Context and Uncertainty-Aware Service Binding in the IoT Computing Continuum*.

Mudanças em relação à v4:

1. **EWMA reintroduzido** como baseline da E1 (9 estratégias), com **3 réplicas independentes** na matriz principal. Cada réplica tem traços exógenos distintos (carga de fundo e requisições).
2. **Orçamento real de telemetria.** O controlador registra, por mensagem, o payload e os bytes na rede (+28 B de UDP/IPv4; o `analyze_runs.py` também reporta +38 B de framing Ethernet). Os bytes/s por execução incluem o descritor local.
   - Medição dos smokes, 3 nós a 5 s: **~142 B/s de payload sem descritor (~159 B/s em UDP/IP)** e **~305 B/s com o descritor em JSON (~322 B/s)**.
   - O formato compacto do TE-B (7 B) reduziria o acréscimo a ~4 B/s; essa implementação é recomendada antes da E1.
3. **Falhas de infraestrutura × resultados da estratégia.**
   - Contadas como infraestrutura e repetidas: conexão recusada ou reiniciada, pipe quebrado, nó inalcançável.
   - **Mantidos como resultado**: timeouts do worker, requisições sem resposta, fallbacks do decisor e **violações de deadline**.
   - Os deadlines por classe de demanda ficam em `configs/testbed/deadlines.e1.json` (baixa 130 ms, média 500 ms, alta 2.000 ms; ~2,5× o tempo isolado do nó mais lento).
4. **LLM com três conjuntos de informação** (`llm_info`):
   - `conventional`: último valor e requisições em voo;
   - `temporal`: + idade, intervalo e os últimos 3 valores;
   - `uncertainty`: + CPU reconstruída, incerteza TE-B e tempo esperado de conclusão.
5. **Saturação e taxa.** O ensaio de saturação a 10 req/s de 21/12 fica **preservado como resultado exploratório** (56% de fallbacks por timeout; fila de até 28 s). Um bloco pequeno de sensibilidade avalia 1 e 4 req/s em torno da capacidade medida do decisor (~4 decisões/s).
6. **Proveniência do LLM** registrada no `controller.json` de cada execução: digest do modelo e versão do Ollama, detalhes do modelo, opções de inferência (temperatura 0, `num_predict` 32, `think=false`, formato JSON, `keep_alive`), template do prompt e seu SHA-256, timeout e política de fallback. Por decisão, o tempo é decomposto em inferência (`prompt_eval + eval`) e fila/overhead.
7. A **regra de decisão v2** (`freshbind/decision_rule.py`, monótona) substitui a v1 nas políticas do testbed antes da E1. A troca fica pendente de aplicação no código de `policies.py`.

| Experimento | Execuções | Tempo |
|---|---:|---:|
| E1-P | 18 | 2,2 h |
| E1 (9 × 4 × 3 × 3 + controle v0) | 336 | 42 h |
| E2 | 72 | 9 h |
| E3 | 48 | 6 h |
| E4 (emulado, LLM × 3 informações × 2 modelos, referências, sensibilidade à taxa) | 107 | 13,4 h |
| **Total** | **563** | **~70 h** |

O binding adaptativo (atualização seletiva e escolha entre política leve e LLM) é proposto à parte, em `reports/ADAPTIVE_BINDING_PROPOSAL.md`.

## Revisão v4 (21/12/2026, após a E0.6a): proposta, condicionada à E0.6b

Status: **proposta**. Nada da E1–E4 foi executado, e a v4 **depende do resultado da E0.6b** (`experiments/e06b/PROPOSAL.md`). Matrizes: `configs/testbed/matrix.E{1P,1,2,3,4}.v4.draft.json`; as v1–v3 ficam como histórico.

### O que muda em relação à v3

1. **Estratégias.** O foco passa à utilidade da incerteza para o binding. Entram as políticas v1 já integradas e testadas no testbed (`freshbind/testbed/policies.py`):
   - `unc_te_a`: incerteza pelas mensagens, sem payload;
   - `unc_te_b`: incerteza pelo descritor local de 7 bytes;
   - `cpu_gb`: reconstrução de estado;
   - `cpu_unc_te_b`: reconstrução de estado com incerteza, a melhor na simulação exploratória;
   - `unc_age`: incerteza só pela idade, substituindo o `aoi_aware`.

   Todas minimizam o **tempo esperado de conclusão** E[c(U)], com U ~ Laplace(centro, r̂). O GB A3 v0 fica como **controle negativo pareado** (falhou na E0.5 e piorou as decisões na simulação).
2. **Descritor local** (`local_descriptor: true`): o agente transmite D(τ) em 60/120 s e estatísticas de 60 s. São 185–211 B em JSON no testbed; a forma compacta da curva TE-B tem 7 B.
3. **E4 com decisor LLM real** (`freshbind/testbed/llm_decider.py`, Ollama). O custo de decisão é registrado à parte da execução do serviço: tempo de parede, inferência pura (`prompt_eval + eval`) e fila. Smoke de 21/12, com 15 decisões a quente por modelo:

   | Decisor | Onde | Decisão a quente (p50) | Válidas | Igual a `cpu_unc_te_b` |
   |---|---|---:|---:|---:|
   | qwen2.5 1.5B | GPU do LuffyUB | 91 ms | 15/15 | 0/15 |
   | qwen3.6 35B (`think=false`) | GPU do LuffyUB | 253 ms | 10/10 | 10/10 |
   | qwen2.5 1.5B | CPU do Jetson (5 W) | **74,6 s** (frio > 120 s) | 14/15 | 1/15 |

   Um decisor LLM no nó Fog é inviável para intervalos ≤ 30 s. Fica como dado para a discussão, não como braço experimental.
   - O modelo de raciocínio exige `think=false`. Sem isso, devolveu resposta vazia em 11/11 chamadas (registro preservado).
   - No smoke integrado, a 10 req/s, **o decisor de 35B saturou** (~4 decisões/s; fila de até 28 s; 56% de fallbacks por timeout). A E4-LLM fica fixada em **2 req/s**, abaixo da vazão do decisor, com um bloco de referência pareado na mesma taxa.
   - O fator `llm_info` (somente último valor × estimativas de incerteza e de estado) mede se a informação de incerteza melhora a decisão do LLM.
4. **E2/E3** usam o subconjunto {LV, `unc_te_b`, `cpu_gb`, `cpu_unc_te_b`, Oracle}.

### Matriz v4

| Experimento | Desenho | Execuções | Tempo |
|---|---|---:|---:|
| E1-P piloto | 8 estratégias × {5, 30 s}, 1 réplica, só operacional | 16 | 2 h |
| **E1** | {RR, LV, `unc_age`, `unc_te_a`, `unc_te_b`, `cpu_gb`, `cpu_unc_te_b`, Oracle} × {1, 5, 15, 30 s} × {periódico, rajadas, aleatório} × 3 réplicas | 288 | |
| E1 controle v0 | GB A3 v0 × {5, 30 s} × 3 perfis × 2 réplicas, pareado | 12 | 37,5 h |
| E2 | 5 estratégias × {I 20%, I 75%, demanda média, demanda alta} × 3 | 60 | 7,5 h |
| E3 | 5 estratégias × {perda 10%, 30%; atraso 50, 200 ms} × 2 | 40 | 5 h |
| E4 | atraso emulado: {LV, `unc_te_b`, `cpu_unc_te_b`} × {0,1; 1; 5; 15 s} × compensação × 3; LLM: 2 modelos × `llm_info` × 3 a 2 req/s; referência {LV, `cpu_unc_te_b`} × 3 | 90 | 11,2 h |
| **Total** | | **490** | **~61 h** |

**Variante reduzida (~30 h).** E1 com {LV, `unc_te_b`, `cpu_gb`, `cpu_unc_te_b`, Oracle} × 4 × 3 × 2 réplicas (120 execuções) e E4 só com LLM e referência (18 execuções).

### Hipóteses da E1 (se a E0.6b aprovar P1)

- **H1.** `unc_te_b` reduz o p95 do tempo de resposta frente ao LV nos intervalos ≥ 5 s.
- **H2.** `cpu_unc_te_b` reduz o p95 frente ao `cpu_gb`, ou seja, a incerteza agrega valor além da reconstrução de estado.
- **H3.** `unc_te_b` a 15 s é não inferior ao LV a 5 s (margem de 5%), com 1/3 do orçamento de monitoramento.

Holm sobre {H1, H2, H3}. A análise segue a seção 5 (blocos pareados com os mesmos traços exógenos e bootstrap sobre blocos).

### Pré-condições pendentes

1. **Relógios:** offsets atuais de −1,9 ms (ROS) e −2,1 ms (Jetson) frente ao LuffyUB, dentro do limite de descarte de 5 ms mas acima da meta de 1 ms. É preciso apontar o NTP dos nós para o LuffyUB (sudo, a cargo do pesquisador).
2. **ROS:** desligamentos abruptos recorrentes (boots de 11, 14 e 20/12), com recuperação ext4 limpa. Verificar a alimentação e manter o ROS sob observação durante as campanhas.
3. **E0.6b aprovada e executada**, com as regras de decisão aplicadas.
4. Aprovação científica desta matriz, ou da variante reduzida.

---

## Revisão v3 (07/12/2026, após a calibração física e a E0.5): matriz proposta para aprovação

Status: **proposta**. Nenhuma execução da E1–E4 foi iniciada. Matrizes: `configs/testbed/matrix.E{1P,1,2,3,4}.v3.draft.json`. As v1/v2 ficam preservadas como histórico.

### O que mudou e por quê

1. **E0.5 negativa.** FreshBind-ML v0 e FreshBind-Stat v0 falharam no critério pré-registrado (ΔMAE +2,35 e +2,26 pp frente ao Age-only, 0/9 blocos; ver `reports/E05_RESULTS.md`). Pela regra fixada na seção 2, a E1 segue com as políticas estatísticas que se sustentam: **Round Robin, Last Value, EWMA, AoI-Aware (risco só pela idade) e Oracle**. Os dois FreshBind v0 ficam só num **bloco secundário pareado** (mesmos traços exógenos das réplicas 0–1, intervalos de 5 e 30 s, 3 perfis), que mede o efeito de um modelo de risco mal especificado sobre o binding. Esse resultado negativo também é publicável.
2. **Heterogeneidade real.** Pela calibração física, um núcleo do LuffyUB é ~16× o Pi e ~50× o Jetson. Com o custo adimensional, todas as estratégias sensíveis à carga mandaram 100% das requisições à nuvem no smoke físico, e o binding ficou trivial. Mudanças na topologia e no custo:
   - **Cloud = 1 núcleo do LuffyUB com RTT de WAN emulado de 80 ms** no caminho da aplicação e +40 ms na telemetria (`configs/testbed/inventory.e1.example.json`);
   - **custo = tempo de conclusão esperado**: `rtt_ms + pontos × µs/ponto ÷ (1 − û)`, com µs/ponto da calibração (ROS 12,55; Jetson 39,1; LuffyUB 0,79) e RTT medido (2,7; 6,1; 80,2 ms);
   - **demanda central "baixa"** (1.300 pontos: 16 ms no ROS, 51 ms no Jetson, 1 ms + 80 ms na nuvem). É nessa região que a escolha entre borda e nuvem depende de conhecer bem a carga da borda.
3. **Taxas** (substituem o placeholder `RHO_0.6`): λ = 0,6 × capacidade residual da borda (ROS + Jetson) = 0,6 × Σ núcleos·(1 − I)/tempo de serviço.

   | Carga de fundo I | baixa | média | alta |
   |---|---:|---:|---:|
   | 20% | 136,6 req/s | 34,8 | 8,9 |
   | **50% (centro)** | **85,3** | 21,8 | 5,5 |
   | 75% | 42,7 | 10,9 | 2,8 |

4. **Carga de fundo** com os geradores validados da E0.5 (`load_generator: e05`; média dentro de ±5 pp em 143/144 execuções físicas). O Jetson tem viés de +4 pp a 20%, que será registrado por execução pelo ground truth.
5. **Duração**: aquecimento de 60 s, **medição de 300 s** (pelo menos 10 atualizações de telemetria a 30 s; ~25 mil requisições no centro) e resfriamento de 30 s. São ~7,5 min por execução com a preparação.
6. **Orçamento de monitoramento** (payload medido de 205–280 B + ~28 B de cabeçalhos): ~250, 50, 17 e 8 B/s por nó nos intervalos de 1, 5, 15 e 30 s. Os contrastes de mesmo orçamento são derivados da E1, por exemplo AoI-Aware a 15 s (17 B/s) contra Last Value a 5 s (50 B/s). O agente custa 0,3% (ROS), 0,7–3% (Jetson) e 0,1% (LuffyUB) de um núcleo.

### Matriz v3

| Experimento | Desenho | Execuções | Tempo |
|---|---|---:|---:|
| E1-P piloto | 5 estratégias × {5, 30 s}, 1 réplica. Só verificações operacionais: o controlador sustenta 85 req/s, 0 falhas, offset de relógio | 10 | 1,2 h |
| **E1** | 5 estratégias × {1, 5, 15, 30 s} × {periódico, rajadas, aleatório} × 3 réplicas | 180 | |
| E1 sanidade | 5 × 4 intervalos, perfil estável, 1 réplica | 20 | |
| E1 FreshBind v0 | {Stat v0, ML v0} × {5, 30 s} × 3 perfis × 2 réplicas, pareado | 24 | 28 h (E1) |
| E2 | {LV, EWMA, AoI, Oracle} × {I 20%, I 75%, demanda média, demanda alta} × 3, a 15 s e perfil aleatório | 48 | 6 h |
| E3 | {LV, EWMA, AoI, Oracle} × {perda 10%, 30%; atraso 50, 200 ms; (30%, 200 ms)} × 2 | 40 | 5 h |
| E4 | LV e EWMA × {0,1; 1; 5; 15 s} × 3, mais AoI × 4 atrasos × compensação {não, sim} × 3 | 48 | 6 h |
| **Total E1–E4** | | **360** | **~45 h** |

Se o calendário exigir, a E1 pode cair para 2 réplicas (120 + 20 + 24 = 164 execuções, ~20 h). Isso reduz os blocos pareados de 36 para 24 por contraste.

### Hipóteses revistas (E1)

- **H1**: AoI-Aware reduz o p95 do tempo de resposta frente ao Last Value nos intervalos ≥ 5 s.
- **H2**: a diferença cresce com o intervalo.
- **H3**: AoI-Aware a 15 s é não inferior (margem de 5% no p95) ao Last Value a 5 s, com 1/3 do orçamento de monitoramento.
- **Secundário**: efeito dos FreshBind v0 (modelos mal especificados) frente ao AoI-Aware nos blocos pareados.

Análise, unidade experimental, blocos, aleatorização, endpoints e critérios de descarte seguem a seção 5. Holm vale sobre {H1, H3}.

### Pré-condições antes do piloto (a cargo do pesquisador)

1. **Relógios**: apontar o timesyncd/chrony do ROS e do Jetson para o LuffyUB. Os offsets medidos (+5,1 e +2,0 ms) estão acima da meta de 1 ms, e o ROS está acima do limite de descarte de 5 ms.
2. **Publicação**: cadastrar no GitHub uma chave SSH do LuffyUB, ou indicar outra forma de autenticação.
3. **Decisão científica** sobre um FreshBind-ML v1 (treino em E0.2 + E0.5 com features invariantes ao nível). Exigiria uma nova campanha confirmatória (E0.6) **antes** de entrar na E1, e não está incluído nesta matriz.
4. Aprovar a matriz v3 (ou a variante com 2 réplicas).

---

# Histórico: proposta v1 (antes da calibração e da E0.5)

## 1. O que a E0.4 muda no desenho

- Na E0.2, o histórico em janela temporal não acrescentou ganho material à previsão do erro (A4–A6 vs A3: |ΔMAE| ≤ 0,08 pp). O candidato congelado usa **idade + última CPU** (`freshbind-ml-gb-a3`). O histórico por contagem de mensagens (A7) e o FreshBind-Stat (lookup com volatilidade das mensagens) foram mantidos como hipóteses a testar em dados novos.
- O ganho sobre Age-only se concentra no perfil estável, em que a última CPU identifica o nível do perfil sintético. **Por isso, a generalização a dinâmicas e níveis novos é a primeira coisa a confirmar (E0.5)**, antes de atribuir ganhos de binding à previsão.

### Relação com `RESEARCH_PROTOCOL.md` v0.1

A numeração E1–E4 abaixo segue a instrução de 07/12/2026 e substitui a do v0.1 (lá: E1 degradação, E2 modelos, E3 comparação, E4 orçamento). Correspondência:

| v0.1 | Esta proposta |
|---|---|
| E2 (modelos de risco) | E0.3/E0.4 + E0.5 |
| E1 + E3 | E1 |
| E4 (orçamento de monitoramento) | eixo "intervalo" da E1, com bytes de telemetria por segundo como endpoint secundário |

**H2 do v0.1** ("a dinâmica histórica tem valor preditivo incremental") **não foi sustentada** pela E0.4 nos dados E0.2. Ela segue aberta para a E0.5 apenas na forma de A7/FreshBind-Stat, com histórico por mensagens.

## 2. E0.5 — confirmação da previsão em campanhas físicas novas (pré-requisito)

Objetivo: avaliar os modelos **congelados** (`models/freshbind-v0`, sem reajuste) em traços novos.

- Nós: Raspberry Pi 4 (Mist), Jetson Nano (Fog) e LuffyUB (Cloud), com o coletor de ground truth a 4 Hz transmitindo para o desktop.
- Dinâmicas novas, diferentes das do treino:
  - periódico com períodos de 20 s e 120 s;
  - rajadas com taxa e duração diferentes;
  - níveis estáveis de 30% e 70% (o treino usou 50%);
  - passeio aleatório com outra variância;
  - a carga da própria aplicação `agri_ts`.
- Intensidades de 20%, 50% e 75%. Seeds novas, registradas antes da coleta.
- Endpoints pré-especificados:
  - MAE e RMSE por campanha de `freshbind-ml-gb-a3`, `freshbind-stat`, `reference-stat-age` e Age-only;
  - diferenças pareadas por campanha;
  - calibração por faixa.
  Critério: o modelo é considerado útil se reduzir o MAE frente ao `reference-stat-age` em pelo menos 2 pp (média das campanhas) e em ≥ 80% das campanhas. Caso contrário, E1 segue apenas com as políticas estatísticas, e o resultado negativo é reportado.

## 3. Fatores e níveis candidatos

| Fator | Níveis | Uso |
|---|---|---|
| Estratégia | Round Robin, Last Value, EWMA (α=0,3), AoI-Aware, FreshBind-Stat, FreshBind-ML, Oracle (privilegiado) | E1 completo; subconjuntos em E2–E4 |
| Intervalo de monitoramento | 1, 5, 15, 30 s | E1; 15 s em E2; 5 s em E3/E4 |
| Perfil de carga de fundo | estável, periódico, rajadas, aleatório | E1; aleatório em E2; rajadas em E3/E4 |
| Intensidade da carga de fundo | 20, 50, 75% | 50% fixo; E2 varia |
| Demanda da aplicação | baixa, média, alta (*) | média fixa; E2 varia |
| Perda de telemetria | 0, 10, 30% | E3 |
| Atraso adicional de comunicação | 0, 50, 200 ms | E3 |
| Atraso adicional de decisão | 0; 0,1; 1; 5; 15 s | E4 (0 compartilhado com E1) |
| Compensação do atraso decisório | não/sim | E4 |

(*) As demandas serão definidas após a calibração nos nós reais: tempos de serviço isolados no nó mais lento de cerca de 50, 200 e 800 ms (`agri_ts` com `points`/`window` ajustados). A taxa de chegada (Poisson) será ρ = 0,6 da capacidade agregada residual estimada na calibração, com a mesma taxa para todas as estratégias de um bloco.

Fixos em todas as execuções:

- aquecimento de 60 s, medição de 240 s e resfriamento de 30 s;
- contabilização das requisições em voo do próprio controlador com peso 1 (`inflight_weight=1`) em todas as estratégias, exceto Round Robin. O smoke test mostrou *herding* forte sem ela;
- λ=1 nas estratégias com risco;
- fases de envio da telemetria escalonadas entre os nós;
- amostragem local a 4 Hz e K=3 mensagens de histórico.

## 4. Matriz principal e experimentos complementares

| Experimento | Desenho | Execuções | Tempo estimado |
|---|---|---:|---:|
| **E1** idade da telemetria | 7 estratégias × 4 intervalos × 4 perfis × 3 réplicas | 336 | ~35 h |
| E2 carga e demanda | 5 estratégias × {20, 50, 75%} + 5 × {baixa, alta} × 3 réplicas, um fator por vez em torno do centro | 75 | ~8 h |
| E3 perda e atraso | 6 estratégias × {perda 10%, perda 30%, atraso 50 ms, atraso 200 ms, (30%, 200 ms)} × 2 réplicas | 60 | ~6 h |
| E4 atraso decisório | 4 estratégias × {0,1; 1; 5; 15 s} × compensação {não, sim} × 3 réplicas | 96 | ~10 h |

O cruzamento completo dos fatores daria mais de 10⁵ combinações. A proposta compartilha o ponto central (5 s, rajadas, 50%, média, sem perda nem atraso) entre E1 e E2–E4, e os experimentos complementares variam um fator por vez em torno dele. As réplicas de E3 podem subir para 3 se a variância entre réplicas de E1 exigir.

**Idade efetiva**: o controlador registra, por decisão:

- `age_at_decision_start = t_decision_start − sample_ts`;
- `age_at_application = t_decision_end − sample_ts`, que inclui o tempo de processamento do decisor e o atraso decisório emulado.

O modelo nunca recebe informação posterior ao instante da decisão. Com compensação, ele recebe a idade **prevista** para o instante de aplicação (idade atual + atraso decisório esperado), o que só usa informação conhecida antes de decidir. Isso exige relógios sincronizados (chrony). A qualidade da sincronização é medida em cada sessão (`calibrate.py net`), com meta de |offset| < 1 ms frente ao menor intervalo de 1 s.

## 5. Unidade experimental, aleatorização e análise

- **Unidade**: a execução. Requisições dentro de uma execução são correlacionadas e não contam como repetições.
- **Bloco**: (réplica, perfil, intervalo, …). Dentro de um bloco, todas as estratégias usam **os mesmos traços exógenos**: carga de fundo com seed por réplica e nó, e traço de requisições com seed por réplica.
- **Ordem**: permutação aleatória com semente registrada (`order.json`), sobre todas as execuções do experimento. Uma execução por vez, sem processos concorrentes nos nós.
- **Endpoint primário**: p95 do tempo de resposta no controlador. Secundários:
  - tempo médio de resposta;
  - fração acima do SLO (2× a mediana isolada do nó mais rápido);
  - excesso de custo frente ao melhor nó segundo o ground truth independente (`analyze_runs.py`);
  - vazão.
- **Hipóteses principais** (E1):
  - H1: FreshBind-ML e FreshBind-Stat reduzem o p95 frente ao Last Value para intervalos ≥ 5 s;
  - H2: o ganho cresce com o intervalo;
  - H3: FreshBind-Stat é não inferior ao FreshBind-ML (margem de 5% no p95).
  O Oracle é referência de limite, não competidor.
- **Análise**: diferenças pareadas por bloco (log da razão de p95), com IC por bootstrap sobre blocos e teste de Wilcoxon pareado por contraste pré-especificado. Correção de Holm sobre a família {H1-ML, H1-Stat, H3}. Os modelos mistos (bloco como efeito aleatório) são análise de sensibilidade. Todos os resultados serão reportados, inclusive os negativos.
- **Critérios de descarte** (pré-especificados): execução com falha de componente, ok_rate < 99%, throttling ativo (Pi `get_throttled ≠ 0x0`) ou |offset de relógio| > 5 ms. A execução é repetida com a mesma configuração e seed, e a original fica preservada em `_incomplete/` ou `failures.jsonl`.

## 6. Riscos e decisões pendentes para revisão

1. **Inventário real**: endereço e acesso do Jetson Nano; estado do SD do ROS (ver `reports/OPERATIONAL_BLOCKERS.md`).
2. **Calibração nos nós**: demandas, ρ e pesos de velocidade (`speed`) por nó.
3. **Generalização (E0.5)**: se falhar, FreshBind-ML sai da matriz principal.
4. **Tempo total** de ~59 h de máquina. Reduzir E1 a 2 réplicas (224 execuções, ~23 h) se o calendário exigir.
5. **Escopo de risco**: a E0.4 avalia apenas o risco de CPU. Memória, rede e fila da aplicação não estão no modelo; a fila é parcialmente coberta pela contabilização em voo.
