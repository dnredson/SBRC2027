# E2 — resultados (sessão `E2-S20261222`, offline)

**Desenho e execução**
- O protocolo pré-registrado é `CONTINUUM_V2_E2_PROTOCOL.md`, publicado no commit `efbefa9` **antes** da avaliação.
- Foram 805 execuções semente×célula (24 células, sementes de avaliação 2000+), cerca de 10 min em 6 processos com
  `nice` e sem GPU.
- Não houve uso de API paga, LLM ou dispositivos.

**Arquivos**

| Tipo | Caminho |
|---|---|
| Dados | `data/continuum_v2/e2/E2-S20261222/` (resumos por execução) |
| Análise congelada | `analysis/continuum_v2/e2_E2-S20261222.json` |
| Figura | `reports/figures/e2_age_curves_E2-S20261222.png` |

**Verificações do protocolo**

| Verificação | Resultado |
|---|---|
| Testes do simulador (`test_e2_sim.py`) | passaram: exatidão do Oracle, causalidade dos snapshots e dos resíduos, cronograma imposto reproduz a fonte, cache nunca antes de disponível |
| Hash do simulador | conferido pelo `run` |
| Critério (b) de consistência | 30 de 360 combinações (8,3%) com regra operacional significativamente melhor que BAYES na mesma idade. Abaixo do limiar de 10%, logo **não houve interrupção**, mas é discutido em §4 |

## 1. Resultado do critério de avanço: **negativo**

- **Nenhuma célula é viável:** nenhuma das 24 células tem regra causal antecipada (EWMA, PQ, PQ0 ou PC) com
  ℓ ∈ {0,25; 0,5; 1} e IC95 < 0 contra a melhor regra imediata, em OL **e** em CL.
- **Nenhum perfil atende o critério de avanço.**
- **Conclusão pré-registrada:** *neste mundo, a antecipação causal não supera a melhor heurística imediata.*

A melhor regra antecipada de cada perfil (o menor contraste entre todas as regras e idades ≥ 0,25 s) ainda perde para
BEST:

| Perfil (agregado nos 3 RTTs) | Melhor antecipada em OL (ms) | Melhor antecipada em CL (ms) |
|---|---|---|
| alta-V1-T0,25-média | PC@0,25: +1,8 | PC@0,25: +2,1 |
| alta-V1-T1-baixa | EWMA@0,25: +14,7 | PC@0,25: +8,7 |
| alta-V2-T0,25-baixa | LV@0,25: +20,4 | PC@0,25: +17,0 |
| alta-V2-T1-média | PQ@0,25: +0,7 | PC@0,25: +0,4 |
| baixa-V1-T0,25-baixa | PQ0@0,25: +4,5 | PQ0@0,25: +4,7 |
| baixa-V1-T1-média | PC@1: +0,03 | PQ@0,25: +0,6 |
| baixa-V2-T0,25-média | PQ@0,25: +3,1 | PQ@0,25: +3,0 |
| baixa-V2-T1-baixa | LV@0,25: +4,1 | LV@0,25: +4,3 |

Nos perfis em que a nuvem domina (demanda média, carga alta e V2 com T = 1 s, por exemplo), as regras antecipadas
**empatam** com BEST (+0,03 a +0,7 ms). Isso ocorre porque quase não há troca de destino a fazer, e não porque a
antecipação ajude.

## 2. Decomposição (agregado, peso igual por célula; IC95 por bootstrap estratificado)

