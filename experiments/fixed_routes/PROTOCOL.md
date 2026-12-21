# Diagnóstico de rotas fixas: registro antes da coleta (22/12/2026)

**Natureza:** diagnóstico exploratório com 16 execuções, proposto pela Aira (`reports/SERVICE_CALIBRATION_PROPOSAL.md`, d488b2d) e revisado em `reports/SERVICE_CALIBRATION_REVIEW.md`. Não é a campanha de calibração, nem a E1–E4, nem a campanha adaptativa, e não envolve LLM. Não há teste de hipótese.

**Pergunta:** com a carga do piloto, escolher um destino por requisição (`last_value_v2`, a política dinâmica do piloto) traz algum ganho frente a mandar tudo ao Pi? E qual é o serviço de cada destino **sem o filtro de seleção** do controlador?

## Desenho

- **Braços:**
  - `last_value_v2`, igual ao braço `none` de T30 do piloto;
  - `fixed_pi` (destino `mist-ros`);
  - `fixed_jetson` (`fog-jetson`);
  - `fixed_cloud` (`cloud-luffyub`).
- **Blocos:** 4 sementes inéditas, 83101–83104, uma por bloco. Cada bloco tem os 4 braços com a mesma carga e as mesmas requisições, com início alinhado (`align_start_s` = 60).
- **Ordem:** desenho de Williams do `fixed_routes_draft.csv` da Aira, copiado sem alteração para `explicit_order`. Os testes conferem que cada braço aparece uma vez por posição e cada uma das 12 transições ordenadas aparece uma vez.

| Bloco | 1º | 2º | 3º | 4º |
|---|---|---|---|---|
| S83101 | LV | Pi | Jetson | Nuvem |
| S83102 | Pi | Nuvem | LV | Jetson |
| S83103 | Nuvem | Jetson | Pi | LV |
| S83104 | Jetson | LV | Nuvem | Pi |

- **Parâmetros fixos (iguais ao piloto):**
  - aquecimento de 60 s, 300 s medidos e 20 s de resfriamento;
  - 1 req/s periódica, demanda baixa (`agri_ts`, 1.300 pontos, janela de 24) e prazo de 130 ms (`deadlines.e1.json`);
  - telemetria a T = 30 s, `refresh = none` (sem sondas de decisão; os endpoints de sonda do agente ficam ativos só para o monitor de relógio D4);
  - `inflight_weight` = 1;
  - carga `e06b`: Pi `regime_switch` 65 ± 18 pp, Jetson `regime_switch` 45 ± 18 pp, nuvem `triangle` 30 ± 8 pp, com sementes de carga = semente × 100 + índice do nó;
  - Jetson em 5 W, a nuvem emulada no núcleo 7 do LuffyUB com RTT de 80 ms e atraso de telemetria de 40 ms, inventário do piloto.
- **Implementação** (commit d220924 e seguintes; ver R5 da revisão):
  - A política `fixed` é uma subclasse de `last_value_v2`. Ela calcula os mesmos custos, faz os mesmos sorteios de desempate e registra `shadow_node` (a escolha do LV) antes de trocar só o destino.
  - O caminho completo cliente → controlador → worker → resposta fica intacto, com a emulação de RTT, todos os nós, agentes, geradores e slots ativos.
  - Durações por relógio monotônico: `decision_compute_mono_ms`, `dispatch_mono_ms` e `handler_mono_ms` (controlador), `exec_mono_ms` e `worker_mono_ms` (worker), `e2e_mono_ms` (cliente).
- **Traços registrados:** `analysis/fixed-routes/registered/` (`SHA256SUMS`, 16 arquivos). Foram gerados pelo próprio `loadgen.py --emit-trace` com os argumentos da campanha. As quatro sementes produzem traços diferentes nos três nós e não colidem com sementes anteriores (7301, 9001 e a semente de agenda 301 da E0.6b).
- **Matriz:** `configs/testbed/matrix.fixed-routes.json`, sha256 `2291efa9432170c9…`.
- **Smoke:** feito com sementes próprias, 83190 em loopback e 83191 físico, que não entram nos dados. Execuções curtas (20 + 60 + 5 s), 4 braços, todas as verificações ok.

