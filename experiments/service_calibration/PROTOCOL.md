# Protocolo definitivo: calibração física dos modelos de serviço (registrado antes da coleta, 22/12/2026)

**Situação:** registrado antes da coleta. Autorizado pelo pesquisador em 21/12/2026 para execução noturna. Este documento substitui o rascunho `reports/SERVICE_CALIBRATION_PROTOCOL.md`, que fica preservado como histórico.

**Código e configuração registrados:**
- `configs/testbed/matrix.service-calibration.json`;
- `experiments/service_calibration/run_calibration.py`;
- `experiments/service_calibration/analyze.py`;
- `freshbind/testbed/{worker,truth,loadgen,controller,common}.py`;
- testes em `experiments/service_calibration/test_calibration.py`.

Os hashes e o commit ficam no commit que publica este arquivo.

## Pergunta

1. Quanto tempo cada nó leva para atender uma requisição de 1.300 pontos (`agri_ts`, janela 24), em função do sinal de CPU que a política vê antes de decidir, sob dois mecanismos de contenção?
2. O sinal de CPU acrescenta poder preditivo a uma constante por nó?
3. Algum modelo ordena corretamente os destinos?

## Matriz (108 configurações)

| Fator | Níveis |
|---|---|
| Dispositivo | `mist-ros` (Pi 4, 4 núcleos), `fog-jetson` (Jetson Nano em 5 W, 2 núcleos online), `cloud-luffyub` (núcleo 7 do LuffyUB, com RTT de 80 ms emulado no controlador) |
| Nível de carga (ciclo de trabalho dos burners, estacionário) | 0, 25, 50, 75, 90, 100% |
| Mecanismo | **M1:** o worker mantém a afinidade com que iniciou (todos os núcleos online; na nuvem, o núcleo 7). **M2:** o worker e **todos** os filhos do pool são presos a um núcleo carregado (Pi: núcleo 3; Jetson: núcleo 1; nuvem: núcleo 7). |
| Sessão | C1, C2, C3, com sementes independentes (84101, 84102, 84103), separadas no tempo |

- **Ordem:** dentro de cada sessão, a ordem dos dispositivos e, dentro de cada dispositivo, a ordem dos 12 degraus (nível × mecanismo) são permutações com semente registrada (`plan.json`; os testes verificam que cada configuração aparece exatamente uma vez).
- **Carga:** um burner preso por núcleo do dispositivo, em fatias de 50 ms (mesmo mecanismo da E0.5/E0.6b), gerador `step` (nível constante).
- **Outros nós:** ficam ociosos, mas com worker, agente e sensor de verdade ativos.
- **Nuvem:** como ela tem um único núcleo, **M1 e M2 são fisicamente idênticos** por construção. O par fica na matriz como réplica interna e controle negativo do mecanismo.
- **Requisições:** 1 req/s periódica, demanda `low` (1.300 pontos), rota fixa para o dispositivo do degrau (`policy=fixed`), pelo caminho completo (reqgen → controlador → worker, com emulação de RTT). Sem prazos.

## Tempo por degrau: como os 150 s se conciliam com o limite de 60 s a 100%

- **Níveis < 100%:** 30 s de estabilização mais 120 s de medição (119 requisições). Depois, 15 s sem carga antes do degrau seguinte.
- **Nível 100%:** a carga **inteira**, estabilização incluída, dura no máximo 60 s: **15 s de estabilização mais 45 s de medição** (44 requisições). Depois, 60 s sem carga. O limite é imposto em três camadas:
  1. pelo plano, conferido nos testes;
  2. pelo runner, por asserção;
  3. pelo próprio `loadgen.py`, que recusa uma duração acima de 60 s a 100%.
- **Consequência:** o nível 100% tem menos requisições e estabilização mais curta. Como a análise usa a **mediana por degrau**, cada degrau pesa igual. Com a telemetria a cada 5 s, 15 s cobrem 3 envios.

## Sessões, separação e recuperação térmica

