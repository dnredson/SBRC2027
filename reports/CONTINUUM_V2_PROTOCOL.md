# Protocolo continuum-v2 • versão de trabalho 0.2 • 22/12/2026

> **v0.2 (22/12, mesma data):** D1 implementada (telemetria de filas, ainda não implantada); matriz B v2 (fila, heurísticas `cv2_*`, prompt idêntico ao do benchmark, controle pareado contra a melhor heurística imediata); H-d1/H-d2; d\* formalizado com cota d\* ≤ R_h ([CONTINUUM_V2_DSTAR_ANTICIPATION.md](CONTINUUM_V2_DSTAR_ANTICIPATION.md)); ledger financeiro persistente e campanha de caracterização da API preparada ([CONTINUUM_V2_API_CHARACTERIZATION.md](CONTINUUM_V2_API_CHARACTERIZATION.md)). Mudanças marcadas com "v0.2". O texto da v0.1 foi preservado onde não houve mudança.

**Estado: RASCUNHO, não registrado.** O registro definitivo, com hash e commit anteriores à coleta, depende de cinco itens (§11): VM real, telemetria de fila, implantação do código v2 nos sites, calibração de sessão das taxas e decisão sobre o decisor remoto. Nenhum dado confirmatório existe. A caracterização exploratória do decisor local (`LOCAL_LLM_CHARACTERIZATION.md`) **não** será usada para ajustar modelos, prompts ou limiares deste protocolo, com uma exceção declarada: o timeout do decisor local (2 s) foi fixado a partir da cauda observada.

## 1. Pergunta e organização para o SBRC

**Pergunta central.** Até que ponto uma decisão contextual mais sofisticada compensa o envelhecimento das informações durante o próprio processo de decisão no contínuo IoT?

**Sobreposição entre RQ1–RQ4.** As quatro perguntas são faces de uma mesma decomposição do resultado de uma decisão:

> J(decisor) − J(heurística imediata) = [J(heurística atrasada) − J(heurística imediata)] + [J(decisor) − J(heurística atrasada)]
> = **custo temporal** + **efeito da decisão** (no mesmo atraso e no mesmo snapshot inicial)

e o efeito da decisão se divide pelo conjunto de informação (convencional → temporal → incerteza). RQ1 (envelhecimento) e RQ2 (incerteza) tratam do valor da informação. RQ3 (LLM × heurísticas) e RQ4 (quando o custo supera o benefício) são a mesma comparação vista por dois lados: o termo de decisão e o termo temporal. Em 14 páginas não cabem quatro estudos independentes. Proposta:

- **QP1 — Valor da informação temporal.** Como a idade da telemetria no despacho e a incerteza estimada (TE-A/TE-B) mudam a qualidade do binding em sites heterogêneos? (funde RQ1 e RQ2)
- **QP2 — Preço da inteligência.** Na latência total, quando um LLM local ou remoto melhora a decisão efetivamente executada, e qual é a latência de equilíbrio d\* a partir da qual nem um decisor perfeito compensa a espera? (funde RQ3 e RQ4)

A contribuição analítica que amarra as duas é a **latência de equilíbrio d\***: o menor atraso em que o Oracle atrasado deixa de superar a melhor heurística imediata. d\* é estimado em replay e testado ao vivo (H4).

## 2. Hipóteses falsificáveis

Todas comparam braços pareados dentro do bloco. Os δ abaixo são os **menores efeitos de interesse** e foram fixados antes dos dados.

