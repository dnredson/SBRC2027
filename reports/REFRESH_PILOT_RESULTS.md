# Piloto operacional de atualização seletiva: resultados (21/12/2026)

**Natureza:** piloto exploratório com 16 execuções e uma réplica por célula. Não há inferência, p-valor nem alegação de ganho. O protocolo foi registrado antes da coleta em `experiments/refresh_pilot/PILOT_PROTOCOL.md` (commit 89afcee), com o desvio D4 registrado em 50e9b8b também antes da primeira execução.

**Dados:**
- Pacote bruto sanitizado: `data/refresh-pilot/freshbind-refresh-pilot-raw.tar.gz`, sha256 `febf706f…`.
  - `RAW_SHA256SUMS` traz os hashes dos arquivos originais.
  - `SANITIZED_FILES` lista os 80 arquivos em que os endereços de LAN e o caminho home foram trocados por marcadores.
- Sumários: `analysis/refresh-pilot/`.
- Análise pré-registrada: `refresh_summary.json`, reproduzida de forma idêntica a partir do pacote.
- Decomposição pós-hoc: `latency_breakdown.json`, gerada por `experiments/refresh_pilot/latency_breakdown.py`. Essa análise **não** foi registrada antes da coleta.

## Execução

- Coleta de 18:15 a 20:08: 16/16 execuções válidas, com 299 requisições cada.
- As verificações de aceitação registradas passaram todas:
  - mesmo calendário de sondas nos dois braços P4 de cada bloco;
  - nenhuma amostra do futuro, com idade corrigida pelo relógio e também crua;
  - nenhuma regressão do armazenamento de observações;
  - requisições, decisões e respostas reconciliadas;
  - bytes contabilizados;
  - nenhuma sonda no braço `none`.
- Não houve nenhum timeout de sonda nem amostra repetida, e nenhum prazo foi perdido (o prazo da demanda baixa é de 130 ms).
- **Bancada:**
  - Pi a 42 °C, `throttled=0x0`.
  - Jetson em 5 W.
  - LuffyUB sem jogo, sem Chrome e sem Steam: o pesquisador fechou os três.
- **Relógios (desvio D4):** o NTP dos nós passou a usar o LuffyUB, mas o ROS não ficou dentro de 1 ms.
  - Pelo monitor (8.088 sondas), o offset durante as execuções variou de −3,0 a +8,2 ms no ROS e de −1,4 a +1,4 ms no Jetson.
  - As idades e o traço de verdade foram corrigidos pelo offset medido. As correções não mudaram nenhuma métrica além da 3ª casa, porque a escala relevante é de segundos.
- **Reprodutibilidade:** com início e cargas alinhados, os braços d0 e d20 de um mesmo T tomaram exatamente o mesmo conjunto de destinos. Por exemplo, `none` em T30 mandou 49,8% das requisições ao Pi nas duas execuções. A diferença de e2e entre essas réplicas (1,5 ms) dá uma ideia do ruído de execução para execução.

## Resultados registrados

As métricas são por execução, na janela medida de 300 s. A coluna "Regret mod." é o regret do modelo de custo v2 calculado com a CPU verdadeira.

