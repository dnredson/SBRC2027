# E1 — Replay exploratório de decisões antecipadas (protocolo registrado)

**Status:** registrado em 22/12/2026 (commit `f150050`), antes de qualquer execução de avaliação com LLM. Executado; resultados em `CONTINUUM_V2_E1_RESULTS.md`, com o desvio documentado lá.
**Natureza:** exploratório (não confirmatório). Não substitui a matriz B; seus resultados servirão para revisá-la.
**Código congelado:** `experiments/continuum_v2/e1_sim.py` e `experiments/continuum_v2/e1_analyze.py`, cujos SHA-256 ficam
registrados no commit deste protocolo e em `meta.json` da sessão. A sessão de avaliação é `E1-S20261222`.

## 1. Pergunta

Quando a decisão de um LLM é tirada do caminho crítico (antecipada e reutilizada), o benefício de qualidade
supera o custo da obsolescência? Ou seja, a antecipação contextual contorna o limite d\* ≤ R_h que vale para
decisores bloqueantes (ver `CONTINUUM_V2_DSTAR_THEORY.md`)?

Há dois efeitos a separar:
- **efeito da antecipação:** remove a latência de decisão do caminho crítico, mas introduz obsolescência;
- **efeito da qualidade do decisor:** compara LLM, heurística e Oracle **com o mesmo cronograma de atualização**.

## 2. Mundo simulado (causal, em malha fechada)

- **Instâncias:** três sítios FIFO de um slot (mist, fog, cloud) com os perfis de `snapshot.SITE_PROFILES`, classe *medium*
  e prazo de 500 ms. Objetivo: J = e2e + 1·max(0, e2e − 500).
- **Tráfego de fundo exógeno, pré-gerado por semente:**
  - regimes calmo/intenso com permanência média de 20 s / 8 s;
  - taxas por sítio: mist 2,5/8,5, fog 0,8/2,8 e cloud 15/75 jobs/s;
  - tamanho exponencial com média igual ao serviço ocioso, multiplicado pelo fator de CPU;
  - CPU segue um processo de Ornstein-Uhlenbeck (média 35 % no regime calmo e 75 % no intenso, desvio 8, τ 5 s).
- **Requisições próprias:** Poisson a 1 req/s durante 300 s, após 30 s de aquecimento. Tamanho = serviço ocioso × fator de CPU
  × lognormal(0; 0,10). As requisições **entram nas filas**, logo as decisões alteram o estado futuro.
- **Telemetria:** um relatório por sítio a cada 1 s, com fase aleatória, perda de 5 % e atraso de entrega de 2 ms.
  - Cada relatório leva a CPU com ruído N(0, 2) e a fila exata (equivalente à telemetria D1 validada no Pi e no Jetson).
  - O controlador guarda os últimos 8 relatórios. O snapshot tem o formato de `snapshot.py`, sem o campo `hidden`.
- **Oracle:** contrafactual exato. Como a fila é FIFO e os tamanhos são fixados na chegada, a conclusão de uma requisição
  despachada é calculada exatamente a partir do estado presente e das chegadas exógenas que a precedem. O teste
  `test_oracle_exact_pointwise` verifica isso. O Oracle não conhece decisões futuras do próprio controlador; essas
  decisões nunca precedem a requisição no mesmo sítio.
- **Sementes:** treino 101; avaliação 201, 202 e 203.
- **RTT da nuvem:** 90 ms no treino; 60, 90 e 120 ms na avaliação.
  - **Declaração:** esses RTTs foram escolhidos depois de uma calibração feita **apenas na semente de treino**.
  - Com 60 ms, o Oracle escolhe a nuvem em 92 % dos casos e R ≈ 3,6 ms: decisão quase trivial.
  - Com 90 ms, as escolhas ficam em 59 % mist e 41 % cloud. Por isso o treino usa 90 ms.
  - Nenhum resultado de avaliação nem de LLM foi visto antes desta escolha.

## 3. Políticas

| Política | Descrição |
|---|---|
| `H_imm` | Melhor heurística imediata. Escolhida **na semente de treino** entre as 7 heurísticas de `strategies.py` (resultado: `ewma`, em `configs/continuum_v2/e1_train.json`). Latência zero. |
| `O_inst` | Oracle instantâneo. |
| `LLM_sync` | LLM por requisição, bloqueante, com um servidor de LLM em fila FIFO. Usa o snapshot do instante em que a decisão começa. |
| `O_sync_lat` | Oracle aplicado nos **mesmos instantes de despacho** de `LLM_sync`. Isola o custo da latência do custo da qualidade. |
| `A_LLM_ttl` | LLM antecipado com validade fixa: atualiza a cada 1,0 s; a decisão vale até 2,0 s após seu contexto. |
| `A_LLM_ctx` | LLM antecipado com invalidação por contexto. A decisão fica inválida quando um relatório entregue muda a escolha da heurística imediata ou muda a fila reportada de algum sítio em ≥ 2 em relação ao contexto da decisão. Idade máxima 5 s. |
| `A_LLM_unc` | LLM antecipado com invalidação por incerteza. A validade é H = margem / taxa de crescimento da incerteza. A margem é a diferença de J estimado entre os dois melhores sítios, pelas dicas de incerteza de `strategies`. A taxa é a soma, nos dois melhores sítios, de serviço × variação média da fila por intervalo. H é limitado a [0,25; 5] s. |
| `A_O_{ttl,ctx,unc}` | Oracle antecipado: mesmos gatilhos e **mesma sequência de latências** da variante LLM correspondente, mas decide com o estado verdadeiro no instante do contexto. |
| `A_H_ttl` | Heurística antecipada (controle de obsolescência): cronograma e latências de `A_LLM_ttl`. |
| `O_d{0,5,10,20,50,100,200,350,500}` | Oracle com latência fixa. Dá a curva E[J\*(d)] e o d\* empírico, para comparar com R_h. |

