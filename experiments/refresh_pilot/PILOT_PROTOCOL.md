# Piloto operacional de atualização seletiva: registro antes da coleta (21/12/2026)

**Natureza:** piloto **exploratório e operacional** de 16 execuções, descrito em `reports/REFRESH_PILOT_PROPOSAL.md` e autorizado pelo pesquisador em 21/12. Não é a E1–E4 nem a campanha adaptativa completa.

- **Sem inferência:** cada célula tem uma execução, e nenhum resultado entra em teste de hipótese.
- **Finalidade:** validar o canal de sondagem, o armazenamento de observações, a reutilização e a contabilidade, e obter as primeiras estimativas de variabilidade física.
- **Pareamento:** os traços de carga e de chegadas são **novos** e iguais nas 16 execuções.

Este arquivo, a matriz e os traços são publicados **antes** da primeira execução física.

## Desenho

| Fator | Níveis |
|---|---|
| Estratégia de atualização (`refresh`) | `none` (LV), `periodic_discard` (P4-descarta), `periodic_reuse` (P4-reúsa), `age` (idade) |
| Intervalo de telemetria periódica T | 5 s, 30 s |
| Atraso adicional da sonda (ida e volta) | 0 ms, 20 ms |

- **Execuções:** 4 × 2 × 2 = **16**, uma por célula.
- **Blocos e ordem:** bloco = (T, atraso). Ordem aleatória dos blocos e das estratégias dentro de cada bloco (`order_seed` 2212):

  | Bloco | Ordem das estratégias |
  |---|---|
  | T30-d0 | discard, none, age, reuse |
  | T30-d20 | none, discard, reuse, age |
  | T5-d0 | discard, none, reuse, age |
  | T5-d20 | age, discard, reuse, none |
- **Matriz:** `configs/testbed/matrix.refresh-pilot.json`.
- **Topologia (E1 v2):**
  - Pi 4 (`mist-ros`): 4 núcleos, 12,55 µs/ponto, RTT 2,7 ms.
  - Jetson Nano (`fog-jetson`): modo de 5 W, 2 núcleos, 39,1 µs/ponto, RTT 6,1 ms.
  - Nuvem emulada no LuffyUB (`cloud-luffyub`): núcleo 7, 0,79 µs/ponto, RTT de aplicação emulado de 80 ms e telemetria com +40 ms.
  - Inventário local fora do git: `configs/testbed/inventory.refresh-pilot.json`.
- **Serviço:** `agri_ts` com 1.300 pontos (demanda `low`), prazo de 130 ms (`deadlines.e1.json`).
- **Chegadas:** periódicas, uma por segundo, 299 requisições por execução.
- **Tempos:** aquecimento de 60 s, medição de 300 s e resfriamento de 20 s. O início é alinhado a múltiplos de 60 s, de modo que a fase entre o agendamento de carga, a grade de telemetria (alinhada ao relógio) e as chegadas é a mesma em todas as execuções.
- **Regra de binding, idêntica nos quatro braços:** `last_value_v2`. É o custo previsto `rtt + pontos·µs/1000·c(u)`, com c da regra de decisão v2 (`freshbind/decision_rule.py`), mais a contabilidade de despachos em voo (`inflight_weight` 1,0). Só muda a informação que a regra recebe.

## Estratégias

| Braço | Sonda | Uso da resposta |
|---|---|---|
| `none` | nunca | — |
| `periodic_discard` | as duas bordas, em paralelo, nas chegadas 4, 8, 12… | só na requisição que sondou; depois é descartada |
| `periodic_reuse` | mesmo calendário | entra no armazenamento e é reutilizada até chegar uma medição mais recente (periódica ou de sonda) |
| `age` | quando a observação de borda mais antiga atinge T/2; balde de fichas de +1/4 por chegada, capacidade 1, começando vazio | reutilizada como no `periodic_reuse` |

