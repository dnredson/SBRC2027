# P-CQS v2 • piloto físico de fidelidade da telemetria × intervalo × classe × carga × heterogeneidade

- **Situação:** **preparado, não executado.** Aguarda a revisão dos autores.
- **Código:** `experiments/continuum_v2/pcqs2.py`, com plano em `configs/continuum_v2/pcqs2.plan.json` (sha256
  `c891b5f2…`) e testes em `test_pcqs2.py` (9).
- **v1 preservado:** `phys_pilot.py` e o plano v1 ficam congelados, porque as testemunhas da revisão os descrevem.
- **Restrições:** sem `sudo`, sem `netem`, sem atraso artificial, sem VM, sem API e sem GPU.
- **Papel do LuffyUB:** controlador e gerador de carga. Ele **não** é destino e **não** é caracterizado como nuvem.
  Qualquer uso futuro dele como executor será rotulado "servidor local de alto desempenho", em estudo separado.

## 1. Pergunta

Em hardware real, **quando informar o trabalho remanescente melhora a decisão** em relação à contagem convencional, e
como isso depende do **intervalo** de monitoramento, da **classe** do pedido, da **intensidade** da carga e da
**heterogeneidade** dos dispositivos? E quanto isso custa em comunicação e instrumentação?

Na teoria (§13), o piloto estima o lado esquerdo da condição de benefício, VoI + P_h, e os custos ε, 𝒜 e C_dec.

## 2. Correções dos problemas apontados pela Aira

| Problema (v1) | Correção no v2 |
|---|---|
| Q: autopareamento e R² = 1 espúrio | `future_pairs`: alvo **estritamente posterior**, tolerância min(h/10, T/5); horizontes < T são **declarados sem suporte**. Horizontes curtos usam registros de chegada, início e fim. O AR é ajustado em sementes de desenvolvimento. O nome é "inclinação", não ρ |
| S: idade da escolha por sondas a 2 s | O "vencedor anterior" foi **eliminado**. As decisões são avaliadas com a telemetria **entregue ao controlador antes** do instante da sonda (`last_delivered`), com a idade registrada (leitura, envio, entrega, uso). Sondas sem telemetria são contadas, nunca descartadas em silêncio |
| S: sinal de G e peso de penalidade | **G = CONST − O_INST ≥ 0** (testado). w = 1, igual ao `snapshot.PENALTY_W` do E1/E2 |
| S: regra de elegibilidade do LLM | Removida. O braço LLM, secundário, é avaliado contra a **EWMA no mesmo cronograma** e contra a heurística imediata, incluindo atrasos, expirações e fallback (§9) |
| Sementes por condição | **Semente exógena comum** às 4 condições de cada bloco. A chegada é obtida por **afinamento** de um fluxo dominante, de modo que ρ menor contém um subconjunto das chegadas de ρ maior (testado). O hash do cronograma é registrado e a ordem é aleatorizada dentro do bloco |
| `inflight_at_arrival` inclui a própria requisição | Uso de `ahead_at_arrival`, do início observado (`--queue-detail`) e da espera medida no dispositivo |
| Sem caminho executável e sem referência de instrumentação | Análise offline testada; bloco **I** (instrumentação desligada/ligada, ABBA). O `execute` recusa sem autorização |
| A mínima retrospectiva incorpora ruído | Os contrastes primários são **diferenças entre regras na mesma sonda**, em que a mínima se cancela. G é descritivo |
| Sondas com classe diferente da demanda-alvo | As sondas usam a **classe-alvo**, sorteada entre baixa e média |

## 3. Desenho

**Unidade experimental:** a **execução** (300 s de carga após 60 s de aquecimento). Sondas e pedidos são subamostras.
Todas as condições dentro de uma execução são **pareadas por sonda**.

**Sondas de decisão:**
- a cada 2,0 s, com jitter U[0; 0,5) semeado, um pedido da classe-alvo vai **aos dois dispositivos no mesmo instante**;
- o J realizado em cada um é o contrafactual da decisão naquele instante;
- a carga das sondas é ≈ 7,5% da capacidade de um slot do Jetson (serviço médio de 168 ms a cada ~2,25 s) e ≈ 2,4% do Pi. Ela entra na fila observada e é uma perturbação declarada.

**Telemetria:** worker com `--queue-detail` e agente a 4 Hz. Cada mensagem traz os campos de contagem **e** de
trabalho. Intervalos maiores são obtidos por **afinamento por fase** do mesmo fluxo (pareado).

### 3.1 Matriz de fatores e níveis

