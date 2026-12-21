# E0.6b — protocolo final pré-registrado

Artigo: *Context and Uncertainty-Aware Service Binding in the IoT Computing Continuum*. FreshBind é o identificador interno.

Estado: **protocolo final**, com a direção científica aprovada pelo pesquisador (revisão da Aira sobre o commit `4519af1`). Este arquivo, o código de análise `experiments/e06b/analyze.py` e os testes `experiments/e06b/test_analyze.py` são commitados e publicados **antes** da coleta. Proposta anterior: `PROPOSAL.md`, mantida como histórico. Qualquer mudança posterior é um desvio e será registrada com data.

## 1. Candidatos congelados (inalterados)

`models/freshbind-v1`, com hashes em `MANIFEST.json` e `SHA256SUMS`, congelados no commit `4519af1`:

- Age-only v1;
- TE-A;
- TE-B (curva D(τ) de 120 s, transmitida em 7 B; a análise aplica a mesma quantização uint8 de 0,5 pp);
- GB-rel-B (primário) e GB-rel-A (secundário);
- CPU-GB.

Referências: GB A3 v0, Age-only v0 (adendo) e constante. **Nenhum ajuste, recalibração ou seleção com dados da E0.6b.**

## 2. Matriz (inalterada; 120 execuções)

3 dispositivos × níveis {30, 45, 65, 80%} × amplitudes {8, 18 pp} × dinâmicas {triangular, troca de regime, AR(1), trens de rajadas, mudança de nível}. Semente 301, agendamentos específicos por dispositivo (`freshbind/testbed/e06b_profiles.py`). Aquecimento de 60 s, 300 s registrados e amostragem a 250 ms.

- Ordem aleatória por dispositivo (semente 2706); os 3 dispositivos rodam em paralelo.
- Orquestrador: `experiments/e06b/campaign.py --i-have-approval`.
- **Bloco** = dispositivo × nível (12 blocos de 10 execuções).

## 3. Regra de decisão (v2) e limites numéricos

A regra v1 da E0.6a usava c(u) = 1/(1 − min(u, 95)/100) sobre U ~ Laplace(centro, r) truncada em [0, 100]. A verificação de 21/12 mostrou que, com centro ≥ ~90%, **o custo esperado diminuía quando a incerteza crescia**: um nó saturado com telemetria incerta parecia mais barato. Antes de qualquer dado da E0.6b, a regra foi substituída pela **v2** (`freshbind/decision_rule.py`):

- c(u) = 1/(1 − u/100) em [0, 95], com continuação linear de mesma derivada fora dessa faixa: 20 + 4(u − 95) acima de 95 e 1 + u/100 abaixo de 0. É convexa e estritamente crescente na reta.
- Escore = E[c(centro + r·Z)], Z ~ Laplace(0, 1), **sem truncagem**. É não decrescente no centro e em r (verificado numericamente e em teste).
- Custo real da decisão (regret): c(u) com u ∈ [0, 100], c(100) = 40.
- Quadratura: 801 pontos na análise e 41 online (diferença relativa ≤ 4%, documentada).
- **Interpretação:** o escore é uma **penalidade heurística de risco**. A combinação "CPU reconstruída + TE-B" (`cpu_unc_te_b`) usa r̂ do TE-B, que estima |U − último|, como escala em torno de ĉ. É uma **aproximação heurística, não uma distribuição condicional de erro validada**.
- **Efeito da correção nos dados exploratórios** (E0.6a, LOSO; registrado antes da coleta):
  - `unc_te_b` contra LV: −32% a −37% de regret a 15 e 30 s, praticamente igual à v1;
  - `cpu_unc_te_b` contra `cpu_gb`: −28% a 5 s, −9% a 15 s e **+3% a 30 s**.

  Sob a v2, a expectativa exploratória **não sustenta** P1(a) a 30 s. Os critérios aprovados foram mantidos, sem afrouxamento.

## 4. Endpoints, comparações múltiplas e margens

### P1, decisional (primário)

Simulação offline de binding com os traços físicos válidos da E0.6b:

- k = 3 nós de **execuções físicas distintas**, mesmo intervalo T e uma decisão sorteada de cada execução;
- 30.000 instâncias por T ∈ {5, 15, 30} s; métrica: regret = custo médio escolhido / custo médio do Oracle − 1;
- **bootstrap por clusters em dois estágios** (B = 2.000): (1) reamostrar os 12 blocos com reposição; (2) dentro de cada bloco sorteado, reamostrar as suas execuções com reposição; (3) **regenerar** as instâncias só a partir das execuções reamostradas, nunca com duas cópias da mesma execução física numa instância;
- as 30.000 instâncias **não** são tratadas como repetições independentes: a incerteza vem só da reamostragem de blocos e execuções. Em cada réplica, todas as políticas são avaliadas nas mesmas instâncias (pareamento).