- **Intervalo:** pelo menos 20 min entre o fim de uma sessão e o início da seguinte.
- **Recuperação térmica:** antes de cada sessão, a temperatura do Pi e do Jetson (máximo das zonas) tem de estar no máximo 3 °C acima da linha de base, medida no início da C1. Espera-se em passos de 60 s, por até 30 min a mais.
- **Registro:** intervalos, temperaturas e espera ficam em `sessions.jsonl`. Um preflight completo (`scripts/preflight.sh`) roda antes de cada sessão.
- **Duração estimada:** ~33 min por (sessão × dispositivo), ~100 min por sessão, ~5,7 h no total com os intervalos.

## Instrumentação

| Medida | Fonte | Domínio de relógio |
|---|---|---|
| **Serviço** (desfecho primário) | `exec_mono_ms` no filho do pool | monotônico do nó |
| Tempo de CPU do processo | `exec_cpu_ms` (`time.process_time()` no filho) | — |
| Fila no worker | `queue_mono_ms` = início no filho − recebimento no handler; `pool_submit_mono_ms`; `return_mono_ms` | monotônico do nó (CLOCK_MONOTONIC é compartilhado entre os processos) |
| Núcleo | `cpu_at_start`, `cpu_at_end` (`/proc/self/stat`) e afinidade do filho (`/proc/<pid>/status`) por requisição | — |
| Afinidade dos filhos | tarefa de controle `affinity`: aplica a afinidade ao worker e a cada filho e **verifica cada PID em `/proc/<pid>/status`** a cada degrau; exige que o número de filhos seja igual a `slots` | — |
| CPU total e por núcleo | `truth.py --per-core` a 4 Hz, com carimbo `mono` | monotônico do nó |
| Frequência e temperatura | `truth.py` a 1 Hz (`scaling_cur_freq` por núcleo e zona térmica da CPU) | monotônico do nó |
| Concorrência | `inflight_at_arrival` no worker; em voo e idade no snapshot do controlador | — |
| **Sinal da política** | `snapshot[device].last_cpu` (telemetria a cada 5 s, amostra de 250 ms), idade e em voo | controlador |
| Rede e restante | `net_ms` = `dispatch_mono_ms` − `exec_mono_ms` | monotônico do controlador menos o do nó (diferença de durações, sem sincronização) |
| Offset dos relógios (D4) | `clock_monitor.py` durante toda a campanha (só para a idade da telemetria, descritiva) | — |

### Domínios de relógio (questão levantada pela Aira)

- `t_exec_start` e `truth.ts` são **ambos** registrados com o relógio de parede **do próprio nó**.
- Na análise do diagnóstico de rotas fixas (`experiments/fixed_routes/analyze.py`, congelada), o `truth.ts` foi corrigido pelo offset D4 para o domínio do controlador e comparado com `t_exec_start`, que continuou no domínio do nó. **Os domínios ficaram misturados**: o erro é o próprio offset, de −3 a +8 ms, diante de amostras de 250 ms.
- O resultado congelado fica preservado. A comparação correta, no mesmo domínio, sai **apenas como análise de sensibilidade separada**: `experiments/fixed_routes/sensitivity_same_clock.py`, com saída em `analysis/fixed-routes/sensitivity_same_clock.json`.
- **Nesta calibração**, toda comparação entre a execução e a verdade é feita no **monotônico do nó** (`truth.mono` contra `child_mono_start`). A única grandeza que cruza domínios é a idade da telemetria, que é só descritiva.

## Segurança da bancada (interrupção imediata da campanha)

- **Monitor (`Monitor` em `run_calibration.py`):** um fluxo SSH de status de longa duração por dispositivo remoto, a cada 10 s. O silêncio desse fluxo por mais de 60 s é, ele mesmo, o sinal de **perda de controle**. Os gatilhos são:
  - `throttled` ≠ 0x0;
  - Pi acima de 75 °C;
  - aumento da contagem de mensagens do kernel com I/O error, erro de mmc, `EXT4-fs error` ou under-voltage, ou do `errors_count` do ext4, em relação à linha de base (checado a cada 30 s);
  - worker-alvo sem resposta a `info` por mais de 30 s;
  - qualquer requisição que atinja o timeout de tarefa do controlador, fixado em **30 s** para esta campanha.
