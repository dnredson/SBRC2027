# FreshBind E0.5 — validação independente dos modelos congelados (07/12/2026)

**Resumo.** O resultado é negativo. Nas 107 execuções físicas válidas da E0.5 (3 dispositivos, perfis e níveis não vistos), **todos os preditores que usam a última CPU generalizam pior que o Age-only**. O GB A3 (FreshBind-ML) piora o MAE em **+2,35 pp** frente ao Age-only, em **0/9 blocos** (Wilcoxon exato p = 0,0039; Holm p = 0,027). O FreshBind-Stat piora em +2,26 pp, também em 0/9. Os dois **falham no critério de utilidade pré-registrado**. A causa identificada é que os modelos aprenderam o mapeamento **nível de CPU → dinâmica** dos perfis sintéticos da E0.2, em que todos os perfis tinham média de 50%. Eles acertam perto de 50% e superestimam fortemente o risco nos níveis não vistos. Não há evidência de aprendizado transferível de dinâmica temporal.

Protocolo pré-registrado no commit `fefaf18`, antes da coleta: [`experiments/e05/PROTOCOL.md`](../experiments/e05/PROTOCOL.md). Dados brutos: `data/e05/freshbind-e05-raw.tar.gz` (SHA-256 em `data/e05/`). Tabelas e figuras: [`analysis/e05`](../analysis/e05).

## Execução

- 108/108 execuções completas, sem falhas de coleta. Duraram das 19:08 às 22:45, com os três dispositivos em paralelo e ordem aleatória pré-registrada.
- Critério de média (±5 pp): 107/108. A exceção foi `jetson-burst-20-202` (+5,14 pp). A repetição prevista no protocolo deu +5,24 pp e a execução **segue inválida**. O desvio é sistemático: no Jetson a 20%, o overhead do coletor desloca a média em +4,0 pp (média de 9 execuções). Nos demais níveis e dispositivos, o desvio médio fica entre −0,04 e +1,44 pp.
- ROS com `get_throttled=0x0` em todas as 36 execuções (temperatura final de 38–53 °C). Jetson a 26,5–30,5 °C; LuffyUB a 38–66,5 °C.
- Foram 1,6 milhão de decisões reconstruídas pelo replay da E0.3 sem alterações. A análise primária usa 107 execuções; a de sensibilidade (108 originais) dá os mesmos resultados, com diferença ≤ 0,03 pp no MAE global.

## Desempenho global (MAE médio por execução, pp; ECE ponderado, pp)

| Modelo | E0.5 MAE | E0.4 LOSO MAE | Razão | ECE E0.5 |
|---|---:|---:|---:|---:|
| Age-only (Ridge) | **14,32** | 18,76 | 0,76 | 6,40 |
| Lookup só de idade (AoI) | **14,27** | 18,77 | 0,76 | 6,23 |
| Constante (média da E0.2) | 16,16 | 21,41 | 0,75 | 6,33 |
| FreshBind-Stat | 16,58 | 14,96 | 1,11 | 9,86 |
| GB A3 (FreshBind-ML) | 16,67 | 14,62 | 1,14 | 10,44 |
| RF A3 | 17,20 | 13,96 | 1,23 | 11,28 |
| GB A6 (candidato da E0.3) | 17,63 | 14,61 | 1,21 | 11,43 |

A ordem da E0.4 **se inverteu**. Os modelos baseados só em idade melhoram em relação à E0.2, porque os alvos da E0.5 são menores (média de 9,7 contra 16,0 pp). Os modelos com última CPU pioram 11–23% e ficam **piores que a constante**.

## Contrastes pré-especificados (9 blocos dispositivo × semente; Wilcoxon exato; Holm)

| Contraste | ΔMAE médio [mín, máx] | Blocos melhores | p (Holm) | Execuções melhores |
|---|---:|---:|---:|---:|
| GB A3 − Age-only | +2,35 [+1,81, +2,52] | 0/9 | 0,027 | 15/107 |
| FreshBind-Stat − Age-only | +2,26 [+1,96, +2,62] | 0/9 | 0,027 | 16/107 |
| GB A3 − FreshBind-Stat | +0,09 [−0,16, +0,33] | 2/9 | 0,129 | 43/107 |
| RF A3 − GB A3 | +0,53 [−0,09, +0,95] | 3/9 | 0,109 | 28/107 |
| GB A6 − GB A3 | +0,95 [+0,76, +1,12] | 0/9 | 0,027 | 4/107 |
| GB A3 − lookup AoI | +2,40 | 0/9 | 0,027 | 15/107 |

**Critério de utilidade** (ΔMAE ≤ −2 pp e melhora em ≥ 8/9 blocos): **não atendido** pelo GB A3 nem pelo FreshBind-Stat, contra o Age-only e contra o lookup AoI.