| ID | Hipótese | Teste | Falsificada se |
|---|---|---|---|
| H1 (QP1) | O regret por decisão de LV cresce com a idade no despacho, em ρ_e ≥ 0,9 | inclinação de regret ~ idade (modelo misto, efeito aleatório de bloco) | IC95% da inclinação inclui 0 nas duas células ρ_e ≥ 0,9 |
| H2 (QP1) | `pred_unc` reduz J médio contra LV em pelo menos δ₂ = 5% de J(LV) em ρ_e = 0,9 | diferença pareada por bloco, IC95% (t), Holm | limite superior do IC da redução < δ₂, o que configura ausência de efeito relevante (teste de equivalência unilateral) |
| H3 (QP2) | Com o mesmo atraso, `llm_temp` escolhe melhor que `pd_lv_temp` (efeito da decisão < 0) | diferença pareada por bloco | IC95% do efeito de decisão contém 0 ou é > 0 |
| H4 (QP2) | O sinal do efeito líquido `llm_temp` − `lv` é o previsto por d\* do replay: piora se a latência p50 do decisor > d\* | concordância de sinal por célula. A previsão é registrada antes da coleta ao vivo | o sinal observado (IC95% excluindo 0) contradiz a previsão em ≥ 1 célula |
| H-d1 (QP2, v0.2) | O custo temporal pareado (`pd_qpu_temp` − `q_pred_unc`) cresce com o atraso pareado por requisição, com inclinação ≈ 1 + w·P(perda de prazo) | regressão por requisição do custo temporal sobre o atraso pareado, efeito aleatório de bloco | IC95% da inclinação exclui o intervalo [1; 1 + w] |
| H-d2 (QP2, v0.2) | Mesmo sem o atraso, o LLM não escolhe melhor que a melhor heurística imediata (efeito de decisão `llmq_temp` − `pd_qpu_temp` ≥ 0) | diferença pareada por bloco | IC95% do efeito de decisão inteiramente < 0, o que significa que o LLM escolhe melhor |
| H5 (QP2, condicional à aprovação) | `api_temp` tem custo temporal maior que `llm_temp` (RTT de WAN mais fila do provedor) | diferença pareada do custo temporal | IC95% contém 0 |

Expectativa *a priori*, registrada para evitar narrativa posterior: no replay exploratório sintético, **d\* ≈ 10–30 ms** (13 ms contra `pred_unc`; v0.2: 11,8 ms [8,1; 16,2] contra a melhor, `unc_te_b`, com d\* ≤ R_h em 100% do bootstrap) e o qwen3.6:35b leva ~350 ms (p50, quente). H4 prevê, portanto, efeito líquido negativo do LLM no caminho crítico. Um resultado positivo só é plausível nas células em que o serviço leva centenas de ms (classe `high`) e o prazo é largo.

## 3. Fatores, níveis e variáveis

**Fatores do desenho (entre blocos):**

| Fator | Níveis (A) | Níveis (B) | Natureza |
|---|---|---|---|
| Carga relativa à borda ρ_e = λ / (μ_mist + μ_fog) | 0,5; 0,9; 1,3 | 0,5; 0,9 | controla filas, a fonte real de oportunidade (auditoria, A1) |
| Mistura de demanda | `medium+high` (50/50); `high` | `medium+high` | razão κ = tempo de decisão / tempo de serviço |
| Intervalo de telemetria T | 1 s; 5 s | 5 s | envelhecimento |
| Topologia | mist + fog + cloud (S3) | S3 | S2 (sem nuvem) apenas como triagem |

**Fator dentro do bloco (braços):** ver §4.

**Variáveis independentes registradas por requisição:** idade na chegada e no despacho, fila reportada e idade dela, classe, tempo de decisão, destino, RTT medido.

**Dependentes.** A primária é J = ponta a ponta + 1·max(0, ponta a ponta − prazo), média por bloco. Secundárias:

- latência ponta a ponta (média, p95, p99);
- latência de decisão (p50, p95);
- violações de prazo (%);
- regret contra a **referência empírica** (mínimo por requisição entre os três braços fixos do mesmo bloco, com o mesmo traço de chegadas, sementes e carga exógena);
- taxa de decisões válidas;
- taxa de fallback e de timeout;
- bytes de monitoramento por requisição;
- custo financeiro por decisão.

## 4. Braços (estratégias e controles)

