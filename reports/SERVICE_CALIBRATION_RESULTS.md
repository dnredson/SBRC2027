# Calibração física do modelo de serviço (E-S): resultados (22/12/2026)

**Situação:** coleta concluída, sem interrupções. Análise registrada executada **sem alterações**. Todas as verificações de aceitação foram aprovadas. **Pendente de revisão humana.**

- **Protocolo definitivo:** `experiments/service_calibration/PROTOCOL.md`, registrado em `2e6e99c` antes da coleta.
- **Análise:** `experiments/service_calibration/analyze.py`, sha256 `7f4fabe4…`, inalterada desde o registro.
- **Resumo:** `analysis/service-calibration/calibration_summary.json`.
- **Modelos congelados:** `models/service-v1/service_models.json`.
- **Figuras:** `analysis/service-calibration/figures/`.
- **Reanálises exploratórias:** `analysis/service-calibration/reanalysis/`.
- **Dados brutos sanitizados:** `data/service-calibration/`. A reprodução a partir do arquivo dá resumo e modelos **idênticos**; ver "Reprodução".

## 1. Execução

| Item | Valor |
|---|---|
| Configurações | 108/108 (3 dispositivos × 6 níveis × 2 mecanismos × 3 sessões), demanda de 1.300 pontos, 1 req/s |
| Sessões | C1/C2/C3 (sementes 84101/84102/84103), ordem de dispositivos e de passos aleatorizada por semente |
| Duração | 00:15–05:53 de 22/12. Cada sessão levou 99,5 min. Intervalos entre sessões de 1.200,7 s e 1.200,6 s |
| Recuperação térmica | Pi a 41,4 / 40,4 / 40,4 °C no início de C1/C2/C3 (base 41,4 °C), espera extra de 0 s. Jetson a 50,0 °C, sensor máximo |
| Requisições | 119 por passo (44 a 100%). **0 falhas e 0 timeouts** em todos os passos |
| Retentativas e paradas | 0 unidades repetidas. **0 paradas de segurança** |
| Segurança | Pi com `throttled=0x0` durante toda a campanha. Temperatura máxima por passo de 57,9 °C (limite 75 °C). 0 erros ext4, de I/O e de subtensão. Preflight posterior limpo nos três nós |
| Afinidade | verificada em todos os 108 passos (worker e todos os filhos). Em M2, 100% das execuções ocorreram no núcleo designado |
| Relógios (descritivo) | offset do ROS com P5–P95 de −1,2 a +4,8 ms (extremos −16,6 / +15,6). Jetson de −1,2 a +1,0 ms. As comparações do lado do nó usam o mesmo relógio (CLOCK_MONOTONIC do nó). O offset só afeta a idade da telemetria, que é descritiva |

## 2. O que foi medido (medianas por passo; três sessões)

### Pi 4 (mist)

| Nível | Serviço M1 (ms) | Serviço M2 (ms) | Tempo de CPU (ms) | Fração de CPU M1/M2 | Frequência |
|---|---|---|---|---|---|
| 0% | 39,5–40,0 | 39,2–40,0 | 39,1–39,9 | 1,00 / 1,00 | 600 MHz (900 e 1.000 MHz em um passo cada) |
| 25% | 16,6–19,9 | 16,3–17,2 | ~16,1 | 1,00 / 1,00 | 1.500 MHz |
| 50% | 16,3–17,3 | 16,2–17,4 | ~16,1 | 0,96 / 0,97 | 1.500 MHz |
| 75% | 20,2–20,7 | 20,0–20,4 | ~16,1 | 0,80 / 0,80 | 1.500 MHz |
| 90% | 24,0–24,1 | 20,1–20,4 | ~16,1 | 0,67 / 0,80 | 1.500 MHz |
| 100% | 24,0–24,5 | 20,0–20,9 | ~16,1 | 0,67 / 0,79 | 1.500 MHz |

