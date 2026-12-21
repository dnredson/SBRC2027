# E0.6b: errata do protocolo e do script de decisão (21/12/2026)

**Origem:** revisão independente do Dot, confirmada pela Aira.

**Impacto no resultado observado: nenhum.** P1a e os dois contrastes individuais de P1b (TE-B e TE-A) foram reprovados, e P2 foi aprovado. A conclusão publicada em `reports/E06B_RESULTS.md` ("P1 reprovado, P2 aprovado"; incerteza como braço secundário na E1) não muda com nenhuma das correções abaixo.

## Artefatos preservados sem alteração

| Artefato | SHA-256 (prefixo) |
|---|---|
| `experiments/e06b/PROTOCOL.md` | `55f08c5aaff4a012` |
| `experiments/e06b/analyze.py` | `2903f6a485f8ca36` |
| `analysis/e06b/confirmatory_summary.json` | `42a82a1bbc045576` |
| `analysis/e06b/p2_per_run.csv` | `8037d38f4444a501` |
| `analysis/e06b/runs.csv` | `18be4593bc2d6d9e` |

Os três primeiros hashes coincidem com os registrados em `results/e06b/campaign/provenance.json` e no commit de pré-registro `62cc228`. Os dados brutos (`data/e06b`) também não foram alterados.

## Inconsistências

### E1. A decisão automática não contempla a exceção "só (b) passa" (divergência entre script e protocolo)

- O `PROTOCOL.md` §4, depois da tabela, diz: *"Se só (b) passar (P1(a) reprovado), `unc_te_b` segue como estratégia de incerteza, e a combinação `cpu_unc_te_b` vira braço secundário na E1."*
- O `analyze.py`, em `main()`, gera o texto de decisão só a partir de `P1_pass` e `P2_pass` (as quatro linhas da tabela) e **ignora a exceção**. Com P1a reprovado e P1b aprovado, o script declararia "P1 fail" sem mencionar que `unc_te_b` continua como estratégia.
- **Na campanha observada** P1b foi reprovado, então a exceção não se aplica e o texto emitido está correto.

### E2. P1b pode ser aprovado só pelo TE-A, promovendo políticas do TE-B (falha do próprio protocolo)

- O protocolo define: *"(b): Holm sobre {TE-B, TE-A}. (b) passa se ao menos um estimador passar após o Holm"* e *"P1 aprovado ⇔ (a) e (b) aprovados"*. As consequências da tabela, porém, promovem **`unc_te_b`** e **`cpu_unc_te_b`**.
- Portanto P1 poderia ser aprovado com (a) e com (b) **sustentado apenas pelo TE-A**, e as políticas do TE-B seriam promovidas sem evidência decisional própria contra o Last Value. A exceção da E1 tem o mesmo defeito.
- O script reproduz fielmente esse defeito do protocolo.
- **Na campanha observada**, o contraste do TE-A também foi reprovado (p de Holm 1,0), e o defeito não teve efeito.

### E3 (menor, conservadora). Definição do p unilateral do bootstrap

- O protocolo define o p como a "fração de réplicas com redução ≤ 0". O script usa (contagem + 1)/(B + 1), uma correção padrão que torna o p **ligeiramente maior**, isto é, mais conservador.
- Com B = 2.000 a diferença é no máximo 1/2.001. Os p observados (≥ 0,37) ficam muito longe de 0,05, então não há impacto.

## Resultados e critérios separados por estimador

Os critérios estão em `PROTOCOL.md` §4. O P1 só usa os intervalos de 15 e 30 s.

- **P1, contraste (b):** a estimativa pontual da redução de regret precisa ser ≥ 20% a 15 e a 30 s; p IU = máximo dos p unilaterais, com Holm sobre {TE-B, TE-A}, < 0,05.
- **P1, contraste (a):** existe só para o TE-B: `cpu_unc_te_b` contra `cpu_gb`, com margem de 10% e p IU < 0,05.
- **P2:** Δ MAE contra o Age-only ≤ −1,5 pp, ≥ 10/12 blocos melhores e p de Holm (Wilcoxon exato, Holm sobre TE-A, TE-B e GB-rel-B) < 0,05.

### TE-B