| Família | Braço | Política ao vivo | Observação |
|---|---|---|---|
| Fixos | `fixed_mist`, `fixed_fog`, `fixed_cloud` | `fixed` | também formam a referência empírica e o **melhor destino fixo** e o **melhor fixo por classe** (calculados a posteriori nos blocos de treino; ver §7) |
| Baseline | `rr` | `round_robin` | |
| Heurísticas | `lv`, `ewma`, `aoi`, `pred` (CPU reconstruída), `te_a`, `te_b`, `pred_unc` | políticas existentes | `pred_unc` = `cpu_unc_te_b` |
| LLM local (R9700) | `llm_conv`, `llm_temp`, `llm_unce` | `llm_v2` (qwen3.6:35b, `think=false`, timeout de 2 s, fallback LV) | controles 3, 4 e 5 |
| Controle de atraso | `pd_lv_temp`, `pd_pu_unce` | `paired_delay` | mesmo snapshot, latência do LLM pareada por `req_id` (controle 2) |
| LLM remoto | `api_temp`, `pd_lv_api` | `llm_v2` remoto | só com aprovação. Confundimento modelo × local declarado |
| Heurísticas com fila (v0.2) | `q_lv`, `q_aoi`, `q_pred_unc` | `cv2_last_value`, `cv2_aoi`, `cv2_pred_unc` | as mesmas funções de `strategies.py` do replay, aplicadas a `live_snapshot`; exigem `queue_telemetry` |
| LLM com fila (v0.2) | `llmq_temp`, `llmq_unce` | `llm_v2 prompt_format=snapshot` | texto idêntico ao do benchmark local e da caracterização da API; fallback `cv2_last_value` |
| Controle de atraso com fila (v0.2) | `pd_qlv_temp`, `pd_qpu_temp` | `paired_delay` | `pd_qpu_temp` usa a melhor heurística imediata como base, que é a referência de d\* |
| Referência privilegiada | Oracle | a posteriori (min. dos fixos por requisição) | não implantável |

Os sete controles pedidos correspondem a: (1) `lv`/`pred_unc` imediatos; (2) `pd_*`; (3–5) `llm_conv/temp/unce`; (6) melhor fixo; (7) melhor fixo por classe.

## 5. Unidade experimental, bloqueamento e randomização

1. **Unidade:** a execução de 300 s de um braço num bloco. **Bloco:** conjunto de execuções que compartilham célula, semente exógena (traço de chegadas, parâmetros das tarefas, perfil de carga de fundo) e janela temporal. Requisições são subamostras correlacionadas: a inferência usa médias por execução, nunca requisições como unidades independentes.
2. **Calibração de sessão (antes de cada sessão, registrada):** tempo de serviço isolado por site e classe (30 requisições), RTT de aplicação (100 sondas), offsets de relógio e governor/frequência. As taxas λ de cada célula são recalculadas a partir dela com regra fixa (`make_matrices.edge_capacity`). As taxas atuais das matrizes são **provisórias**.
3. **Ordem:** blocos intercalados entre células em ordem aleatória com semente registrada. Dentro do bloco, ordem aleatória dos braços com uma restrição: cada `paired_delay` vem depois do LLM que ele pareia (`explicit_order`, verificado pelo runner).
4. **Isolamento:** uma execução por vez; limpeza de processos entre execuções; verificação de identidade ao vivo dos workers a cada execução; aquecimento de 60 s e resfriamento de 20 s.

## 6. Critérios de oportunidade de decisão (registrados antes do replay)

Uma célula só entra nas comparações de QP2 se, nos braços fixos dos blocos de triagem (os 2 primeiros blocos de cada célula, depois excluídos da análise confirmatória):

- **O1, global:** o Oracle empírico melhora J em pelo menos 5% sobre o melhor fixo.
- **O2, dentro da classe:** em **cada** classe de demanda da célula, o Oracle empírico melhora J em pelo menos 5% sobre o melhor fixo **por classe**, e o destino ótimo difere do fixo por classe em pelo menos 10% das requisições.

Uma célula que falha em O2 é relatada como **controle de dominância**, e o resultado negativo é preservado. Os limiares não podem ser alterados depois da triagem.

## 7. Dimensionamento por precisão