| Bloco | Braço | Sondas | Bytes/s (fio) | Msgs/s | Idade escolhido (s) | Reúso/obs | Regret mod. (ms) | e2e média | e2e p95 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| T30-d0 | none | 0 | 28 | 0,10 | 15,8 | – | 14,0 | 56,5 | 84,8 |
| T30-d0 | P4-descarta | 74 | 184 | 1,09 | 13,7 | – | 10,6 | 58,9 | 88,3 |
| T30-d0 | P4-reúsa | 74 | 184 | 1,09 | 7,9 | 3,8 | **2,5** | 60,3 | 89,2 |
| T30-d0 | idade | 20 | 70 | 0,37 | 10,5 | 13,0 | 9,0 | 59,1 | 86,4 |
| T30-d20 | none | 0 | 28 | 0,10 | 15,9 | – | 13,8 | 58,0 | 84,9 |
| T30-d20 | P4-descarta | 74 | 184 | 1,09 | 13,5 | – | 10,6 | 65,1 | 112,6 |
| T30-d20 | P4-reúsa | 74 | 184 | 1,09 | 7,8 | 3,8 | **2,4** | 66,3 | 112,5 |
| T30-d20 | idade | 20 | 70 | 0,37 | 10,9 | 12,9 | 8,9 | 60,9 | 86,8 |
| T5-d0 | none | 0 | 166 | 0,60 | 2,6 | – | 5,1 | 62,5 | 85,8 |
| T5-d0 | P4-descarta | 74 | 321 | 1,59 | 2,4 | – | 3,3 | 63,9 | 90,1 |
| T5-d0 | P4-reúsa | 74 | 322 | 1,59 | 2,0 | 2,8 | 1,9 | 61,5 | 88,3 |
| T5-d0 | idade | 60 | 292 | 1,40 | 2,0 | 3,0 | 2,8 | 62,0 | 87,7 |
| T5-d20 | none | 0 | 165 | 0,60 | 2,6 | – | 5,2 | 62,0 | 85,6 |
| T5-d20 | P4-descarta | 74 | 322 | 1,59 | 2,3 | – | 3,5 | 68,1 | 111,5 |
| T5-d20 | P4-reúsa | 74 | 322 | 1,59 | 2,1 | 2,8 | 1,8 | 67,4 | 111,6 |
| T5-d20 | idade | 60 | 293 | 1,40 | 1,9 | 3,0 | 2,6 | 66,8 | 110,4 |

Medidas da sonda:
- **RTT pela LAN:** p50 de cerca de 5,7 ms no ROS (p95 ≈ 10 ms) e cerca de 0,9 ms no Jetson. Com o atraso emulado de 20 ms, ficam em cerca de 27 e 25 ms.
- **Espera antes da decisão nas requisições que sondam:** cerca de 6 ms em d0 e cerca de 28 ms em d20.
- **Requisições em voo na decisão:** sempre 0, porque com 1 requisição/s e serviço de 1 a 70 ms não há concorrência. Por isso o risco de *herding* **não foi testado**.

### O mecanismo funciona como especificado

- **Reúso:** cada sonda guardada serviu de 2,8 a 3,8 decisões nos braços P4-reúsa e de 3 a 13 no braço `idade`.
- **Idade da informação:** o reúso reduziu a idade da borda mais antiga em T30 de cerca de 17 s (descarta) para cerca de 2 s.
- **Regret do modelo:** com o mesmo calendário e os mesmos bytes, P4-reúsa ficou em 2,4–2,5 ms e P4-descarta em 10,6 ms em T30. Em T5 foram 1,8–1,9 ms contra 3,3–3,5 ms.
- **Braço idade:** é o mais barato dos braços que sondam (70 B/s em T30) e já tira 5 ms do regret do modelo frente a `none`.
- **Custo do atraso:** o atraso de 20 ms na sonda passa direto para a latência das requisições que sondam (p95 de 86–90 para 110–113 ms).

### Comparação declarada antes dos dados: P4-reúsa em T30 contra LV (`none`) em T5

| | P4-reúsa T30 (d0 / d20) | LV T5 (d0 / d20) |
|---|---|---|
| Bytes/s, msgs/s | 184, 1,09 | 166, 0,60 |
| Regret do modelo | 2,5 / 2,4 | 5,1 / 5,2 |
| e2e média | 60,3 / 66,3 | 62,5 / 62,0 |

No regret do modelo, a ordem é a **oposta** à do replay: no achado A1 da auditoria, o LV em T5 dominava. Na latência real o resultado é misto e mudou com o atraso. A comparação é entre blocos, ou seja, em horários diferentes, ainda que com a mesma carga alinhada.

