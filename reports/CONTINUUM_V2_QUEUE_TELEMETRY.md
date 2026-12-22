# Telemetria de filas (dependência D1) e matriz B v2 • 22/12/2026

Estado: **implementada e testada localmente; ainda não implantada nos dispositivos** (depende do D3, que requer autorização). O código é compatível com Python 3.6: `worker.py`, `agent.py` e `common.py` foram analisados sintaticamente pelo Python 3.6.9 do Jetson, via stdin, sem gravar arquivos.

## Por que a fila

No modelo de decisão do continuum-v2, a conclusão é RTT + serviço × (fila + 1) / slots. Até aqui, o controlador só conhecia a CPU reportada e os **seus próprios** pedidos em voo (`NodeView.inflight`). Ele não via a fila criada pelo gerador de carga nem por outros clientes. Os snapshots sintéticos, os prompts do LLM e as heurísticas `te_a`, `te_b` e `pred_unc` já raciocinavam sobre a fila. Ao vivo, faltava a variável.

## Desenho: cada canal no seu papel

1. **Worker (serviço)** — `QueueStats`:
   - conta a requisição ao receber e ao responder: `n` = em execução + aguardando um slot (pool FIFO, então `running = min(n, slots)`);
   - acumula chegadas, conclusões e ∫n dt;
   - registra o pico desde a última leitura e a EWMA do tempo de execução medido.
   
   O controle `queue` responde fora do pool, como `echo` e `clock`, sem enfileirar.
2. **Agente (monitoramento)**:
   - com `--worker-port`, lê o worker local por TCP em loopback a cada amostra de CPU (4 Hz);
   - anexa às mensagens UDP periódicas e às respostas de probe os campos `q_n`, `q_wait`, `q_slots`, `q_mean`, `q_peak`, `q_arr`, `q_done`, `q_svc_ms` e `q_ts`;
   - `q_mean` e `q_peak` cobrem a **janela desde o último reporte**, calculada pela integral, então rajadas entre amostras não se perdem;
   - uma leitura falha deixa os campos **ausentes** (nunca zero) e incrementa `q_err`.
3. **Controlador (decisão)**:
   - `State.telemetry` guarda `queue`, `queue_ts`, `hist_queue[8]`, `hist_queue_t` e `qtel` no `NodeView`;
   - agentes antigos, sem os campos, continuam funcionando;
   - o registro de decisão inclui `queue` por nó.
4. **Campanha:** o fator `queue_telemetry: true` passa `--worker-port` aos agentes.

**Overhead medido no desktop (loopback):** a leitura leva 0,05 ms p50 e 0,17 ms p99, com 0,03 ms de CPU por leitura e +119 bytes por mensagem. Nos dispositivos, será medido no smoke pós-implantação, como `agent_cpu_s`, já registrado.

## Mesma função objetivo e mesmo texto em todos os ramos

`freshbind/continuum/live.py` ganhou `live_snapshot(nodes, now, request)`. Ele monta, a partir dos `NodeView`, um snapshot **no mesmo esquema dos snapshots sintéticos**:

- o serviço vem de `points × us_per_point` calibrado; na falta deste, da EWMA medida pelo worker, com a origem registrada;
- `load_k = 0` por padrão, porque ao vivo a fila já carrega a carga e o termo de inflação por CPU é uma hipótese do gerador sintético.

Com isso:

- **Heurísticas ao vivo** `cv2_last_value`, `cv2_ewma`, `cv2_aoi`, `cv2_prediction`, `cv2_te_a`, `cv2_te_b` e `cv2_pred_unc` chamam **as mesmas funções** de `strategies.py` usadas no replay. Sem telemetria de fila, caem no fallback declarado (`_cv2.fallback_used`), nunca numa substituição silenciosa.
- **`llm_v2 prompt_format="snapshot"`** usa `snapshot.render()`, **o mesmo texto** do benchmark local e da caracterização da API. O formato `legacy` foi mantido por compatibilidade.
- **Teste de paridade:** 30 snapshots × 7 estratégias produzem a mesma escolha a partir de `NodeView`s e do snapshot original, e os 3 níveis de prompt produzem texto **idêntico**.

## Testes (`test_queue_telemetry.py`, 8)

