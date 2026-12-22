# Auditoria cruzada da revisão P-CQS/E2 da Aira (`3f4012d`)

- **Data:** 22/12/2026.
- **Revisão auditada:** `CONTINUUM_V2_PCQS_REVIEW.md`, com os scripts `pcqs_work_review.py` e `pcqs_nested_review.py`,
  os testes `test_pcqs_review.py` e o resultado `analysis/continuum_v2/pcqs_method_review.json`.
- **Reimplementação independente:** `experiments/continuum_v2/pcqs_crossaudit.py`, com saída em
  `analysis/continuum_v2/pcqs_crossaudit.json`. Ela não reutiliza as classes da revisão e tem seu próprio
  instrumentador de sítio, `TSite`.
- **Integração:** a branch `freshbind/pcqs-method-review` foi incorporada por *fast-forward* (5 commits, até `3f4012d`).
  Os artefatos congelados (E1, E2, `phys_pilot.py` v1, plano v1) não foram alterados.

## 1. Reprodução

| Item | Resultado |
|---|---|
| Testes da revisão (8) e do piloto v1 (4) | **12/12 passam**, em uma *worktree* isolada com Python 3.14.4 |
| `pcqs_work_review` (805 execuções semente×célula) | JSON **idêntico** ao publicado |
| `pcqs_nested_review` (389 execuções) | JSON **idêntico** ao publicado |
| Níveis da tabela pareada, pela **minha** reimplementação | idênticos: contagem 21,59 / 31,37 / 12,23; trabalho 17,20 / 32,33 / 0,84 (250 ms / 1 s / instante); BEST 19,90 |
| Sinal do contraste por célula | positivo nas 12 células (0,03 a 15,12). Trabalho > contagem em 8/12 células a 250 ms e em 5/12 a 1 s. Confere |
| Ganho por demanda | baixa +8,60 / −1,48; média +0,17 / −0,44. Confere |

## 2. Verificações pedidas

| Aspecto | Verificação | Resultado |
|---|---|---|
| **Causalidade** | O "trabalho no relatório" é calculado no evento `report` depois de `Site.advance(ts)`. Um *assert* novo em `TSite.state` confirma que nenhum job com chegada > ts entra no estado, e `q` coincide com a contagem reportada. O braço "instante" é **privilegiado** (estado em t), e a revisão o declara assim | Sem vazamento temporal. O trabalho exato é **privilegiado em tamanho** (tamanhos conhecidos pelo simulador): é um limite, não uma política |
| **Pareamento** | Mesmo caminho BEST e mesma amostra de CPU. Os custos alternativos são calculados por `oracle(t)` antes do despacho e são determinísticos. A redução a 1 s usa a fase do índice de emissão, contando perdas | Correto |
| **Composição das filas** | O fundo é dimensionado pelo serviço *médio*. A regra LV multiplica a fila pelo serviço da classe *que chega* (Pi: 20,2 contra 86,1 ms) | Confirmado. **É a causa principal do efeito** (§3) |
| **Agregação entre sementes** | Pedido → semente → célula, com peso igual. As células que diferem só no RTT **compartilham sementes** | Médias corretas. ICs estratificados por célula **subestimam** a incerteza (§4) |
| **Informação privilegiada** | `exact_report`, `exact_now` e `work_*` usam tamanhos verdadeiros. `*_drain` e `work_flow` usam idade conhecida e taxa média da configuração | Declarado na revisão. Nenhuma política operacional usa futuro |
| **Defeitos do piloto v1** (Q, S, ganho, LLM, sementes, `inflight`) | Testemunhas congeladas e inspeção do código: `_pairs_at_horizon` pareia a amostra consigo mesma; `switching` atribui o mesmo custo a todas as idades com sondas a 2 s; `gain = CONST − O_INST`, sinal oposto ao do protocolo; S tem sementes diferentes por RTT; `inflight_at_arrival` inclui a própria requisição (`worker.py`: incremento antes da leitura); peso de penalidade 3 em `switching` contra 1 em `snapshot.PENALTY_W` | **Todos confirmados.** Corrigidos no P-CQS v2 (`CONTINUUM_V2_PCQS2_PROTOCOL.md` §2) |

**Erro meu, encontrado na auditoria:** o protocolo pré-registrado do E2 diz "J = e2e + 3·max(0, e2e − D)", mas o código
usa `snapshot.PENALTY_W` = **1**. Os resultados do E2 estão corretos para w = 1. A errata está no relatório do E2.

## 3. Explicação alternativa: a interação "conteúdo × intervalo" é de composição, não de frescor

Avaliei a mesma regra de decisão, J(rtt + serviço da classe + estimativa da fila), com a mesma CPU e o mesmo caminho,
variando só a estimativa da fila. Todos os braços usam as 389 execuções semente×célula com T = 250 ms.

| Estimativa | 250 ms | 1 s | Instante |
|---|---:|---:|---:|
| `count_cls`: contagem × classe que chega (a "contagem" da revisão) | 21,59 | 31,37 | 12,23 |
| `count_med`: contagem × tamanho médio do fundo (corrige a composição; causal) | 19,00 | 34,37 | 2,80 |
| `count_comp`: contagem × tamanho médio real dos jobs na fila (privilegiado) | 18,52 | 33,78 | 1,91 |
| `work`: trabalho exato no relatório (privilegiado) | 17,20 | 32,33 | 0,84 |
| `work_drain`: trabalho − idade | 17,69 | 35,78 | — |
| `work_flow`: trabalho − idade + entrada média × idade | 16,64 | 29,26 | — |

Excesso médio sobre o Oracle de um passo, em ms; menor é melhor.

