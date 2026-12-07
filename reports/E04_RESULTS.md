# FreshBind E0.4 — ablação de características e congelamento do candidato (07/12/2026)

**Resumo.** Na E0.2, o ganho preditivo da E0.3 sobre Age-only **não vem do histórico**: vem da combinação de idade e última utilização numa árvore. Acrescentar ao par (idade, última CPU) estatísticas ou descritores temporais em janela de 10, 30 ou 60 s altera o MAE médio em no máximo 0,08 pp, com sinal inconsistente entre campanhas. Um histórico das últimas três mensagens (A7, post hoc) reduz o MAE em 0,13 pp (GB, 4/5 campanhas) e 0,22 pp (RF, 5/5). O efeito é consistente, mas pequeno. **Nesta base de dados não há evidência de que o modelo aprenda dinâmica temporal**, e o FreshBind não deve reivindicar isso. O candidato congelado passa a ser Gradient Boosting com **idade + última CPU** (A3).

## Ablação, cenário A, janela de 10 s (LOSO, 5 campanhas)

Média por campanha de MAE e RMSE (pp) e R². Entre colchetes, a faixa de MAE entre campanhas. A6/10 s reproduz exatamente as previsões publicadas da E0.3 (diferença máxima 0,0).

| Conjunto | GB MAE | GB RMSE | GB R² | RF MAE | RF RMSE | RF R² |
|---|---:|---:|---:|---:|---:|---:|
| A1 idade | 18,51 [17,84–19,52] | 23,69 | 0,140 | 18,02 [17,35–19,10] | 23,36 | 0,164 |
| A2 última CPU | 18,09 [17,44–18,54] | 23,47 | 0,156 | 18,05 [17,40–18,49] | 23,51 | 0,153 |
| **A3 idade + CPU** | **14,62** [13,85–15,73] | 20,67 | 0,346 | **13,96** [13,18–14,99] | 20,34 | 0,367 |
| A4 A3 + média, desvio | 14,61 | 20,56 | 0,352 | 13,87 | 20,32 | 0,367 |
| A5 A3 + passos, inclinação, deltas 1/5/10 s | 14,62 | 20,60 | 0,350 | 13,89 | 20,38 | 0,364 |
| A6 completo (E0.3) | 14,61 [14,00–15,67] | 20,56 | 0,353 | 13,90 [13,22–14,89] | 20,37 | 0,365 |
| A7 A3 + últimas 3 mensagens (post hoc) | 14,49 [13,88–15,44] | 20,56 | 0,353 | 13,73 [13,08–14,94] | 20,29 | 0,370 |

Referências: constante 21,41; Age-only (Ridge, E0.3) 18,76; lookups estatísticos `stat_age` 18,77, `stat_age_last` 15,73, **FreshBind-Stat** (`stat_age_last_vol`) 14,96 (RMSE 21,22; R² 0,310).

### Diferenças pareadas por campanha (ΔMAE, pp; < 0 indica melhora)

| Contraste | GB média [mín, máx] | GB campanhas melhores | RF média [mín, máx] | RF campanhas melhores |
|---|---:|---:|---:|---:|
| A1 − A3 | +3,89 [+3,79, +4,00] | 0/5 | +4,07 [+3,83, +4,17] | 0/5 |
| A2 − A3 | +3,47 [+2,81, +3,77] | 0/5 | +4,10 [+3,50, +4,47] | 0/5 |
| A4 − A3 | −0,01 [−0,10, +0,18] | 3/5 | −0,08 [−0,17, −0,00] | 5/5 |
| A5 − A3 | +0,00 [−0,11, +0,09] | 2/5 | −0,06 [−0,14, +0,03] | 4/5 |
| A6 − A3 | −0,01 [−0,16, +0,15] | 3/5 | −0,06 [−0,17, +0,04] | 4/5 |
| A7 − A3 | −0,13 [−0,28, +0,03] | 4/5 | −0,22 [−0,51, −0,06] | 5/5 |
| A6/30 s − A3 | +0,04 | 2/5 | −0,05 | 3/5 |
| A6/60 s − A3 | −0,04 | 3/5 | −0,01 | 3/5 |

Decomposição do ganho do GB A6 sobre Age-only (4,15 pp):

- classe do modelo com a mesma entrada (A1 GB − Age-only Ridge): 0,25 pp;
- interação idade × última CPU (A1 − A3): 3,89 pp;
- histórico (A3 − A6): 0,01 pp.

Com as mesmas entradas, RF − GB = −0,67 pp em A3 (5/5 campanhas).

### Onde o histórico ajuda ou atrapalha

- **Por intervalo**. ΔMAE de A6 − A3 (GB/RF):
  - 1 s: −0,08 / −0,04;
  - 5 s: −0,34 / −0,48;
  - 15 s: +0,23 / +0,18;
  - 30 s: +0,15 / +0,12.

  O pequeno benefício aparece em 5 s, quando o histórico está parcialmente disponível. Em 15 e 30 s, as features ficam 100% ausentes com janela de 10 s e a piora é pequena. Janelas de 30 e 60 s restauram a disponibilidade (`availability.png`), sem ganho agregado. A7, disponível em 100% das decisões, ajuda em 5–30 s (−0,12 a −0,51 pp) e piora o GB em 1 s (+0,25).