- **Efeito dominante no Pi: escala de frequência (DVFS).** Ocioso, o Pi fica a 600 MHz e a tarefa consome ~39,5 ms de CPU. Com qualquer carga ≥ 25%, sobe a 1.500 MHz e consome ~16 ms.
- **A contenção aparece acima de 50%.** A fração de CPU cai para 0,67 (M1) ou 0,80 (M2), o que acrescenta ~4–8 ms.
- **Resultado:** o serviço com carga é **menor** que ocioso.

### Jetson Nano 5 W (fog)

| Nível | Serviço M1 (ms) | Serviço M2 (ms) | Fração de CPU | Frequência |
|---|---|---|---|---|
| 0% | 55,2–57,8 | 55,0–56,8 | 0,98–0,99 | 403–614 MHz |
| 25% | 59,3–61,1 | 59,7–61,4 | 0,85 | 826–922 MHz |
| 50% | 69,5–70,6 | 68,5–69,8 | 0,73 | 921,6 MHz (teto do modo 5 W) |
| 75% | 82,4–85,4 | 85,7–88,3 | 0,60 | 921,6 MHz |
| 90% | 95,7–96,0 | 94,4–95,3 | 0,53 | 921,6 MHz |
| 100% | 95,1–101,0 | 91,3–98,4 | 0,51–0,56 | 921,6 MHz |

- No Jetson, a contenção domina: +36 a +43 ms a 100%.
- O DVFS também existe, mas o teto de 921,6 MHz limita o ganho a ~4 ms de CPU (55 → 51 ms).
- A 0%, a fila tem mediana de 7–10 ms, contra 1,6–2,9 ms com carga. A explicação provável é a latência de despertar em baixa frequência; a causa não foi isolada.
- O sinal de CPU visto pela política a 0% fica entre 4 e 20% (atividade de fundo do Jetson). O domínio calibrado começa em 4,2% (M2) ou 6% (M1).

### Nuvem (LuffyUB, núcleo 7)

- Serviço de 1,1–1,5 ms em todos os níveis e mecanismos. A rede emulada mais o controlador somam ~81,1–81,5 ms.
- O efeito da carga é de −0,4 a 0 ms (|Δ| ≤ 1 ms em todos os pontos).

### Figuras

- `fig_service_vs_signal`: serviço × sinal de CPU visto pela política, com as curvas dos três modelos.
- `fig_service_vs_freq`: serviço × frequência.
- `fig_cpu_share`: fração de CPU por nível.

## 3. Comparação dos modelos (análise registrada)

Média, entre dobras, do erro absoluto das medianas de passo, em ms (redação corrigida em 22/12 após a revisão da Aira; os números não mudam). A sessão é a réplica.

### LOSO (deixa uma sessão inteira de fora; 3 dobras)

| Célula | constante | v2 (histórico) | dobradiça (pwl) | Elegível? | Escolhido |
|---|---|---|---|---|---|
| Pi M1 | 5,92 | 142,9 | **1,59** | sim (menor em 3/3 dobras; −4,33 ms) | pwl (u0 = 30) |
| Pi M2 | 4,66 | 144,1 | **1,10** | sim (3/3; −3,56 ms) | pwl (u0 = 10) |
| Jetson M1 | 15,38 | 441,0 | **3,76** | sim (3/3; −11,6 ms) | pwl (u0 = 30) |
| Jetson M2 | 15,08 | 441,2 | **4,65** | sim (3/3; −10,4 ms) | pwl (u0 = 30) |
| Nuvem M1 | **0,12** | 9,11 | 0,06 | não (redução de 0,06 ms < margem de 0,5 ms) | constante (1,08 ms) |
| Nuvem M2 | **0,14** | 9,28 | 0,07 | não (0,07 ms < 0,5 ms) | constante (1,14 ms) |

- **O v2 não é elegível em nenhuma célula.** Ele erra entre 9 e 441 ms, porque prevê uma desaceleração explosiva perto de 100%, que não existe.
- **M1 e M2 dão a mesma conclusão.** O M2 só reduz a contenção no Pi a 90–100% (fração 0,80 contra 0,67).

