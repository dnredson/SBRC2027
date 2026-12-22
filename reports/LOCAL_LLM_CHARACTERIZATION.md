# Caracterização exploratória do decisor LLM local (R9700) • 22/12/2026

**Classificação: EXPLORATÓRIA.** Os resultados não ajustam modelos, prompts nem limiares do protocolo confirmatório. A única exceção é declarada: o timeout de 2 s do braço local foi fixado a partir da cauda observada. Os snapshots são **sintéticos**. A concordância com uma função de custo **não** é benefício de binding.

## 1. Montagem

- **Hardware:** Radeon AI PRO R9700 (gfx1201, 32 GiB) no LuffyUB, Ollama 0.40.13. A GPU estava ociosa e sem processos antes de cada bloco. Um gate abortava se houvesse modelo de outro projeto carregado ou GPU ocupada. Ele abortou uma vez, logo após o descarregamento do 35B (pico transitório de 15%, sem processo externo na verificação seguinte). O 1,5B foi então rodado numa sessão separada (B). Nenhuma sessão de outro projeto foi interrompida.
- **Modelos instalados e usados:** `qwen3.6:35b` (35,5 B, Q4_K_M, digest `a7eb95c5…`) e `qwen2.5:1.5b-instruct-q4_1`. Não usados: `placement-ctl-qwen3-1.7b` (pertence a outro projeto) e `qwen3-embedding` (não é gerador). Nenhum modelo foi baixado (disco com 99% de uso).
- **Snapshots:** `data/continuum_v2/snapshots/bench.json`, 120 snapshots, semente 1, sha256 `6465f1d5…`. São causais e anonimizados (A/B/C, ciclo balanceado das 6 permutações) e têm **cota do vencedor do Oracle** (40 por camada). Portanto, o conjunto é de caracterização, não uma carga representativa. Contêm três sites: mist e fog com tempos de serviço históricos, e uma **nuvem hipotética** (vCPU 2× o desktop, RTT de 25, 60 ou 120 ms). As mesmas entradas foram usadas em todas as estratégias.
- **Chamada:** `/api/generate`, streaming (para medir TTFT), `temperature=0`, `seed=0`, saída estruturada por JSON Schema (`site ∈ {A,B,C}`), `num_predict=32`, `think=false`. No subconjunto com raciocínio: `think=true`, `num_predict=2048`.
- **Medidas por chamada:** tempo de parede, TTFT, durações do Ollama (carga, prompt, geração), tokens, validade, e uma janela de 20 Hz com ocupação da GPU, VRAM, potência e tempo de CPU do Ollama.
- **Fases:** frio (descarregar → 1 decisão, 3×); quente (360 = 120 snapshots × 3 níveis de informação, ordem aleatória, 3 aquecimentos descartados); raciocínio (20); concorrência 2 e 4 (24 cada).
- **Dados:** `data/continuum_v2/llm_bench/S20261222{a,b}/`. **Análise:** `analysis/continuum_v2/llm_bench_S20261222{a,b}.json` (`experiments/continuum_v2/analyze_bench.py`). O `session.json` da sessão A foi reconstruído depois do aborto e está rotulado como tal.

## 2. Custo de inferência

| Modelo / fase | n | Parede p50 / p95 (ms) | TTFT p50 | Tokens entrada / saída | Prompt tok/s | Saída tok/s | GPU ocupada | VRAM máx. | Potência |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 35B frio | 3 | 22.371 / 22.607 (carga 21,5 s) | — | 210 / 10 | — | — | — | 24,2 GiB | — |
| 35B quente, convencional | 120 | **336 / 431** | 227 | 210 / 10 | 1.234 | 92 | 81% | 24,8 GiB* | 132 W |
| 35B quente, temporal | 120 | 356 / 453 | 245 | 352 / 11 | 1.885 | 94 | 80% | | 143 W |
| 35B quente, incerteza | 120 | 350 / 453 | 262 | 420 / 9 | 2.050 | 108 | 81% | | 146 W |
| 35B raciocínio (temporal) | 20 | **17.836 / 18.914** | — | 349 / **1.797** | — | 113 | 90% | | 235 W |
| 35B concorrência 2 / 4 | 24/24 | 517 / 688 (p50) | — | 351 / 11 | — | — | ~78% | | |
| 1,5B frio | 3 | 756 (carga 0,67 s) | — | 222 / 7 | — | — | — | 3,5 GiB | — |
| 1,5B quente (3 níveis) | 360 | **79–89 / 91–103** | 33–44 | 222–432 / 7 | 9–12 mil | 159–166 | 75–77% | 3,6 GiB | 124–143 W |

\*VRAM total da placa, incluindo ~1,2 GiB de uso de base. `/api/ps` mostrou `size_vram = size` (22,2 GB) depois de cada partida a frio, ou seja, o modelo inteiro estava na GPU. CPU do processo Ollama: ~3 ms por decisão quente, então a inferência roda de fato na GPU.

**Vazão:** 35B, 2,64 decisões/s em série, 2,83/s com 2 chamadas e 3,65/s com 4; a latência por chamada dobra. 1,5B: 11,8/s, 11,9/s e 14,1/s. **Validade:** 360/360 em cada modelo no modo quente, 0 timeouts e 0 fallbacks. No raciocínio, **11/20 respostas inválidas (55%)**: a saída estruturada e o orçamento de 2.048 tokens não seguraram o texto final. **Cold start:** 21,5 s no 35B e 0,67 s no 1,5B. Um decisor descarregado por `keep_alive` custa uma ordem de grandeza mais que um prazo inteiro.

