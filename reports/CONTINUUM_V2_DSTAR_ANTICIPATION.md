# Latência de equilíbrio d\*, validade do contexto e decisões antecipadas por LLM • 22/12/2026

Resultados **exploratórios**, em replay sobre os snapshots **sintéticos** de caracterização. Nenhuma campanha nova foi executada. Reprodução: `python3 experiments/continuum_v2/dstar_analysis.py`, que grava `analysis/continuum_v2/dstar.json` (determinístico: hash idêntico entre execuções; 1.000 réplicas bootstrap sobre snapshots).

## 1. A contribuição: um orçamento de latência para qualquer decisor bloqueante

Seja J = ponta a ponta + w · max(0, ponta a ponta − prazo), com w = 1. Defina:

- R_h: o regret médio da heurística imediata h contra o Oracle de latência zero;
- J\*(d): o objetivo médio do **Oracle clarividente atrasado**, que bloqueia a requisição por d e escolhe o melhor site para o estado encontrado na aplicação. Nenhum decisor com latência d faz melhor.

**d\*_h** é o menor d com J\*(d) ≥ J_h(0).

**Proposição.** Sob as três hipóteses abaixo, vale E[J\*(d)] ≥ E[J\*(0)] + d. Portanto:

1. d\*_h ≤ R_h;
2. **qualquer** decisor bloqueante D com latência d satisfaz E[J_h] − E[J_D] ≤ R_h − d.

Hipóteses:

- **A1:** a decisão está no caminho crítico, e sua latência soma-se ao ponta a ponta.
- **A2:** o contexto é marginalmente estacionário no horizonte d: E[min_l g(c_l(x(d)))] = E[min_l g(c_l(x(0)))].
- **A3:** g(e) = e + w·max(0, e − prazo) é não decrescente com inclinação ≥ 1.

*Prova.* Para cada l, g(d + c_l) ≥ g(c_l) + d (A3). Tomando o mínimo, J\*(d) ≥ d + min_l g(c_l(x(d))). Tomando a esperança e usando A2, E[J\*(d)] ≥ d + E[J\*(0)]. Como E[J_h] = E[J\*(0)] + R_h e E[J_D(d)] ≥ E[J\*(d)], as duas conclusões seguem. ∎

**Leitura.** O "preço da inteligência" de um decisor por requisição tem um teto independente do modelo: o ganho máximo sobre a melhor heurística é o regret que ela ainda deixa, menos a latência. Quanto melhores as heurísticas, menor o orçamento de latência. Isso transforma a pergunta "o LLM ajuda?" em duas medidas separadas: R_h, uma propriedade da carga e das heurísticas, e d, uma propriedade do decisor e do caminho até ele.

## 2. Validação empírica das hipóteses (replay sintético, 120 snapshots)

| Heurística imediata | R_h (ms) | d\*_h (ms) [IC95] | d\* ≤ R_h no bootstrap |
|---|---:|---:|---:|
| `unc_te_b` (melhor) | 12,25 | **11,81** [8,06; 16,22] | 100% |
| `pred_unc` | 13,15 | 12,67 [7,47; 18,92] | 100% |
| `unc_te_a` | 14,29 | 13,75 [8,76; 19,95] | 100% |
| `ewma` | 16,21 | 15,57 [10,73; 21,07] | 100% |
| `aoi_aware` | 22,31 | 21,33 [16,39; 26,97] | 100% |
| `last_value` | 26,41 | 25,19 [10,33; 44,14] | 100% |
| `prediction` | 33,48 | 31,79 [10,23; 58,46] | 100% |

Por classe:

- `low`: a melhor é `pred_unc`, com d\* = 9,6 ms [5,3; 15,1];
- `medium`: a melhor é `unc_te_b`, com d\* = 10,7 ms [5,5; 17,0].

Verificação de cada hipótese:

- **A3 e inclinação.** No primeiro trecho de estado constante (d < 50 ms), dJ\*/dd = 1,065 = 1 + w·P(o Oracle perde o prazo). Por isso d\* ≈ R_h/1,065, estritamente abaixo de R_h. Na classe `medium`, a inclinação é 1,000 (o Oracle nunca perde o prazo) e d\* = R_h exatamente.
- **A2.** No conjunto, E[min conclusão] varia de 90,5 a 95,1 ms entre os atrasos de 0 e 16 s (±3%). A estacionariedade é aproximada. O conjunto é **selecionado** em t0 (snapshots difíceis, vencedores balanceados) e o estado oculto é um passeio aleatório refletido em 0, então A2 não vale por construção.
- **Onde a cota falha.** Só na classe `medium`, para `prediction` (90,5% das réplicas), e **só quando R_h ≥ 49 ms**. Nesses casos, o cruzamento cai além do trecho congelado de 50 ms, onde A2 deixa de valer. A violação máxima é de 0,195 ms. Dentro do horizonte em que o estado não muda, a cota é exata. Fora dele, é aproximada na medida da não estacionariedade.

