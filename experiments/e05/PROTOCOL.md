# E0.5 — validação independente dos modelos congelados (protocolo congelado)

Este protocolo foi congelado e versionado **antes** da coleta dos dados confirmatórios. As alterações posteriores serão registradas como desvios, com data.

## Objetivo

Estimar, em campanhas físicas novas, o desempenho dos preditores de risco congelados na E0.4. O alvo é o erro absoluto de manter o último valor de CPU entregue ao orquestrador. Interessam em especial:

- a generalização para dispositivos e níveis de utilização não vistos;
- a dependência em relação ao valor de 50%;
- as cargas periódicas e aleatórias;
- a calibração.

**Nenhum modelo é reajustado, recalibrado ou selecionado com dados da E0.5.**

## Modelos (somente leitura)

| Nome | Artefato | Treino |
|---|---|---|
| Age-only | `models/freshbind-v0-addendum/reference-age-ridge` (Ridge da E0.3 com base idade, log1p e raiz) | E0.2, congelado antes da E0.5 |
| FreshBind-Stat | `models/freshbind-v0/freshbind-stat.json` | E0.2 |
| GB A3 | `models/freshbind-v0/freshbind-ml-gb-a3` | E0.2 |
| RF A3 | `models/freshbind-v0/reference-rf-a3` | E0.2 |
| GB A6 | `models/freshbind-v0/reference-gb-a6` | E0.2 |
| referências | `reference-stat-age` (lookup AoI) e `reference-constant` (média da E0.2) | E0.2 |

Os hashes estão em `models/freshbind-v0/MANIFEST.json` e `models/freshbind-v0-addendum/MANIFEST.json`. As previsões usam os JSON portáteis, equivalentes ao sklearn (diferença ≤ 4×10⁻¹⁴ pp).

## Desenho físico

**3 dispositivos × 4 perfis × 3 médias nominais × 3 sementes = 108 execuções**, igual à matriz candidata.

- Dispositivos:
  - Raspberry Pi 4 (ROS), 4 núcleos, governor ondemand;
  - Jetson Nano no modo de **5 W (nvpmodel 1)**, com 2 núcleos ativos a 921,6 MHz, configuração mantida por decisão do pesquisador;
  - LuffyUB, Ryzen 9 9950X, com o coletor restrito aos **núcleos 4–7**. Os núcleos 0–3 ficam com o orquestrador e o SO. O processo vê 8 CPUs.
- Médias nominais: 20%, 50% e 75% do conjunto de núcleos atribuído. Sementes: 201, 202 e 203, distintas de 42 e de 101–105.
- Perfis (`freshbind/testbed/e05_profiles.py`), com média realizada do agendamento igual à nominal (±0,005) e valores em [0, 1]:

  | Perfil | E0.2 (treino, média 50%) | E0.5 |
  |---|---|---|
  | Estável | 50% constante | média nominal constante (20, 50 e 75%) |
  | Periódico | onda quadrada 20/80%, meio-período 3–17 s | **senoide**, período 40, 60 ou 120 s, amplitude 0,8·min(m, 1−m) |
  | Rajadas | 100% por 2–7 s e 33% por 3d | nível m + 0,8(1−m) por **1–15 s**, intervalos exponenciais, base ajustada para a média |
  | Aleatório | níveis {10, 30, 70, 90}% por 2–9 s | níveis contínuos Beta(m, κ=4) por **1–12 s**, deslocados para a média |

- Mecanismo idêntico ao da E0.2: um burner fixado por núcleo, fatias de 50 ms e `/proc/stat` amostrado a cada **250 ms**. Há **60 s de aquecimento** no nível médio antes de cada execução, seguidos de **300 s** registrados. Temperatura e frequência são lidas a 1 Hz (na E0.2, a 4 Hz) para reduzir a carga do coletor.
- Execução: os três dispositivos rodam em paralelo (hardware distinto); dentro de cada dispositivo, a execução é sequencial, em ordem aleatória com semente 2705 (`order.json`). A saída vai por stdout via SSH ao LuffyUB, sem escrita no armazenamento dos nós. Há checkpoint por execução (CSV + SHA-256), retomada sem sobrescrever e `failures.jsonl`.
- Tempo estimado: 36 execuções por dispositivo × ~6,2 min ≈ 3,7 h.

## Critérios operacionais (avaliados antes da análise de previsão)

- Execução completa: 1.200 amostras, `#META` e `#END` presentes e hash conferido.
- Média de CPU observada dentro de ±5 pp da média nominal.
- Pi: `get_throttled` = 0x0 no início e no fim.
- Uma execução que viole algum critério é repetida uma vez, e o original é preservado. A análise primária usa as execuções válidas, com uma análise de sensibilidade sobre todas.
- **Smoke dos geradores** (antes da campanha): 12 combinações de perfil × média, semente 201, 60 s, por dispositivo, com o mesmo critério de ±5 pp. Os dados do smoke não entram na avaliação.

## Reconstrução e alvo

