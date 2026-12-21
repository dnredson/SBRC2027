# E0.6b: resultados confirmatórios (21/12/2026)

> **Errata (21/12):** ver `reports/E06B_PROTOCOL_ERRATUM.md`. A regra de decisão do protocolo e do `analyze.py` tinha duas falhas: a exceção "só (b)" não era tratada, e o TE-A podia promover políticas do TE-B. **Sem impacto neste resultado:** P1a e os dois contrastes de P1b foram reprovados.

**Decisão pré-registrada:** **P1 reprovado, P2 aprovado.** A incerteza da telemetria é **estimável**, mas **não mostrou utilidade decisional** no binding. Pela tabela de decisão de `experiments/e06b/PROTOCOL.md` §4, a E1 usa os baselines e a reconstrução de estado como estratégias principais, e as políticas de incerteza ficam como **braço secundário**.

## Integridade

- **Coleta:** 120/120 execuções OK, 0 falhas de infraestrutura, das 11:06 às 15:07 (5 dinâmicas × 4 níveis × 2 amplitudes × 3 dispositivos, 300 s cada).
- **Proveniência** em `results/e06b/campaign/provenance.json`, com os mesmos hashes do protocolo publicado no commit `62cc228`:
  - commit `62cc228`;
  - protocolo `55f08c5a…`;
  - análise `2903f6a4…`.
- **Validade:** 120/120. A maior |média observada − média do agendamento| foi 3,47 pp (limite de 5). Não houve NaN, o ROS ficou em `throttled=0x0` no início e no fim de todas as execuções, e nenhuma execução precisou de repetição. A análise de sensibilidade com as originais é, portanto, **idêntica** à primária.
- **Viés médio de nível por dispositivo:** ROS +0,03 pp, Jetson +0,86 pp, LuffyUB +1,20 pp.
- **ROS após a campanha:** 44,8 °C, `throttled=0x0`, root rw, 0 erros de I/O e ext4.
- **Sem reajuste:** modelos v1 congelados (`models/freshbind-v1`). O preditor portátil foi conferido contra o sklearn em 2.000 linhas por modelo (diferença < 1e-6).
- **Dados brutos:** `data/e06b/freshbind-e06b-raw.tar.gz`, com `ARCHIVE.sha256` e `RAW_SHA256SUMS` (240 arquivos). O arquivo não contém IPs nem nomes de usuário.
- **Linhas de decisão:** 1.783.064 (períodos 1/5/15/30 s, 4 fases).

## P2: estimação (co-primário). **Aprovado**

Diferença pareada de MAE contra o Age-only v1, por bloco dispositivo × nível. Wilcoxon exato bilateral com Holm sobre os três estimadores.

| Estimador | Δ MAE médio (pp) | IC95 bootstrap por blocos | Blocos melhores | p de Holm | Passa |
|---|---:|---|---:|---:|:-:|
| TE-A | −3,80 | [−3,97; −3,63] | 12/12 | 0,0015 | sim |
| **TE-B** | **−3,80** | [−3,96; −3,65] | 12/12 | 0,0015 | **sim** |
| GB-rel-B | −2,62 | [−2,79; −2,45] | 12/12 | 0,0015 | sim |

- O critério exigia Δ ≤ −1,5 pp, ≥ 10/12 blocos e p de Holm < 0,05.
- **Calibração (ECE, reportada, fora da regra):**
  - **TE-B: 0,24 pp** (≤ 2 pp, passa);
  - GB-rel-B: 2,27 pp (não passa);
  - TE-A: 1,70 pp;
  - Age-only: 5,82 pp;
  - v0 GB A3: 12,1 pp.

## P1: utilidade decisional (co-primário). **Reprovado**

Regret médio frente ao Oracle com 3 nós candidatos, regra de decisão v2, 30.000 instâncias e bootstrap em dois estágios (blocos, depois execuções; B = 2.000). A redução é calculada como 1 − regret(política)/regret(referência), e valor positivo significa melhor.

| Comparação | Margem | 5 s (sec.) | 15 s | 30 s | p IU (15, 30) | Resultado |
|---|---:|---:|---:|---:|---:|:-:|
| (a) `cpu_unc_te_b` vs `cpu_gb` | 10% | +6,8% | −8,6% | −20,1% | 0,84 | reprovado |
| (b) `unc_te_b` vs `last_value` | 20% | +10,2% | −9,5% | +0,6% | 0,60 (Holm 1,0) | reprovado |
| (b) `unc_te_a` vs `last_value` | 20% | +2,8% | −4,0% | +2,8% | 0,60 (Holm 1,0) | reprovado |

Os IC95 de todas as reduções contêm zero; por exemplo, (a) a 30 s fica em [−39%; +12%].

Regret pontual (k = 3):

| Política | 5 s | 15 s | 30 s |
|---|---:|---:|---:|
| Last Value | 5,4% | 10,0% | 14,5% |
| `unc_age` | 6,3% | 15,5% | 18,6% |
| `unc_te_a` | 5,2% | 10,4% | 14,0% |
| `unc_te_b` | 4,8% | 11,0% | 14,4% |
| `unc_gb_rel_b` | 6,0% | 13,6% | 19,2% |
| `cpu_gb` | 4,8% | 10,1% | **12,6%** |
| `cpu_unc_te_b` | **4,5%** | 10,9% | 15,1% |
| v0 GB A3 | 15,3% | 25,9% | 27,2% |