**Latências medidas comparadas com d\*:**

| Decisor | Latência p50 quente (local, R9700) | Razão sobre d\* = 11,8 ms |
|---|---:|---:|
| qwen3.6:35b | 336–356 ms | 28–30× |
| qwen2.5:1.5b | 79–89 ms | 6,6–7,4× |
| Claude Haiku 5.5 (API) | não medida (campanha preparada) | — |

## 3. Limitações do d\*

1. **Dependência do conjunto.** R_h, e portanto d\*, dependem da carga, do prazo, de w e da família de heurísticas. O conjunto de caracterização é balanceado e selecionado, não representativo. O número absoluto não é transferível. A **cota** sim, sob A1–A3.
2. **Média, não cauda.** A cota vale para o J médio. Para o p95 ou para a taxa de violação, d\* precisa ser estimado separadamente. A prova não se estende a quantis sem hipóteses adicionais.
3. **A1 é uma escolha de arquitetura.** Antecipação, reúso, lotes e decisões assíncronas tiram a latência do caminho crítico, e a cota deixa de valer. É exatamente o espaço da seção 4.
4. **A2 falha em transientes.** No início de uma rajada, esperar pode revelar estado mais novo, e um decisor atrasado pode ganhar com isso. No replay sintético, o efeito é ≤ 0,2 ms. Ao vivo, será medido.
5. **Modelo de serviço.** Supõe um slot FIFO com a fila como variável de estado. Com vários slots ou serviço heterogêneo, o J muda, embora a prova não dependa da forma de c_l.

**Validação ao vivo planejada (matriz B v2):**

- **H-d1:** o custo temporal pareado de `pd_qpu_temp` contra `q_pred_unc` cresce com o atraso pareado, com inclinação ≈ 1 + w·P(perda de prazo). Medido por requisição, por regressão no atraso.
- **H-d2:** `llmq_*` − `pd_*` estima o efeito de decisão a mesmo atraso. O replay prevê ≥ 0 nos níveis convencional e temporal.
- **H4:** o sinal do efeito líquido do LLM segue a previsão (latência p50 > d\*, logo piora).

## 4. Proposta experimental: decisões antecipadas e reúso condicionado à validade do contexto

### 4.1 Ideia

Retirar o decisor do caminho crítico, removendo A1. A restrição de **latência** é trocada por uma de **validade**: a decisão é calculada sobre um contexto que, quando aplicada, está L mais velho. Isso pode acontecer de duas formas:

- **Antecipação (pré-vinculação):** o LLM decide antes da requisição chegar.
- **Reúso:** uma decisão já tomada vale para várias requisições enquanto o contexto continuar válido.

### 4.2 Evidência de replay (limite superior e decisores reais)

J médio de uma decisão tomada em t0 e aplicada em t0 + L, sem latência no caminho crítico. A referência é `unc_te_b` imediata: J = 104,84.

| L | 0 | 0,05 s | 0,25 s | 0,5 s | 1 s | 2 s | 4 s |
|---|---:|---:|---:|---:|---:|---:|---:|
| Oracle antecipado | 92,60 | 93,90 | 94,52 | 96,85 | 100,49 | **112,73** | 124,79 |
| `unc_te_b` antecipada | 104,84 | 105,17 | 106,22 | 108,26 | 106,97 | 110,83 | 117,37 |

- **Horizonte de validade:** com qualidade de Oracle, uma decisão antecipada ainda supera a melhor heurística imediata até **L\* ≈ 1 s**. Por classe: 1 s em `low` e 0,5 s em `medium`. A 2 s, já perde. Com intervalo de reporte T = 5 s, uma decisão vale por uma fração pequena do intervalo.
- **Decisores reais** (escolhas efetivas do benchmark local, mesmos snapshots), diferença em J contra `unc_te_b` imediata:

| Decisor e nível | L = 0 | L = 0,5 s | L = 1 s |
|---|---:|---:|---:|
| qwen3.6:35b convencional | +213,4 | +211,4 | +214,7 |
| qwen3.6:35b temporal | +221,3 | +224,8 | +234,3 |
| qwen3.6:35b incerteza | **+6,0** | +14,3 | +9,7 |
| qwen2.5:1.5b (qualquer nível) | +291 a +322 | +303 a +324 | +311 a +328 |