Contrastes (redução relativa de regret, 1 − R_A/R_B):

- **(a)** `cpu_unc_te_b` contra `cpu_gb`, margem de 10%, intervalos de 15 e 30 s;
- **(b)** `unc_te_b` contra `last_value` e `unc_te_a` contra `last_value`, margem de 20%, intervalos de 15 e 30 s.

Regras de inferência:

- **Margens verificadas na estimativa pontual.** O componente passa se a estimativa pontual ≥ margem **e** o p unilateral do bootstrap (fração de réplicas com redução ≤ 0) < 0,05. O limite inferior unilateral de 95% (percentil 5) é reportado, e ≥ margem é classificado como "aprovação forte".
- **Intervalos:** teste intersection-union sobre 15 e 30 s (p = máximo dos dois; os dois intervalos precisam passar). Não há correção, porque a interseção é conservadora por construção.
- **(b):** Holm sobre {TE-B, TE-A}. (b) passa se ao menos um estimador passar após o Holm.
- **P1 aprovado** ⇔ (a) e (b) aprovados.
- 5 s e k = 2 são secundários.

### P2, estimação (co-primário)

- MAE por execução, média por bloco e diferenças pareadas contra o Age-only v1 nos 12 blocos.
- Wilcoxon exato bilateral por estimador, com **Holm sobre {TE-A, TE-B, GB-rel-B}**.
- Um estimador passa se a diferença média pontual ≤ −1,5 pp, ≥ 10/12 blocos melhoram e p de Holm < 0,05.
- **P2 aprovado** ⇔ o TE-B passa (é a fonte de incerteza das políticas da E1). TE-A e GB-rel-B são reportados com o mesmo critério.
- Calibração: ECE ≤ 2 pp para TE-B e GB-rel-B. É reportada, mas não entra na regra de P2.

### Regras de decisão após a E0.6b

| P1 | P2 | Consequência |
|---|---|---|
| aprovado | aprovado | E1 com `unc_te_b` e `cpu_unc_te_b` como estratégias principais. O artigo pode afirmar utilidade decisional e estimativa adequada. |
| **aprovado** | **reprovado** | As políticas de incerteza **entram na E1 como principais**, porque o endpoint primário é decisional. O artigo afirma **apenas utilidade decisional**: r̂ é tratado como escore de risco ordinal, sem alegações de precisão ou calibração do erro. A precisão do estimador é limitação explícita, e a revisão dos estimadores (v2) fica como trabalho futuro com nova validação independente. |
| reprovado | aprovado | A incerteza é estimável, mas não mostrou utilidade decisional. A E1 usa os baselines e a reconstrução de estado como principais, e a incerteza fica como braço secundário. Reportado. |
| reprovado | reprovado | A integração dos estimadores no binding é interrompida e o resultado negativo é reportado. |

Se só (b) passar (P1(a) reprovado), `unc_te_b` segue como estratégia de incerteza, e a combinação `cpu_unc_te_b` vira braço secundário na E1.

## 5. Secundários (descritivos)

- v0 GB A3 contra GB-rel-B (absoluto contra relativo);
- estratos por nível (45% contra demais), amplitude, dinâmica, dispositivo, intervalo e idade;
- erro nos 60 s após a mudança de nível (dinâmica `level_shift`, decisões em [150, 210) s);
- CPU-GB contra persistência;
- regra pessimista;
- figura de previsto contra observado só com a E0.6b;
- custo de inferência por dispositivo (já medido).

## 6. Falhas, exclusões e operação

- Execução válida: completa (1.200 amostras, `#META`, `#END`, SHA-256), |média observada − média do agendamento| ≤ 5 pp, sem NaN e ROS com `throttled=0x0`.
- Uma violação gera **uma** repetição, com o original preservado. Uma repetição válida substitui a original na análise primária; a de sensibilidade usa as originais.
- Falhas de infraestrutura (SSH, desligamento do ROS, ausência de `#END`) são registradas em `failures.jsonl` e repetidas uma vez.
- **Pré-condições** (21/12; registros em `results/e06b-prep/preflight` e no relatório da coleta):
  - dispositivos ociosos e de uso exclusivo durante a campanha;
  - nenhum modelo carregado no Ollama e nenhum outro cliente nas últimas 24 h (verificado);
  - Pi a 38,9 °C, `throttled=0x0`, SD rw, 0 erros;
  - a sincronização NTP com o LuffyUB **não é necessária para a E0.6b** (o replay usa o relógio local de cada dispositivo), mas é para a E1.
- **Nenhum outro experimento roda no LuffyUB durante a coleta.**
