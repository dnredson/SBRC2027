# E0.6a — estimação robusta da incerteza da telemetria (exploratória)

Artigo: *Uncertainty-Aware Service Binding in the IoT Computing Continuum*. FreshBind continua só como identificador interno.

**Natureza.** Todos os resultados abaixo são **exploratórios**. A E0.6a usa como dados de desenvolvimento a E0.2 e a E0.5, que já tinham sido analisadas antes de os estimadores v1 serem desenhados. Nenhum número aqui confirma generalização; a confirmação fica para a E0.6b (`experiments/e06b/PROPOSAL.md`). Os modelos v0, os pré-registros e os resultados negativos anteriores ficaram intactos.

## Resumo

1. **Diagnóstico da E0.5.**
   - A previsão dos modelos v0 é função do nível de CPU e **ignora a volatilidade realizada**, enquanto o erro real acompanha a volatilidade.
   - Só 6,1% das decisões da E0.5 caíram em regiões pouco cobertas pela E0.2: houve **concept shift**, e não principalmente extrapolação.
   - Nível e amplitude estão confundidos no desenho da E0.5, então a causalidade do nível não pode ser afirmada.
2. **Features relativas generalizam.** Estimadores com volatilidade relativa (TE-A, TE-B, GB relativo) reduzem o MAE frente ao Age-only em **2,5–3,1 pp em 14/14 grupos** no esquema sem vazamento (LOSO). No esquema mais estrito (dispositivo e semente disjuntos), o **TE-A sem parâmetros é o melhor** (8,38 pp contra 8,45 do GB-rel-B).
3. **A CPU absoluta prejudica sob mudança de nível.** No leave-one-level-out, as variantes com CPU absoluta vão a 13,6–17,3 pp, contra 9,3–9,9 das relativas.
4. **A incerteza melhora decisões** na simulação offline de binding, com 3 nós e telemetria a 30 s. O Last Value tem regret de 73,6%. A política ciente da incerteza com o descritor de 7 bytes cai para 49,9%, a reconstrução de CPU para 40,1%, e **a reconstrução combinada com a incerteza para 31,7%**. Os modelos v0 pioram as decisões (88,3%).
5. **Limites.** Não há ganho nas rajadas (o TE-B piora) nem no perfil aleatório. O ganho vem sobretudo de reconhecer regimes calmos e periódicos, a partir de 5 s.

## Auditoria (itens 1 e 3 da instrução)

| Verificação | Resultado |
|---|---|
| Integridade | 4 esquemas originais (24 folds) com predições OOF, logs de seleção por fold e checkpoints; 2 esquemas adicionais da auditoria (17 folds) |
| **Separação dos grupos físicos** | **Problema encontrado.** Na E0.5, o agendamento de carga é função de (perfil, nível, semente), **não do dispositivo**: 23 de 33 agendamentos são idênticos nos 3 dispositivos, e os estáveis são compartilhados por 9 grupos. **O LOGO e o LODO compartilham traços exógenos entre treino e teste.** Os dois foram preservados como executados, e acrescentei **LOSO** (deixa fora todos os dispositivos de uma semente) e **LODSO** (teste com dispositivo e semente disjuntos do treino), com seleção interna também agrupada por semente. O LOSO é o esquema primário deste relatório. |
| Causalidade | Testes de perturbação: alterar amostras ou mensagens posteriores à observação não muda nenhuma feature (`experiments/e06a/test_e06a.py`); idade ≥ 0 e observação ≤ decisão em todas as linhas. Não há perfil, semente, nível nominal nem parâmetro do gerador entre as features. |
| Seleção de hiperparâmetros | Só em partições internas (GroupKFold por grupo físico; por semente no LOSO/LODSO). **O GB escolheu a maior capacidade do grid (profundidade 6, folha 200) em 100% das seleções**, ou seja, o ótimo pode estar fora do grid. O TE-B escolheu janela de 120 s com interpolação linear (extrapolação `cap` × `power` dividida). O TE-A escolheu a escala linear em 24/24. |
| Regularidade da amostragem | Em 175 mil intervalos, só 2 desviam mais de 10% de 250 ms (LuffyUB; máximo 0,39 s). A média é 0,2500 s em todos os dispositivos (`analysis/e06a/audit`). |
| Offline × `freshbind/dfunction.py` | Idênticos com amostragem regular (teste unitário). Nos traços físicos, a janela por contagem do dispositivo contra a janela por tempo offline difere em no máximo **0,20 pp** em D(τ) (p99 0,13) e 0,17 pp no risco, abaixo da quantização de 0,5 pp do payload. As features online do controlador e do agente (`freshbind/causal_features.py`) reproduzem as offline (testes). |
| Reutilização da E0.5 | A E0.5 já tinha sido analisada: o desenho das features, a escolha das variantes e a interpretação foram influenciados por ela. **Nenhum resultado da E0.6a é confirmatório.** |