| Fator | Níveis | Onde varia | Observação |
|---|---|---|---|
| **Fidelidade** (conteúdo) | contagem × classe (`count_cls`); contagem × mistura observada (`count_mix`); trabalho causal (`work`); trabalho com correção de idade (`work_age`) | dentro da execução (por sonda) | `count_mix` é o controle de composição (auditoria §3) |
| **Intervalo** T | 0,25 s; 1 s; intervalo com **orçamento de bytes equiparado** para a contagem | dentro da execução (afinamento) | Os bytes por campo são medidos. A equiparação usa `byte_matched_interval` |
| **Classe** do pedido | baixa; média | dentro da execução (classe da sonda) | As duas classes existem na carga de fundo (50/50) |
| **Intensidade** ρ | 0,5; 0,8 | entre execuções | Mesma semente exógena (afinamento) |
| **Heterogeneidade** | `balanced` (ρ igual nos dois); `pi_heavy` (Jetson a 0,3·ρ) | entre execuções | Pi = Wi-Fi e mais rápido; Jetson = Ethernet e ~3× mais lento |
| Referências | `fixed:mist`, `fixed:fog`; imediata convencional (`count_cls` a 0,25 s); melhor imediata e melhor fixo **escolhidos na fase dev** | por sonda | O controle de destino fixo e o da heurística imediata são obrigatórios |
| **Instrumentação** | `--queue-detail` desligado/ligado | bloco I, ABBA | Mede o custo da porta FIFO (+4–8 ms no smoke test) |

**Cenários de dominância preservados.** Em `balanced` com ρ = 0,5, espera-se que o Pi domine para a classe média. Esses
cenários **são mantidos e relatados**. Neles, a hipótese é de equivalência (H4).

### 3.2 Fases e duração estimada

| Fase | Execuções | Conteúdo | Duração |
|---|---|---|---|
| **dev** | 2 blocos × 4 condições = 8 | Calibra os modelos de serviço e RTT (causais), escolhe a melhor imediata e o melhor fixo e mede o desvio-padrão dos contrastes | ~54 min |
| **screen** | 3 blocos × 4 = 12 | Triagem: estimativas e dimensionamento. **Não confirmatória** | ~81 min |
| **I** (instrumentação) | 4 pares ABBA × 2 = 8 (120 s) | Custo da instrumentação | ~24 min |
| **Total do piloto** | 28 | | **≈ 2,7 h** (plano: 159 min) |
| Confirmação (depois da revisão, sementes novas) | n por condição (§6), no máximo 10 × 4 = 40 | Contrastes primários | ≤ 4,5 h |
| Campanha B v3 (malha fechada, §9) | 5 braços × 4 condições × 6 blocos = 120 | Decisão real e braço LLM secundário | ≈ 12–13 h |

## 4. Hipóteses (pré-especificadas)

| # | Hipótese |
|---|---|
| H1 (VoI com composição corrigida) | `count_mix − work_age` > 0 em ρ = 0,8 e `pi_heavy`, nas duas classes. Previsão da simulação: +2 a +5 ms |
| H2 (composição) | `count_cls − count_mix` > 0 para a **classe baixa** (a contagem × classe leve subestima a fila) e ≈ 0 para a média |
| H3 (interação conteúdo × intervalo) | Com a regra corrigida pela idade (`count_mix` contra `work_age`), a vantagem do trabalho **não diminui** de 0,25 s para 1 s, isto é, interação ≤ 0. Bilateral, com estimativa. A hipótese contrária, da revisão, é interação > 0 |
| H4 (dominância) | Em `balanced` com ρ = 0,5, \|contrastes\| < 1 ms (equivalência, TOST com margem de 1 ms) |
| H5 (orçamento) | Com bytes equiparados, `work_age@1 s` ≤ `count_mix@T_eq` |
| H6 (vários slots, descritiva) | Medida só no bloco de caracterização, não na decisão: com slots > 1, o erro da espera com primeira disponibilidade FIFO é bem menor que o da contagem |

## 5. Contrastes e análise

1. **Por sonda:** J[regra1] − J[regra2] na mesma sonda. **Por execução:** a média, que é a unidade.
2. **Família primária** (Holm, α = 0,05):
   - C1 = `count_mix@0,25 − work_age@0,25`;
   - C2 = `count_mix@1 − work_age@1`;
   - C3 = C1 − C2 (interação);
   - C4 = `count_cls − work_age`@0,25, a imediata convencional contra a nova.
   Todos são estimados por condição (ρ × heterogeneidade) e por classe.
3. **Modelo descritivo das execuções:** contraste ~ ρ + heterogeneidade + classe + interações, com a execução como
   unidade (efeito aleatório de bloco/semente).