**Conclusão provisória e falsificável.** A antecipação elimina o custo temporal, mas **não ajuda os decisores locais medidos**: mesmo com latência zero, eles escolhem pior que a melhor heurística. No nível de incerteza, o 35B se aproxima dela porque copia a dica: em 89% das vezes, a escolha coincide com a da heurística. O "preço da inteligência" decompõe-se então em:

- **latência**, que a antecipação resolve dentro de L\*;
- **qualidade**, que só um decisor melhor resolve.

A antecipação só vale a pena para um decisor cuja qualidade em L ≤ L\* supere a heurística. Esse é o critério de entrada para os experimentos abaixo.

### 4.3 Mecanismos a avaliar

- **M1 — Tabela antecipada.** A cada reporte de telemetria (ou a cada Δ), o LLM calcula, fora do caminho crítico, a escolha por classe de requisição e faixa de prazo, sobre `live_snapshot` com uma requisição representativa. A requisição aplica a tabela em microssegundos. Cada entrada leva o digest do contexto e o instante.
- **M2 — Reúso condicionado.** A entrada vale enquanto um **predicado de validade** for verdadeiro. Se ele falhar, a requisição usa a heurística imediata e dispara um recálculo assíncrono. Predicados candidatos, a comparar:
  - (a) **TTL por idade**: idade da decisão ≤ L_max, calibrado por L\*;
  - (b) **margem**: a escolha continua a melhor no objetivo **heurístico** recalculado a cada reporte, com folga ≥ m. A heurística barata age como guarda da decisão cara;
  - (c) **mudança de contexto**: |Δq| ou |ΔCPU| do site escolhido acima de δ desde a decisão.
- **M3 (opcional) — LLM como ajustador.** O LLM ajusta de forma assíncrona os parâmetros das heurísticas (λ do `aoi`, peso de risco). A decisão continua imediata.

### 4.4 Experimentos

**E1 — Replay sobre traços (sem custo, sem GPU contínua).** Estender o gerador para **sequências** (reportes a cada T, chegadas de Poisson, perfis e06b), porque os snapshots atuais são instantâneos isolados. Braços:

- heurística imediata;
- Oracle bloqueante (d);
- Oracle antecipado (L);
- M2 com (a), (b) e (c);
- as escolhas reais do LLM local (rótulos gravados) como decisor antecipado.

Métricas:

- J e regret;
- taxa de reúso;
- idade da decisão na aplicação;
- **violação de validade**: reúso cuja escolha difere do Oracle na aplicação;
- chamadas ao decisor por requisição.

Gate registrado antes: E2 só ocorre se algum decisor real, antecipado, tiver ΔJ < 0 contra a melhor heurística com IC95 excluindo 0.

**E2 — Ao vivo, depois da matriz B e condicionado a E1.** Braços:

- `llm_ant` (M1);
- `llm_reuse_ttl` e `llm_reuse_margin` (M2);
- `q_pred_unc` imediata;
- **controle de defasagem pareado** `q_pred_unc_ant`: a mesma heurística calculada com a mesma antecedência, para separar defasagem de qualidade.

Fatores: período de recálculo ∈ {T/4, T}, folga m ∈ {frouxa, estrita}.

Hipóteses:

- **HA1:** J(`llm_ant`) < J(`q_pred_unc`) só quando E1 prevê, com a previsão registrada antes;
- **HA2:** o reúso por margem reduz em ≥ 50% as chamadas ao decisor, com aumento de J ≤ δ₂;
- **HA3:** a margem supera o TTL com o mesmo orçamento de chamadas.

Custo de API: escala com a **taxa de recálculo**, não com a taxa de requisições. A 1 recálculo por reporte e por classe, o custo é O(sites × classes / T), não O(λ).

**Implementação prevista.** Uma política `llm_anticipatory` em `freshbind/continuum/live.py`, com thread de recálculo e cache com predicado, registrando `decision_age_at_application`, `validity` e `fallback`. Reaproveita `live_snapshot`, `render`, o ledger e o fallback `cv2_*`. **Não implementada nesta etapa:** a proposta precede E1.

### 4.5 Ameaças específicas

- O predicado (b) usa o modelo de objetivo da heurística. Se esse modelo estiver errado, o reúso herda o erro.
- O recálculo assíncrono compete pela GPU com outros projetos. Vale o gate de GPU do benchmark.
- Antecipar decisões por classe ignora a requisição individual (tamanho, prazo exato). As faixas de prazo mitigam isso em parte.
- Os ganhos medidos com Oracle são limites superiores, não previsões.