- **Regra do armazenamento**, para mensagens periódicas e sondas: um valor só substitui o armazenado se o instante de medição (`sample_ts`) for **estritamente mais recente**. Uma resposta só é usada depois de recebida. Respostas atrasadas de outra sonda nunca são usadas.
- **Rastreamento:** cada amostra tem `sample_seq` monotônico, o que permite detectar amostras repetidas. Cada observação conta os próprios usos (`observations.jsonl`).
- **Timeout da sonda:** 100 ms, fixado antes dos testes. No fallback, a requisição decide com o valor armazenado. Timeout ou falha da estratégia contam como **resultado**.
- **Atraso emulado:** o agente retém a resposta por 0 ou 20 ms. O RTT realizado é medido e entra **uma única vez** na latência fim a fim da requisição que sondou.
- **A nuvem não é sondada.** Ela segue com a telemetria periódica.

## Carga e chegadas registradas (novas sementes)

Família de agendamentos da E0.6b (`e06b_profiles.schedule`, gerador `e06b` com queimadores fixados por núcleo). A semente exógena é **7301** (E0.5 usou 201–203; E0.6b, 301) e varia por dispositivo.

| Nó | Dinâmica | Nível | Amplitude | Faixa realizada | SHA-256 (prefixo) |
|---|---|---:|---:|---|---|
| Pi | `regime_switch` | 65% | 18 pp | 44,7–80,7% | `65baff1f568c9f83` |
| Jetson | `regime_switch` | 45% | 18 pp | 24,1–60,1% | `c08d56c95707d5d5` |
| Nuvem | `triangle` | 30% | 8 pp | 22,3–37,5% | `007ef7d6f543bb29` |
| Chegadas | periódicas, 1/s, semente 7301 | | | 299 requisições | `560d58fc120e8de4` |

Os arquivos estão em `analysis/refresh-pilot/registered/` (com `SHA256SUMS`).

Racional da carga:
- As trocas de regime do Pi (dwell médio de 20 s) alternam o melhor destino entre Pi e nuvem, e no Jetson tornam-no competitivo quando o Pi está alto.
- O Pi **não** foi levado a ≥ 95%. A auditoria do replay mostrou que 72–81% do ganho modelado de reutilização vinham dessa região de custo convexo. Aqui se mede o efeito fora da saturação, e esta é uma escolha declarada.

## Medições registradas por execução

- **Latência:** fim a fim (cliente e controlador), p50/p95, falhas e prazo perdido.
- **Comunicação:** bytes por segundo de telemetria (payload e IPv4/UDP) e de sondas (pedido e resposta, nos dois sentidos), mensagens por segundo.
- **Informação:** idade no instante da decisão, por origem (`push` / `probe_own` / `probe_cached`).
- **Sondas:** RTT por nó, espera antes da decisão, timeouts, amostras repetidas.
- **Reutilização:** usos por resposta e decisões com valor reutilizado.
- **Carga e serviço:** despachos em voo, tempo de execução por nó, distribuição de destinos.
- **Regret modelado** (regra v2 com a CPU verdadeira, fluxo de 4 Hz, no instante da decisão).
- **Análise:** `experiments/refresh_pilot/analyze.py`.

## Aceitação operacional (por execução e por bloco)

1. Mesmo calendário de sondas nos dois braços P4 do bloco.
2. Nenhum valor usado com instante de medição futuro.
3. Nenhum retrocesso no armazenamento.
4. Requisições, decisões e respostas conciliadas.
5. Bytes contabilizados.
6. Nenhuma sonda no braço `none`.

Uma execução que falhe na aceitação **por causa de infraestrutura** (SSH, nó fora, `DONE` ausente) é repetida uma vez, preservando o original. Falhas de estratégia (timeouts, prazos) são resultados e não são repetidas.

## Comparações descritivas declaradas antes dos dados

1. Contrastes dentro do bloco:
   - P4-reúsa contra P4-descarta (efeito de guardar a resposta, mesmas sondas);
   - P4-reúsa contra LV;
   - idade contra P4-reúsa.
2. **Entre blocos, por causa da auditoria do replay (A1):** P4-reúsa com T = 30 s contra LV com T = 5 s. Mostra o custo em latência e bytes de buscar informação sob demanda, contra simplesmente enviar telemetria periódica com mais frequência.
3. Nenhum p-valor e nenhuma alegação de ganho. A variabilidade observada só serve para dimensionar uma validação futura.

