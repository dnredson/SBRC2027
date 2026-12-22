# Estado do projeto em 22/12/2026 • continuum-v2 (sexta etapa: piloto P-CQS v2 executado)

> **Escopo científico congelado** desde 22/12. Branch `freshbind/continuum-v2`; `main` e `paper/testbed-scope`
> intocadas. Sem sudo, netem, atraso artificial, API, VM ou GPU. Implantação com rollback `20261222-pcqs2`.
> Protocolo congelado e publicado antes da coleta (`df4f1c2`).

## Sexta etapa em uma tela

| Frente | Resultado |
|---|---|
| Mitigação da porta FIFO | Fila interna do pool preservada. O início e o fim de cada job são registrados pelo processo filho em tmpfs. Invariante exato `n_run + n_wait + n_end = q_n`. Validada em teste e nos dois dispositivos. |
| Correção de sinal (Aira) | O §7(c) agora diz **C1 ou C2 ≥ +1 ms** (era ≤ −1). Código e testes alinhados. Registrado no §10 do protocolo antes da coleta, junto com a idade por `q_ts` + offset de relógio. |
| [Piloto P-CQS v2](reports/CONTINUUM_V2_PCQS2_RESULTS.md) | **28/28 execuções**, 0 falhas, 0 violações de invariante, no máximo 48 °C. A reanálise é idêntica byte a byte. **Avanço REPROVADO:** (a) passa formalmente; (b) passa, G = 40–2 114 ms; (c) passa só por um ponto frágil (+3,1, IC cruzando 0); **(d) reprovado** (n = 452 por condição). H1, H2 e H4 não sustentadas; H3 e H5 refutadas no sentido oposto; H6 não testável. O trabalho melhora a estimativa da espera (MAE −31 a −66%) sem melhorar a decisão. A correção de idade piora 17–50 ms a 1 s. Custo: +57% de bytes; nenhum custo detectável na execução. |

**Testes:** 111 nas suítes do continuum-v2, todos passando.

**Recomendação consolidada:** encerrar a linha de telemetria de trabalho como melhoria de decisão. Não executar a
confirmação nem a matriz B v3 condicionadas a este piloto. Relatar o P-CQS v2 como resultado negativo pré-registrado.

---

# Registro anterior: quinta etapa do continuum-v2


> Branch `freshbind/continuum-v2`, que inclui por *fast-forward* a revisão P-CQS da Aira (`1cd31fe`…`3f4012d`). `main` e `paper/testbed-scope` intocadas. Sem `sudo`, `netem`, API, VM, limpeza de disco ou deduplicação. Nenhuma campanha confirmatória. Uma implantação com rollback e um smoke test físico de 15,4 min.

## Quinta etapa em uma tela

| Frente | Resultado |
|---|---|
| [Auditoria da revisão P-CQS](reports/CONTINUUM_V2_PCQS_CROSSAUDIT.md) | Os 12 testes passam e os 2 JSON são idênticos; a reimplementação independente reproduz os níveis. **Todos os achados da Aira confirmados**, sem erros na implementação. Duas interpretações qualificadas: (1) a interação conteúdo × intervalo (+5,34 ms) **desaparece com a composição corrigida** (−0,24 [−0,55; 0,10]) e **inverte com a idade corrigida** (−2,74), de modo que o trabalho vale ~2 ms em qualquer intervalo e até 5 ms a 1 s com correção de idade; (2) os ICs agregados do E2 ficam 10–38% mais largos com bootstrap por agrupamento de sementes, sem mudar conclusões. Erro meu: o protocolo do E2 dizia w = 3 (o código usa 1). |
| [Telemetria de trabalho remanescente](reports/CONTINUUM_V2_WORK_TELEMETRY.md) | `workest.py` (resíduo condicional, primeira disponibilidade FIFO com vários slots, regras de retorno declaradas) e `worker --queue-detail` (porta FIFO; espera e execução observadas). Convencional preservado. 10 testes, incluindo **ausência de vazamento** com 1, 2 e 4 slots. Implantado no Pi e no Jetson com rollback novo. **Smoke test** (9 771 pedidos, 0 falhas): MAE da espera −17 a −30% com 1 slot e ~−90% com vários slots; **custo**: +49% de bytes por mensagem, 55–150 µs por estimativa e **+4 a 8 ms de latência pela porta FIFO** (mitigação proposta). |
| [P-CQS v2](reports/CONTINUUM_V2_PCQS2_PROTOCOL.md) | Corrige os 9 problemas apontados pela Aira. Fatores: fidelidade (4 regras) × intervalo (0,25 / 1 s / orçamento de bytes) × classe (dentro da execução) × ρ (0,5 / 0,8) × heterogeneidade (balanced / pi_heavy). A unidade é a execução, com sondas pareadas, controles de destino fixo, heurística imediata, instrumentação e orçamento. Piloto de 28 execuções (~2,7 h); confirmação ≤ 4,5 h; B v3 ≈ 12–13 h, com o braço LLM secundário contra a EWMA no mesmo cronograma. **Não executado.** |
| [Teoria §13](reports/CONTINUUM_V2_DSTAR_THEORY.md) | Definições formais de **VoI**, **envelhecimento**, **perda/valor da previsão** e **custo da decisão**. Decomposição exata J_h − J_r = VoI − Δ𝒜 + (P_h − P_r) − C_dec; cota bloqueante d\*\* = VoI + P_h ≤ R_h; condição suficiente com erro de estimação 2(1+w)ε. Exemplo exato (cadeia de Markov, 39/39 verificações) reproduz "o trabalho perde a idades longas" **com VoI ≥ 0**. |