4. **ICs:** t por condição; bootstrap **por agrupamento** de bloco (semente comum entre as condições).
5. **Secundárias:**
   - G = CONST − O_INST, descritiva e retrospectiva, **não é ganho implantável**;
   - erro ε da estimativa (MAE contra a espera realizada);
   - bytes/s e CPU do agente e do worker;
   - custo da instrumentação (bloco I);
   - previsibilidade com `future_pairs` (horizontes ≥ T).
6. **Relatório completo:** todos os cenários, inclusive os de dominância, e todas as sondas excluídas, com motivo.

## 6. Dimensionamento

- A unidade é a execução. O desvio-padrão do **contraste pareado** (C1–C3) entre execuções vem da fase **dev+screen**.
- n = ⌈((z₀,₉₇₅ + z₀,₈)·sd/δ)²⌉ + 1, com δ = 2 ms (diferença mínima de interesse, a ordem do ganho previsto), α = 0,05
  e poder de 0,8. Fica limitado a [4, 10] por condição (`n_runs`).
- **Se n > 10, a confirmação é declarada sem poder suficiente para δ = 2 ms.** Nesse caso, ou se amplia δ (registrando
  isso) ou o estudo fica descritivo.
- As 3 repetições de triagem servem **só** para triagem. A confirmação usa **sementes novas**.

## 7. Critérios de avanço e de interrupção

**Avanço para a confirmação** (depois da revisão dos autores):
- (a) o custo da instrumentação (bloco I) na latência do cliente é < 3 ms, ou a mitigação de §4.2 do relatório de
  telemetria foi implementada e testada;
- (b) existe pelo menos uma condição com G ≥ 5 ms, ou seja, há oportunidade de troca;
- (c) a triagem estima C1 ou C2 **≥ +1 ms** (vantagem do trabalho; ver a correção 10.1) em pelo menos uma condição;
- (d) o n calculado é ≤ 10.

Sem (b) em nenhuma condição, o resultado é registrado como "sem oportunidade de troca na bancada" e a campanha B v3 não
é executada nessa configuração.

**Interrupção:**
- temperatura acima de 80 °C ou *throttling*;
- mais de 1% de pedidos com falha;
- violação de invariante (`n_run > slots` ou `n_run + n_wait + n_end ≠ q_n`; ver a correção 10.3);
- diferença de relógio inconsistente;
- outro projeto usando a CPU do controlador.

## 8. Riscos metodológicos restantes

| Risco | Tratamento |
|---|---|
| Sondas simultâneas perturbam as filas, e o contrafactual é "decidir com a sonda já lá" | Taxa ≈ 7,5% (Jetson) e ≈ 2,4% (Pi) da capacidade, medida e relatada; sondas incluídas na fila observada; G descrito como retrospectivo |
| Custo da porta FIFO (+4–8 ms) confunde instrumentação e decisão | O bloco I mede o custo. Todas as condições do piloto usam a **mesma** instrumentação, então os contrastes de regra não são afetados. A mitigação em código é recomendada antes da B v3 |
| Wi-Fi do Pi: variação de RTT não controlada | RTT estimado causalmente (eco e respostas anteriores) e registrado. A heterogeneidade é um fator, não um ruído a eliminar |
| Avaliação de um passo, sem realimentação | É declarada. A malha fechada fica para a B v3 |
| Fluxo de fundo sintético | Regimes semeados; a generalização é limitada às tarefas `agri_ts` |
| A estimativa de trabalho usa a média por classe; o serviço do Jetson varia com a temperatura | Janela móvel e monitoramento térmico; ε é relatado por dispositivo |

## 9. Matriz B v3 (campanha em malha fechada, depois do piloto)

| Braço | Papel |
|---|---|
| `fixed_best` | Destino fixo escolhido na fase dev do piloto |
| `imm_count` | Heurística imediata convencional (contagem; a melhor da dev) |
| `imm_work` | Heurística imediata com trabalho causal e correção de idade |
| `fs_ewma` | **Controle do LLM:** EWMA calculada nos instantes de contexto do LLM e usada nos mesmos usos (cronograma idêntico) |
| `llmq_unce` | **Investigação secundária:** LLM local (qwen3.6:35b) com a mesma telemetria. O resultado E1/E2 do vencedor anterior **não** é critério de exclusão |

- **Fatores:** ρ × heterogeneidade, como no piloto, com T = 0,25 s.
- **Tamanho:** 6 blocos por condição (a confirmar pelo piloto), cerca de 12–13 h.
- **Contraste do LLM:** `llmq_unce − fs_ewma`, que isola o valor da previsão VoP do envelhecimento 𝒜 (teoria §13.4).
- **GPU:** usada **somente** com a guarda e sem concorrência com outros projetos.