| Componente | Contraste | Estimativa (ms) |
|---|---|---|
| Regret da melhor regra imediata | R = BEST − O_INST | **+22,5** [22,2; 22,8] |
| Lacuna de modelo/informação de BEST | M = BEST − BAYES@0 | +21,7 [21,4; 22,0] |
| Melhor destino constante | CONST − BEST | +4,4 [4,1; 4,7] |
| **Fronteira com estado verdadeiro** | BAYES@0,25 − BEST | **−1,8** [−2,1; −1,5] |
| | BAYES@1 − BEST | **+5,3** [5,1; 5,6] |
| Custo de envelhecimento (Bayes) | BAYES@0,25 − O_INST | +20,7 |
| | BAYES@1 − O_INST | +27,8 |
| Envelhecimento por regra (K3), em +0,25 / 0,5 / 1 / 2 s | EWMA | +3,0 / 4,7 / 7,0 / 9,4 |
| | PC | +5,8 / 8,4 / 11,1 / 13,7 |
| | STALE (vencedor anterior) | +25,6 / 34,5 / 42,1 / 48,5 |
| Erro de previsão contra Bayes (K4) | EWMA@0,25 | +10,4 |
| | PC@0,25 | +11,3 |
| | STALE@0,25 | +5,1 |
| | EWMA@1 | +7,3 |
| | PC@1 | +9,5 |
| | STALE@1 | +14,4 |
| Efeito acumulado nas filas (K5 = CL − OL) | EWMA@0 / @1 / @2 | +0,8 / +2,2 / +3,4 |
| | PC@0 / @1 / @2 | +5,6 / −3,4 / −5,5 |

**Leitura**

1. **Lacuna grande, mas fechada pela informação.**
   - M (+21,7 ms) é quase todo o regret R (+22,5 ms).
   - BAYES@0, com o **estado verdadeiro** (carga real remanescente nas filas), chega a 0,8 ms do Oracle clarividente.
   - Portanto, o que separa BEST do Oracle é **o que a telemetria não vê** (o trabalho remanescente na fila e o
     estado no instante do uso), e não a clarividência.
   - O E2 mede M com σ(X_t), e B(σ(X_t)) ≤ B(I_t). M mistura lacuna de **informação** (a telemetria é amostrada e
     contém só o número de jobs) e de **modelo**.
2. **Horizonte fundamental ℓ\*\*.** Uma decisão antecipada com o estado **verdadeiro**:
   - vence BEST com 0,25 s de idade (−1,8 ms agregado; IC < 0 em 10 de 24 células);
   - **perde** com 1 s (+5,3 ms; nenhuma célula com IC < 0).
   Assim, ℓ\*\* fica entre 0,25 e 1 s no agregado e é < 0,25 s em 4 de 8 perfis. Há duas qualificações:
   - **em uso, isso vale como limite**: B(σ(X_{t−ℓ})) limita no sentido de um passo qualquer regra baseada na
     telemetria, por §11 da teoria;
   - **BAYES é aproximado**: ele não modela os próprios despachos futuros, fixa a CPU no contexto e usa K = 16. Em
     ℓ = 1 há violações (§4), então o limite em 1 s não é estrito.
3. **O vencedor anterior é a pior forma de antecipar.**
   - Com 0,25 s, STALE já perde 25,6 ms em relação a si próprio com idade 0, contra 3,0 ms da EWMA.
   - Isso confirma fora do LLM a correção da auditoria do E1: tratar o vencedor anterior como limite inferior
     superestima muito o custo da antecipação.
4. **Os preditores causais envelhecem mais devagar que STALE, mas não chegam perto de Bayes.**
   - O erro de previsão contra BAYES na mesma idade, de 7–11 ms, é maior que o custo de envelhecimento das próprias
     regras.
   - O limitante é **o modelo** (o que se infere da telemetria), não a idade.
5. **Efeito acumulado (K5).**
   - É pequeno para EWMA (≈ 1–3 ms, maior em carga alta: +3,7 ms em ℓ = 1 contra +0,7 ms em carga baixa).
   - É grande e de sinal variável para PC:
     - carga baixa: **+10,0 ms** em ℓ = 0 e +6,6 ms em ℓ = 1;
     - carga alta: −13,3 ms em ℓ = 1.
   - A correção online de PC aprende só com os destinos que ela própria escolhe (viés de seleção). Em malha fechada,
     isso pode prendê-la num destino (carga baixa) ou, por acaso, espalhar a carga (carga alta).
   - **Preditores que aprendem com as próprias decisões precisam ser avaliados em malha fechada.** A avaliação em um
     passo não os representa.

## 3. Estratégias autônomas e cronograma fixado

**AU, contra CL BEST@0.** Todas as combinações AU são **piores** que a regra imediata:

| Invalidação | Faixa (ms) |
|---|---|
| ctx | +2,6 a +8,2 |
| unc | +5,3 a +11,4 |
| ttl | +7,0 a +17,9 |