- Contadores, integral, pico e janela do leitor.
- Falha de leitura resulta em campos ausentes.
- **Pipeline real em loopback:** um worker e um agente reais em subprocessos, com um socket UDP no papel de controlador. Uma rajada de 6 requisições num worker de 1 slot aparece como `q_peak ≥ 2` e `q_arr = 6`, com `q_err = 0`. Repetido 8 vezes, passou em todas.
- Paridade entre heurísticas e prompts.
- Fallback do `cv2_*`.
- `llm_v2` no modo snapshot.
- Armazenamento no controlador, inclusive com agente antigo.

**Limitação:** o caminho de *probe* (refresh seletivo) transporta os campos, mas o controlador ainda não os lê. A matriz B não usa refresh (`refresh="none"`), e os braços lentos (LLM) recusam refresh.

## Matriz B v2 (rascunho, `status: draft`)

O gerador é `make_matrices.py`, e o arquivo é `configs/continuum_v2/matrix.B.draft.json`. A matriz A **não mudou** (verificado byte a byte).

| | v1 | **v2** |
|---|---|---|
| Telemetria | só CPU | `queue_telemetry: true` |
| Heurísticas | `lv` e `pred_unc` (CPU, `cpu_unc_te_b`) | `lv` (ponte com o histórico), `q_lv` e `q_pred_unc` (fila, funções do replay) |
| LLM | `llm_temp` e `llm_unce` (prompt de CPU) | `llmq_temp` e `llmq_unce` (`render()`, mesmo texto do benchmark e da API), com fallback `cv2_last_value` |
| Controle de atraso | `pd_lv_temp` | `pd_qlv_temp` **e** `pd_qpu_temp`, este contra a melhor heurística imediata, que é a referência de d\* |
| Braços × blocos | 8 × 16 = 128 execuções (~15 h) | 10 × 12 = **120 execuções (~14 h)**. São 6 blocos por célula até o dimensionamento cego (protocolo §7). |
| Braço por API | — | `optional_arms` (`api_q_temp`, `pd_qpu_api`): Haiku 5.5 via ledger `matrixB-api`, **fora de `arms`, não executável** |

Validação offline:

- `campaign.expand` gerou 120 execuções, todas com `queue_telemetry`;
- `runner.check_matrix` não encontrou injeção nem endpoint ou chave;
- `order_paired` confirmou que, nos 12 blocos, os braços `pd_*` vêm depois de `llmq_temp`;
- todas as políticas foram instanciadas como o controlador faria.

Antes do registro, ainda é preciso:

- recalcular as taxas pela calibração da sessão;
- calibrar `us_per_point` por site;
- implantar o código nos dispositivos (D3);
- ter a VM em nuvem (D2).

## Validação física (terceira etapa, 22/12/2026)

### Implantação com rollback

- **Script:** `experiments/continuum_v2/deploy_devices.py`, com registro em `data/continuum_v2/deploy/20261222*.json`.
- **Rollback:** em cada dispositivo, a instalação anterior foi copiada para `~/freshbind-tb.rollback-20261222`, com o hash da
  árvore `.py` registrado. O script recusa sobrescrever uma cópia de rollback existente e oferece `--rollback`.
- **O que foi enviado:** apenas código (29 arquivos: `freshbind/__init__.py`, `freshbind/testbed/*.py` e
  `freshbind/continuum/*.py`). O SHA-256 de cada arquivo confere no destino. Python: Pi 3.13.5, Jetson 3.6.9.
- **Correção encontrada na implantação:** no Pi, o recibo marcava `tc_available = false`, porque o shell não interativo
  do SSH não tem `/usr/sbin` no PATH. `guards.local_tc` agora tenta também `/usr/sbin/tc` e `/sbin/tc`. Depois de
  reimplantar (`--update`), `validate_receipts` passou nos três hosts.
- **Equivalência por recibo** (`data/continuum_v2/receipts/S20261222-deploy.json`): as saídas de referência são idênticas
  às do recibo anterior à implantação e idênticas entre os três hosts. O `apps.py` e o `boot_id` não mudaram.

### Teste físico

- **Script:** `experiments/continuum_v2/queue_phys_test.py`, com dados em `data/continuum_v2/queue_phys/S20261222/`.
- **Não é campanha e não faz parte da matriz confirmatória.**

**Validação independente.** No próprio dispositivo, um observador separado amostra `/proc/net/tcp{,6}` a 50 Hz e conta os
sockets de clientes remotos (ESTABLISHED ou CLOSE_WAIT) na porta do worker. Ele não usa código do worker nem do agente e
compartilha o relógio do dispositivo com `q_ts`. A carga é Poisson em malha aberta, alternando fases de 10 s a 0,5× e
1,4× a capacidade.

