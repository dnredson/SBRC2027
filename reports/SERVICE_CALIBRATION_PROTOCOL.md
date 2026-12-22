> **Substituído em 22/12/2026** pelo protocolo definitivo `experiments/service_calibration/PROTOCOL.md`, registrado antes da coleta. Este rascunho fica preservado como histórico.

# Protocolo proposto: calibração física dos modelos de serviço (rascunho para discussão, 22/12/2026)

**Situação:** proposta. **Não autorizada e não executada.** Parte da seção "Calibração" de `SERVICE_CALIBRATION_PROPOSAL.md` (Aira) e da revisão em `SERVICE_CALIBRATION_REVIEW.md`. Os números finais de sessões e níveis dependem do resultado do diagnóstico de rotas fixas.

## Pergunta e entregáveis

1. Quanto tempo cada nó leva para atender uma requisição, em função do que a política consegue observar **antes** da decisão (último valor de CPU, idade, requisições em voo), da demanda e do mecanismo de carga?
2. A CPU acrescenta informação além de uma constante por nó e demanda?
3. **Entregáveis:**
   - curvas ŝₙ(demanda, sinal) congeladas e versionadas, com domínio de validade explícito;
   - erros fora da amostra;
   - a decisão de qual modelo de serviço usar no experimento freshness × fidelidade (`FRESHNESS_FIDELITY_DESIGN.md`).

## Fatores

| Fator | Níveis | Observações |
|---|---|---|
| Nó | Pi, Jetson (5 W), nuvem emulada (núcleo 7) | Um nó por vez. Os outros ficam ociosos, mas com agentes ativos. |
| Ciclo de trabalho dos burners (nominal) | 0, 25, 50, 75, 90, 100% | Degraus estacionários, sem troca de regime. 100% limitado a 60 s por degrau. |
| Mecanismo de carga | **M1** original: um burner preso por núcleo, ciclo em fatias de 50 ms, worker sem afinidade. **M2** contenção controlada: worker e filhos do pool presos a um núcleo carregado (`taskset`, afinidade dos processos filhos verificada por `/proc/<pid>/status`), com o mesmo número de slots dentro do contraste. | Responde se CPU% prevê latência quando a carga disputa de fato com o serviço. Qualquer mudança de slots ou afinidade fica registrada. |
| Demanda | 1.300 pontos (primária). 8.000 pontos (secundária) só se o prazo e a fila permitirem a 1 req/s. | `agri_ts`, janela de 24 |
| Sessão | ≥ 3 sessões em horários ou dias diferentes, cada uma com semente própria | A sessão é a unidade de validação |

- **Taxa:** 1 req/s periódica, com rota fixa por nó, pelo caminho completo (cliente → controlador → worker, com emulação de RTT).
- **Capacidade e fila:** uma **fase separada**, registrada antes, com rampa de taxa e critério de parada por p95 > 2× a mediana em repouso ou por violação de prazo. Ela só acontece depois desta calibração e nunca é misturada com ela.

## Por degrau

- 30 s de estabilização (descartados) e 120 s de medição, cerca de 120 requisições.
- A ordem dos (ciclo × mecanismo) é aleatorizada por sessão, com semente registrada.
- Por nó e sessão: 6 níveis × 2 mecanismos × 150 s ≈ 30 min. Com 3 nós e 3 sessões, ≈ 4,5 h de coleta, fora o preflight.

## Medições (instrumentação a acrescentar antes do registro)

| Componente | Fonte |
|---|---|
| Rede ida e volta | `dispatch_mono_ms` − `worker_mono_ms` (o controlador menos o tempo de residência no worker), com relógios monotônicos locais e sem depender de sincronização |
| Fila no worker | `t_exec_start` − `t_worker_recv`. A versão monotônica fica a acrescentar. |
| Serviço | `exec_mono_ms` (já implementado) e **tempo de CPU do processo** (`time.process_time()` no filho do pool, a acrescentar) |
| Processamento no controlador | `decision_compute_mono_ms` e `handler_mono_ms` − `dispatch_mono_ms` |
| Contexto | CPU por núcleo a 4 Hz (a acrescentar ao `truth.py`; hoje só a CPU total), frequência, temperatura, `throttled` e concorrência (`inflight_at_arrival`) |
| Sinal disponível à política | Último valor de telemetria, idade e em voo no instante da decisão, conforme o controlador registra |

As variáveis ficam separadas: ciclo programado, utilização total observada, carga do núcleo do worker e tempo de CPU do processo. A explicação por escalonamento justo do Linux continua sendo **hipótese** até M1 × M2.

## Segurança da bancada (interrupção imediata)

- `throttled` ≠ 0x0 no Pi;
- erro de I/O, de ext4 ou de subtensão no kernel;
- temperatura do Pi > 75 °C;
- perda de controle por SSH, ou um worker que não responde por 30 s.

Em qualquer desses casos o degrau é interrompido, preservado e registrado. Nenhuma intervenção destrutiva é feita no armazenamento. A saturação a 100% fica limitada a 60 s por degrau.

## Modelos candidatos (definidos antes dos dados)

1. **Constante:** ŝ = mediana por nó × demanda.
2. **v2 histórico:** ŝ = pontos × µs/ponto × c_v2(u)/1000, com os coeficientes atuais.
3. **Empírico simples por nó:** ŝ = a + b·max(0, u − u₀), linear por partes com um joelho. O u₀ é escolhido por validação **dentro do treino**.
4. **Empírico com em voo** (só se a fase de fila for autorizada): 3 + termo de requisições em voo.

**Entradas permitidas:** só sinais disponíveis antes da decisão. A CPU de referência (truth) entra apenas como diagnóstico, nunca como preditor.

## Validação

- **Teste:** sessões inteiras, com deixar-uma-sessão-fora, e níveis de carga inteiros, com deixar-um-nível-fora, para medir a extrapolação. Nenhum parâmetro é escolhido no teste.
- **Métricas:**
  - erro absoluto médio e mediano do serviço;
  - viés por nível e por regime;
  - **ordenação dos destinos** nos blocos de rota fixa do diagnóstico (dados externos): fração de requisições em que o modelo ordena corretamente os três destinos observados, ponderada pela diferença de latência.
- **Regra de parcimônia:** se o modelo 3 não superar o 1 em erro **e** em ordenação, fora da amostra e em todas as sessões, registra-se que **a CPU não acrescenta informação** nesta bancada e mecanismo. Esse resultado é preservado e muda o desenho seguinte: o problema de ligação sensível à carga perde o objeto, a menos que M2 mostre o contrário.

## Reaplicação a dados antigos (análise de sensibilidade, nunca evidência nova)

- O replay da Aira, a utilidade decisional da E0.6b e o regret do piloto serão recalculados com o ŝ congelado, em análise versionada, indicando os domínios sem cobertura (por exemplo, u > 90% no Pi).
- Os resultados P1 e P2 da E0.6b e o resultado do piloto ficam preservados como estão.
- Nenhum replay recupera a latência física de uma rota que não recebeu a requisição.

## O que fica fora

E1–E4, a campanha adaptativa, LLM e a fase de fila e capacidade (que precisa de registro próprio).