Replay causal idêntico ao da E0.3/E0.4 (`experiments/e03/build_dataset.replay` e `experiments/e04/build_msg_history.message_history`): cenário A, intervalos de transmissão de 1, 5, 15 e 30 s, 4 fases, histórico em janela de 10 s (GB A6), K=3 mensagens (FreshBind-Stat) e decisões a partir de 60 s após a primeira amostra. Com 300 s registrados, isso dá ~240 s de decisões por execução.

## Análise pré-especificada

- **Unidade**: a execução física (n=108). Decisões dentro de uma execução são correlacionadas. **Bloco**: dispositivo × semente (9 blocos com os 12 perfis × médias cada).
- **Endpoint primário**: MAE por execução, agregado como média entre as execuções do bloco.
- **Critério de utilidade** (fixado na proposta E1–E4 e restrito aqui ao Age-only Ridge, que é o comparador pedido): o GB A3 é considerado útil se ΔMAE(GB A3 − Age-only) ≤ −2 pp na média dos 9 blocos **e** se for negativo em ≥ 8 dos 9 blocos. O mesmo critério é reportado para o FreshBind-Stat. Também é reportado contra `stat_age`.
- **Contrastes pareados por execução e por bloco** (Wilcoxon exato sobre os 9 blocos; Holm sobre a família): GB A3 − Age-only, FreshBind-Stat − Age-only, GB A3 − FreshBind-Stat, RF A3 − GB A3 e GB A6 − GB A3.
- **Estratos**: dispositivo, média nominal, perfil, intervalo de transmissão e faixa da última CPU.
- **Dependência de 50%**: MAE do perfil estável a 20, 50 e 75%; erro e viés por faixa de `last_cpu` (centrada em 50 ± 5 contra as demais).
- **Calibração**: média prevista contra observada em faixas fixas (0, 2, 5, 10, 20, 40, 60, 100). Erro de calibração ponderado. Curvas por dispositivo e por média nominal.
- **Mudança de distribuição**: MAE da E0.5 contra o MAE LOSO da E0.4 para o mesmo modelo; distribuição de `last_cpu` e do alvo na E0.2 contra a E0.5.
- **Figura de erro previsto contra observado só com as previsões da E0.5**.
- **Custo**: inferência por dispositivo (`calibrate.py inference`: carga separada, warmup de 300, 3.000 chamadas, p50/p95/p99).
- Resultados negativos são reportados integralmente. Nenhuma afirmação sobre aprendizado de dinâmica temporal será feita sem suporte nos dados.

## Registro pré-campanha (07/12/2026, antes da coleta confirmatória)

- **Smoke dos geradores**: 36/36 execuções (3 dispositivos × 12 perfis × médias, semente 201, 60 s, aquecimento de 20 s) dentro de ±5 pp, com máximo de 4,28 pp. Desvio médio:
  - ROS: +0,14, +0,02 e −0,03 pp (20, 50 e 75%);
  - LuffyUB: +0,51, +0,15 e −0,07 pp;
  - **Jetson: +3,57, +1,15 e +0,34 pp**, pelo overhead do coletor em 2 núcleos a 921,6 MHz. A utilização efetiva do Jetson a 20% fica, portanto, em torno de 23–24%.
  Os dados do smoke ficam em `results/e05-prep/generator-smoke` e não entram na avaliação.
- **Temperatura**: a leitura passou a priorizar o sensor do CPU (`cpu-thermal`, `CPU-therm`, `k10temp`). Antes, o Jetson reportava o PMIC fixo em 50 °C.
- **Infraestrutura**: o smoke distribuído revelou falta de isolamento entre execuções (workers de execuções anteriores ocupando portas). O defeito foi corrigido com limpeza pré-execução e verificação da etiqueta do worker. A E0.5 não usa o controlador nem os workers.

## Registro pós-campanha (07/12/2026, 22:45)

- 108/108 execuções completas. Uma violou o critério de ±5 pp (`jetson-burst-20-202`, +5,14 pp). A repetição prevista no protocolo deu +5,24 pp e a execução foi mantida como inválida.
- **Desvios de implementação** (não alteram o desenho nem a análise):
  1. a opção `--only` do orquestrador e a opção `--rerun` do construtor de dataset foram adicionadas **depois** da coleta, só para executar a regra de repetição;
  2. a análise de sensibilidade foi operacionalizada como "todas as execuções originais, sem repetições".
- Os modelos não foram alterados. As previsões vêm dos artefatos com os hashes registrados.

## Reprodução

```bash
tar -C results/e05 -xzf data/e05/freshbind-e05-raw.tar.gz      # ou coleta: experiments/e05/campaign.py --out results/e05/campaign
(cd results/e05 && sha256sum -c ../../data/e05/RAW_SHA256SUMS)
.venv/bin/python experiments/e05/build_dataset.py results/e05/campaign/raw --rerun results/e05/rerun/raw results/e05/dataset
.venv/bin/python experiments/e05/evaluate.py results/e05/dataset analysis/e05
.venv/bin/python experiments/e05/evaluate.py results/e05/dataset analysis/e05/sensitivity-all-original --include-invalid
.venv/bin/python -m unittest discover -s experiments/e05 -p 'test_*.py'
```
