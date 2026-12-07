# FreshBind testbed (mínimo, sem Kubernetes)

Binding = escolha, por requisição, do nó que executa a tarefa. Todos os workers têm o mesmo serviço instalado (este repositório). Não há migração de containers.

| Componente | Arquivo | Onde roda | Canal |
|---|---|---|---|
| Agente de monitoramento | `agent.py` | cada nó | UDP → controlador (telemetria) |
| Worker de tarefas | `worker.py` (+ `apps.py`) | cada nó | TCP (aplicação) |
| Controlador central e políticas | `controller.py`, `policies.py` | desktop (Cloud) | recebe requisições/telemetria, despacha aos workers |
| Gerador de requisições | `reqgen.py` | desktop | TCP → controlador |
| Carga de fundo | `loadgen.py` | cada nó | local |
| Ground truth independente | `truth.py send` / `truth.py serve` | nós → desktop | TCP dedicado; encaminha ao Oracle por UDP |
| Calibração | `calibrate.py node` / `calibrate.py net` | nó / desktop | — |
| Campanhas | `campaign.py`, `analyze_runs.py` | desktop | SSH para os nós |

Compatibilidade:

- O código dos nós (`common`, `apps`, `worker`, `agent`, `loadgen`, `truth`, `calibrate`, `../portable_trees.py`, `../stat_model.py`, `policies`) usa só a biblioteca padrão e é compatível com Python ≥ 3.6 (`vermin -t=3.6-`). Foi executado com 3.9 no smoke test.
- Os modelos rodam nos nós e no controlador em Python puro a partir dos JSON portáveis, sem sklearn.

Timestamps registrados (relógio de parede; nós sincronizados por chrony):

- telemetria: `sample_ts`, `send_ts` (agente) e `recv_ts` (controlador);
- decisão: `t_gen`, `t_arrival`, `t_decision_start`, `t_decision_computed`, `t_decision_end` (após o atraso decisório emulado) e `t_dispatch`;
- worker: `t_worker_recv`, `t_exec_start`, `t_exec_end`, `t_worker_send`;
- conclusão: `t_complete`;
- idade da telemetria no início e na aplicação da decisão.

Impairments emulados no próprio agente (sem root ou `tc`): perda (`--loss`) e atraso adicional (`--extra-delay-ms`). O atraso decisório é emulado no controlador (`--decision-delay`), com compensação opcional (`--compensate-delay`).

Smoke test local (três nós emulados por núcleos disjuntos do desktop):

```bash
taskset -c 0-3 .venv/bin/python freshbind/testbed/campaign.py \
  --matrix configs/testbed/matrix.smoke-v2.json --inventory configs/testbed/inventory.local-smoke.json \
  --out results/e1-prep/smoke-local-v2
.venv/bin/python freshbind/testbed/analyze_runs.py results/e1-prep/smoke-local-v2
```

Com nós reais, copie `configs/testbed/inventory.example.json` para `configs/testbed/inventory.json` (não versionado), use aliases SSH do `~/.ssh/config` e sincronize o repositório nos nós (`git pull` ou `rsync`). Os logs dos nós chegam ao desktop pela saída padrão do SSH; nada é gravado no SD.