## Onde e por que os modelos falham

- **Dispositivo.** A piora do GB A3 é parecida no ROS (+2,49), no Jetson (+2,11) e no LuffyUB (+2,47 pp). O hardware não é o fator determinante; a falha vem da mudança na distribuição da carga.
- **Nível de utilização.** É o fator dominante:

  | Média nominal | Age-only | GB A3 | FreshBind-Stat | RF A3 | GB A6 |
  |---|---:|---:|---:|---:|---:|
  | 20% | 13,73 | 19,27 | 18,07 | 20,23 | 21,11 |
  | 50% (visto no treino) | 15,11 | **12,56** | 12,88 | 12,72 | 12,94 |
  | 75% | 14,09 | 18,26 | 18,82 | 18,75 | 18,93 |

- **Dependência de 50%.** Com última CPU em 45–55%, o GB A3 prevê 3,0 pp e o observado é 3,9. Em 0–10%, prevê 28,2 contra 8,4 observados; em 90–100%, 30,3 contra 14,3. No perfil estável, o GB A3 tem MAE de 1,59 pp a 50%, mas de 19,3 pp a 20% e 18,3 pp a 75%: o modelo associa níveis distantes de 50% às transições abruptas que, na E0.2, eram a única forma de chegar a esses níveis. O padrão é o mesmo nas árvores e no lookup (`last_cpu_dependence.png`).
- **Perfis periódico e aleatório.** No agregado, o GB A3 também fica pior que o Age-only no periódico (13,94 contra 9,93) e no aleatório (15,39 contra 11,86). Só vence a 50% no periódico e quase empata a 50% no aleatório (12,59 contra 12,60).
- **Histórico.** Sob mudança de distribuição, o histórico em janela **piora** o desempenho (GB A6 − GB A3 = +0,95 pp, 0/9 blocos).
- **Calibração.** Os modelos com última CPU superestimam o risco fora de 50% (ECE de 9,9–11,4 pp). O Age-only também se descalibra nos intervalos longos: a 15 e 30 s, prevê mais erro do que ocorre e fica pior que a constante (18,9 contra 16,5; 19,9 contra 17,4 pp). A curva de risco por idade foi aprendida com dinâmicas mais violentas que as da E0.5. Ver `calibration.png` e `predicted_vs_observed.png`, este último feito só com previsões da E0.5.
- **Intervalo de transmissão.** A 1 s, todos os modelos ficam entre 4,8 e 7,5 pp. A diferença entre eles cresce com o intervalo.

## Custo de inferência por dispositivo (JSON portátil; p50, µs)

Age-only: 1,9 (ROS), 10,2 (Jetson) e 0,2 (LuffyUB). FreshBind-Stat: 9,6 / 44,3 / 1,0. GB A3: 106 / 405 / 12,9. RF A3: 112 / 397 / 11,3. GB A6: 122 / 473 / 12,3. A carga do modelo foi medida à parte: a RF A3 leva 62 ms no Jetson. Os modelos mais baratos foram também os mais precisos na E0.5. Detalhes em `reports/E05_PREP_DEVICES_CALIBRATION.md`.

## Conclusões e implicações

1. **O FreshBind-ML v0 (GB A3) e o FreshBind-Stat v0 não generalizam** para níveis de utilização e dinâmicas não vistos, em nenhum dos três dispositivos. As decisões metodológicas anteriores, que eram a escolha do candidato A3 e a seleção sobre a E0.2, são preservadas como registro. Os modelos continuam congelados e **não serão reajustados com dados da E0.5**.
2. A E0.4 já mostrava que o histórico não contribuía. A E0.5 acrescenta que o ganho atribuído à última CPU era **específico do conjunto de treino**. O artigo não deve afirmar que o modelo aprende dinâmica temporal.
3. A informação de idade generaliza melhor, mas o seu nível de risco depende da distribuição das dinâmicas. Para binding, o que importa é a **ordenação relativa entre nós**, e não o valor absoluto, mas isso ainda precisa ser medido na E1.
4. Para um eventual FreshBind-ML v1, o treino precisa cobrir vários níveis e dinâmicas: E0.2 + E0.5, com features invariantes ao nível ou normalização por nível. Como a E0.5 deixaria de ser independente, **seria necessária uma nova campanha confirmatória (E0.6)** antes de qualquer alegação. Essa decisão fica para a revisão científica.

## Limitações

- Mesma família de geradores sintéticos (burner por duty cycle); sem carga real de aplicação nos traços.
- Viés de +4 pp do Jetson a 20%.
- LuffyUB restrito a 4 núcleos, com o orquestrador nos demais.
- Replay com entrega instantânea.
- Os 9 blocos limitam o poder estatístico dos contrastes pequenos (RF − GB, GB − Stat).