**Para onde vai o tempo (35B quente):** cerca de 200 ms de processamento do prompt (210–420 tokens a 1,2–2 mil tok/s) e ~100 ms para gerar ~10 tokens. Reaproveitar o cache de prefixo (cabeçalho fixo primeiro) e encurtar o prompt reduziria o tempo. **Isso não foi otimizado**, para não ajustar o decisor com estes dados.

## 3. Qualidade da escolha (snapshots idênticos, sintético)

Referência de acerto das heurísticas no mesmo conjunto, com decisão instantânea: Last Value 67%, `pred_unc` 64%, TE-B 57%, Oracle 100% (`analysis/continuum_v2/replay_heuristics.json`).

| Modelo / informação | Acerto contra o Oracle | Concordância com LV | Concordância com `pred_unc` | Participação do rótulo "A" (esperado ~33%) |
|---|---:|---:|---:|---:|
| 35B convencional | 45% | 40% | 41% | **57%** |
| 35B temporal | 44% | 39% | 39% | 45% |
| 35B incerteza | 60% | 79% | **89%** | 23% |
| 1,5B convencional | 42% | 41% | 33% | 68% |
| 1,5B temporal / incerteza | 31% | 23% | 24% | **100%** |

- Com informação convencional ou temporal, o 35B escolhe **pior que a heurística imediata**. A informação temporal (idade, histórico) não melhorou a escolha.
- Com a dica de incerteza (fila estimada ± r e J esperado), o 35B **copia a dica** em 89% das vezes. O ganho de acerto vem da dica, não do raciocínio do modelo. É exatamente o risco L8 da auditoria.
- **Viés de posição:** o 35B escolhe o primeiro item da lista em 57% das decisões no modo convencional. O 1,5B escolhe "A" em 100% nos modos temporal e incerteza, um comportamento degenerado. Sem a permutação balanceada, esse viés se confundiria com a qualidade de destinos específicos.
- O modo raciocínio não melhorou a qualidade: acerto de 30% contando as inválidas como erro, ou 6/9 entre as válidas, com amostra pequena. Custou ~50× mais tempo.

## 4. Decomposição informação × decisão × tempo (replay, `analyze_bench.py`)

Para cada chamada quente com latência medida d, comparou-se: heurística imediata H; a mesma escolha de H aplicada após d (controle de atraso pareado); e o LLM aplicado após d. H é o LV no nível convencional e `pred_unc` nos níveis temporal e incerteza. Médias de J (ms penalizados) com IC95% bootstrap:

| Modelo / informação | Custo temporal (atrasada − imediata) | Efeito da decisão (LLM − atrasada) | Líquido (LLM − imediata) | Violações de prazo LLM / imediata |
|---|---:|---:|---:|---:|
| 35B convencional | +570 [544, 598] | +232 [113, 376] | +802 [683, 945] | 90% / 10% |
| 35B temporal | +614 [582, 647] | +257 [124, 425] | +871 [743, 1.034] | 90% / 10% |
| 35B incerteza | +583 [551, 615] | **+9 [1, 19]** | +591 [559, 625] | 80% / 10% |
| 1,5B convencional | +102 [96, 108] | +292 [177, 420] | +394 [279, 520] | 70% / 10% |
| 1,5B temporal | +108 [103, 114] | +342 [218, 486] | +451 [327, 590] | 70% / 10% |

**Latência de equilíbrio.** No mesmo conjunto, o Oracle atrasado de d deixa de superar a melhor heurística imediata quando d > **d\* ≈ 13 ms** (`pred_unc`; 26 ms contra LV; 10–30 ms por classe). Pela definição, d\* é no máximo o regret restante da melhor heurística imediata, porque cada ms de decisão entra na latência ponta a ponta. Logo, **nenhum decisor por requisição com latência acima do regret restante pode compensar no caminho crítico**, por melhor que seja a escolha. O 35B quente está ~25× acima de d\*. O 1,5B está ~6× acima e ainda escolhe pior.

## 5. O que isto permite afirmar, e o que não permite

- **Permite:** custos de latência, validade, viés de posição, uso efetivo da GPU, vazão e cold start do decisor local nesta bancada; e a observação estrutural de que, com prazos da ordem de 10² ms e decisão no caminho crítico, o custo temporal domina.
- **Não permite:** afirmar benefício ou prejuízo de binding na bancada física. Os snapshots são sintéticos, a nuvem é hipotética e a escala de J depende dos prazos registrados. Afirmar que LLMs "não servem" também não se sustenta: o resultado vale para a **decisão por requisição no caminho crítico**. Desenhos em que o LLM fica fora do caminho crítico (ajuste periódico de política, reúso de decisões; ver `reports/LLM_DECISION_REUSE_PROPOSAL.md`) e tarefas de serviço longas (classe `high`, segundos) não foram avaliados e são os regimes em que d\* pode ser grande.
- **Implicação para o protocolo:** H4 pré-registra a previsão de efeito líquido negativo onde a latência p50 > d\*. A matriz inclui a classe `high`, em que o serviço leva centenas de ms a ~1 s e o regret restante é maior, para testar onde a previsão pode se inverter.