| Critério | 15 s | 30 s | p | Exigido | Resultado |
|---|---:|---:|---:|---|:-:|
| P1(a) `cpu_unc_te_b` vs `cpu_gb` | −8,6% | −20,1% | IU 0,84 | ≥ 10% e p < 0,05 | **reprovado** |
| P1(b) `unc_te_b` vs `last_value` | −9,5% | +0,6% | IU 0,60; Holm 1,0 | ≥ 20% e p < 0,05 | **reprovado** |
| P2 Δ MAE vs Age-only | −3,80 pp | — | Holm 0,0015 | ≤ −1,5 pp, ≥ 10/12 blocos, p < 0,05 | **aprovado** (12/12 blocos) |

- Calibração: ECE de 0,24 pp (≤ 2 pp), reportada fora da regra.
- O protocolo define P2 = TE-B.

### TE-A

| Critério | 15 s | 30 s | p | Exigido | Resultado |
|---|---:|---:|---:|---|:-:|
| P1(a) | não testado | | | | — |
| P1(b) `unc_te_a` vs `last_value` | −4,0% | +2,8% | IU 0,60; Holm 1,0 | ≥ 20% e p < 0,05 | **reprovado** |
| P2 Δ MAE vs Age-only | −3,80 pp | — | Holm 0,0015 | ≤ −1,5 pp, ≥ 10/12 blocos, p < 0,05 | **aprovado** (12/12 blocos) |

- Calibração: ECE de 1,70 pp. O protocolo não previa critério de calibração para o TE-A.
- **A aprovação de P2 pelo TE-A é reportada, mas não promove nenhuma política**: o P2 agregado é definido pelo TE-B, e as políticas do TE-B são avaliadas só pela evidência do próprio TE-B.

## Correção: função de decisão v2 (versão posterior, identificada separadamente)

- **Código:** `experiments/e06b/decision_v2.py` (`VERSION = "e06b-decision-v2"`), com testes em `experiments/e06b/test_decision_v2.py`.
- **Saídas:** `analysis/e06b-decision-v2/decision_v2.json` (aplicada ao resumo publicado) e `decision_v2_all_combinations.json` (as 32 combinações).
- **Não recalcula nenhuma estatística.** Relê o `confirmatory_summary.json` publicado (o hash é registrado na saída), reaplica os critérios de forma independente e confere que coincidem com os flags congelados (`consistent_with_frozen_flags: true`).
- **Correções:**
  - **C1:** trata explicitamente a exceção "só (b)".
  - **C2:** nenhum estimador é promovido pela aprovação de outro.
    - `unc_te_b` só é principal com o P1(b) do próprio TE-B; `cpu_unc_te_b` só com P1(a) e o P1(b) do próprio TE-B.
    - `unc_te_a` só é principal com o P1(b) do próprio TE-A.
    - As alegações do artigo são separadas por estimador.
- **Ambiguidade do protocolo**, resolvida e sinalizada na saída (`resolution_notes`): com P1(b) do TE-B aprovado, P1(a) reprovado e P2 reprovado, a exceção conflita com a linha "P1 e P2 reprovados".
  - A v2 segue a exceção, porque o endpoint decisional é o primário, e restringe as alegações a utilidade decisional.
  - Interrupção da integração: nenhum contraste (b) aprovado e TE-B reprovado em P2, como na linha 4 da tabela.
- **Testes** (todas as 2⁵ combinações de P1a, P1b-TE-B, P1b-TE-A, P2-TE-B e P2-TE-A):
  - ausência de promoção cruzada nos dois sentidos;
  - monotonicidade (aprovar um critério a mais nunca rebaixa uma estratégia);
  - reprodução da tabela literal onde ela é inequívoca e o (b) é sustentado pelo TE-B;
  - casos sinalizados;
  - extração dos critérios a partir de resumos sintéticos;
  - resultado observado.
- **Resultado da v2 na campanha de 21/12:**
  - critérios: P1a, P1b-TE-B e P1b-TE-A reprovados; P2-TE-B e P2-TE-A aprovados;
  - linha literal: "P1 fail, P2 pass";
  - principais: Last Value, EWMA e `cpu_gb`;
  - secundários: `unc_te_b`, `cpu_unc_te_b` e `unc_te_a`;
  - nenhuma nota de resolução acionada.
  
  Coincide com o resultado publicado.
- **Status:** a v2 foi escrita **depois** do resultado confirmatório. Ela não altera a conclusão desta campanha e não deve ser aplicada retroativamente para reinterpretá-la. Para campanhas futuras (por exemplo, uma revalidação dos estimadores), deve ser pré-registrada junto com o protocolo da campanha, antes da coleta.