## Medidas e análise registradas (`experiments/fixed_routes/analyze.py`, sha256 `64a01f9e80ee4bd3…`)

- **Unidade de replicação: o bloco (semente).**
  - As requisições são medidas repetidas e **nunca** são tratadas como réplicas.
  - Todo contraste é calculado primeiro dentro de cada bloco. Entre blocos só se reportam os 4 valores, a média com pesos iguais, o mínimo, o máximo e a contagem de sinais.
  - Não há p-valor nem IC sobre requisições.
- **Contraste primário, por bloco:** C = média da e2e do cliente em `last_value_v2` − média em `fixed_pi`, sobre as requisições bem-sucedidas.
  - Ao lado, por braço: o denominador (sucessos e falhas), o p95, as falhas e as violações de prazo (toda falha conta como violação).
  - Se houver falhas diferenciais, os braços não serão ordenados só pela latência.
- **Secundários descritivos:**
  - cada braço − `fixed_pi`, por bloco;
  - o mesmo contraste dentro de cada **regime programado** do Pi (baixo ou alto);
  - a e2e medida pelo relógio monotônico;
  - as proporções de destino e de sombra;
  - o tempo de decisão, de dispatch e de execução;
  - o serviço por nó contra a CPU de referência (D4, no início da execução), em faixas de 10 pp e por regime programado, ao lado do serviço previsto pela fórmula v2 para as mesmas requisições;
  - a comparação casada por requisição entre execuções do bloco: a melhor rota fixa por `req_id`, a distância do LV até ela e a fração de vezes em que o LV escolheu a melhor. O ruído entre execuções não é separável.
- **Regime programado:** o valor do traço registrado no instante t0 + 60 + offset_s ≥ nível do perfil (65% no Pi, 45% no Jetson).

## Verificações de validade e regras de falha

- **Por execução:**
  - IDs reconciliados (requisições = decisões = arrivals registrados);
  - destino correto (100% ao alvo nos braços fixos);
  - traços de carga idênticos aos registrados;
  - nenhuma sonda de decisão;
  - cobertura do relógio D4 (estimativa de offset a até 30 s para toda decisão).
- **Por bloco:** carga e plano idênticos nos 4 braços. **Global:** nenhuma sobreposição de janelas.
- **Bancada:**
  - preflight antes e depois da campanha: Pi `throttled=0x0`, root rw, 0 erros de I/O, ext4 ou subtensão; Jetson em 5 W; LuffyUB sem carga interativa;
  - exclusividade (o outro projeto está suspenso hoje);
  - identidade dos workers verificada pela tag da execução (`verify_workers`);
  - nada é gravado no SD dos nós: a saída dos componentes volta por SSH para o controlador.
- **Relógios:** monitor D4 (`clock_monitor.py`) durante toda a campanha, com cobertura e lacunas reportadas.
- **Falha de infraestrutura** (exceção do executor, worker sem resposta, erro de instrumentação, destino incorreto, conflito de bancada):
  - a execução fica preservada em `_incomplete/`;
  - o bloco é interrompido para diagnóstico;
  - a execução é repetida **uma vez** retomando a mesma campanha, e o desvio é registrado.
- **Falhas reais do serviço** (timeout ou erro do worker em execução válida) **ficam como resultado**.

## Interpretação, decidida antes dos dados (item 6 da proposta)

- Se o Pi fixo vencer nos dois regimes, em todos os blocos, o cenário vira **controle de dominância**: a escolha dinâmica não tem o que ganhar com esta demanda e esta carga. O achado é preservado, e nenhum cenário é alterado para "dar espaço" à política.
- Se o vencedor mudar com o regime, as condições ficam localizadas para uma validação independente futura.
- Se houver instabilidade entre blocos, medir a variabilidade antes de escolher qualquer campanha.

## Desvios

- Nenhum até o registro. Os ajustes 1–3 da revisão (sombra com trabalho idêntico, sombra não contrafactual, comparação casada entre execuções) fazem parte deste registro.