## Achado principal (pós-hoc): o modelo de custo não descreve a bancada

O regret registrado mede a distância a um **modelo**, c(u) = 1/(1 − u). A decomposição da latência real mostra que esse modelo está errado para o mecanismo de carga da bancada, que usa burners presos um por núcleo com ciclo de trabalho:

| Nó | CPU verdadeira na decisão | Execução observada (média) | Execução pelo modelo c(u) |
|---|---:|---:|---:|
| ROS | ~45% (n = 1.588) | 19,7 ms | 16,7 ms (referência) |
| ROS | ~81% (n = 392) | **21,6 ms** | **48,0 ms** |
| Jetson | ~27% (n = 547) | 62,4 ms | 60,1 ms (referência) |
| Jetson | ~61% (n = 129) | **72,4 ms** | **111,0 ms** |

- O worker disputa a CPU com um burner por núcleo, e o escalonador do Linux reparte o tempo de forma justa. Com isso, a desaceleração real fica perto de 1,1–1,2× e não segue a curva M/M/1. Em nenhum momento o modelo foi validado com execução real sob essa carga: a E0.6a e a E0.6b só usaram c(u) em replay.
- **Consequência:** quando o Pi está em regime alto (~80%), a política acha que ele custa cerca de 84 ms e manda a requisição à nuvem, que custa cerca de 84 ms reais. O Pi teria respondido em cerca de 32 ms ponta a ponta.
- Em todas as execuções, a e2e média fica de 24 a 33 ms **acima** da e2e das requisições que a própria execução mandou ao Pi (`pi_always_gap_ms`).
  - Essa lacuna é uma ordem de grandeza maior que as diferenças entre braços (±3 ms em d0).
  - A conta supõe que o Pi aguentaria o tráfego extra sem desacelerar. Com cerca de 2% de utilização pelo serviço, a suposição é plausível, mas não foi testada.
- **Inversão:** informação mais fresca faz a política seguir o modelo errado com mais fidelidade. Em T30, `none` foi o braço que mais mandou ao Pi (49,8%) e teve a **menor** e2e (56,5 ms). P4-reúsa foi o que menos mandou (41,8%) e teve a **maior** e2e em d0 (60,3 ms), justamente o braço com o melhor regret do modelo (2,5 ms). Em T5 a ordem dos braços muda, e as diferenças ficam dentro do ruído.

## Interpretação

1. **Engenharia: o piloto passou.** Sondagem, armazenamento com carimbo de tempo, regra de só aceitar valor mais recente, reúso, calendário pareado, contabilização de bytes e correção do relógio funcionam na bancada física, sem falhas e com decisões reproduzíveis.
2. **Ciência: a pergunta "atualização seletiva melhora a ligação?" não pode ser respondida nesta bancada** enquanto o custo usado para decidir e para pontuar for c(u). O ganho de regret do reúso (de cerca de 10 para cerca de 2,5 ms em T30) é real **em relação ao modelo**, mas não aparece na latência, porque o modelo prevê errado justamente nos regimes em que a decisão importa.
3. **O mesmo problema atinge resultados anteriores.** O "custo verdadeiro" e o regret da E0.6a, da E0.6b (utilidade decisional) e do replay da Aira usam c(u). Esses resultados continuam válidos **como propriedades do estimador sob o modelo**, mas não dizem nada sobre a latência física. É preciso declarar isso antes de qualquer uso no artigo.
4. O replay previa a dominância do LV em T5 (achado A1). No físico, o regret do modelo deu a ordem oposta. Mesmo assim, as duas leituras herdam o modelo e nenhuma delas deve ser usada como evidência.

## Limitações

- É uma réplica por célula, com uma única semente de carga e uma única ordem.
- A carga do ROS ficou entre 45 e 81% e nunca passou de 95%: a região que, no replay, concentrava 72–81% da economia (achado A2) não foi exercitada.
- Com 1 requisição/s não há concorrência (zero requisições em voo), então *herding* e filas não foram avaliados.
- O offset de relógio tem incerteza de cerca de ±2 ms. Isso é irrelevante para idades em segundos.
- A decomposição da latência por destino e a verificação do modelo de serviço são pós-hoc.

