# Telemetria de trabalho remanescente • implementação, testes, implantação e smoke test físico (22/12/2026)

## 1. O que foi implementado

**`freshbind/continuum/workest.py`** (novo; Python ≥ 3.6, só biblioteca padrão):
- **`ServiceModel`:** uma janela de 200 tempos de serviço **concluídos** por classe. É atualizada **somente** na
  conclusão, de modo que nunca vê o serviço de um pedido inacabado.
- **Estimativas no instante da leitura:**

| Campo | Definição |
|---|---|
| `work_ms` | Σ das médias de classe dos que aguardam + Σ do **resíduo condicional** E[S − e \| S > e] dos que executam (empírico, por classe) |
| `work_naive_ms` | o mesmo, com max(0, média − e) no lugar do resíduo |
| `wait_next_ms` | espera de um **novo** pedido pela primeira disponibilidade FIFO. Os slots ficam livres nos resíduos e os pedidos em espera são alocados em ordem. Com 1 slot é igual a `work_ms`; com vários slots, é diferente do trabalho total |

- **Regras de retorno declaradas**, contadas em `rules`:

| Regra | Quando se aplica |
|---|---|
| `class` | média da própria classe |
| `prior` | média prévia declarada |
| `pooled` | média de todas as classes |
| `unknown` | nenhuma amostra; contribui 0, e é contada |
| `tail_unseen` | o tempo decorrido já passou de todas as amostras; resíduo 0, e é contado |

**`freshbind/testbed/worker.py`, flag `--queue-detail`** (sem a flag, o comportamento é **idêntico** ao anterior, e há
teste para isso):
- Porta de admissão **FIFO explícita**: o pedido só entra no pool quando há slot livre, na ordem de chegada. Assim,
  "aguardando" e "executando" são **observados**, não inferidos de min(n, slots).
- Tabela por pedido com classe, admissão, início e tempo decorrido. A classe vem de `req["klass"]` ou de
  `"<task>:<points>"`.
- A resposta a `queue` ganha o campo `detail`, com contagens por classe, tempos decorridos, estimativas, `est_us` e
  `read_us` (custo da estimativa) e `model_bytes` (memória do modelo).
- Toda resposta de serviço ganha `ahead_at_arrival` = `inflight_at_arrival − 1`, porque o campo antigo inclui a própria
  requisição (achado da Aira). O campo antigo foi mantido por compatibilidade.

**`freshbind/testbed/agent.py`:**
- Repassa `q_run`, `q_work_ms`, `q_work_naive_ms`, `q_wnext_ms`, `q_oldest_wait_ms`, `q_cls`, `q_rules`, `q_est_us`,
  `q_read_us` e `q_model_bytes`.
- Os campos convencionais (`q_n`, `q_wait`, `q_svc_ms`, …) **continuam presentes**.
- O total de bytes das mensagens periódicas vai para `agent_summary.bytes_out`.

## 2. Testes (`experiments/continuum_v2/test_workest.py`, 10 testes)

| Teste | O que verifica |
|---|---|
| Resíduo condicional, janela e regras de retorno | Valores exatos: E[S \| S > 25] = 65 para {10, 20, 30, 100}; *tail_unseen*; *pooled*; *unknown* |
| 1 slot | `wait_next` = `work`; versão ingênua |
| Vários slots | Primeira disponibilidade FIFO: resíduos 80 e 30, dois em espera de 100 ⇒ 130 ms. Com slot ocioso, 0 |
| **Ausência de vazamento temporal**, com 1, 2 e 4 slots | Um traço FIFO é reproduzido no `QueueDetail`. Os tamanhos de **todos os jobs ainda inacabados** em cada corte são triplicados, e a saída em todo t ≤ corte permanece **idêntica**. O teste também confirma que detecta mudança depois do corte |
| Worker real em loopback (1 e 2 slots) | `n_run` = min(4, slots) e `n_wait` = o restante, observados; tabela de classes; `ahead = inflight − 1`; trabalho 0 ao esvaziar; o agente repassa os campos |
| Worker padrão | sem `detail` e sem `q_work_ms`: comportamento anterior |

Verificações adicionais:
- O código implantado passa no parser com `feature_version=(3, 6)`, o Python do Jetson.
- As 8 verificações de `test_queue_telemetry` continuam passando.

## 3. Implantação

- **Bancada verificada antes:** nenhum processo FreshBind nos dispositivos, carga ~0, nenhum outro projeto ativo nos
  dispositivos. No controlador, carga 0,3–0,6 e GPU sem uso relevante. A sessão `treino` não foi tocada.
- **Comando:** `deploy_devices.py --tag 20261222-qd`, com uma **nova** cópia de rollback (`<repo>.rollback-20261222-qd`).
  A cópia anterior (`rollback-20261222`) foi preservada.
- **Resultado:** 30 arquivos, hashes SHA-256 conferidos nos dois dispositivos (Python 3.13.5 no Pi e 3.6.9 no Jetson).
  Registro em `data/continuum_v2/deploy/20261222-qd.json`.

## 4. Smoke test físico (`qd_smoke.py`, sessão `QD-S20261222`)

- **Duração:** 15,4 minutos, dentro do limite de 30.
- **Escopo:** **não é campanha**. Pi (Wi-Fi) e Jetson (Ethernet) em rede real, com o LuffyUB **apenas** como controlador
  e gerador de carga.
- **Desenho por dispositivo:**
  - pares ABBA de 90 s, com 1 slot e carga Poisson aberta a ρ = 0,7, classes baixa/média em 50/50, mesma semente
    dentro do par;
  - A: worker sem `--queue-detail`;
  - B: worker com `--queue-detail`;
  - mais uma execução B com slots = ncpu (60 s).