## 1. Diagnóstico da mudança de distribuição (Frente B; `analysis/e06a/diagnosis`)

**Evidência empírica:**

- **Nível × volatilidade.** Dentro do estrato de volatilidade realizada de 1–3 pp/passo, o risco previsto pelo GB A3 v0 vai de 2,9 a 28,1 pp conforme o nível, enquanto o observado fica entre 3,7 e 13,4. Num mesmo nível (15–30%), o observado varia de 0,8 a 18,8 pp entre os estratos de volatilidade, e o previsto fica em ~21 nos três.
- **Cobertura.** 93,9% das decisões da E0.5 caem em células (nível × volatilidade das mensagens) bem cobertas pela E0.2, e mesmo nelas o v0 erra (16,9 contra 14,6 pp do Age-only). O alvo médio caiu de 16,0 para 9,7 pp, e o desvio-padrão histórico, de 14,2 para 7,2.
- **Estável × dinâmico.** A vitória do v0 a 50% vem do perfil estável (1,6 pp). Nos dinâmicos a 50%, o v0 já é pior que o Age-only (16,2 contra 15,2).
- **Calibração.** Todos os modelos superestimam o risco na E0.5, o Age-only inclusive (+6,3 pp de viés), com o maior viés na idade de 5–15 s.
- **Escassez de histórico.** A janela de 10 s do orquestrador fica 100% indisponível a 15 e 30 s, e 46% a 5 s.
- **Jetson.** Perfil estável a 20%: +4,4 pp no nível, desvio-padrão da CPU 1,9 contra ~0,9 nos outros dispositivos e piso do alvo 2,2 contra 0,8–0,9 pp. É um efeito pequeno perto dos erros do v0 (~18 pp).

**Hipóteses (não controladas):** os modelos v0 aprenderam o mapeamento nível → dinâmica específico da E0.2. Na E0.5, a amplitude é proporcional a min(m, 1−m), então nível e amplitude estão confundidos. A E0.6b varia os dois de forma independente.

## 2. Features, cenários e estimadores (Frentes C e D)

- **Cenário A** (só o orquestrador; últimas 8 mensagens): idade, intervalo, número de mensagens, desvio, |Δ| consecutivo médio, último valor centralizado, tendência, autocorrelação, |Δ| nas defasagens de 1, 2 e 4 mensagens, e função D nas defasagens de mensagem.
- **Cenário B** (dispositivo, 4 Hz): estatísticas da janela local de 60 s e **D(τ) = média de |U(t) − U(t−τ)|** para τ ∈ {0,25; 1; 2; 5; 10; 15; 30} s, nas janelas de 30, 60 e 120 s. D(30 s) não é estimável na janela de 30 s (0% de cobertura).
- **TE-A:** D_A(1 mensagem) × idade/T. **TE-B:** D(idade) interpolado da curva local, linear até 0 abaixo de 0,25 s e mantido constante acima de 30 s.
- **Custo do TE-B no dispositivo** (`freshbind/dfunction.py`, incremental): atualização por amostra de 11 µs (ROS), 56 µs (Jetson) e 1 µs (LuffyUB), ou ≤ 0,02% de um núcleo a 4 Hz. **Payload de 7 bytes** (uint8, passo de 0,5 pp); estado de ~490 valores. A quantização não altera o MAE (Δ ≤ 0,01 pp).

## 3. Validação agrupada (Frente E; MAE do risco em pp, média dos folds)