### LOLO (deixa um nível inteiro de fora): extrapolação

| Nível retirado | Pi M1 const / pwl / v2 | Pi M2 const / pwl / v2 | Jetson M1 const / pwl / v2 | Jetson M2 const / pwl / v2 |
|---|---|---|---|---|
| 0% | 19,4 / **20,4** / 23,3 | 19,4 / **25,2** / 23,1 | 27,0 / 4,1 / 5,9 | 30,8 / 8,8 / 6,1 |
| 25% | 7,8 / 5,3 / 5,7 | 3,9 / 1,2 / 5,5 | 23,5 / 2,3 / 16,3 | 26,3 / 2,7 / 15,6 |
| 50% | 7,2 / 1,0 / 15,8 | 3,6 / 2,0 / 16,0 | 13,8 / 4,5 / 44,1 | 17,6 / 6,1 / 45,0 |
| 75% | 3,7 / 2,7 / 44,7 | 0,4 / 1,4 / 45,2 | 14,1 / 5,0 / 152,9 | 17,7 / 4,4 / 150,5 |
| 90% | 3,8 / 1,7 / 139,5 | 0,3 / 0,3 / 142,4 | 26,2 / 4,2 / 492,2 | 25,8 / 4,8 / 490,8 |
| 100% | 4,0 / 1,0 / 628,4 | 0,4 / 0,8 / 632,3 | 28,8 / 2,6 / 1.934,7 | 24,7 / 5,9 / 1.939,4 |

- **No Pi, o nível 0% não é previsível pelos demais**: a pwl erra 20–25 ms, pior que a constante. A transição de 600 para 1.500 MHz é um degrau que nenhum modelo em u aprende sem ver o estado ocioso. Por isso o modelo congelado só vale **dentro do domínio calibrado**, que inclui o nível 0.
- **No Jetson, a pwl extrapola bem** (2–9 ms) em todos os níveis.
- **Limitação da forma escolhida:** no Pi, a dobradiça desce até 13,7 ms (M1) ou 15,3 ms (M2) no joelho u0, abaixo de qualquer mediana observada (~16 ms). É um artefato de forçar um degrau numa dobradiça; o LOSO não o penaliza porque nenhum passo cai entre 0 e 25%. Na prática, para sinais de CPU entre ~25 e ~45%, ŝ_Pi fica ~1,5–3 ms abaixo do observado. Entre 0 e 25% não há passos medidos, e ŝ interpola linearmente o que, na bancada, é um degrau de frequência.

### Efeito da carga: ausência de evidência × evidência de ausência (regra registrada)

| Célula | Classe registrada | Leitura |
|---|---|---|
| Nuvem M1/M2 | **evidência de ausência** | todos os Δ(nível − 0%) ficam dentro de ±1 ms nas 3 sessões |
| Jetson M1/M2 | **presente** | Δ(100%) = +36 a +43 ms nas 3 sessões, contra margem de 2,8 ms |
| Pi M1/M2 | **inconclusivo** (pela regra) | ver abaixo |

- **A regra registrada só testa desaceleração.** O Pi tem um efeito **grande, consistente e de sinal oposto**: −15 a −23 ms em todos os níveis com carga, nas 3 sessões e nos 2 mecanismos.
- **Mantenho o rótulo registrado.** Ao lado, registro que não se trata de ausência de efeito, e sim de um efeito fora das categorias previstas (desvio R1, abaixo).

### Ordenação dos destinos

- **Interna (LOSO, 216 combinações de níveis por sessão retirada, por mecanismo):**
  - constante e pwl acertam o destino de menor custo em **100%** das combinações, com regret 0;
  - v2 acerta **63,9%**, com regret médio de 15,2–17,3 ms;
  - na ordenação completa ponderada, a pwl chega a 0,994–1,000, a constante a 0,963–0,966 e o v2 a 0,74–0,76.