## Pré-condições, verificadas e registradas antes da primeira execução

- **Bancada exclusiva**, sem campanhas concorrentes.
- **Pi:** `throttled=0x0`, root rw, 0 erros de I/O.
- **Jetson:** modo de 5 W.
- **LuffyUB:** sem carga interativa pesada, sobretudo nos núcleos 4–7. No preflight de 21/12 às 16:10 havia um jogo, o Chrome e o Steam abertos, e o pesquisador foi solicitado a fechá-los.
- **Relógios:** NTP dos nós no LuffyUB, com |offset| ≤ 1 ms verificado por `calibrate.py net` (não atingido; ver o desvio D4). Os comandos com sudo estão em `reports/CLOCK_SYNC_COMMANDS.md`.
- **Código:** implantado nos nós a partir do commit publicado, com hashes conferidos.

## Desvios em relação à proposta

- O desenho emparelha a carga **entre blocos também** (a mesma semente nas 16 execuções) e alinha o início. A proposta exigia só a mesma carga dentro do bloco.
- Os bytes das sondas incluem campos de diagnóstico (timestamps do agente), por isso são um **limite superior** do custo de uma sonda mínima. O tamanho das mensagens é medido como implementado.
- A sonda é um endpoint UDP do agente que devolve a amostra corrente de 4 Hz, e não uma nova leitura da CPU no instante do pedido. A idade dentro da amostra (≤ 250 ms) entra na idade registrada.

### D4. Relógios: monitor de offset e correção na análise (registrado em 21/12 às 18:25, antes da primeira execução)

- **Situação:** às 17:53, ainda com os servidores da internet, os offsets eram ROS −3,9 ms e Jetson −1,5 ms. O pesquisador então apontou o NTP dos nós para o LuffyUB (chrony com `allow` na LAN e timesyncd nos nós, com poll de 16 a 64 s). Das 18:00 às 18:12, quatro medições por `calibrate.py net` deram ROS +1,8, +2,8, +2,7 e +5,7 ms e Jetson −0,3, +1,7, +1,2 e +1,0 ms. O próprio timesyncd do ROS relatava offset de −3,5 ms e jitter de 2,0 ms. O cliente timesyncd sobre esse enlace não mantém |offset| ≤ 1 ms, então a pré-condição registrada **não foi atingida**.
- **Decisão (antes de qualquer dado):** o piloto roda com o NTP na LAN, e o offset passa a ser **medido** durante toda a campanha em vez de suposto:
  - `experiments/refresh_pilot/clock_monitor.py`, no LuffyUB, envia a cada 5 s uma rajada de 3 sondas UDP a cada borda, no mesmo endpoint de sonda do agente, com ids `clk:`. O controlador nunca aceita respostas a esses ids.
  - O offset é estimado no estilo NTP, ((t2 − t1) + (t3 − t4))/2, com a sonda de menor RTT de cada rajada, e é interpolado no instante de cada decisão.
- **Análise:** `analyze.py` passa a reportar também as idades corrigidas (`age_*_clockcorr`) e o regret com o tempo do traço de verdade corrigido (`*_clockcorr`). A verificação de causalidade da aceitação passa a ser `no_future_values_clockcorr`: idade corrigida ≥ −2 ms e toda idade com estimativa de offset a até 30 s. A verificação bruta fica como informação. As métricas brutas continuam reportadas.
- **Custo e interferência:**
  - O monitor acrescenta 0,6 sonda/s por borda, cerca de 0,14 kB/s, que é tráfego de medição e **não** entra no custo de comunicação dos braços.
  - O monitor roda nos 16 braços, então a interferência é igual em todos.
  - O contador de sondas do agente (`agent stats`) inclui as sondas do monitor. A análise usa só o lado do controlador.
- **Limite:** a estimativa supõe atraso simétrico. Com RTT mínimo de cerca de 3 a 4 ms, o erro do offset fica limitado a cerca de ±2 ms, a mesma ordem da tolerância de causalidade. Idades abaixo de cerca de 5 ms não são interpretáveis individualmente.