Regras comuns às políticas antecipadas:
- sem decisão válida, usa `H_imm` (*fallback* imediato);
- resposta inválida do LLM é descartada e não substitui a decisão anterior;
- um único servidor de LLM por política: o gatilho que dispara com uma chamada em curso marca uma atualização pendente.

Todos os limiares (1,0 s, 2,0 s, ΔQ ≥ 2, 5 s e o intervalo [0,25; 5] s) foram **fixados a priori**:
- o TTL vem do horizonte de validade de ~0,5–1 s medido no benchmark sintético independente (`analysis/continuum_v2/dstar.json`);
- ΔQ = 2 corresponde a uma mudança de dois jobs;
- 5 s equivale a cinco relatórios.

Nenhum limiar é ajustado nos dados de avaliação.

**LLM:**
- modelo local `qwen3.6:35b` (Ollama), prompt de nível `uncertainty` (o melhor do benchmark sintético);
- temperatura 0, seed 0, `num_predict` 32, saída estruturada, `think` falso, timeout de 20 s;
- 3 chamadas de aquecimento descartadas;
- guarda de GPU antes de cada política: aborta se houver modelo alheio carregado ou GPU ocupada.

**A latência medida de cada chamada real avança o relógio simulado.** Nenhum dado sai da máquina.

## 4. Métricas e análise (definidas antes da execução)

Por política e semente:
- J médio, regret contra `O_inst` (no sistema) e regret pontual contra o Oracle no instante de chegada (no próprio estado);
- e2e p50/p95 e taxa de violação do prazo;
- latência no caminho crítico;
- para as políticas antecipadas:
  - **taxa de reúso** (fração de requisições atendidas por decisão em cache);
  - **taxa de fallback**;
  - **idade da decisão no uso**;
  - **validade:** fração dos usos em que o rótulo em cache coincide com a escolha do Oracle no despacho, por faixa de idade de 0–0,5, 0,5–1, 1–2 e > 2 s;
  - **frequência de atualização** (chamadas por segundo);
  - **custo amortizado:** segundos de GPU do LLM e chamadas por requisição;
  - decisões que chegam já vencidas (UNC).

Decomposições pré-especificadas:
- **Síncrono:** J(LLM_sync) − J(O_inst) = [J(O_sync_lat) − J(O_inst)] (latência) + [J(LLM_sync) − J(O_sync_lat)] (qualidade).
- **Antecipado, para cada gatilho g:** J(A_LLM_g) − J(O_inst) = [J(A_O_g) − J(O_inst)] (antecipação/obsolescência) + [J(A_LLM_g) − J(A_O_g)] (qualidade).
- **Benefício da antecipação para o LLM:** J(LLM_sync) − J(A_LLM_g).
- **Benefício da qualidade sob antecipação:** J(A_H_ttl) − J(A_LLM_ttl).

**Incerteza:**
- IC95 por bootstrap em blocos de 30 s, pareados entre políticas (mesmas chegadas), 2000 reamostragens, estratificados por semente;
- relato por semente e agregado.

**Critérios de leitura (não confirmatórios):**
- "antecipação supera o limite" exige que J(A_LLM_g) < J(H_imm) com IC95 inteiramente abaixo de zero na diferença pareada;
- qualquer outro resultado é relatado como **negativo ou inconclusivo** e preservado integralmente.

**Teste da teoria:**
- d\* empírico, interpolado em O_d, comparado a R_{H_imm} por semente;
- a teoria prevê d\* ≤ R sob chegadas Poisson independentes do estado (A2 aproximadamente válida). Uma violação seria relatada.

## 5. Limitações declaradas antes da execução

- **Mundo sintético:** os parâmetros foram calibrados apenas no treino, pela diversidade de escolhas do Oracle. Não há
  evidência física de benefício.
- **Uma classe só (medium).** A decisão antecipada é um rótulo único para "a próxima requisição".
- **Um único modelo LLM.** A latência real da GPU local (~350 ms p50 no benchmark) é a que vale.
- **Uma execução por semente.** A variação entre execuções do LLM (latência) não é replicada.
- **O Oracle antecipado não é um limite superior de toda antecipação possível**, apenas da antecipação com o mesmo
  cronograma.
