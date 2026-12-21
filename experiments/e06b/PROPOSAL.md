# E0.6b — validação independente dos estimadores de incerteza v1 (proposta para pré-registro)

Status: **PROPOSTA, não aprovada. Nenhum dado da E0.6b foi coletado.** Depois de aprovada, esta versão será commitada antes da coleta, como foi feito com a E0.5 em `fefaf18`.

Contexto: a E0.6a foi exploratória e reutilizou a E0.5, que já tinha sido analisada (ver `reports/E06A_RESULTS.md`). Os candidatos v1 foram congelados em `models/freshbind-v1` (hashes em `MANIFEST.json` e `SHA256SUMS`) **antes** de qualquer dado da E0.6b. O objetivo principal do artigo, *Uncertainty-Aware Service Binding in the IoT Computing Continuum*, é mostrar a **utilidade da incerteza para decisões de binding**. Por isso o endpoint primário da E0.6b é decisional; a precisão do estimador é endpoint co-primário.

## Candidatos congelados (somente leitura)

| Id | Artefato | Informação usada |
|---|---|---|
| Age-only v1 | `age_only.json` | idade |
| TE-A | `te_a.json` | últimas 8 mensagens entregues (sem payload) |
| TE-B | `te_b.json` + `freshbind/dfunction.py` | curva D(τ) local de 120 s, **7 bytes** |
| GB-rel-B (primário) | `gb_rel_b.portable.json` | features relativas A + B (sem CPU absoluta) |
| GB-rel-A (secundário) | `gb_rel_a.portable.json` | features relativas A |
| CPU-GB (comparativo) | `cpu_gb_rel_b.portable.json` | preditor direto de u(t), resíduo sobre o último valor |
| Referências | `models/freshbind-v0` e o adendo (GB A3, Stat, Age-only v0), constante | — |

Regras de decisão avaliadas offline (definidas em `experiments/e06a/decision_sim.py` e implementadas no testbed em `freshbind/testbed/policies.py`):

- `last_value`;
- `unc_X`: minimiza E[c(U)] com U ~ Laplace(último valor, r̂_X);
- `cpu_gb`: c(ĉ);
- `cpu_unc_te_b`: E[c(U)] com U ~ Laplace(ĉ, r̂_TE-B);
- `oracle`.

## Matriz física: 120 execuções

| Fator | Níveis | Motivo |
|---|---|---|
| Dispositivo | ROS (Pi 4), Jetson Nano (5 W), LuffyUB (núcleos 4–7) | mesmos nós |
| Nível médio | **30, 45, 65, 80%** | intermediários não usados no desenvolvimento; 45% perto de 50; 80% fora da faixa de 20–75% |
| Amplitude | **8 e 18 pp, independente do nível** | desfaz o confundimento nível × amplitude da E0.5 |
| Dinâmica (inédita) | onda triangular (períodos de 30–90 s), troca de regime em dois estados (permanência exponencial de 20 s), AR(1) (φ ∈ {0,8; 0,9; 0,95}), trens de rajadas agrupadas, **mudança de nível no meio da execução** | dinâmicas e mudanças de regime ausentes da E0.2 e da E0.5 |

- São 3 × 4 × 2 × 5 = **120 execuções**, uma por combinação.
- O agendamento depende **também do dispositivo** (`freshbind/testbed/e06b_profiles.py`, semente 301), então nenhuma execução compartilha traço exógeno. Isso elimina o vazamento detectado na E0.6a.
- 120/120 agendamentos foram verificados: média igual à nominal (±0,005) e valores em [0, 1].
- Mecanismo, amostragem (250 ms), aquecimento (60 s) e duração (300 s) iguais aos da E0.5.
- Os 3 dispositivos rodam em paralelo, e dentro de cada um a ordem é aleatória com semente 2706.
- Tempo estimado: 40 × 6,2 min ≈ **4,2 h**.
- **Blocos** para inferência: dispositivo × nível (12 blocos, cada um com 10 execuções).

## Endpoints e critérios de aprovação (pré-especificados)

**P1, decisional (primário).** Simulação offline de binding com os traços físicos da E0.6b:

- k = 3 nós de execuções distintas, mesmo intervalo de monitoramento, custo convexo c(u) = 1/(1 − u), 30.000 instâncias por intervalo;
- intervalos de 5, 15 e 30 s;
- métrica: regret relativo ao Oracle;
- IC 95% por bootstrap de blocos (as instâncias são reamostradas a partir de execuções de blocos reamostrados).

Aprovação para integrar a incerteza no binding (E1), exigindo **as duas condições**:

- (a) `cpu_unc_te_b` reduz o regret frente ao `cpu_gb` em ≥ 10% (relativo) nos intervalos de 15 e 30 s, com IC 95% excluindo 0;
- (b) `unc_te_b` **ou** `unc_te_a` reduz o regret frente ao `last_value` em ≥ 20% (relativo) a 15 e 30 s, com IC 95% excluindo 0.

Na E0.6a exploratória (LOSO), os valores foram: (a) −21%/−21%; (b) −35%/−32% (TE-B).

**P2, estimação (co-primário).** MAE por execução, média dos blocos.

- Critério: TE-A, TE-B e GB-rel-B reduzem o MAE frente ao Age-only v1 em ≥ 1,5 pp e em ≥ 10/12 blocos.
- Calibração: ECE ponderado ≤ 2 pp para TE-B e GB-rel-B.

**Secundários:**

- absoluto × relativo (v0 GB A3 contra GB-rel-B);
- estratos por nível (incluindo 45% contra demais), amplitude, dinâmica, dispositivo, intervalo e idade;
- mudança de nível: erro nos 60 s após a mudança;
- preditor de CPU contra persistência;
- regra pessimista contra custo esperado;
- custo de inferência por dispositivo (já medido; ver o relatório).

**Regras de decisão após a E0.6b:**

1. P1 aprovado → a E1 inclui `unc_te_b` e `cpu_unc_te_b` (e `unc_te_a`) como estratégias principais.
2. P1 reprovado e P2 aprovado → a incerteza é estimável, mas não demonstrou utilidade decisional. A E1 segue com os baselines, e as estratégias de incerteza entram como braço secundário. O resultado é reportado.
3. P1 e P2 reprovados → interrompe-se a integração dos estimadores no binding, e o artigo reporta o resultado negativo.

Nenhum candidato será reajustado, recalibrado ou selecionado com dados da E0.6b. Variantes não listadas acima não entram na análise confirmatória.

## Falhas e exclusões

As regras são as da E0.5:

- execução completa (1.200 amostras, `#META`, `#END`, hash conferido);
- média observada dentro de ±5 pp da média do agendamento;
- ROS com `throttled=0x0`.

Uma violação gera **uma** repetição; o original é preservado. A análise primária usa as execuções válidas, e a de sensibilidade, todas as originais.

O Jetson tem viés conhecido de +3,6 pp a 20%. Com o nível mínimo de 30%, o viés esperado é menor, mas qualquer exclusão será relatada.

O ROS registrou desligamentos abruptos recorrentes (boots de 11, 14 e 20/12). Uma interrupção durante a execução invalida só aquela execução, que é repetida.

## Smoke prévio (autorizado sem a campanha)

Uma execução de 60 s por dinâmica a 45% e 18 pp por dispositivo (15 no total), seguindo o critério de ±5 pp. Os dados do smoke não entram na análise.

## Registro do smoke dos geradores (21/12/2026; dados fora da análise)

- 15/15 execuções (5 dinâmicas a 45% e 18 pp × 3 dispositivos, 60 s) dentro de ±5 pp do agendamento. Desvio: ROS +0,01 a +0,08 pp; Jetson +0,47 a +1,62; LuffyUB +1,15 a +1,68. ROS com `throttled=0x0`. Ver `analysis/e06b-prep/validation.csv`.
- O viés do LuffyUB está maior que na E0.5 (+0,15 pp a 50%). Hipótese: o Ollama mantinha o qwen3.6:35b carregado (`keep_alive`) durante o smoke. **Pré-condição da campanha:** descarregar os modelos do Ollama no LuffyUB (`keep_alive=0`) e não rodar outras cargas no host.