**Testes (na época):** 107 nas suítes do continuum-v2 (80 anteriores + 8 da revisão + 10 `test_workest` + 9 `test_pcqs2`), todos passando.

**Decisões do pesquisador:**

1. Revisar o P-CQS v2 e autorizar ou não o piloto (~2,7 h de bancada).
2. Decidir sobre a mitigação da porta FIFO (início registrado no processo filho) antes do piloto ou da B v3.
3. Confirmar a B v3 com o braço LLM secundário (`llmq_unce` contra `fs_ewma`).

---

# Registro anterior: quarta etapa do continuum-v2 (22/12/2026)

> Branch `freshbind/continuum-v2`, que agora inclui os 3 commits da revisão independente da Aira (`45457d9`, `4c83f52`, `ca3a756`, integrados por *fast-forward*). `main` e `paper/testbed-scope` intocadas. Nenhuma API paga, nenhuma VM, nenhum dispositivo usado, nenhum arquivo excluído, nenhuma deduplicação. Os dados e scripts congelados do E1 estão inalterados.

## Quarta etapa em uma tela

| Frente | Resultado |
|---|---|
| [Auditoria cruzada do E1](reports/CONTINUUM_V2_E1_CROSSAUDIT.md) | A auditoria da Aira foi reproduzida **byte a byte**, e cada ponto foi verificado com código independente (`e1_crossaudit.py`). **Todos os achados confirmados; nenhum erro encontrado na implementação dela.** Os denominadores das frequências estavam errados (taxas reais 1,000/0,669/1,348 inícios/s, e não 3,10/2,10/4,26); chamadas de aquecimento e encerramento entravam no custo; "GPU-s" era tempo de parede. Os cronogramas de CTX e UNC divergiram dos controles. Houve 21 esgotamentos de latência, sem efeito nos pedidos. Os controles com cronograma fixado reproduzem os publicados no TTL. **Achados novos meus:** o mesmo erro de taxa no LLM síncrono, e um artefato de empate do gatilho CTX (5 s, múltiplo de T; 45 de 692 refreshes). **Conclusão retirada:** "nem o Oracle antecipado vence". A EWMA antecipada fica só +0,6 a +2,0 ms acima da imediata. Errata anexada ao relatório do E1. |
| [Revisão de d\*](reports/CONTINUUM_V2_DSTAR_THEORY.md#revisão-fase-2-após-a-auditoria-independente-da-aira) | Errata §8 com 6 correções: a igualdade vale **sse Γ = Δ** (não Γ = Δ = 0); com penalidade, κ₊ chega a 1 + w; Δ do E1 mistura histórico e deriva. Novidades: limite por **cordas**, sem derivadas (§9); decomposição B − F = histórico + deriva (§10; semente 203: −0,87 + 1,67); **referencial preditivo** B(𝓘) = E[min_a E[J_a\|𝓘]] com hierarquia, cota E[J_ant] − E[J_h] ≥ 𝒜(ℓ) − M_h e horizonte ℓ\*\* (§11); d\* como primeiro cruzamento, com existência, unicidade e não monotonicidade (§12). Exemplos exatos em `dstar_revision.json`. |
| [E2 offline](reports/CONTINUUM_V2_E2_RESULTS.md) ([protocolo](reports/CONTINUUM_V2_E2_PROTOCOL.md), publicado antes, `efbefa9`) | 24 células (2^(4−1) × 3 RTTs com sementes comuns) e 805 execuções. **Critério de avanço negativo:** nenhuma regra causal antecipada (EWMA, PQ, PQ0, PC) vence a melhor imediata em idade ≥ 0,25 s, em nenhuma célula. O regret da melhor imediata (22,5 ms) é quase todo **lacuna de informação/modelo** (BAYES com o estado verdadeiro chega a 0,8 ms do Oracle). Com o estado verdadeiro, a antecipação vence com 0,25 s (−1,8 ms), mas perde com 1 s (+5,3 ms): ℓ\*\* fica entre 0,25 e 1 s. O vencedor anterior envelhece 8× mais rápido que a EWMA. Um preditor adaptativo (PC) mostra efeito acumulado grande em malha fechada (viés de seleção). Sob cronograma fixado com invalidação por incerteza, PC é 2,1–2,4 ms melhor que EWMA, mas ainda pior que a regra imediata. |
| [Matriz B e piloto físico](reports/CONTINUUM_V2_PHYS_PILOT_PROTOCOL.md) | Proposta B v3: 1 braço LLM condicionado; controle `fs_ewma` (cronograma fixado) no lugar do vencedor; `fixed_best`; telemetria de **trabalho remanescente** (`queue_work_ms`) como fator; T de 1/0,25 s; RTT cruzado com sementes. Piloto P-CQS com 42 execuções (~4,3 h): contenção, dinâmica de fila e oportunidade de troca por sondas pareadas, com "nuvem" emulada em CPU (sem VM). Plano e análise testados offline; **o `execute` recusa por construção. Não executado.** |

**Testes:** continuum-v2 com 80 testes (69 + 7 `test_e2_sim` + 4 `test_phys_pilot`), todos passando.

**Pendências e decisões do pesquisador:**

1. **Piloto físico P-CQS:** autorizar ou não. Isso envolve `sudo` para `tc netem` no controlador, cerca de 4,3 h de bancada sem outros projetos na CPU, e a ligação do caminho de execução (revisado antes).
2. **Matriz B v3:** confirmar a direção (menos LLM, mais telemetria de trabalho remanescente). Será gerada só depois do piloto.
3. **Telemetria `queue_work_ms`:** autorizar a mudança no agente e a reimplantação com rollback. É o principal candidato a ganho, segundo o E2.
4. Pendências anteriores sem mudança: crédito da API, deduplicação do disco (não feita) e VM (não autorizada).

---

# Registro anterior: terceira etapa do continuum-v2 (22/12/2026)

> Branch `freshbind/continuum-v2`, publicada após verificação de segredos, dados pessoais e endereços privados. `main` e `paper/testbed-scope` intocadas. Nenhuma VM, nenhuma matriz confirmatória iniciada, nenhum arquivo excluído. **Uma** chamada de API foi feita (recusada por falta de crédito, sem cobrança).

## Terceira etapa em uma tela

| Frente | Resultado |
|---|---|
| Push | Os 10 commits (6 da Aira e 4 da segunda etapa) foram verificados e publicados. Varredura das linhas adicionadas: nenhuma chave, e-mail, IP privado, MAC, caminho pessoal ou valor do inventário; a única coincidência foi `127.0.0.1` em teste. Nenhum `inventory.json`, SQLite ou arquivo de chave versionado. |
| [API Anthropic](reports/CONTINUUM_V2_API_CHARACTERIZATION.md#terceira-etapa-22122026-chamada-real-de-integração-e-pré-registro) | Uma sonda real (Haiku 5.5, API 2026-10-21) passou pelo ledger persistente, com teto de **US$ 0,50 incluindo a sonda**. Resposta **HTTP 400 "credit balance too low"**: chave aparentemente reconhecida, nenhuma cobrança, ledger com gasto 0. **Condição não satisfeita: a campanha não foi iniciada.** Plano pré-registrado (`preregistered`, SHA-256 `c6812eff…`), com agenda S1/S2/S3 proposta. |
| [Implantação e telemetria física](reports/CONTINUUM_V2_QUEUE_TELEMETRY.md#validação-física-terceira-etapa-22122026) | Código implantado no Pi e no Jetson com cópia de rollback e hashes verificados; recibos validados nos três hosts (correção do PATH do `tc`). Validação independente via `/proc/net/tcp`: contadores **exatos** (925, 3627, 311, 625 de 925, 3627, 311, 625), média por janela com correlação ≥ 0,99995. Overhead +0,3% (Pi) e +0,7% (Jetson) de um núcleo, sem efeito detectável no tempo de execução. Resultados **idênticos** entre a instalação antiga e a nova. |
| [Disco](reports/LUFFYUB_DISK_DIAGNOSIS.md#confirmação-dos-modelos-e-blocos-recuperáveis-terceira-etapa-22122026) | O serviço usa os 4 modelos de `/usr/share/ollama`, sem órfãos (o "órfão" de 1,19 GiB era o `placement-ctl`). **21,66 GiB duplicados confirmados por SHA-256**, recuperáveis por hardlink sem remover modelo algum. `~/.ollama` foi lido em 14–15/12 por algum processo e não deve ser tratado como abandonado. qwen3.5:27b preservado. Nada foi alterado. |
| [Teoria de d\*](reports/CONTINUUM_V2_DSTAR_THEORY.md) | Hipóteses, prova, condições de igualdade (Γ = 0 e Δ = 0), identidade J\*(D) − J\*(0) = E[D] + Γ − Δ e generalização com **módulo de deriva**: d\* ≤ R_h/(1 − κ₊). Contraexemplos **exatos**: seleção (d\*/R = 1,25 e 1,38), dreno (1,28), custo saturante (1,21), latência correlacionada (−2,5 ms), penalidade forte (0,09), interferência. Nenhum contraexemplo com A1–A3 satisfeitas. As "violações" antigas eram efeitos de reamostragem. |
| [E1](reports/CONTINUUM_V2_E1_RESULTS.md) ([protocolo](reports/CONTINUUM_V2_E1_PROTOCOL.md), registrado antes) | **Negativo.** Nenhuma política com LLM supera a melhor heurística imediata (A_LLM − H_imm entre +12,6 e +16,9 ms, IC > 0). **Nem o Oracle antecipado vence** (+3,7 a +6,9 ms), porque o custo da obsolescência (18–21 ms) supera R_h (14 ms). A heurística antecipada decide melhor que o LLM com o mesmo cronograma (−14,9 ms). O LLM síncrono perde por ~1,1 s. A antecipação elimina a latência, mas não supera o limite. Houve um desvio por interferência minha, corrigido por repetição; as execuções contaminadas estão preservadas. |

**Testes:** 69 nas suítes do continuum-v2 (62 anteriores + 7 de `test_e1_sim`), todos passando.

**Pendências e decisões do pesquisador:**

1. **API:** adicionar crédito (mínimo de US$ 5 no Console), fixar o limite do workspace e manter a recarga automática desligada. Depois, autorizar uma nova sonda; se ela passar, aprovar o plano (`approved`) e as datas de S1–S3.
2. **Matriz B:** revisar conforme o E1. Prioridade para as heurísticas `q_*`, LLM síncrono apenas como controle negativo e braços antecipados fora da confirmatória.
3. **E2 offline (sem LLM)**, a pré-registrar: curva S(ℓ) de obsolescência, telemetria a 0,25 s, decisões por contexto e acionamento seletivo.
4. **Disco:** autorizar ou não a deduplicação por hardlink (21,66 GiB) e a limpeza regenerável (~12 GiB). Identificar quem usa `~/.ollama`.
5. VM (D2), ainda não autorizada.

---

# Registro anterior: segunda etapa do continuum-v2 (22/12/2026)

> Branch `freshbind/continuum-v2`. `main` e `paper/testbed-scope` intocadas. Nenhuma campanha confirmatória, nenhuma VM, **nenhuma chamada de API** (nem paga nem gratuita), nenhum arquivo do usuário excluído.

## Segunda etapa em uma tela

| Entregável | Resultado |
|---|---|
| [Auditoria do acesso à API (Aira)](reports/CONTINUUM_V2_CREDENTIAL_AUDIT.md) | Implementação sólida: permissões, `O_NOFOLLOW`, travas antes da leitura da chave, sem credencial em redirecionamentos, erros redigidos. **Chave configurada**, conforme `check` (`OK 0600`); autenticação remota não testada. Sete achados (2 médios, 3 baixos, 2 informativos), tratados com adições retrocompatíveis. Os 10 testes dela passam sem mudança. |
| [Controle financeiro persistente](reports/CONTINUUM_V2_CREDENTIAL_AUDIT.md#4-controle-financeiro-persistente-tarefa-6) | `freshbind/continuum/ledger.py`: SQLite compartilhado entre processos e threads; reserva antes do envio; retomada idempotente; tetos de chamadas e por minuto; **parada automática persistente**; órfãos e falhas ambíguas contados como gasto. 13 testes, incluindo 4 processos e 6 threads concorrentes com o orçamento exato. |
| [Telemetria de filas (D1) e matriz B v2](reports/CONTINUUM_V2_QUEUE_TELEMETRY.md) | Fluxo worker → agente → controlador, com média e pico por janela e compatibilidade com Python 3.6. Heurísticas `cv2_*` e `llm_v2` usam **as mesmas funções e o mesmo texto** do replay, do benchmark e da API (paridade testada). B v2: 10 braços × 12 blocos = 120 execuções (~14 h), em rascunho. **Não implantada nos dispositivos.** |
| [Caracterização da API](reports/CONTINUUM_V2_API_CHARACTERIZATION.md) | Preparada, não executada: os mesmos 120 snapshots e o mesmo `render()` e schema do benchmark local; conexão fria e quente, sem schema, com raciocínio, concorrência e horários. **680 chamadas, ≤ US$ 0,125 (esperado US$ 0,04)**. Ledger de US$ 0,20. Pipeline validado com mock. |
| [d\*, validade e antecipação](reports/CONTINUUM_V2_DSTAR_ANTICIPATION.md) | **Proposição:** sob A1–A3, qualquer decisor bloqueante ganha no máximo R_h − d sobre a heurística h, logo d\* ≤ R_h. Replay: d\* = 11,8 ms [8,1; 16,2] contra `unc_te_b`, cota válida em 100% do bootstrap; falha só além do horizonte de estado congelado, por ≤ 0,2 ms. Uma decisão antecipada com qualidade de Oracle vale até ~1 s. As escolhas **reais** do 35B, mesmo com latência zero, ficam +213/+221 ms piores (convencional/temporal): **o limite atual é a qualidade, não só a latência.** Inclui proposta E1 (replay de traços) e E2 (ao vivo, condicionada a E1). |
| [Disco do LuffyUB (D5)](reports/LUFFYUB_DISK_DIAGNOSIS.md) | 6,8 G livres (99%). ≈ 12 G seguros e regeneráveis (snaps desativados, journal, apt, guestfs, pip) e **≈ 22 G de blobs Ollama duplicados** num repositório (`~/.ollama`) que o serviço não usa. Os 17 G do cache do uv **não liberam nada** (hardlinks com as venvs). Nada foi excluído. |

**Testes:** 62 nas suítes do continuum-v2, todos passando (claude_access 10, continuum 24, ledger 13, queue_telemetry 8, api_campaign 7). Todas as suítes históricas passam (algumas exigem a `.venv`, e a da e03 roda do próprio diretório, como antes). As análises commitadas de `llm_bench` foram reproduzidas byte a byte depois da mudança no `analyze_bench`.

**Pendências e decisões do pesquisador:**

1. Aprovar a chamada única `probe --live` e configurar no Console o limite de gastos do workspace.
2. Aprovar o plano `api_campaign.draft.json`, mudando `status` para `approved`, e as janelas das sessões S2 e S3.
3. Liberar espaço em disco (decidir sobre o `~/.ollama` e o qwen3.5:27b).
4. Autorizar a implantação do código v2 nos dispositivos (D3) e o smoke da telemetria de filas neles.
5. Aprovar a VM (D2).
6. Recalcular as taxas e o dimensionamento da matriz B v2 depois da calibração.
7. Decidir se E1 (replay de traços para antecipação e reúso) entra antes da matriz B.

---

# Registro anterior: primeira etapa do continuum-v2 (22/12/2026)

> **Branch experimental atual: `freshbind/continuum-v2`** (a partir de `site-replication` `7d03354`; `main` e `paper/testbed-scope` intocadas). Nenhuma campanha confirmatória iniciada, nenhum recurso contratado, nenhuma API paga usada.

## Continuum-v2 em uma tela

| Entregável | Conteúdo principal |
|---|---|
| [Auditoria](reports/CONTINUUM_V2_AUDIT.md) | Cálculos da Aira reproduzidos byte a byte e corretos, mas o recorte Pi × Jetson omite o braço do desktop. **Sem o sleep de 80 ms, a CPU do controlador vence 100% dos 2.990 pares, e a oportunidade de decisão histórica era artificial.** Pi está em **Wi-Fi** (não documentado). Onze limitações da verificação estática e do decisor LLM histórico corrigidas. Classificação V/R/S/A de todas as campanhas anteriores. |
| [Arquitetura](reports/CONTINUUM_V2_ARCHITECTURE.md) | Serviço (mist/fog/cloud real), decisão (heurísticas no controlador, LLM na R9700, API remota), monitoramento e transporte separados. Sem atraso artificial no braço físico, verificado em configuração, `tc` e identidade ao vivo do worker. |
| [Protocolo (rascunho)](reports/CONTINUUM_V2_PROTOCOL.md) | QP1 (valor da informação temporal) e QP2 (preço da inteligência), latência de equilíbrio d\*, H1–H5, critérios de oportunidade, precisão, Holm/BH, ITT para timeouts, matrizes A (1.080 exec., ~126 h) e B (128 exec., ~15 h). |
| [Decisor local](reports/LOCAL_LLM_CHARACTERIZATION.md) (exploratório) | qwen3.6:35b na R9700 inteiramente na GPU: quente 336–356 ms p50, frio 21,5 s, 2,6–3,7 decisões/s, 100% válidas sem raciocínio, 55% inválidas com raciocínio (~18 s). Viés de posição. Com a dica de incerteza, copia a heurística (89%). Em snapshots sintéticos, **d\* ≈ 13 ms**, então o custo temporal domina. |
| [Nuvem](reports/CLOUD_DEPLOYMENT_OPTIONS.md) e [custos](reports/CONTINUUM_V2_COSTS.md) | Recomendado: OpenStack institucional, se existir, ou AWS c7g.large sa-east-1 (~0,12 US$/h; B ≈ 3 US$, A ≈ 17 US$). API: 0,03–2,5 US$ por mil decisões. O limitante é a latência, não o dinheiro. |

**Código novo:** `freshbind/continuum/` (papéis, guardas, snapshots, estratégias, decisores, políticas ao vivo `llm_v2` e `paired_delay`), `experiments/continuum_v2/` (runner com guardas obrigatórias, benchmark, análises, matrizes, 24 testes). Mudanças mínimas e retrocompatíveis em `worker.py` (identidade com hash no `info`), `controller.py` (`--policy-args`), `campaign.py` e `policies.py`. Todas as suítes passam (a da E0.3 só quando rodada do próprio diretório, como antes).

**Verificações já feitas na bancada:** diagnóstico somente leitura dos 3 equipamentos; recibos de sessão válidos nos 3 (kernels e instalações distintos, saídas idênticas inclusive no Python 3.6 do Jetson, nenhum shaping), gerados a partir de diretório temporário removido em seguida; smoke local ao vivo de `llm_v2` e `paired_delay` (48/48 pareadas).

**Bloqueios antes do registro (protocolo §11):** D1 telemetria de fila no agente; D2 VM aprovada; D3 implantação do código v2 nos sites; D4 decisão sobre API remota; D5 espaço em disco no LuffyUB (6,6 GB livres).

**Decisões pendentes do pesquisador:** (1) nuvem institucional existe? (2) aprovar VM (c7g.large sa-east-1, e opcionalmente us-east-1); (3) aprovar smoke de latência de API em snapshots sintéticos (< 1 US$); (4) escolher a matriz B ou A; (5) liberar a implantação do código nos dispositivos; (6) liberar espaço em disco.

---

# Registro anterior: revisão da bancada (22/12/2026)

> **Revisão de escopo de 22/12.** [Resultados recalculados, inventário das campanhas afetadas e plano de repetição](reports/SITE_REPLICATION.md). O identificador histórico `cloud-luffyub` corresponde à CPU do desktop local com atraso artificial nas rotas fixas. A GPU R9700 foi usada em testes separados do decisor. Não há medida de execução do serviço agrícola em nuvem. As recomendações históricas de avanço ficam suspensas até validar o ambiente novo.

## Registro histórico das campanhas locais

**Artigo:** *Context and Uncertainty-Aware Service Binding in the IoT Computing Continuum* (título revisado em 21/12). FreshBind é só o identificador interno do projeto.

**Branch experimental:** `freshbind/e04-e1`, publicada no GitHub. A chave SSH `luffyub-sbrc2027` foi instalada pelo pesquisador. A `main` é do manuscrito e não é alterada por este trabalho.

## Dispositivos (verificação de 21/12; ver `reports/OPERATIONAL_BLOCKERS.md`)

- **ROS** (Pi 4, Python 3.13.5): SD em rw, 0 erros ext4, sem erros de I/O, `throttled=0x0`.
  - Teve **desligamentos abruptos recorrentes** (boots de 11, 14 e 20/12), com recuperação limpa. A causa não foi identificada.
- **Jetson Nano** (Python 3.6.9, modo de 5 W): ok.
  - O código novo roda com paridade numérica.
  - Ollama 0.5.13 na LAN.
- **LuffyUB** (cliente, controlador e trabalhador de CPU local. O processo vê 8 CPUs): Ollama 0.40.13 só no endereço de LAN do LuffyUB (porta 11434; ver `ollama_url` no inventário local), na GPU R9700.
- **Relógios:** desde 21/12, o NTP dos nós aponta para o LuffyUB (chrony com `allow` na LAN). O Jetson fica dentro de cerca de ±1,4 ms. O ROS oscila entre −3 e +8 ms (timesyncd, jitter de cerca de 2 ms), então a meta de 1 ms não é atingida. Campanhas devem rodar `experiments/refresh_pilot/clock_monitor.py` e corrigir na análise.

## Linha experimental

| Etapa | Situação |
|---|---|
| E0.1 | piloto |
| E0.2 | 5 campanhas (desenvolvimento) |
| E0.3/E0.4 (exploratórias) | GB A3 escolhido; o histórico não contribuía |
| **E0.5** (confirmatória, pré-registrada) | **negativa**: os modelos v0 não generalizam para outros níveis de CPU (GB A3 +2,35 pp contra Age-only, 0/9 blocos) |
| **E0.6a** (exploratória; reutiliza a E0.5) | estimadores v1 de incerteza com features **relativas**; `reports/E06A_RESULTS.md` |
| **E0.6b** (confirmatória, pré-registrada) | **P1 reprovado, P2 aprovado** (`reports/E06B_RESULTS.md`). 120/120 execuções válidas. TE-B −3,80 pp contra Age-only em 12/12 blocos (ECE 0,24 pp), mas sem redução detectável de regret (IC contêm 0). Pela tabela pré-registrada, a incerteza vira **braço secundário** na E1. Errata da regra de decisão (exceção "só (b)" e promoção cruzada TE-A→TE-B) em `reports/E06B_PROTOCOL_ERRATUM.md`, **sem impacto**. A função de decisão v2 (`experiments/e06b/decision_v2.py`) é separada e testada nas 32 combinações. |
| Replay de atualização seletiva (Aira, exploratório) | integrado em 21/12 (`reports/REFRESH_SCREEN.md`). **Auditoria independente** em `reports/REFRESH_SCREEN_AUDIT.md`: implementação correta e reprodução byte a byte, mas (A1) no replay a telemetria periódica mais frequente domina a sondagem com reutilização, (A2) o ganho vem de ~1% das decisões em CPU ≥ 95% e (A3) o Jetson quase nunca é escolhido. |
| **Piloto de atualização seletiva** (exploratório, 16 execuções) | **coletado em 21/12, 16/16 válidas, todas as verificações de aceitação ok** (`reports/REFRESH_PILOT_RESULTS.md`; dados em `data/refresh-pilot/`). O mecanismo funciona: o reúso reduz o regret do modelo em T30 de 10,6 para 2,5 ms com os mesmos bytes. Porém o **modelo de custo c(u) não descreve a bancada**: a execução no Pi vai só de 19,7 para 21,6 ms entre 45 e 81% de CPU, enquanto a fórmula v2 prevê 29,6 e 84,7 ms (valores corrigidos pela errata do relatório). Por isso a política manda requisições ao desktop com atraso emulado (~84 ms) que o Pi atenderia em ~32 ms (confirmado sem viés de seleção pelo diagnóstico de rotas fixas), e a informação mais fresca **piora** a e2e em T30. Desvio D4: o ROS não ficou dentro de 1 ms com o NTP na LAN; o offset foi monitorado e corrigido. Próximo passo recomendado: calibração do modelo de serviço (E-S) e repontuação dos resultados anteriores. |
| Auditoria da Aira e proposta de calibração | revisada em 21/12 (`reports/SERVICE_CALIBRATION_REVIEW.md`). Reprodução byte a byte; o viés de seleção apontado foi confirmado como objeção de método. Errata no relatório do piloto. |
| **Diagnóstico de rotas fixas** (exploratório, pré-registrado, 16 execuções) | **coletado em 21/12, 16/16 válidas, 0 falhas, todas as verificações ok** (`reports/FIXED_ROUTES_RESULTS.md`; dados em `data/fixed-routes/`). O Pi fixo é o melhor destino em 299/299 requisições nos 4 blocos e nos dois regimes, então pela regra registrada o cenário é **controle de dominância**. C = LV − Pi fixo: −0,08 / +23,9 / +21,1 / +25,6 ms (média +17,6). Sem viés de seleção, a execução no Pi vai de ~18–20 ms (CPU 42–55%) para ~21–22 ms (CPU 75–87%), contra 67–163 ms do modelo v2. Próximo passo recomendado: calibração física do modelo de serviço (`reports/SERVICE_CALIBRATION_PROTOCOL.md`, **não autorizada**). Desenho frescor × fidelidade em `reports/FRESHNESS_FIDELITY_DESIGN.md`, condicionado a uma regra de seleção de cenário. |
| Sensibilidade de relógio das rotas fixas (exploratória) | 22/12: a comparação entre `t_exec_start` e `truth.ts` misturava domínios de relógio (achado da Aira). Refeita no mesmo domínio em `analysis/fixed-routes/sensitivity_same_clock.json`: **0/3.588** requisições mudam de amostra de referência, então os resultados congelados não mudam. |
| **Calibração física do serviço (E-S)** (pré-registrada em `2e6e99c`, 108 configurações) | **coletada em 22/12 (00:15–05:53), 108/108, 0 falhas, 0 paradas de segurança, todas as verificações ok** (`reports/SERVICE_CALIBRATION_RESULTS.md`; dados em `data/service-calibration/`; modelos em `models/service-v1/`). O v2 é inelegível em todas as células (LOSO 9–441 ms). A dobradiça é elegível no Pi e no Jetson (M1 e M2); no desktop fica a constante, com **evidência de ausência** de efeito da carga. No Pi, o DVFS domina: 600 MHz e ~39,5 ms ocioso, contra 1.500 MHz e 16–24 ms com carga. O rótulo registrado é "inconclusivo" (desvio R1). Com 1.300 pontos, constante e dobradiça acertam 100% do melhor destino (o Pi domina), contra 64% do v2. Reanálises exploratórias: com o custo calibrado, a atualização seletiva não tem objeto nesse cenário, e a E0.6b confirmatória não muda. Piloto frescor × fidelidade proposto e **não recomendado com 1.300 pontos** (`reports/FRESHNESS_FIDELITY_PILOT_PROPOSAL.md`). |
| **Triagem de rotas em demanda média** (protocolo da Aira, `e25bba5`; revisão em `reports/MEDIUM_ROUTES_REVIEW.md`; 18 execuções) | **coletada em 22/12 (08:14–10:20), 18/18, 0 falhas, 0 sobreposições, 0 violações de prazo, 0 paradas de segurança. Negativa:** o desktop com atraso emulado domina em 6/6 blocos e nos dois regimes; G_b de 0,05–0,38 ms contra uma referência de ~4,3 ms; critério 0/6 (`reports/MEDIUM_ROUTES_RESULTS.md`; dados em `data/medium-routes/`). A calibração de 5.100 pontos **não é recomendada** por este critério e não foi proposta. |
| E1–E4 | matriz v5 proposta (`reports/E1_E4_PROTOCOL.md`), **precisa de revisão final à luz da E0.6b**. **Não autorizada.** |

## E0.6a em uma linha por achado

- **Auditoria.**
  - O LOGO e o LODO tinham **vazamento de agendamento exógeno** entre dispositivos (o agendamento da E0.5 não depende do dispositivo). Foram preservados, e acrescentei o LOSO e o LODSO, sem vazamento.
  - Causalidade, regularidade da amostragem e equivalência entre a implementação offline e o dispositivo (≤ 0,20 pp) foram verificadas.
  - O grid de GB ficou no limite.
- **Estimação (LOSO).** TE-A, TE-B e GB relativo reduzem o MAE frente ao Age-only em **2,5–3,1 pp em 14/14 grupos**. No esquema mais estrito (LODSO), o **TE-A sem parâmetros empata ou vence o GB**.
- **A CPU absoluta prejudica sob mudança de nível** (LOLO: 13,6–17,3 pp contra ~9,7 das variantes relativas).
- **Não há ganho nas rajadas nem no perfil aleatório.** O ganho vem de reconhecer regimes calmos e periódicos, a partir de 5 s.
- **Utilidade decisional** (simulação offline, 3 nós, 30 s; regret frente ao Oracle):
  - Last Value: 73,6%;
  - incerteza TE-B (7 B): 49,9%;
  - CPU reconstruída: 40,1%;
  - **CPU reconstruída + incerteza: 31,7%**;
  - v0: 88,3%.
- **Custo.**
  - TE-A/TE-B: 3–102 µs por chamada no Jetson/Pi; atualização do descritor de 56 µs por amostra no Jetson; payload de 7 B.
  - GB v1: 1,2 ms (Pi) e 3,8 ms (Jetson).

## Artefatos congelados (somente leitura)

- `models/freshbind-v0`: GB A3, RF A3, GB A6, Stat e referências. Reprovados na E0.5.
- `models/freshbind-v0-addendum`: Age-only Ridge e constante.
- **`models/freshbind-v1`**: Age-only v1, TE-A, TE-B (7 B), GB-rel-B (primário), GB-rel-A (secundário) e CPU-GB. Congelados **antes** de qualquer dado da E0.6b; hashes em `MANIFEST.json`.

## Testbed

O testbed implementa os 6 componentes; o runner tem isolamento entre execuções e aleatorização. Itens novos:

- descritor local no agente (`--local-descriptor`);
- políticas v1 de custo esperado sob incerteza (`unc_age`, `unc_te_a`, `unc_te_b`, `unc_gb_rel`, `cpu_gb`, `cpu_unc_te_b`);
- **decisor LLM via Ollama** (`llm`), chamado fora do lock, com tempo de decisão registrado à parte da execução do serviço e fallback declarado.

Smoke do LLM, com decisão a quente:

| Modelo | Onde | Tempo por decisão | Concordância com a política de custo esperado |
|---|---|---:|---|
| qwen2.5 1.5B | GPU do LuffyUB | 91 ms | 0/15 |
| qwen3.6 35B (`think=false`) | GPU do LuffyUB | 253 ms | 10/10 |
| qwen2.5 1.5B | Jetson | **74,6 s** | — |

O smoke integrado a 10 req/s saturou o decisor de 35B, então a E4-LLM foi fixada em 2 req/s.

## Pendências históricas do pesquisador

1. Revisar `reports/E06B_RESULTS.md`.
2. Aplicar os comandos de `reports/CLOCK_SYNC_COMMANDS.md` (NTP dos nós no LuffyUB); depois verifico offsets ≤ 1 ms.
3. Investigar os desligamentos do ROS e fazer imagem preventiva do SD (cartão de 11/2018).
4. Revisão final da matriz E1–E4 v5, com a incerteza como braço secundário, e decisão sobre a proposta adaptativa (`reports/ADAPTIVE_BINDING_PROPOSAL.md`). Nenhuma das duas foi iniciada.
5. Endereços de LAN removidos dos arquivos atuais em 21/12 (o histórico do git não foi reescrito). Os endereços ficam no inventário local, fora do git (`configs/testbed/inventory.json`: `ollama_url` e `ssh`), e em variáveis de ambiente (`FRESHBIND_OLLAMA_URL`, `FRESHBIND_SSH_ROS`, `FRESHBIND_SSH_JETSON`, além das de `CLOCK_SYNC_COMMANDS.md`).
6. **Bancada liberada após o diagnóstico de rotas fixas (21/12, 22:48):** nenhum processo do FreshBind nos 3 dispositivos e nenhum modelo carregado no Ollama. A E1 não começa sem a aprovação da nova matriz.

7. Revisar `reports/FIXED_ROUTES_RESULTS.md`, `reports/SERVICE_CALIBRATION_REVIEW.md` e decidir sobre a calibração (`reports/SERVICE_CALIBRATION_PROTOCOL.md`).

8. Revisar `reports/MEDIUM_ROUTES_REVIEW.md` e `reports/MEDIUM_ROUTES_RESULTS.md`, e decidir sobre o próximo cenário. Qualquer cenário alternativo precisa de um novo desenho pré-registrado. **Bancada liberada em 22/12, depois da triagem.**

Uso de IA registrado em `reports/AI_USAGE.md`.