- Com L = 0,35 s, ctx e unc saem *melhores* que com L = 0,05 s. A causa é mecânica: com latência maior, o cache é
  usado menos (73% contra 96% em ctx) e mais pedidos caem no fallback imediato BEST. **Não** é um benefício da latência.
- As frequências de atualização por segundo, na janela de 300 s, ficam entre 0,76 e 2,45.

**FS (cronograma do EWMA imposto):**

| Decisor | Invalidação | L = 0,05 s | L = 0,35 s |
|---|---|---|---|
| PC − EWMA | unc | **−2,4** [−3,0; −1,8] | **−2,1** [−2,6; −1,7] |
| PC − EWMA | ctx | +2,3 | +1,6 |
| STALE − EWMA | ctx | +3,9 | +6,7 |
| STALE − EWMA | unc | +0,2 [−0,4; 0,8] | +3,7 |

- Com o mesmo cronograma e invalidação por incerteza, o preditor de conclusão **é melhor** que EWMA, mas ambos
  continuam piores que BEST imediato.
- O vencedor anterior é pior que EWMA antecipada (H5 confirmada, exceto unc com L = 0,05 s, que é inconclusivo).

## 4. Consistência da referência preditiva

Houve 30 casos de regra operacional com IC < 0 contra BAYES na mesma idade:
- 26 deles em ℓ = 1 s, concentrados em PQ e PC;
- magnitude de 1 a 2,5 ms;
- 9 células.

Interpretação: em idade grande, o MC de BAYES (que ignora os próprios despachos futuros e congela a CPU no contexto) é
**subótimo** por alguns ms. Como **8,3% < 10%**, o protocolo não interrompe a análise. No entanto:
- as afirmações "ℓ\*\* < 1 s" são **aproximadas**;
- a fronteira em 0,25 s (BAYES vence BEST) é robusta a esse viés, porque um BAYES melhor só a tornaria mais favorável.

Em ℓ = 0, STALE@0 = O_INST é melhor que BAYES@0 (−0,67 ms), como esperado: o Oracle conhece as chegadas exógenas
futuras. Esse caso não entra na contagem de violações, que considera só as regras operacionais.

## 5. Fatores (efeitos principais descritivos, codificação ±1, resolução IV)

| Contraste | Carga alta | V2 | T = 1 s | Demanda média | RTT (linear, por +30 ms) |
|---|---|---|---|---|---|
| K1 PC@0,5 − BEST | +5,2 | +3,0 | −2,5 | −10,2 | +1,3 |
| K1 EWMA@0,5 − BEST | +6,0 | +3,4 | −3,8 | −6,4 | −0,7 |
| K3 EWMA@1 (envelhecimento) | +4,8 | +4,3 | −4,6 | −3,1 | +2,0 |
| F BAYES@0,25 − BEST | −1,1 | −2,4 | −1,7 | +1,6 | −1,4 |
| R (regret de BEST) | +4,4 | 0,0 | +2,6 | −12,8 | +9,0 |

**Leitura:**
- **Intensidade e variabilidade** aumentam o custo de envelhecimento e o prejuízo da antecipação causal.
- **T = 1 s** o reduz, porque a informação já é velha (a idade adicional pesa menos) e BEST piora.
- **Demanda média** quase elimina as diferenças, porque a nuvem domina e há poucas trocas.
- **RTT maior** aumenta o regret (+9 ms por +30 ms), isto é, aumenta a oportunidade de troca. Ao mesmo tempo, aproxima
  BAYES@0,25 de vencer BEST.
- Este efeito do RTT é estimado **sem confundimento com a semente**, ao contrário do E1.
- As regiões em que uma decisão antecipada **com informação perfeita do estado** venceria são carga alta, V2 e T = 1 s
  (H2, parcialmente confirmada). Mesmo assim, só com idade ≤ 0,25 s.

## 6. Hipóteses

