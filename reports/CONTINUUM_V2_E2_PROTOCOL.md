# E2 — Quando uma decisão antecipada pode superar uma heurística imediata? (protocolo pré-registrado)

- **Natureza:** exploratória e **exclusivamente offline**: sem API paga, sem LLM e sem dispositivos físicos.
- **Sessão:** `E2-S20261222`.
- **Registro:** este documento, com o código e a configuração de desenvolvimento, é commitado e publicado **antes** da
  execução nas sementes de avaliação.

**Artefatos congelados** (sha256, prefixo):

| Arquivo | sha256 (prefixo) |
|---|---|
| `experiments/continuum_v2/e2_sim.py` | `e34ce47ddbe70cea` |
| `experiments/continuum_v2/e2_run.py` | `07df512ff1abe3c2` |
| `experiments/continuum_v2/e2_analyze.py` | `1c3860ee1a941dff` |
| `configs/continuum_v2/e2_dev.json` | `bc322cd7169e38f3` (seleções do desenvolvimento) |

- O simulador do E1 é importado **somente para leitura** (classe `Site`) e não foi alterado.
- O `e2_run.py run` recusa executar se o hash do simulador divergir do registrado no arquivo de desenvolvimento.

## 1. Pergunta e referencial

A pergunta vem da revisão teórica (`CONTINUUM_V2_DSTAR_THEORY.md` §11). Uma regra antecipada usa a informação I_{t−ℓ};
uma heurística imediata h usa I_t. Vale:

  E[J_ant] − E[J_h] ≥ 𝒜(ℓ) − M_h,

com 𝒜(ℓ) = B(I_{t−ℓ}) − B(I_t) (custo de envelhecimento) e M_h = E[J_h] − B(I_t) (lacuna de modelo de h).

O E2 mede, **por cenário**:
- o custo de envelhecimento;
- a lacuna de modelo das heurísticas;
- o erro de previsão dos preditores causais;
- o efeito acumulado das decisões sobre as filas.

Com isso, delimita onde decidir antecipadamente pode valer a pena.

## 2. Mundo simulado (`e2_sim.World`)

**Sítios.** Três sítios FIFO de uma vaga (mist, fog, cloud). Os perfis de serviço vêm de `snapshot.SITE_PROFILES`.

**Tráfego de fundo exógeno:**
- Poisson modulado por um regime de dois estados.
- A taxa média por sítio é igual à do E1 (carga alta) ou 0,6 × essa (carga baixa).
- O tamanho é exponencial e é inflacionado pela CPU (processo OU por regime, τ = 5 s).

**Telemetria:**
- Relatórios periódicos com intervalo T e fase aleatória por sítio.
- Perda de 5% e entrega em 2 ms.
- Histórico de 8 amostras.

**Pedidos próprios:**
- Poisson com 1/s (carga baixa) ou 2/s (carga alta), na janela [30, 330) s.
- Fator de tamanho lognormal (σ = 0,1).
- Prazo e classe vêm de `snapshot.DEADLINE_MS`.
- J = e2e + 3·max(0, e2e − D).

**Números aleatórios comuns.** A trajetória do mundo depende só de (semente, sítio, variabilidade, carga). Logo os três
níveis de RTT **usam as mesmas sementes e o mesmo tráfego**, e os intervalos T compartilham o tráfego. Isso corrige o
confundimento semente×RTT do E1.

## 3. Fatores e desenho

Fração 2^(4−1) com I = ABCD, cruzada com 3 RTTs da nuvem, totalizando **24 células**.

| Fator | Níveis |
|---|---|
| A: intensidade de chegada (fundo e próprios) | baixa / alta |
| B: variabilidade e autocorrelação | V1: razão 1,5 entre regimes, permanência 20/8 s · V2: razão 4, permanência 4/1,6 s |
| C: intervalo de monitoramento T | 0,25 s / 1 s |
| D: demanda computacional (classe) | baixa / média |
| RTT da nuvem | 60 / 90 / 120 ms |

**Fatores dentro de cada execução:**
- **Idade da decisão ℓ** ∈ {0; 0,1; 0,25; 0,5; 1; 2} s.
- **Horizonte de previsão:** PQ projeta até o instante de uso e PQ0 não projeta.
- **Invalidação** (modo AU): ttl, ctx ou unc.
- **Latência do decisor** (modo AU): L ∈ {0,05; 0,35} s.