- Os IC95 do regret são largos e se sobrepõem entre todas as políticas v1 e o Last Value. Por exemplo, a 30 s o Last Value fica em [7,8%; 34,0%] e o `cpu_gb` em [7,3%; 33,2%].
- Só o v0 GB A3 se separa, e para pior.

## Leitura

1. **A estimação generaliza.** As features relativas (TE-A, TE-B) corrigem a falha da E0.5: −3,8 pp em todos os 12 blocos, inclusive nos níveis 30/65/80%, onde o v0 falhou. O TE-B, de 7 bytes, é também bem calibrado.
2. **A estimação não se converteu em decisão.** Com a regra v2 e 3 nós, ponderar o custo pela incerteza não reduz o regret de modo detectável frente ao Last Value nem frente à CPU reconstruída.
   - Isso é coerente com a ressalva registrada antes da coleta: com a regra v2, a E0.6a já não sustentava P1(a) a 30 s.
   - O efeito agregado é pequeno diante da variabilidade entre execuções.
3. **O cenário da E0.6a não se repetiu.** Na E0.6a (E0.5, LOSO, regra v1), a incerteza reduzia o regret a 30 s de 73,6% (Last Value) para 49,9% (TE-B). Na E0.6b os regrets são bem menores (Last Value 14,5%), então há menos espaço para ganho. Uma explicação possível, **não verificada**, é que os agendamentos da E0.6b diferem menos entre os nós candidatos que os perfis da E0.5.

## Secundários descritivos (§5; `analysis/e06b/secondaries/`)

O script `experiments/e06b/secondaries.py` foi escrito **depois** do resultado confirmatório. Ele reutiliza o `analyze.py` sem mudanças e usa B = 500. Nenhuma decisão depende dele.

- **Estratos de MAE (TE-B contra Age-only, pp):**
  - nível 45%: 3,95 contra 7,78; demais níveis: 4,00 contra 7,80, sem vantagem do nível de treino;
  - amplitude 8 pp: 2,53; amplitude 18 pp: 5,44;
  - dispositivos entre 3,93 e 4,05.
  - **Dinâmica:** triangle 1,79, level_shift 3,05, burst_train 4,33, ar1 4,43, regime_switch 6,34. No burst_train o TE-A (3,82) supera o TE-B.
- **Janela de 60 s após a mudança de nível** (`level_shift`, decisões em [150, 210) s): o MAE do TE-B sobe de 2,40 para 4,93 pp, contra 7,95 do Age-only. O GB-rel-B degrada mais (de 4,28 para 7,27).
- **v0 GB A3 contra GB-rel-B:** 13,4 contra 5,2 pp; o absoluto continua falhando fora do nível de treino (18,3 pp a 80%).
- **CPU-GB contra persistência** (erro sobre u(t_dec), pp):

  | Período | CPU-GB | Persistência |
  |---|---:|---:|
  | 1 s | 2,77 | 2,20 |
  | 5 s | 4,60 | 4,03 |
  | 15 s | 6,73 | 6,21 |
  | 30 s | 7,95 | 7,67 |

  **A reconstrução de CPU não supera a persistência na E0.6b**, embora o `cpu_gb` tenha o menor regret pontual a 30 s. Os dois resultados são compatíveis com ruído, já que os IC do regret se sobrepõem.
- **Regra pessimista**, custo(último + r̂), k = 3, a 30 s:

  | Política | Regret | IC95 |
  |---|---:|---|
  | `pess_te_b` | 12,6% | [7,5; 27,3] |
  | `pess_cpu_gb_te_b` | 12,6% | — |
  | Last Value | 14,3% | — |
  | custo esperado (TE-B) | 14,9% | — |

  A 15 s, a pessimista também fica pontualmente abaixo (9,0% contra 9,3% do Last Value). Diferente da E0.6a, a regra pessimista fica à frente do custo esperado, mas as diferenças são muito menores que os IC. **É hipótese para trabalho futuro, não achado.**
- **k = 2:** nenhuma política v1 supera o Last Value pontualmente a 15/30 s, exceto `pess_te_b` a 15 s (11,5% contra 11,8%) e `pess_cpu_gb_te_b` a 30 s (15,4% contra 16,4%).
- **Calibração por bins** (20 quantis por estimador): `analysis/e06b/secondaries/calibration_bins.csv`. A figura de previsto contra observado ainda não foi gerada.

## Consequências (pela tabela pré-registrada)

- **Estratégias principais da E1:** Last Value, EWMA, `cpu_gb` (reconstrução de estado), Oracle e referências.
- **Braço secundário:** `unc_te_b` e `cpu_unc_te_b`, reportados sem alegação de ganho.
- **O que o artigo pode afirmar:** que a incerteza da telemetria é estimável de forma causal, barata (7 B, µs no dispositivo) e calibrada (TE-B). **Não pode afirmar** que, na E0.6b, essa incerteza melhorou o binding.
- **Proposta adaptativa** (`reports/ADAPTIVE_BINDING_PROPOSAL.md`): o resultado aumenta a relevância da pergunta "quando vale a pena buscar informação nova?" (refresh seletivo por valor da informação) em lugar de "como ponderar a informação velha". A proposta continua dependente de aprovação científica, e esta leitura é sugestão, não decisão.
- **A matriz E1–E4 v5 precisa de revisão final** à luz deste resultado antes de qualquer coleta. A E1–E4 não foi iniciada.