**Contrastes** (agregado, IC95 por bootstrap):

| Contraste | 250 ms | 1 s | Interação 250 − 1 s |
|---|---|---|---|
| `count_cls − work` (o da revisão) | +4,38 | −0,96 | **+5,34** [4,93; 5,75] |
| `count_med − work` (composição corrigida) | +1,80 | +2,04 | **−0,24** [−0,55; +0,10] |
| `count_med − work_flow` (composição corrigida, idade corrigida) | +2,37 | +5,10 | **−2,74** [−3,97; −1,46] |
| `count_comp − work` (composição conhecida) | +1,31 | +1,45 | — |

Os ICs da interação usam o bootstrap por agrupamento de sementes (§4).

**Leitura:**
1. **Corrigida a composição, a interação desaparece** (−0,24, IC contém 0). O ganho do trabalho sobre a contagem fica
   **constante**, em ~1,8–2,0 ms, em 250 ms, 1 s e no instante.
2. **Com correção de idade, a interação inverte.** O valor do trabalho é **maior** a 1 s (+5,1 ms) do que a 250 ms
   (+2,4). A conclusão "o trabalho só vale com alta frequência" depende de a regra não corrigir a idade. Por que a
   contagem por classe "vence" a 1 s: ela subestima a fila (classe leve) e com isso compensa por acaso a
   superestimação de um relatório envelhecido.
3. **Na demanda média** (a composição bate com a classe), os dois contrastes coincidem: interação +0,61 [0,38; 0,86],
   pequena.
4. **Teoria (§13 de `CONTINUUM_V2_DSTAR_THEORY.md`):** o contraste entre regras plug-in é VoI + (P_h − P_r). Ele mede
   a informação **e** a previsão juntas. O exemplo exato reproduz a troca de sinal com VoI ≥ 0.
5. **O que a revisão tem de certo, e mantenho:**
   - o ganho de um decisor com estado atual **não** identifica o efeito de acrescentar um campo periódico;
   - o trabalho exato é privilegiado, e uma estimativa causal pode errar.
   - O que corrijo é a atribuição do efeito ao intervalo de atualização.
6. **Ressalva sobre o mundo simulado.** No E2, os tamanhos de fundo são exponenciais (sem memória). Por isso o tempo
   decorrido do job em serviço não informa nada, e a estimativa causal condicional coincide com `count_med`, exceto
   pelos pedidos próprios. **O valor físico do resíduo condicional depende da variabilidade real do serviço**, que é
   baixa nas tarefas `agri_ts`. Isso é medido no smoke test (`CONTINUUM_V2_WORK_TELEMETRY.md`).

## 4. Agregação: bootstrap por agrupamento de sementes

As 3 células de RTT de um perfil usam o **mesmo mundo exógeno** para cada semente (números aleatórios comuns, por
desenho). O bootstrap estratificado por célula reamostra as sementes de modo independente por célula e, por isso,
ignora essa correlação. Reagreguei os contrastes congelados do E2 reamostrando **identificadores de semente em conjunto
dentro de cada perfil**:

| Contraste do E2 (agregado) | Estimativa | IC estratificado (publicado) | IC por agrupamento | Razão de largura |
|---|---:|---|---|---:|
| R = BEST − O_INST | +22,49 | [22,22; 22,79] | [22,10; 22,88] | 1,37 |
| BAYES@0,25 − BEST | −1,80 | [−2,10; −1,51] | [−2,13; −1,48] | 1,11 |
| BAYES@1 − BEST | +5,34 | [5,05; 5,64] | [4,98; 5,69] | 1,20 |
| K1 PC@0,5 − BEST | +12,13 | [11,57; 12,67] | [11,43; 12,87] | 1,30 |
| K2 EWMA@0,25 − BEST | +9,82 | [9,44; 10,23] | [9,27; 10,36] | 1,38 |
| K2 PC@0,5 − BEST | +11,16 | [10,75; 11,56] | [10,70; 11,59] | 1,10 |

Os ICs publicados do E2 eram **10–38% estreitos demais**. **Nenhuma conclusão muda**, porque todos os sinais e todas as
decisões dos critérios se mantêm. Os ICs por célula não são afetados, já que cada célula tem sementes distintas.

## 5. Contraexemplos e limites da própria revisão

- **"Sinal positivo da interação nas 12 células":** é verdade para `count_cls`. Com `count_med`, o sinal varia
  (de −2,96 a +1,86 por célula). Com `work_flow`, é negativo em 7 de 12. O sinal depende da regra.
- **Regras sem correção de idade:** a tabela da revisão não aplica nenhuma, nem na contagem nem no trabalho (a revisão
  declara isso). Uma política física sempre conhece a idade do relatório, então a correção é causal.
- **Redução de frequência:** "1 s" é a redução das trajetórias de 250 ms, com CPU de 250 ms. A revisão declara isso; é
  uma comparação de conteúdo da fila, e não de uma telemetria a 1 Hz completa.

## 6. Decisão

**Todos os achados factuais e computacionais da Aira são confirmados, e nenhum erro foi encontrado na implementação
dela.** Ficam qualificadas duas interpretações:

| Interpretação da revisão | Correção | Seção |
|---|---|---|
| A interação conteúdo × intervalo seria efeito de frescor | É sobretudo de composição e de previsão | §3 |
| As células RTT de cada perfil foram tratadas como independentes nos ICs (o que já estava no E2) | Os ICs agregados precisam de bootstrap por agrupamento | §4 |

A revisão foi integrada por *fast-forward*. As correções do piloto entram no P-CQS v2.