## 10. Registro de correções antes da coleta (22/12/2026, congelado antes da primeira execução)

Todas as correções abaixo foram feitas **antes** de qualquer dado do piloto existir. Nenhuma altera fatores, níveis,
hipóteses, contrastes ou o número de execuções.

### 10.1 Sinal de C1/C2 no critério (c) (apontado pela Aira)

- **Definição:** todo contraste é J[a] − J[b] em ms. C1 = `count_mix@0,25 − work_age@0,25` e
  C2 = `count_mix@1 − work_age@1`.
- **Interpretação:** se a telemetria de trabalho dá custo **menor**, então J[work_age] < J[count_mix] e o contraste é
  **positivo**.
- **O que estava errado:** §7(c) dizia "C1 ou C2 ≤ −1 ms (vantagem do trabalho)". Agora diz **C1 ou C2 ≥ +1 ms**.
- **Partes já corretas, conferidas:**
  - H1 ("`count_mix − work_age` > 0");
  - H3 (vantagem que não diminui com T ⇔ C2 ≥ C1 ⇔ C3 = C1 − C2 ≤ 0);
  - H5 (`work_age@1 − count_mix@T_eq` ≤ 0).
- **Código e testes alinhados:**
  - `pcqs2_analyze.py` documenta a convenção e usa `C ≥ +ADV_MS`;
  - `test_pcqs2_pipeline.AnalysisSign` constrói um caso em que o trabalho escolhe o destino certo e exige C1 > 0, e o
    caso inverso, em que exige C1 ≤ 0.

### 10.2 Idade da informação (erro meu, encontrado na implementação)

- **Antes:** `evaluate` calculava a idade como t_sonda − `send_ts`, misturando o relógio do controlador com o do
  dispositivo e usando o envio, não a leitura.
- **Agora:** idade = t_sonda − (`q_ts` − offset). O offset (dispositivo − controlador) é medido antes de cada execução
  por trocas NTP-like com o worker, usando a mediana de 15.
- O RTT usado pelas regras é a mediana dessas mesmas trocas. É causal, porque é medido antes da execução.

### 10.3 Mitigação da porta FIFO (aprovada)

- **Problema:** a porta explícita do v1 da instrumentação custava +4–8 ms no smoke test.
- **Nova instrumentação:**
  - os pedidos vão direto à **fila interna do pool**, que fica preservada;
  - cada processo filho grava, num arquivo próprio em um diretório tmpfs privado do worker, o registro de início e de
    fim do job que executa (uma `pwrite` de 64 bytes, com o token repetido para descartar leituras rasgadas);
  - o worker lê esses registros a cada leitura de fila.
- **Estados observados:** aguardando, executando e **encerrado** (execução terminada, resposta em trânsito).
- **Invariante exato:** `n_run + n_wait + n_end = q_n`. A tabela de pedidos é atualizada sob o mesmo lock do contador.
- **Testes:** `test_workest` com carga concorrente (150 leituras, invariante em todas) e remoção do diretório no
  SIGTERM.
- **Validação física do custo:** o **bloco I** mede o custo desta versão, e o critério (a) se aplica a ela.

### 10.4 Calibração das taxas de chegada

- ρ é convertido em taxa com as médias de execução por classe medidas no smoke test `QD-S20261222`, anterior a este
  protocolo:
  - Pi: baixa 16,1 / média 64,8 ms;
  - Jetson: 54,3 / 205,0 ms.
- **Modelos de serviço das regras:**
  - execuções **dev**: a mesma calibração prévia (mistura = média das classes);
  - execuções **screen**: as médias medidas nas execuções dev (causal em relação ao screen).
- **Prazos:** baixa 400 ms e média 900 ms; w = 1.

### 10.5 Seleções de desenvolvimento

- **Melhor imediata convencional:** entre `count_cls@0,25` e `count_mix@0,25`.
- **Melhor fixo:** entre `fixed:mist` e `fixed:fog`.
- Ambas são escolhidas pelo menor J médio nas sondas das execuções **dev**. C4 continua definido com `count_cls`, como
  pré-registrado.

### 10.6 H6 fora do alcance do plano aprovado

Todas as 28 execuções usam 1 slot. H6 (vários slots) **não é testável** neste piloto e será relatada apenas com a
evidência descritiva do smoke test. Não foi acrescentada nenhuma execução.

### 10.7 Artefatos congelados para a coleta

Os hashes (`pcqs2.py`, `pcqs2_run.py`, `pcqs2_analyze.py`, `workest.py`, `worker.py`, `agent.py` e o plano) estão no
commit que publica esta seção. A sessão é `PCQS2-S20261222`.
