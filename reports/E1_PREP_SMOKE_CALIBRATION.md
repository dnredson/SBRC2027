# Preparação E1: calibração e smoke tests (07/12/2026, somente LuffyUB)

O ROS e o Jetson estavam inacessíveis (ver [bloqueios](OPERATIONAL_BLOCKERS.md)). As medições abaixo vêm só do desktop e **não substituem** a calibração dos nós Mist e Fog.

## Calibração do nó Cloud (LuffyUB, `calibrate.py node`, Python 3.9, núcleos 4–7)

| Medida | Resultado |
|---|---|
| Demanda baixa (`agri_ts`, 2.000 pontos) | p50 2,80 ms; p99 2,82 ms |
| Demanda média (8.000 pontos) | p50 11,42 ms; p99 11,47 ms |
| Demanda alta (24.000 pontos) | p50 34,64 ms; p99 36,19 ms |
| `synthetic` 2M iterações | p50 89,4 ms |
| Vazão, demanda média (1/2/4/8 processos) | 88 / 176 / 323 / 326 tarefas/s: satura em 4, o limite de afinidade |
| Overhead do agente (4 Hz, envio a cada 1 s e 5 s) | 0,15% de um núcleo |
| GB A3 portátil: carga / inferência p50, p95, p99 | 0,27 ms / 14,7, 15,6, 28,9 µs |
| FreshBind-Stat: carga / inferência | 0,05 ms / 1,16, 1,34, 1,53 µs |
| Temperatura | o `thermal_zone` exposto marca 16,8 °C e **não é o sensor do CPU** (o k10temp fica em hwmon). Throttling não se aplica ao x86. |

Os níveis de demanda são provisórios. Na proposta, eles serão redefinidos pelo tempo de serviço no nó mais lento (Pi): cerca de 50, 200 e 800 ms.

## Smoke tests locais (3 nós emulados: 1 + 1 + 2 núcleos disjuntos, Python 3.9 nos nós, controlador em Python 3.14)

Cada execução teve aquecimento de 10 s, 40 s de medição, 60 req/s de demanda média, carga de fundo em rajadas a 50% e telemetria a cada 5 s. Foi feita uma réplica por configuração: **sem valor inferencial**.

- **v1** (sem contabilização de requisições em voo): 9/9 execuções completas, 2.408/2.408 requisições por execução. As estratégias sensíveis à carga sofreram *herding*: p95 de 62–125 ms e excesso de custo de 2,5–5,6 frente ao melhor nó real, contra 24,7 ms e 1,29 no Round Robin. O Oracle só evitou o problema porque a verdade a 4 Hz se atualiza rápido. Conclusão: `inflight_weight=1` passou a ser fixo no protocolo.
- **v2** (`inflight_weight=1`): 9/9 execuções completas e 100% de sucesso. p95 entre 23,6 e 24,7 ms em todas as estratégias, porque a carga ainda está baixa para diferenciar. Excesso de custo médio: Oracle 0,23, Last Value 0,42, EWMA 0,44, FreshBind-ML 0,49, AoI-Aware 0,72, FreshBind-Stat 0,80, Round Robin 1,33. Overhead de decisão (p50, 3 nós): 9 µs (LV/EWMA), 24–27 µs (lookups) e 65 µs (GB portátil). O atraso decisório de 5 s elevou a idade na aplicação de ~2,1 s para ~9,1 s, e o tempo de resposta passou a refletir o atraso (5.015 ms). A compensação é exercitada com o mesmo traço, mas uma réplica não permite comparar.
- Também verificados:
  - perda emulada (30% → 6/12 e 7/13 mensagens descartadas);
  - atraso emulado;
  - checkpoint (DONE + MANIFEST.sha256);
  - ordem aleatória com semente registrada;
  - versões por execução;
  - encerramento gracioso a partir da execução 3 da v1.

O tempo de resposta é dominado pelo serviço local (~11 ms). Na E1, ρ e as demandas serão definidos a partir da calibração nos nós reais, para que a escolha do nó tenha efeito mensurável.

Artefatos: `analysis/e1-prep/` (sumários, matrizes, ordem, manifestos por execução e `RAW_SHA256SUMS` dos dados brutos mantidos em `results/e1-prep/` no LuffyUB).