| Dispositivo | Slots | Leituras | Exato | Erro ≤ 1 | MAE | Viés | Pico observado / reportado | Média por janela: MAE / corr. | Contadores (agente = cliente) |
|---|---:|---:|---:|---:|---:|---:|---|---|---|
| Pi 4 | 1 | 96 | 90,6% | 99,0% | 0,10 | −0,04 | 19 / 17 | 0,026 / 0,99996 | 925 = 925 |
| Pi 4 | 4 | 95 | 68,4% | 95,8% | 0,36 | −0,19 | 171 / 167 | 0,17 / 0,99999 | 3627 = 3627 |
| Jetson Nano | 1 | 95 | 97,9% | 100% | 0,02 | 0,00 | 18 / 17 | 0,042 / 0,99995 | 311 = 311 |
| Jetson Nano | 2 | 94 | 93,6% | 100% | 0,06 | −0,06 | 47 / 46 | 0,089 / 0,99997 | 625 = 625 |

- As diferenças instantâneas têm viés ligeiramente negativo. O observador conta a conexão desde o *handshake* TCP, e o
  worker só conta após ler a requisição. Com fila muito longa (171 no Pi com 4 slots, sob sobrecarga deliberada) e o
  pareamento de ±15 ms, a concordância exata cai para 68%, mas a média por janela permanece com correlação 0,99999.
- `q_err` foi 0 em todas as leituras. Nenhuma requisição se perdeu.

**Overhead do monitoramento.** Condições:
- A: sem leitura de fila;
- B: leitura de fila a cada relatório de 1 s;
- C: B com amostragem de CPU a 20 Hz.

Ordem ABC × 3, carga Poisson constante a 0,5× da capacidade, mesma semente por repetição.

| Dispositivo | Condição | CPU do agente (núcleo·s/s) | Exec p50 (ms) | Cliente p50 / p95 (ms) | Falhas |
|---|---|---:|---:|---:|---:|
| Pi 4 | A | 0,0043 | 66,4 | 74,2 / 98,9 | 0 |
| Pi 4 | B | 0,0073 | 66,9 | 74,9 / 100,9 | 0 |
| Pi 4 | C | 0,0244 | 67,3 | 75,5 / 102,4 | 0 |
| Jetson | A | 0,0152 | 217,3 | 265,1 / 664,0 | 0 |
| Jetson | B | 0,0224 | 205,9 | 224,8 / 382,9 | 0 |
| Jetson | C | 0,0590 | 212,6 | 227,6 / 614,1 | 0 |

- A leitura de fila custa cerca de **+0,3% de um núcleo** no Pi e **+0,7%** no Jetson. Isso equivale a ~3 ms e ~7 ms de
  CPU por leitura em Python, valores bem maiores que os 0,03 ms do desktop.
- A medida de CPU tem granularidade de 10 ms, o que explica os valores repetidos entre repetições.
- **Não há efeito detectável sobre o tempo de execução.** A diferença B − A é de +0,5 ms no Pi e −11 ms no Jetson, dentro
  da variação entre repetições. O p95 do cliente no Jetson oscila muito entre repetições (383–664 ms), em todas as condições.
- A condição C mistura o custo da amostragem de CPU a 20 Hz com o da fila. A comparação limpa é B − A.
- **Falha de instrumento:** a CPU do worker no Jetson não foi medida (aparece como 0,0). O `procps` antigo do Jetson não
  aceita `ps -o times`. No Pi, a CPU do worker foi igual em A e B (1,508 núcleo·s/s).
- **Sobreposição:** parte do bloco de overhead rodou enquanto o E1 usava a GPU e um núcleo do controlador. As métricas de
  CPU são medidas no dispositivo e não são afetadas. As latências do cliente sim, mas igualmente em A, B e C, que são
  pareadas.

**Equivalência de resultados.** Os mesmos 30 pedidos determinísticos (*medium*, sementes 7000–7029) foram servidos pela
instalação **anterior** (cópia de rollback) e pela **nova**, na ordem antiga/nova/antiga/nova:
- resultados **idênticos** nos dois dispositivos;
- exec p50: Pi 63,7 / 63,5 / 63,9 / 64,3 ms; Jetson 201,4 / 200,6 / 201,7 / 200,0 ms.

**Conclusão:** a telemetria de fila (D1) está validada fisicamente nos dois dispositivos. Ela é exata nos contadores,
fiel à fila observada e tem overhead pequeno. A matriz confirmatória **não** foi iniciada.