- **Por perfil**. O ganho de A3 sobre Age-only está concentrado no perfil **estável** (MAE 15,14 → 1,56 pp) e, em parte, no de rajadas (21,21 → 17,94). No periódico, A3 fica ligeiramente pior que Age-only (21,22 vs 20,91), e no aleatório praticamente não muda (17,95 vs 18,09). A última CPU funciona sobretudo como **assinatura de nível dos perfis sintéticos** (o estável fica em 50%). Esse ganho pode não se transferir para outros níveis e dinâmicas, e por isso a E0.5 foi proposta.
- **Calibração**. As curvas por faixa de GB e RF (A1, A3, A6, A7) e do FreshBind-Stat acompanham a diagonal nas médias. A RF A1 subestima a faixa alta (prevê ~46, observa ~51). A curva agrega decisões correlacionadas.

## Custo (execução isolada, LuffyUB, 1 núcleo fixado, warmup 300, 3.000 chamadas)

| Modelo | Bytes (pickle ou JSON) | Carga | Inferência individual p50 / p95 / p99 | Lote |
|---|---:|---:|---:|---:|
| GB A3, sklearn 1.9.1 | 86.827 | 0,37 ms | 308 / 321 / 358 µs | 130 ns/linha |
| GB A6, sklearn | 86.939 | 0,36 ms | 326 / 343 / 367 µs | 205 ns/linha |
| RF A3, sklearn | 914.768 | 0,19 ms | 963 / 996 / 1.014 µs | 247 ns/linha |
| RF A6, sklearn | 848.352 | 0,19 ms | 989 / 1.027 / 1.047 µs | 316 ns/linha |
| GB A3, **portátil, Python puro** (3.9) | 38.365 | 0,27 ms | **14,7 / 15,6 / 28,9 µs** | — |
| RF A3, portátil (3.9) | 509.145 | 3,7 ms | 15,7 / 16,9 / 17,7 µs | — |
| FreshBind-Stat, JSON (3.9) | 6.980 | 0,05 ms | 1,16 / 1,34 / 1,53 µs | — |
| AoI lookup `stat_age`, JSON (3.9) | 1.028 | 0,01 ms | 0,51 / 0,55 / 0,59 µs | — |

Na chamada individual do sklearn, o custo é dominado pela sobrecarga da biblioteca. O preditor portátil reproduz o pipeline do sklearn (erro máximo 4×10⁻¹⁴ pp em 50.000 linhas) com custo cerca de 20 vezes menor e não exige sklearn nos nós (o Jetson com JetPack 4 tem Python 3.6). Os valores são do desktop e precisam ser medidos de novo no Pi e no Jetson (`calibrate.py node`).

## Congelamento (`models/freshbind-v0`, hashes em `MANIFEST.json` e `SHA256SUMS`)

| Artefato | Papel | Entradas |
|---|---|---|
| `freshbind-ml-gb-a3` | **FreshBind-ML** (primário) | `age_s, last_cpu` |
| `freshbind-stat` | **FreshBind-Stat** | idade × faixa de CPU × tercil de `msg_absdelta_mean` (K=3 mensagens) |
| `reference-stat-age` | AoI-Aware (risco só pela idade) | `age_s` |
| `reference-rf-a3` | referência de acurácia | `age_s, last_cpu` |
| `reference-gb-a6` | candidato preliminar da E0.3, para rastreabilidade | 9 features da E0.3 |
| `freshbind-ml-gb-a7` | sensibilidade: histórico por mensagens | A3 + 3 features de mensagem |

Os modelos foram ajustados nas cinco campanhas E0.2, com os mesmos hiperparâmetros validados por LOSO, sem dados futuros e sem busca de hiperparâmetros. Cada artefato de árvore tem o pickle do pipeline sklearn e a exportação portátil (ordem das features, medianas de imputação, colunas indicadoras de ausência, árvores, agregação e clipping [0, 100]). O manifesto registra versões (Python 3.14.4, numpy 2.5.4, scipy 1.18.1, scikit-learn 1.9.1, joblib 1.6.0, threadpoolctl 3.7.0), os hashes do tarball E0.2 e dos datasets derivados, e a concordância portátil × sklearn.

**Justificativa da seleção.**

- A3 empata com A6 (−0,01 pp, sem consistência entre campanhas) com 2 features em vez de 9.
- A3 não depende de janela nem sofre ausência estrutural para intervalos longos.
- O GB tem cerca de 1/10 do tamanho da RF; o portátil tem custo de inferência semelhante.
- A RF continua 0,67 pp mais precisa (5/5 campanhas) e fica como referência.
- O FreshBind-Stat chega a 0,35 pp do GB A3 com 7 kB e ~1 µs, e é a opção de footprint mínimo.

## Limitações

- Exploratória: reutiliza a E0.2 (5 campanhas, um nó, quatro cargas sintéticas, replay com entrega instantânea). A7 e os lookups foram definidos após a E0.3.
- n = 5 campanhas. As decisões são correlacionadas e não contam como repetições.
- O ganho de A3 depende da identificação dos níveis dos perfis sintéticos. Não há evidência de generalização para dinâmicas e níveis novos.
- Tempos medidos no desktop com afinidade de 8 CPUs. O hardware de implantação ainda não foi medido.

[Tabelas e figuras](../analysis/e04) · [protocolo e reprodução](../experiments/e04/README.md) · [modelos](../models/freshbind-v0)