| Esquema | Constante | Age-only | TE-A | TE-B | GB idade+CPU | GB A rel | GB A abs | GB B rel | GB B abs |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| LOGO¹ | 15,16 | 13,34 | 10,85 | 10,88 | 11,51 | 10,41 | 10,22 | 9,79 | 9,70 |
| LODO¹ | 14,19 | 12,45 | 9,81 | 9,97 | 11,26 | 9,55 | 9,50 | 9,14 | 9,15 |
| LOLO (nível) | 13,47 | 11,99 | **8,89** | 9,25 | 17,26 | 9,86 | 16,03 | 9,74 | 13,56 |
| LOPO (dinâmica) | 15,74 | 14,11 | **10,92** | 11,07 | 14,48 | 13,47 | 14,49 | 12,07 | 12,99 |
| **LOSO (primário)** | 16,83 | 14,93 | 12,71 | 12,52 | 12,81 | 12,21 | 12,07 | 12,02 | 11,91 |
| **LODSO (estrito)** | 13,12 | 11,39 | **8,38** | 8,75 | 10,29 | 8,76 | 8,61 | 8,45 | 8,44 |

¹ Com vazamento de agendamento exógeno (ver a auditoria).

**Diferenças pareadas por grupo (LOSO, 14 grupos)** contra o Age-only reajustado por fold:

- TE-A: −2,59 pp [−3,30; −1,39], 14/14 grupos;
- TE-B: −2,53, 14/14;
- GB-A-rel: −2,73, 14/14;
- GB-B-rel: −3,00, 14/14;
- GB-B-abs: −3,06, 14/14.

Entre os candidatos:

- GB-B-rel − TE-B = −0,48 (14/14);
- TE-B − TE-A = +0,06 (5/14), um empate;
- GB-A-abs − GB-A-rel = −0,16 (12/14);
- GB-B-abs − GB-B-rel = −0,06 (8/14).

Nos grupos da E0.5, todos os v1 ficam em 8,3–8,8 pp, contra **16,9 do v0 GB A3** e 11,5 do Age-only.

**Absoluto × relativo.** Dentro da distribuição, a CPU absoluta acrescenta até 0,2 pp. **Sob mudança de nível (LOLO), ela é prejudicial**: o GB idade+CPU vai a 17,3, contra 9,7 do GB-B-rel. As variantes relativas são as que generalizam.

**Estratos (LOSO):**

- O ganho aparece no estável (10,2 → 0,7 pp) e no periódico (8,9 → 6,3–7,0).
- **É praticamente nulo no aleatório** (11,2 → 10,9) e **ausente nas rajadas** (19,3 → 19,1–20,8; o TE-B piora).
- Aparece a partir de T = 5 s (a 1 s, todos ficam em ~3,9).
- Por nível: a 20%, o TE-A dá 5,96 contra 9,93 do Age-only e 19,5 do v0.
- Calibração (ECE): GB-B-rel 0,36, TE-B 0,72, Age-only 0,53, **TE-A 3,55**. O TE-A ordena bem, mas tem escala descalibrada.

## 4. Predição direta de CPU (Frente F)

O baseline estima u(t) diretamente, em vez do erro. Ele foi inspirado no princípio de *predictive load awareness* de Hamid, Boujelben e Zarai (2026, *Network* 6(3):69, DOI 10.3390/network6030069). O PDASS, avaliado lá em simulador, usa EWM, filtro de Kalman ou AR(p) sobre snapshots atrasados. **Esta implementação não é uma reprodução do PDASS:** é um GB de resíduo com as mesmas features causais, comparado com persistência, média e tendência.

| Esquema | Persistência | Tendência local | Tendência por mensagens | GB-A rel | GB-B rel | GB-B abs |
|---|---:|---:|---:|---:|---:|---:|
| LOSO | 13,67 | 14,25 | — | 13,07 | **12,72** | 12,56 |
| LODSO | 9,82 | 10,73 | — | 9,57 | **9,10** | 9,24 |
| LOLO | 10,09 | 10,89 | 10,87 | 10,42 | 10,33 | 17,01 |

A reconstrução melhora pouco a persistência no MAE (−0,7 a −1,0 pp) e colapsa sob mudança de nível quando usa CPU absoluta. Ainda assim, ela se mostrou valiosa para as decisões (seção 5).

## 5. Utilidade decisional (simulação offline de binding; `experiments/e06a/decision_sim.py`)

Configuração:

- 3 nós sorteados de execuções distintas da E0.5, com **agendamentos exógenos distintos**, mesmo intervalo e fases diferentes;
- custo convexo c(u) = 1/(1 − u);
- predições OOF do LOSO;
- 30.000 instâncias por intervalo;
- métrica: regret relativo ao Oracle.

| Política | T = 1 s | 5 s | 15 s | 30 s |
|---|---:|---:|---:|---:|
| Last Value | 10,2% | 32,6% | 61,0% | 73,6% |
| Incerteza, Age-only | 10,1% | 32,0% | 58,2% | 71,0% |
| Incerteza, TE-A | 9,1% | 24,7% | 48,0% | 62,6% |
| Incerteza, TE-B (7 B) | 9,4% | 22,5% | 39,6% | 49,9% |
| Incerteza, GB-B-rel | 9,5% | 23,0% | 39,2% | 47,2% |
| Pessimista (último + r̂), TE-B | 9,0% | 23,9% | 42,6% | 52,5% |
| CPU reconstruída (GB-B-rel) | 9,8% | 24,9% | 38,4% | 40,1% |
| **CPU reconstruída + incerteza TE-B** | **8,6%** | **16,6%** | **27,7%** | **31,7%** |
| v0 GB A3 (incerteza) | 10,0% | 34,1% | 69,8% | 88,3% |

Com 2 nós, o padrão é o mesmo (a 30 s: LV 51,7%, TE-B 41,9%, CPU 35,7%, combinação 28,0%).

Leitura:

- A incerteza acrescenta valor **além** da reconstrução de estado.
- A regra de custo esperado supera a pessimista.
- Estimadores mal especificados (v0) são piores que não usar incerteza.

Ressalvas:

- Na combinação, r̂ estima |U − último|, e não |U − ĉ|: é uma aproximação declarada.
- Os nós são homogêneos e o custo é sintético.
- Não há interação real entre decisões e carga (offline). A E1 mede isso no testbed.

## 6. Custo por dispositivo (candidatos v1, p50 por chamada)

| Candidato | ROS | Jetson (Py 3.6) | LuffyUB |
|---|---:|---:|---:|
| Age-only | 2,6 µs | 12,7 µs | 0,2 µs |
| TE-A | 2,8 µs | 11,7 µs | 0,3 µs |
| TE-B (a partir de 7 B) | 36 µs | 102 µs | 3,2 µs |
| GB-rel (300 árvores, prof. 6) | 1,16 ms | 3,78 ms | 93 µs |
| CPU-GB | 1,14 ms | 3,59 ms | 92 µs |
| Custo esperado (41 pontos) | 43 µs | 234 µs | 4,4 µs |

Carga dos 6 artefatos: 181 ms (ROS), 321 ms (Jetson), 24 ms (LuffyUB). O GB ocupa ~0,9 MB de JSON por modelo.

## 7. Candidatos congelados (`models/freshbind-v1`; hashes em `MANIFEST.json`)

São Age-only v1, TE-A, TE-B (7 B), GB-rel-B (primário), GB-rel-A (secundário, sem payload) e CPU-GB (comparativo).

- Escolhidos por critérios de robustez fixados nas partições internas, e não pelo melhor agregado.
- Treinados em toda a base de desenvolvimento (508 mil decisões, 127 execuções).
- Exportação portátil idêntica ao sklearn (diferença 0,0).
- Funcionam no Python 3.6.9 do Jetson.

## Limitações

- Exploratório, com reutilização da E0.5 já analisada e LOGO/LODO com vazamento de agendamento (o LOSO/LODSO corrige).
- Grid de GB no limite.
- Um único mecanismo de carga sintética (burner por duty cycle).
- Não há carga real de aplicação nos traços.
- A simulação de decisão é offline, com nós homogêneos.
- O TE-A está mal calibrado na escala.
- Nenhum estimador antecipa rajadas.
- O ROS teve desligamentos abruptos recorrentes, com o sistema de arquivos recuperado sem erros (ver `PROJECT_STATE.md`).

Reprodução: `experiments/e06a/` (`build.py` → `evaluate_dev.py` → `summarize.py`, `decision_sim.py`, `diagnose_e05.py`, `audit_sampling.py`, `freeze_v1.py`; testes `test_*.py`).