- **Ação ao disparar:**
  - mata imediatamente os geradores de carga em todos os nós e o reqgen corrente;
  - escreve `SAFETY_STOP.json`;
  - encerra a campanha **sem nova tentativa**, preservando todos os dados.
- **Proibido:** nenhum reparo, reboot automático, fsck, remontagem ou alteração no cartão SD.
- **Garantias de que a carga termina sozinha** (camadas independentes):
  1. cada burner para no próprio prazo de parede (≤ 150 s; ≤ 60 s a 100%);
  2. cada burner para assim que o processo `loadgen` desaparece, por exemplo se a sessão SSH cair (verificação de PID a cada fatia de 50 ms, testada com `kill -9`);
  3. o comando roda sob `timeout`;
  4. o runner mata os geradores ao fim de cada unidade, de cada sessão e em qualquer exceção.
- **Execução persistente:** sessão `tmux` própria (`fbcal`), sob `systemd-inhibit --what=sleep:idle`, que impede a suspensão só enquanto o processo vive, sem alteração permanente no sistema. Logs ficam em `results/service-calibration/`.
- **Checkpoints:** cada unidade (sessão × dispositivo) só conta como completa com `DONE` e um `MANIFEST.sha256` válido. Na retomada, unidades completas são puladas.

## Critérios de aceitação e consequências (registrados antes dos dados)

| Verificação | Consequência se falhar |
|---|---|
| Unidade concluída (DONE + manifesto) | **Falha de infraestrutura:** a unidade vai para `_incomplete/` e é repetida **uma vez**. Se falhar de novo, fica faltando, e a análise segue com as sessões completas daquele dispositivo (LOSO com 2 sessões), registrando o desvio. |
| Parada de segurança | Nenhuma retomada nesta noite. As unidades completas são analisadas só como **exploratórias**. |
| ≥ 95% das requisições esperadas em cada degrau, 0 timeouts | Degrau marcado; sensibilidade sem ele. |
| Afinidade verificada em todo degrau; em M2, ≥ 99% das requisições no núcleo designado | Degrau excluído da comparação M1 × M2. |
| `loadgen` termina com 0 | Degrau marcado. |
| Carga realizada (mediana da verdade − nível) dentro de ±10 pp abaixo de 100%, no Pi e no Jetson | **Só marcação.** Sensibilidade sem os degraus marcados. |

## Análise (`analyze.py`, registrada)

- **Unidade de réplica:** a **sessão**. Requisições dentro de um degrau são medidas correlacionadas de uma configuração: entram resumidas pela mediana e **nunca** como réplicas.
- **Modelos, por (dispositivo, mecanismo)**, ajustados sobre as **medianas por degrau** (cada degrau pesa igual):
  1. **const:** mediana das medianas de treino.
  2. **v2:** `pontos × µs/ponto × c_v2(u) / 1000`, com os coeficientes históricos, sem ajuste.
  3. **pwl:** dobradiça `a + b1·min(u, u0) + b2·max(0, u − u0)`, com as duas inclinações livres. O `u0` ∈ {10, …, 90} é escolhido por deixar-uma-sessão-fora **dentro** do treino.
- **Entradas:** só o sinal que a política vê, `last_cpu`. A CPU de verdade, a frequência e o núcleo entram **só no diagnóstico**.
- **Erro:** por degrau, a mediana de |s − ŝ| sobre as requisições. O erro de uma dobra é a média sobre os degraus dela.
- **Validação:**
  - **LOSO:** 3 dobras;
  - **LOLO:** deixar-um-nível-fora, 6 dobras com todas as sessões, para medir a extrapolação.
