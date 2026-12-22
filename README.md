# FreshBind — SBRC 2027

> **continuum-v2 (22/12/2026).** Arquitetura física sem atraso artificial, auditoria da bancada, protocolo em rascunho e caracterização exploratória do decisor LLM local: ver [PROJECT_STATE.md](PROJECT_STATE.md) e `reports/CONTINUUM_V2_*.md`.

> **Revisão de escopo de 22/12.** [Resultados recalculados, inventário das campanhas afetadas e plano de repetição](reports/SITE_REPLICATION.md). O identificador histórico `cloud-luffyub` corresponde à CPU do desktop local com atraso artificial nas rotas fixas. A GPU R9700 foi usada em testes separados do decisor. Não há medida de execução do serviço agrícola em nuvem. As recomendações históricas de avanço ficam suspensas até validar o ambiente novo.

**Working title** — Context and Uncertainty-Aware Service Binding in the IoT Computing Continuum.

Research project initiated 2026-12-03. Target: SBRC 2027; results and novelty are not yet established.

## Research questions
- RQ1: How do telemetry age and resource dynamics affect binding decisions in heterogeneous IoT computing continuums?
- RQ2: Can a volatility-aware freshness model improve decisions over load-aware and age-aware baselines?
- RQ3: Under what conditions can this improve performance without increasing monitoring traffic?

## Roadmap
E0: single-node telemetry pilot; E1: binding characterization; E2: risk modeling; E3: algorithm evaluation; E4: monitoring trade-off. E0 is exploratory, not evidence of binding performance.

## Repository
- `RESEARCH_PROTOCOL.md`: evolving scientific protocol.
- `experiments/e0/`: pilot protocol, collector and offline analysis.
- Future manuscript and experimental campaigns will be separated.

See [project state](PROJECT_STATE.md) for completed experiments and scope limitations.