A fração tem resolução IV: os efeitos principais não se confundem com interações de 2ª ordem, mas pares de interações
de 2ª ordem se confundem entre si. Por isso os efeitos fatoriais (§6) são descritivos.

## 4. Políticas

**Operacionais (causais):**

| Sigla | Descrição |
|---|---|
| LV | último valor (`last_value`) |
| EWMA | `ewma` |
| BEST | melhor regra imediata **selecionada no desenvolvimento**, por célula, entre 7 heurísticas e 3 destinos constantes |
| CONST | melhor destino constante |
| PQ | preditor causal de fila: AR(1) em torno de uma média móvel online, projetado até o instante de uso; ρ por sítio estimado no desenvolvimento |
| PQ0 | o mesmo, sem projeção |
| PC | preditor de tempo de conclusão: modelo do PQ + correção online pelo resíduo das conclusões **já observadas** dos próprios pedidos |

**Referências privilegiadas (nunca operacionais):**

| Sigla | Descrição |
|---|---|
| STALE | vencedor exato no instante do contexto |
| BAYES(ℓ) | Monte Carlo (K = 16) de argmin_a E[J_a no uso \| estado verdadeiro em t − ℓ]. Simula o regime, as chegadas e os tamanhos futuros; não modela os despachos próprios futuros. Para ℓ = 0 é o decisor preditivo com informação completa sobre o estado atual |
| O_INST | Oracle instantâneo clarividente, contrafactual exato de um passo. É a "referência clarividente futura" do pedido, usada **só como limite** |

Não se incluiu um "preditor de filas" alimentado pelo futuro.

## 5. Modos de avaliação (separação pedida)

| Modo | O que isola |
|---|---|
| **OL**: trajetória de referência roteada por BEST; cada regra e cada idade é avaliada por pedido pelo contrafactual exato de um passo | (3) custo de envelhecimento (K3), (4) erro de previsão (K4) e a lacuna de modelo (M), **sem realimentação** |
| **CL**: cada (regra, ℓ) roteia os próprios pedidos; a decisão do pedido em t é calculada em t − ℓ, sem reúso | anticipação em malha fechada com idade fixa (K2) |
| CL − OL do mesmo contraste | (5) efeito acumulado sobre as filas (K5) |
| **AU**: cache com latência L e invalidação; fallback para BEST | (2) estratégias autônomas (K6_AU) |
| **FS**: cronograma realizado pelo decisor EWMA imposto a PC e STALE (ctx e unc; o ttl é idêntico por construção) | (1) cronograma fixado (K6_FS) |

## 6. Métricas, contrastes e análise (`e2_analyze.py`, congelado)

**Métricas:**
- **Primária:** J médio por pedido na janela.
- **Secundárias:** taxa de perda de prazo, p95 de e2e, validade (escolha = Oracle) e atualizações por segundo na janela
  (denominador = 300 s por execução, corrigindo o erro do E1).

**Unidade de reamostragem:** a semente, pareada entre políticas na célula.
- IC por célula: bootstrap percentil com 2000 réplicas.
- Perfil (8 combinações A–D, agregando os 3 RTTs) e agregado: média com peso igual por célula e bootstrap estratificado.

**Contrastes:**

| Código | Contraste |
|---|---|
| K1 (OL) | J[r@ℓ] − J[BEST@0], para r ∈ {LV, EWMA, PQ, PQ0, PC} e para todo ℓ |
| K2 (CL) | o mesmo em malha fechada |
| K3 | J[r@ℓ] − J[r@0], o envelhecimento de cada regra |
| K4 | J[r@ℓ] − J[BAYES@ℓ], o erro de previsão em relação ao referencial preditivo |
| K5 | (K2 − K1), o efeito acumulado |
| K6_AU | J[AU] − J[CL BEST@0] |
| K6_FS | J[decisor] − J[EWMA], sob o mesmo cronograma |
| F_bayes | BAYES@ℓ − BEST@0, a fronteira: uma decisão antecipada com o estado verdadeiro pode vencer a melhor imediata? |
| F_aging | BAYES@ℓ − O_INST |
| R | BEST − O_INST |
| M | BEST − BAYES@0 |