- **Agente:** 4 Hz.
- **Resultado geral:** 0 falhas em 9 771 pedidos, e todos os invariantes válidos (`n_run ≤ slots`,
  `n_run + n_wait = q_n`).

### 4.1 Qualidade da estimativa contra a espera realizada

A espera realizada é o intervalo entre o recebimento no worker e o início no processo filho, no relógio do próprio
dispositivo. A estimativa usada é a da última leitura antes do recebimento; a idade mediana é 118–134 ms.

| Dispositivo | Execução | Espera média (ms) | Contagem × serviço EWMA: MAE / r | **Trabalho condicional: MAE / r** | Ingênuo: MAE / r |
|---|---|---:|---|---|---|
| Pi 4, 1 slot | B par 0 | 32,1 | 39,9 / 0,34 | **33,2 / 0,42** | 33,0 / 0,42 |
| Pi 4, 1 slot | B par 1 | 41,7 | 39,8 / 0,46 | **32,1 / 0,57** | 32,1 / 0,57 |
| Jetson, 1 slot | B par 0 | 94,3 | 91,0 / 0,48 | **67,8 / 0,61** | 67,9 / 0,61 |
| Jetson, 1 slot | B par 1 | 100,8 | 88,4 / 0,66 | **61,9 / 0,74** | 62,0 / 0,74 |
| Pi 4, 4 slots | B | 10,5 | 119,1 / 0,44 | **9,6 / 0,59** | 81,9 / 0,53 |
| Jetson, 2 slots | B | 23,7 | 116,7 / 0,37 | **21,3 / 0,62** | 75,7 / 0,55 |

**Leitura:**
- **Com 1 slot**, o trabalho estimado reduz o MAE em 17–30% e aumenta a correlação em relação à contagem.
- O **resíduo condicional não acrescenta quase nada** ao ingênuo. As tarefas `agri_ts` têm serviço quase determinístico
  por classe, então o tempo decorrido informa pouco além da média. Isso confirma a ressalva de §3.6 da auditoria: o
  valor do resíduo condicional depende da variabilidade do serviço.
- **Com vários slots**, a contagem × serviço e o trabalho total **superestimam muito** a espera (viés de +64 a +118 ms).
  A primeira disponibilidade FIFO reduz o MAE em ~90%. O tratamento correto dos slots é a maior contribuição prática
  da nova telemetria.
- **Correlações moderadas** (0,4–0,75). Mesmo com 125 ms de idade, chegadas novas e variação de serviço dominam o erro.
  Descontar a idade **sem** modelar chegadas (`*_drain`) cria viés negativo de −17 a −61 ms, como na simulação.

### 4.2 Custo da instrumentação

Pares A/B com **o mesmo cronograma de pedidos**:

| Dispositivo | Classe | Execução A → B | Espera A → B (ms) | Cliente A → B (ms) |
|---|---|---|---|---|
| Pi 4 | baixa | +3,3% / +4,1% | +4,0 / +5,5 | +5,3 / +8,4 |
| Pi 4 | média | +2,8% / +2,6% | +3,7 / +6,1 | +6,1 / +8,5 |
| Jetson | baixa | −1,0% / −0,2% | +6,2 / +8,3 | +5,9 / +8,2 |
| Jetson | média | −0,3% / −0,2% | +4,6 / +6,5 | +4,1 / +6,8 |

| Recurso | A | B |
|---|---|---|
| Bytes por mensagem periódica | 385–390 | 572–593 (**+49%**; +~760 B/s a 4 Hz) |
| CPU do agente, Pi (núcleo·s/s) | 0,0070–0,0072 | 0,0073–0,0074 |
| CPU do agente, Jetson | 0,0257–0,0278 | 0,0254–0,0278 |
| Tempo de estimativa (mediana / máximo) | — | Pi 55–61 / 110 µs; Pi com 4 slots 88 / 190 µs; Jetson 140–148 µs / 1,1 ms |
| CPU do worker, Pi | 0,53–0,59 | 0,55–0,61 (+~0,02 núcleo) |
| CPU do worker, Jetson | — | não mensurável: o `procps` antigo não tem `ps -o times`, limitação já conhecida |
| Memória do modelo | — | ≈ 26 KiB para 3 classes × 200 amostras (`tracemalloc` local) |

**Achado relevante.** A porta FIFO explícita **acrescenta de 4 a 8 ms de espera e de latência** nos dois dispositivos
com ρ = 0,7. A execução fica +3% no Pi e inalterada no Jetson. A causa provável é a passagem de bastão entre threads:
liberar o slot, acordar o próximo e enviá-lo ao pool. Sem a porta, o job já está na fila interna do pool. Como o custo
se acumula na fila (cada job a mais aumenta o serviço efetivo), ele é **da mesma ordem** dos ganhos de decisão em
discussão (2–5 ms).

**Mitigação proposta, antes da campanha:**
- registrar o início **no processo filho** (memória compartilhada herdada por fork, compatível com Python 3.6),
  mantendo a fila interna do pool;
- **ou** tratar `--queue-detail` como condição experimental, com o controle de instrumentação do P-CQS v2 (§5)
  medindo o custo.

Com duas repetições por dispositivo, este é um sinal de triagem, consistente nos 8 pares classe × par.

## 5. Limitações

- O smoke test tem 2 pares por dispositivo e 90 s por execução. Não é estimativa confirmatória.
- A espera medida inclui o atraso de envio ao pool.
- Com a porta FIFO, "executando" começa no envio ao pool, não no início real no filho. A diferença é medida por
  `pool_submit_mono_ms`.
- O Wi-Fi do Pi e a Ethernet do Jetson diferem. A latência do cliente inclui a rede, enquanto a espera e a estimativa
  são medidas no dispositivo.
