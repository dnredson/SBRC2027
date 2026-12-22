# Custos estimados do continuum-v2 • 22/12/2026

**Nada foi contratado e nenhuma API paga foi chamada.** Os cálculos estão em [`experiments/continuum_v2/cost_model.py`](../experiments/continuum_v2/cost_model.py) → [`analysis/continuum_v2/costs.json`](../analysis/continuum_v2/costs.json). Valores em USD.

## 1. Bases

- **Tamanho dos prompts (medido localmente, tokenizador Qwen):** convencional 210, temporal 352 e incerteza 420 tokens de entrada; ~10 de saída. Para outros tokenizadores, aplicamos margem de **+30%** (temporal 458, incerteza 546) e 15 tokens de saída. O cabeçalho fixo é pequeno (< 1.024 tokens), então **não se conta com cache de prompt**.
- **Modelos com raciocínio** (família GPT-5): se o esforço de raciocínio não puder ser zerado, os tokens de raciocínio são cobrados como saída. A coluna "com raciocínio" soma 300 tokens de saída por decisão, um limite superior ilustrativo.
- **Volumes de decisões:** smoke de 1 mil; piloto de 10 mil; braços de API opcionais em B, 21 mil; braço de API da matriz A, 82 mil; três níveis de informação em A, 250 mil.
- **Preços de API.** Anthropic: página oficial de preços da documentação da plataforma, consultada em 22/12/2026. OpenAI: anúncios oficiais do GPT-5 e do GPT-5.4 mini/nano; **a página viva de preços não pôde ser aberta**, então é preciso confirmar.
- **Preços de VM:** rastreadores secundários; ver `CLOUD_DEPLOYMENT_OPTIONS.md`.

## 2. API remota, nível "incerteza" (546 tokens de entrada, 15 de saída)

| Modelo (US$/MTok entrada / saída) | US$ por mil decisões | 1 mil | 10 mil | 21 mil (B opcional) | 82 mil (A) | 250 mil |
|---|---:|---:|---:|---:|---:|---:|
| Claude Haiku 5.5 (0,10 / 0,50) | 0,062 | 0,06 | 0,62 | 1,30 | 5,10 | 15,53 |
| Claude Sonnet 5.5 (2 / 10) | 1,24 | 1,24 | 12,42 | 26,08 | 102,03 | 310,50 |
| Claude Opus 5.5 (4 / 20) | 2,48 | 2,48 | 24,84 | 52,16 | 204,06 | 621,00 |
| GPT-5 nano (0,05 / 0,40) | 0,033 (0,15 c/ raciocínio) | 0,03 (0,15) | 0,33 (1,53) | 0,70 (3,22) | 2,74 (12,59) | 8,32 (38,33) |
| GPT-5 mini (0,25 / 2,00) | 0,17 (0,77) | 0,17 (0,77) | 1,67 (7,67) | 3,50 (16,10) | 13,68 (62,97) | 41,62 (191,62) |
| GPT-5.4 nano (0,20 / 1,25) | 0,13 (0,50) | 0,13 (0,50) | 1,28 (5,03) | 2,69 (10,56) | 10,51 (41,32) | 31,99 (125,74) |
| GPT-5.4 mini (0,75 / 4,50) | 0,48 (1,83) | 0,48 (1,83) | 4,77 (18,27) | 10,02 (38,37) | 39,19 (150,09) | 119,25 (456,75) |

O custo por decisão é **dominado pela entrada**. O custo financeiro não é o limitante: um braço inteiro da matriz A com um modelo pequeno custa entre 3 e 15 US$. O limitante é a **latência**. A caracterização local indica d\* ≈ 13 ms, e uma API remota acrescenta RTT de WAN e fila do provedor, provavelmente centenas de ms (a medir). O desenho com API serve para **medir o preço temporal da inteligência remota**, não para buscar ganho de binding.

**Recomendação de teto:** etapa 1, smoke de latência com 1 mil decisões em **snapshots sintéticos** (nenhum dado da bancada sai do laboratório) num modelo pequeno de cada provedor, menos de 1 US$. Etapa 2, só se a etapa 1 justificar: braço de API em B, teto de 20 US$. O adaptador recusa chamadas sem `allow_paid`, `FRESHBIND_ALLOW_PAID_API=1`, orçamento e preços explícitos, e acompanha o gasto acumulado contra o teto.

## 3. VM em nuvem (on-demand, 30 GB de disco, 1 IPv4, 5 GB de saída)

| Opção | 10 h | 30 h | 60 h | Matriz B (~16 h) | Matriz A (~130 h) |
|---|---:|---:|---:|---:|---:|
| AWS sa-east-1 c7g.large (recomendada) | 1,97 | 4,42 | 8,09 | 2,71 | 16,66 |
| AWS sa-east-1 t3.medium (burstável, não recomendada) | 1,53 | 3,10 | 5,46 | 2,01 | 10,95 |
| AWS us-east-1 c7g.large (2º nível de RTT) | 1,26 | 2,87 | 5,30 | 1,74 | 10,95 |
| GCP southamerica-east1 e2-standard-2 | 1,76 | 4,07 | 7,53 | 2,45 | 15,62 |
| Azure Brazil South D2as_v5 (limite superior de 0,23/h) | 3,32 | 8,14 | 15,37 | 4,76 | 32,26 |
| OpenStack institucional | ~0 | ~0 | ~0 | ~0 | ~0 |

O tráfego é pequeno: ~1,5 M de requisições × ~2 KB mais telemetria ≈ 3–5 GB na matriz A. Com a VM ligada só durante as sessões, o custo segue a tabela. Uma VM esquecida ligada por um mês custaria ~80 US$ (c7g.large sa-east-1).

## 4. Custos locais e de tempo

| Item | Matriz B | Matriz A |
|---|---:|---:|
| Tempo de bancada (7 min por execução) | ~15 h (2 sessões) | ~126 h (3–4 semanas em sessões de 8 h) |
| GPU R9700 ocupada (braços LLM locais) | ~4 h (32 execuções) | ~21 h (180 execuções) |
| Energia da GPU nos braços LLM (~140 W quente) | ~0,5 kWh | ~3 kWh |
| Disco (traços) | ~2 GB | ~15–20 GB; **hoje há só 6,6 GB livres no LuffyUB** |
| Calibração, triagem e replay | ~4 h | ~8 h |

## 5. Resumo por matriz

| | B (reduzida) | A (completa) |
|---|---|---|
| Dinheiro | 3 US$ de VM (+ ≤ 20 US$ de API, opcional) | 17 US$ de VM + 5–60 US$ de API, conforme o modelo |
| Tempo | ~20 h de bancada | ~135 h de bancada |
| Dependências | D1 (telemetria de fila), D2 (VM), D3 (implantação), D5 (disco) | B + D4 (API aprovada) + 2º site de WAN recomendado |