O alvo é a meia-largura do IC95% da diferença pareada de J entre braços: h = 5% de J(LV). Com n blocos, h = t₀,₉₇₅,ₙ₋₁ · σ_d / √n. Sem piloto, σ_d é desconhecido. Na triagem histórica, os desvios entre blocos foram de 1–3 ms, sem filas. Com filas, espera-se que sejam de 5 a 20× maiores.

| σ_d / J(LV) | n para h = 5% |
|---|---:|
| 5% | 7 |
| 8% | 13 |
| 10% | 18 |
| 15% | 38 |

Regra: (i) os 2 blocos de triagem por célula estimam σ_d **cegamente**, apenas a variância agrupada das diferenças, sem ver a direção dos efeitos; (ii) n final = max(5, valor da tabela) por célula, limitado ao orçamento da matriz; (iii) se o n necessário exceder o orçamento, a célula é relatada como descritiva, sem teste. Fixamos A com 5 blocos e B com 8 por célula. Os 2 de triagem não entram na análise confirmatória.

## 8. Análise

- **Primária:** para cada hipótese, diferença pareada por bloco das médias por execução, com IC95% t e IC bootstrap por blocos como sensibilidade.
- **H1:** modelo linear misto regret ~ idade + classe + (1|bloco), por célula.
- **Comparações múltiplas:** H1–H4 formam a família primária, corrigida por Holm (α = 0,05). As comparações entre heurísticas e entre níveis de informação formam a família secundária, com Benjamini-Hochberg (q = 0,10), e são relatadas como exploratórias.
- **Timeouts e falhas (intenção de tratar):** um timeout ou resposta inválida conta como decisão inválida. A requisição é atendida pelo fallback declarado (LV), com o tempo gasto até o timeout incluído na ponta a ponta. A taxa de validade é relatada à parte. Não se excluem requisições por desempenho.
- **Saturação do decisor:** se λ superar a capacidade medida do decisor (~2,6–3,7 decisões/s para o 35B na caracterização exploratória), a fila de decisão faz parte do resultado e é relatada como "capacidade do decisor", sem reponderar.
- **Separação das alegações:** concordância com o Oracle ou com a função de custo é **descritiva**. Benefício de binding só se afirma com J medido.

## 9. Critérios de exclusão (operacionais, cegos ao braço)

Uma execução é excluída e repetida no fim da matriz, com nova semente registrada, se: (a) a verificação de identidade ou de injeção falhar; (b) um worker ou agente cair; (c) faltar o monitor de relógio por mais de 30 s; (d) houver processo ou modelo externo na GPU durante um braço LLM; (e) houver throttling (`vcgencmd get_throttled ≠ 0x0`) ou temperatura > 80 °C; (f) houver lacuna de telemetria > 3T em algum site. Toda exclusão é registrada com motivo. Um bloco com 2 ou mais exclusões é repetido inteiro.

## 10. Avanço e interrupção

| Etapa | Avança se | Interrompe se |
|---|---|---|
| 0. Implantação | recibos válidos nos 3 sites e `tc` limpo | — |
| 1. Calibração de sessão | κ e μ medidos; taxas recalculadas | site instável (CV do tempo de serviço isolado > 30%) |
| 2. Triagem (2 blocos/célula) | ≥ 1 célula satisfaz O1 e O2 | nenhuma célula satisfaz O2 → relatar dominância, **sem procurar outra carga** |
| 3. Replay com snapshots registrados ao vivo | d\* e previsão de H4 registrados (commit) | — |
| 4. Confirmatória (B; A se houver tempo) | — | disco < 5 GB livres; falhas > 10% das execuções; gasto de API ≥ teto aprovado |

## 11. Dependências antes do registro