| | Resultado |
|---|---|
| H1: o envelhecimento custa e cresce com ℓ | **Confirmada** em todas as células (F_aging > 0, crescente) |
| H2: BAYES antecipado vence BEST só onde M é grande | **Parcial.** Vence com 0,25 s em 10 de 24 células (carga alta/V2/T = 1 s e baixa-V2-T1), nunca com 1 s |
| H3: os preditores causais não vencem BEST com ℓ ≥ 0,5 | **Confirmada.** Não vencem em nenhuma idade ≥ 0,25 |
| H4: K5 pequeno em carga baixa | **Confirmada para EWMA** (+0,7 ms). **Refutada para PC** (+6,6 a +10 ms, por viés de seleção) |
| H5: STALE pior que EWMA sob cronograma fixado | **Confirmada** em 3 de 4 combinações. Inconclusiva em unc com L = 0,05 |

## 7. Limites fundamentais e condições para benefício (síntese)

1. **Por informação, uma decisão antecipada nunca vence uma imediata com a mesma fonte.** Ela só pode vencer por
   **modelo** (M_h > 𝒜(ℓ)). No E2, a lacuna existe (M ≈ 22 ms), mas os preditores causais simples não a fecham. O que a
   fecha é o **trabalho remanescente verdadeiro nas filas**, que a telemetria de contagem não informa.
2. **O custo de envelhecimento cresce rapidamente** quando o estado varia rápido (V2) e quando a informação era fresca
   (T = 0,25 s). Com o estado verdadeiro, a janela de benefício termina **entre 0,25 e 1 s**.
   - Um decisor bloqueante com latência ≥ ~1 s (no E1, o LLM local levou em média ~0,35 s de parede por chamada) não tem
     espaço neste mundo.
   - Mesmo com 0,25 s, só haveria benefício se ele fosse tão bom quanto um preditor com o estado verdadeiro.
3. **A métrica relevante é a telemetria, não o decisor.** O maior ganho potencial (R ≈ 22 ms) está em **informar o
   trabalho remanescente**: a fila em ms, e não em número de jobs. Isso vale também para a decisão imediata.
4. **O efeito acumulado importa para preditores adaptativos.** Os resultados de um passo não substituem a avaliação em
   malha fechada.

## 8. Limitações

- Mundo sintético sem calibração física.
- Fração 2^(4−1), com interações de 2ª ordem confundidas aos pares.
- BAYES aproximado (§4).
- BEST selecionado com 5 sementes. Em 5 células, uma regra imediata causal (PQ, PQ0 ou PC) venceu BEST em OL na idade 0
  (−0,4 a −3,1 ms). Logo BEST nem sempre é a melhor imediata, o que **favorece** as regras antecipadas nas comparações.
  Mesmo assim, nenhuma venceu BEST com ℓ ≥ 0,25.
- Os resumos por execução guardam médias e somas por blocos de 30 s, não registros por pedido. O desenho é reproduzível
  pelas sementes.

---

## Errata (quarta etapa, 22/12/2026)

Detalhes em `CONTINUUM_V2_PCQS_CROSSAUDIT.md`.

1. **Peso da penalidade.** O protocolo diz "J = e2e + 3·max(0, e2e − D)", mas o código usa `snapshot.PENALTY_W` = **1**.
   Todos os números deste relatório estão corretos para w = 1. O protocolo congelado não foi editado.
2. **ICs agregados.** As células de RTT de um perfil compartilham sementes, e o bootstrap estratificado por célula
   ignorava essa correlação. Com bootstrap por agrupamento de sementes, os ICs agregados ficam **10–38% mais largos**.
   Por exemplo, BAYES@0,25 − BEST: [−2,13; −1,48] em vez de [−2,10; −1,51]; R: [22,10; 22,88]. **Nenhuma conclusão e
   nenhum critério muda.** Os ICs por célula não são afetados.
3. **Interpretação de §7.3** ("informar o trabalho remanescente"). A revisão da Aira e a auditoria mostram que o ganho
   do trabalho exato **reportado periodicamente** sobre a contagem é bem menor que M:
   - ≈ 1,8–2,0 ms com a composição corrigida;
   - até 5 ms com a idade corrigida.
   O ganho de ~22 ms exige o estado **no instante** da decisão. A frase "o maior ganho potencial está em informar o
   trabalho remanescente" deve ser lida como um limite com informação privilegiada, não como o ganho de um campo
   periódico.
