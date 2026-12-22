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