## Recomendação para o próximo experimento

**Não** fazer agora uma validação confirmatória da atualização seletiva, nem a E1–E4 ou a campanha adaptativa, enquanto continuarem baseadas em c(u). O próximo passo é **E-S, a calibração do modelo de serviço na bancada**: curto, exploratório e sem política.

1. **Medir em vez de supor.** Varrer a carga de fundo de 0 a 100% em degraus, com o mesmo mecanismo de burners, em cada nó e em cada nível de demanda. Rodar o worker isolado, a uma taxa baixa e fixa, e registrar a execução e a e2e contra a CPU verdadeira, com réplicas por nível.
   - Incluir pelo menos uma variante em que a carga compete de fato com o worker, por exemplo com o worker preso a um núcleo carregado ou com tantos burners quanto núcleos mais 1. Sem isso, CPU% não prevê latência, e o problema de ligação sensível ao contexto perde o objeto.
2. **Ajustar ĉ(u) por nó** com validação cruzada entre níveis e registrar a curva antes de usá-la. O regret de todas as análises seguintes passa a usar a e2e observada, ou ĉ(u) validado, e não c(u).
3. **Repontuar, sem coletar de novo,** este piloto, o replay da Aira e a utilidade decisional da E0.6b com ĉ(u). Os traços de verdade já estão no pacote. Assim se vê quanto de cada conclusão sobrevive.
4. **Só então** repetir este piloto, já com o código e os controles prontos:
   - com ĉ(u);
   - com carga que leve o Pi ao regime em que a escolha importa;
   - com taxa maior que 1 req/s, para testar *herding* e requisições em voo;
   - com o braço de telemetria periódica do mesmo orçamento de bytes como controle (LV com T igual ao custo do P4-reúsa);
   - com mais de uma semente de carga.
5. **Reúso de decisões do LLM** (`reports/LLM_DECISION_REUSE_PROPOSAL.md`): continua como proposta. A mesma dependência vale para ela, porque o erro de reúso medido em modo sombra só tem sentido com um custo real ou validado.

## Errata (22/12/2026, após a auditoria pareada da Aira; detalhes em `reports/SERVICE_CALIBRATION_REVIEW.md`)

1. **Reprodutibilidade das rotas.** A frase "os braços d0 e d20 de um mesmo T tomaram exatamente o mesmo conjunto de destinos" está **errada**. Ela vale para `none` e para P4-reúsa em T30. Por ID de requisição, os destinos diferem em `age` (15 em T30, 7 em T5), P4-descarta (1 e 27) e P4-reúsa em T5 (15). As proporções iguais de destinos não implicam rotas idênticas. O pareamento registrado (mesma carga e mesmo calendário P4) não muda.
2. **"Execução pelo modelo c(u)" na tabela do achado principal.** Os valores de 48,0 e 111,0 ms aplicam só a razão c(u)/c(u₀) à mediana observada em carga baixa, o que mede a inclinação da curva. A fórmula operacional absoluta, que é a que a política usa, dá 29,6 ms (Pi a 45%), 84,7 ms (Pi a 81%) e 129,0 ms (Jetson a 61%), contra 19,7, 21,6 e 72,4 ms observados. O modelo superestima o serviço já em carga moderada.
3. **"O Pi teria respondido em cerca de 32 ms".** Essa conta usa as requisições que a política mandou ao Pi, que foram selecionadas: em CPU alta, a política só escolheu o Pi quando via leituras antigas e baixas. A observação de execução de cerca de 22 ms sob CPU de referência de cerca de 81% é direta, mas não foi aleatorizada. O contrafactual fica pendente até o diagnóstico de rotas fixas (`experiments/fixed_routes/PROTOCOL.md`).