- **Externa (rotas fixas de 21/12, modelos M1, 4 blocos × 299 decisões):**
  - constante e pwl: 100% de acerto, regret 0;
  - v2: 93% / 50% / 60% / 38% de acerto, com regret de 2,6 / 24,1 / 19,9 / 29,2 ms por bloco.
- **Por que constante e pwl empatam no melhor destino:** com 1.300 pontos, o Pi domina em todo o domínio calibrado.
  - Pi (rede + ŝ) fica em ≤ ~53 ms;
  - Jetson fica em ≥ ~67 ms;
  - nuvem fica em ~82,5 ms.
  - A pwl só acrescenta informação na ordem entre Jetson e nuvem, que troca com o Jetson acima de ~55% de CPU.

## 4. O que os resultados permitem afirmar

1. **O modelo v2 está refutado como descrição da bancada,** com erro de 1 a 3 ordens de grandeza acima do da constante e nenhuma célula elegível. Isso explica a perda de +17,6 ms do LV no diagnóstico de rotas fixas.
2. **O sinal de CPU tem valor preditivo** para o serviço no Pi e no Jetson (pwl elegível em 4/4 células, nos dois mecanismos). Na nuvem há **evidência de ausência** de efeito da carga.
3. **Para escolher o melhor destino com 1.300 pontos, o modelo não importa**, desde que seja calibrado: constante e pwl dão regret 0 nos dados internos e externos. Isso é **evidência de ausência de ganho de decisão** da pwl sobre a constante *neste cenário e neste domínio*. Não é evidência de que o contexto seja inútil em cenários com troca de destino: eles não foram medidos (**ausência de evidência**).
4. **A relação no Pi não é monotônica em u.** Ela é dominada pelo governador de frequência. Um modelo que use só a CPU é frágil fora do domínio calibrado, e o LOLO no nível 0 mostra isso.

## 5. Reanálises exploratórias com os modelos congelados

**Regras:** só análises de sensibilidade. Os resultados originais estão preservados e os hashes congelados foram verificados. Domínio sinalizado. As fontes não são estacionárias em relação à calibração (outros dias e outras cargas).

- **Piloto de atualização seletiva (16 execuções, regret modelado com a CPU verdadeira, correção D4):**
  - o regret com v2 reproduz exatamente os valores congelados;
  - com o modelo calibrado, o regret é de **24–29 ms em todas as execuções**, com média de 25,9–26,6 ms em cada modo de atualização (none / age / periodic_discard / periodic_reuse);
  - pelo modelo calibrado, o modo de atualização não muda nada: o custo vem de seguir o v2 para longe do Pi;
  - a direção bate com o +17,6 ms *observado* nas rotas fixas, mas as execuções e o tipo de medida (modelada × observada) são diferentes;
  - 0 decisões ficaram fora do domínio.
- **Replay da Aira (1.300 pontos):**
  - com o custo calibrado, o **limite superior de ganho com atualização perfeita e gratuita é 0** em T = 5, 15 e 30;
  - toda sondagem só custa: −0,61 a −26,1 ms, conforme cota e custo da sonda;
  - nesse cenário, a atualização seletiva **não tem objeto**.
- **E0.6b (simulação de decisão, regret relativo, conjuntos mistos):**
  - LV com v2: 5,4% / 10,4% / 14,7% em T5 / T15 / T30;
  - LV com o calibrado: 0,76% / 1,39% / 1,79%;
  - com o calibrado, nenhuma política com incerteza supera o LV (as diferenças são ≤ 0,1 pp, sem inferência). Com v2, CPU-GB e CPU-TE-B ficavam abaixo do LV;
  - 427 de 594 mil linhas do Jetson têm CPU abaixo do domínio calibrado (< 6%) e estão sinalizadas;
  - a conclusão confirmatória da E0.6b (`analysis/e06b/confirmatory_summary.json`) **não muda**.

## 6. Desvios e limitações

- **R1, regra do efeito de carga unilateral:**
  - a classificação registrada não previa efeito negativo, embora o D-S1 já reconhecesse o DVFS antes da coleta;
  - o rótulo "inconclusivo" do Pi foi mantido, e a leitura descritiva aparece separada;
  - nenhum critério foi alterado.