- **D1.** O agente deve reportar a fila do worker (inflight e enfileirados), e o `llm_v2` e as heurísticas devem usá-la. **v0.2: implementada e testada localmente** ([CONTINUUM_V2_QUEUE_TELEMETRY.md](CONTINUUM_V2_QUEUE_TELEMETRY.md)), com parse verificado no Python 3.6.9 do Jetson. Falta a implantação nos dispositivos (D3) e a medida do overhead neles.
- **D2.** VM em nuvem aprovada e provisionada, com identidade e transporte documentados.
- **D3.** Código v2 implantado nos sites e recibos válidos. O teste de integração de 22/12 já validou os recibos nos 3 equipamentos atuais a partir de um diretório temporário.
- **D4.** Decisão sobre o decisor remoto: provedor, modelo, teto financeiro e anonimização. Sem aprovação, os braços `api_*` saem da matriz A. **v0.2:** a chave Anthropic está configurada (verificada só pela interface `check`; autenticação não testada); há ledger persistente com parada automática; a caracterização (680 chamadas, ≤ US$ 0,125) está preparada e aguarda aprovação.
- **D5.** Espaço em disco no LuffyUB: hoje restam 6,6 GB. São necessários ≥ 20 GB para A. **v0.2:** diagnóstico em [LUFFYUB_DISK_DIAGNOSIS.md](LUFFYUB_DISK_DIAGNOSIS.md) (6,8 G livres; ≈ 12 G seguros e regeneráveis mais ≈ 22 G de modelos Ollama duplicados num repositório não servido). Nada foi excluído.

## 12. Ameaças à validade

- **Interna:** dependência entre execuções do mesmo bloco por deriva térmica e DVFS (mitigada pela ordem aleatória e pelo registro de frequência); a referência empírica ignora a interação entre requisições, porque cada braço fixo gera sua própria fila; o pareamento do `paired_delay` é por `req_id`, mas o estado do sistema diverge entre execuções.
- **De construto:** J com peso 1 para atraso é uma escolha. Por isso se relatam também ponta a ponta e violações separadamente. A fila reportada só é a variável de estado relevante para o serviço de um slot.
- **Externa:** três sites e uma única VM; um modelo local; Wi-Fi em ambiente doméstico ou de laboratório; serviço agri_ts em CPU (não é inferência). Modelo × local confundidos no braço remoto.
- **De conclusão:** muitas comparações, mitigadas por Holm/BH e pela família primária pequena; σ_d desconhecido, mitigado pela reestimação cega.
- **Viés do pesquisador ou do assistente:** a escolha de células depois de ver o LLM ganhar é proibida (§6 e §10). Resultados negativos são preservados.

## 13. Matrizes

| | Células | Braços | Blocos/célula | Execuções | Duração (7 min/exec.) | VM em nuvem | Decisões LLM local | Decisões de API |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **A — completa** | 12 | 18 | 5 | 1.080 | **~126 h** (~5,3 dias contínuos; 3–4 semanas em sessões de 8 h) | ~130 h | ~0,25 M (3 braços × 60 blocos × ~1.370 req.) | ~0,08 M (1 braço) |
| **B — reduzida** | 2 | 8 | 8 | 128 | **~15 h** (2 sessões) | ~16 h | ~0,04 M | 0 (opcional: +2 braços → 160 execuções, ~19 h, ~0,02 M de decisões de API) |
| **B v2 (v0.2, rascunho atual)** | 2 | 10 | 6 | 120 | **~14 h** | ~15 h | ~0,04 M (2 braços LLM) | 0 (braços `api_q_temp`/`pd_qpu_api` em `optional_arms`, fora de `arms`) |

Os custos estão em `CONTINUUM_V2_COSTS.md`. **Atenção:** o decisor local (qwen3.6:35b) atende ~2,6 decisões/s em série e ~3,7/s com 4 chamadas concorrentes, ao custo de dobrar a latência por chamada. Nas células com λ > ~3,5 req/s, o braço LLM satura, as chamadas atingem o timeout de 2 s e o fallback decide. Isso é previsto e será relatado como capacidade do decisor (§8). A preserva todos os contrastes. B preserva os contrastes centrais de QP2 (imediato × atrasado × LLM, com informação temporal e incerteza) e de QP1 em forma reduzida (LV × `pred_unc`), mantendo a referência empírica e o melhor fixo.

Arquivos: `configs/continuum_v2/matrix.{A,B}.draft.json` (gerados por `experiments/continuum_v2/make_matrices.py`, `status: draft`; o runner recusa executá-los).