**Efeitos fatoriais.** Regressão das médias de célula em A, B, C, D e RTT (linear e quadrático). São descritivos.

## 7. Hipóteses (direções declaradas antes)

| # | Hipótese |
|---|---|
| H1 | Em todas as células, F_aging > 0 e cresce com ℓ: a informação envelhecida custa. |
| H2 | **Antecipação com o estado verdadeiro** (BAYES@0,25 e @1) vence BEST, com IC < 0, apenas onde a lacuna de modelo M é grande: tipicamente carga alta, variabilidade V2 e T = 1 s. |
| H3 | Os preditores causais (PC, PQ) **não** vencem BEST em ℓ ≥ 0,5 s na maioria dos perfis, porque o modelo deles é próximo ao das heurísticas imediatas. |
| H4 | O efeito acumulado K5 é pequeno (|K5| < 1 ms) em carga baixa e pode ser não desprezível em carga alta. |
| H5 | Sob cronograma fixado, STALE é pior que EWMA antecipada, replicando o achado da auditoria do E1 fora do caso do LLM. |

## 8. Critérios

**Viável por célula:** existe r ∈ {EWMA, PQ, PQ0, PC} e ℓ ∈ {0,25; 0,5; 1} com IC95(K1) < 0 **e** IC95(K2) < 0.

**Avanço:** a investigação preditiva justifica a campanha física e um decisor de maior latência (por exemplo, um LLM
local de cerca de 0,35 s) **somente se** houver pelo menos um perfil (agregado nos 3 RTTs) e um ℓ ∈ {0,5; 1} com:
- K1 e K2 com IC95 < 0;
- melhoria ≥ 1 ms nos dois modos.

**Caso negativo.** Se nenhum perfil atender, **o E2 conclui que, neste mundo, a antecipação causal não supera a melhor
heurística imediata**. O relatório descreverá então:
- a fronteira BAYES (F_bayes), ou seja, o que seria possível com informação perfeita do estado;
- a decomposição em envelhecimento, erro de previsão e acúmulo.

**Interrupção:**

| Condição | Ação |
|---|---|
| (a) falha dos testes `test_e2_sim.py` (exatidão do Oracle, causalidade, cronograma imposto, cache após disponibilidade) | **não executar** |
| (b) violação da referência preditiva em mais de 10% das combinações (célula, regra, ℓ ∈ {0; 0,25; 1}), isto é, regra operacional significativamente **melhor** que BAYES com a mesma idade | resultados tratados como **inválidos para a decomposição**: indicaria que o MC de BAYES é ruim ou que há vazamento |
| (c) divergência do hash do simulador | o `run` aborta |

**Sem seleção retrospectiva.** Todas as 24 células e todos os contrastes acima são relatados. Nenhuma célula é
removida, e BEST e CONST foram fixados no desenvolvimento.

## 9. Dimensionamento (desenvolvimento)

**Sementes de desenvolvimento:** 1000–1004. Elas serviram para:
- a seleção de BEST e de CONST;
- o ρ do AR(1);
- o piloto do desvio-padrão entre sementes de K1 e K2 com PC@0,5.

**Regra de dimensionamento:** n = ⌈(1,96·sd/2 ms)²⌉, limitado a [8, 60]. Isso dá IC de semi-largura ≈ 2 ms por célula,
e cerca de 1,2 ms por perfil.

| Resultado | Valor |
|---|---|
| Total | **805 execuções semente×célula** |
| Células no teto de 60 | 12 |
| Células com sd ≈ 0 (BEST e PC escolhem a nuvem quase sempre) | ficam no mínimo de 8 |

**Sementes de avaliação:** a partir de 2000, iguais para os 3 RTTs.

## 10. Limitações conhecidas

- Mundo sintético e parâmetros fixados por construção (a partir do E1), sem calibração física.
- Sítios com uma vaga e FIFO.
- O fundo não reage às decisões próprias.
- BAYES não modela os próprios despachos futuros e usa o fator de CPU no instante do contexto. É um decisor preditivo
  **aproximado**; o critério (b) monitora a sua consistência.
- OL é uma avaliação de um passo, não um limite do sistema.
- A seleção de BEST com 5 sementes pode escolher regras quase empatadas.
- Não há LLM no E2: a relevância para decisores de alta latência entra só pela idade ℓ e por L.