- **R2, reprodução a partir do arquivo sanitizado:**
  - a sanitização altera 36 arquivos cobertos pelos MANIFEST das unidades, e a análise registrada recusa essas unidades;
  - criei `experiments/service_calibration/reproduce_from_archive.py`. Ele substitui **só** a verificação do manifesto: um arquivo sanitizado é aceito apenas se o hash bruto publicado em `RAW_SHA256SUMS` for **igual** ao do manifesto;
  - resultado: 495 arquivos idênticos e 36 certificados, com 0 rejeitados; resumo e modelos idênticos;
  - o `calibration_summary.json` derivado, escrito pela análise dentro do diretório da campanha, foi excluído do arquivo bruto. A cópia fica em `analysis/service-calibration/`.
- **R3, forma da dobradiça no Pi:** o artefato do joelho está descrito na seção 3. Para uso futuro, recomenda-se um modelo com frequência, ou com um indicador "ocioso", como covariável. Isso exige um novo registro.
- **O governador de frequência não foi alterado** (decisão D-S1). Os resultados valem para o governador padrão do Pi e para o modo de 5 W do Jetson.
- **Validade externa:**
  - a carga sintética (burners) e uma única demanda (1.300 pontos) foram usadas;
  - 3 sessões no mesmo dia e na mesma noite dão réplicas de sessão, não de dias;
  - a temperatura ambiente não foi controlada.
- **Atribuição do sinal:** o `u` é o último instantâneo da telemetria visto pela política (idade mediana de ~2,3 s), não a CPU no instante da execução. A análise com a CPU verdadeira do nó (`ref_cpu`) está no resumo, para comparação.

## 7. Recomendações científicas

1. **Substituir o v2 pelos modelos congelados `service-v1`** em qualquer análise ou política futura. Avaliar só dentro do domínio, com fallback para a constante calibrada fora dele.
2. **Com 1.300 pontos, o cenário é controle de dominância.** Experimentos de frescor, incerteza ou atualização seletiva **não têm objeto** nele, por falta de troca de destino. Para estudar decisão, é preciso um cenário em que ŝ preveja troca do melhor destino (a regra de ≥ 20% do `FRESHNESS_FIDELITY_DESIGN.md`). Isso requer uma **nova calibração na demanda-alvo**: a escala por pontos (`us_per_point`) não foi validada, e não extrapolo. A demanda de 8.000 pontos está fora desta autorização.
3. **Tratar o estado de frequência como contexto.** No Pi, "CPU baixa" significa serviço mais lento. Uma política que leia só a CPU erra o sinal. É um achado relevante para o artigo: o contexto útil não é monotônico, e o modelo de serviço precisa vir da medição.
4. **Antes de qualquer experimento confirmatório de decisão,** revisar a matriz E1–E4 à luz deste resultado, porque o cenário-base não tem problema de decisão.
5. **Revisão humana** dos modelos congelados e do desvio R1 antes de usar `service-v1` em qualquer registro novo.

## Reprodução

```bash
mkdir -p /tmp/sc && tar -xzf data/service-calibration/freshbind-service-calibration-raw.tar.gz -C /tmp/sc
mkdir -p /tmp/fr && tar -xzf data/fixed-routes/freshbind-fixed-routes-raw.tar.gz -C /tmp/fr
.venv/bin/python experiments/service_calibration/reproduce_from_archive.py data/service-calibration /tmp/sc \
    /tmp/sc/service-calibration/campaign --fixed-routes /tmp/fr/fixed-routes/campaign --freeze /tmp/sc/models
.venv/bin/python experiments/service_calibration/plots.py /tmp/sc/service-calibration/campaign/calibration_summary.json --outdir /tmp/sc/fig
.venv/bin/python experiments/service_calibration/reanalysis.py --models /tmp/sc/models/service_models.json --out /tmp/sc/re
```