- **M1 e M2:** são **sempre avaliados separadamente**.
- **Elegibilidade:** pwl (ou v2) é elegível contra const, para um (dispositivo, mecanismo), se tiver erro LOSO **menor em todas as dobras** e redução média ≥ max(0,5 ms; 5% do erro da const). Caso contrário fica a const, e o resultado é registrado como **"o sinal de CPU não acrescenta informação preditiva detectável"** naquela célula.
- **Efeito da carga**, com margem m = max(1 ms; 5% da mediana no nível 0):
  - **presente:** mediana(100) − mediana(0) > m nas 3 sessões, ou o mesmo para 90%;
  - **evidência de ausência:** |mediana(L) − mediana(0)| ≤ m em todo nível e sessão;
  - **inconclusivo:** os demais casos.
  - Isso separa **ausência de evidência** (inconclusivo, ou não elegível com efeito presente) de **evidência de ausência**.
- **Ordenação dos destinos:**
  - **Interna, LOSO e por mecanismo:** para cada combinação de níveis (Pi, Jetson, nuvem) da sessão deixada de fora, a latência observada por destino é a mediana de `dispatch_mono_ms` do degrau, e a prevista é a mediana de treino de `net_ms` mais ŝ(sinal do degrau). Métricas: concordância do argmin, regret médio e concordância por pares ponderada pela diferença. A combinação de estados é sintética (os nós foram medidos em momentos diferentes), e isso será dito.
  - **Externa:** sobre os dados do diagnóstico de rotas fixas (modelos M1), descritiva e de pouca informação, porque o Pi dominou ali.
- **Congelamento:** os modelos escolhidos são reajustados nas 3 sessões e congelados em `models/service-v1/service_models.json`, com o domínio de validade (faixa de `u` observada), o hash do resumo e o commit.
- **Gráficos:** curvas observadas e previstas são descritivas e geradas depois por `plots.py`, sem efeito sobre as decisões.

## Decisões tomadas antes da coleta a partir dos smokes (registradas como tais)

Os smokes de loopback (semente 84190) e físicos (84191, 84192) **não** são dados da calibração.

- **D-S1:**
  - **O que o smoke mostrou:** no Pi, o serviço foi **mais lento ocioso** (~38 ms a 600 MHz) do que a 100% (~20–24 ms a 1.500 MHz). O regulador de frequência (DVFS) domina a curva. No loopback, uma tarefa de 2 ms num núcleo a 100% não ficou mais lenta, o que é compatível com a preempção no despertar do escalonador.
  - **O que mudou:** o rascunho previa uma dobradiça monótona (b ≥ 0), que não representa isso. O modelo 3 passou a ter as **duas inclinações livres**.
  - **O que não mudou:** o regulador de frequência **não** foi alterado. Isso seria uma mudança de sistema e um ajuste de cenário; a frequência fica registrada como covariável.
- **D-S2:** no Jetson em 5 W, `/proc` lista 4 CPUs permitidas na partida, mas só 2 estão online. Por isso, a afinidade M1 esperada é a do `os.sched_getaffinity` do worker, também registrada por degrau.

## Reanálise offline (só sensibilidade exploratória, depois da coleta)

Ela só acontece se houver modelo elegível, ou se a const calibrada diferir materialmente do v2. Recalcula com ŝ congelado:
- a utilidade decisional da E0.6b;
- o replay da Aira;
- o regret do piloto de atualização seletiva.

Regras:
- Os resultados originais ficam preservados.
- Pontos fora do domínio calibrado (sinal, demanda e regime não estacionário) são **marcados e contados**, nunca extrapolados em silêncio.
- Latência física de rota não executada **não** é reconstruída.

## O que fica fora

E1–E4, LLM, a campanha adaptativa, a rampa de capacidade e fila, e a demanda de 8.000 pontos.

## Desvios

Nenhum até o registro (D-S1 e D-S2 são decisões pré-coleta, descritas acima).
