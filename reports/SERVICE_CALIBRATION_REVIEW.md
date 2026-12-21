# Revisão crítica da auditoria pareada e da proposta de calibração da Aira (22/12/2026)

**Objeto:** branch `freshbind/service-calibration`, commit `d488b2d`.
- `reports/SERVICE_CALIBRATION_PROPOSAL.md`
- `experiments/refresh_pilot/paired_audit.py`
- `analysis/refresh-pilot/paired_audit.json`
- `experiments/service_calibration/fixed_routes_draft.csv`

**Veredito:** a auditoria está correta e reproduz byte a byte. Ela corrige dois pontos do meu relatório do piloto (R2 e R3) e identifica um viés de seleção real (R4). Integrei os quatro arquivos por fast-forward na `freshbind/e04-e1`, sem alterar os dados congelados. A proposta de rotas fixas foi implementada com três ajustes de método, todos registrados antes da coleta (R5).

## R1. Reprodução

- `python3 -I experiments/refresh_pilot/paired_audit.py` em Python 3.14.4 reproduz `analysis/refresh-pilot/paired_audit.json` **byte a byte** (`cmp`).
- O script confere o SHA-256 do pacote sanitizado e as 16 médias publicadas de e2e e regret D4, com tolerância de 10⁻⁸ ms.
- Conferi de forma independente, contra `refresh_summary.json`, os contrastes pareados de reúso − descarte:

| Bloco | Δ regret do modelo (ms) | Δ e2e (ms) |
|---|---:|---:|
| T30-d0 | −8,10 | +1,41 |
| T30-d20 | −8,19 | +1,17 |
| T5-d0 | −1,37 | −2,39 |
| T5-d20 | −1,68 | −0,65 |

  O calendário de 74 sondas é o mesmo nos dois braços. A tabela de rotas que mudaram entre d0 e d20 também confere.

## R2. Errata do meu relatório: reprodutibilidade das rotas

- O `REFRESH_PILOT_RESULTS.md` afirmava que "os braços d0 e d20 de um mesmo T tomaram exatamente o mesmo conjunto de destinos". Isso só vale para `none`, nos dois T, e para P4-reúsa em T30.
- Por ID de requisição, os destinos diferem em: `age` 15 (T30) e 7 (T5), P4-descarta 1 (T30) e 27 (T5), P4-reúsa 15 (T5).
- O erro veio de generalizar a partir de proporções de destino iguais, sem comparar ID a ID.
- O pareamento registrado (mesma carga e mesmo calendário P4) **não** é afetado.
- A errata foi acrescentada ao relatório do piloto.

## R3. Errata: os 48 e 111 ms da minha decomposição

- A Aira tem razão de que são outra conta. `latency_breakdown.py` ancora c(u) na mediana observada abaixo de 50% de CPU e aplica só a **razão** c(u)/c(u₀). Isso mede a inclinação da curva, não o custo que a política usa.
- A fórmula operacional absoluta, pontos × µs/ponto × c_v2(u) / 1000, dá no Pi:

| CPU do Pi | Modelo absoluto | Observado |
|---:|---:|---:|
| 44,8% | 29,6 ms | 19,7 ms |
| 80,7% | 84,7 ms | 21,6 ms |

  O modelo, portanto, **superestima já em carga moderada (+50%)**, e não só perto da saturação. O rótulo da minha tabela ("Execução pelo modelo c(u)") era ambíguo e foi corrigido na errata.
- A falta de correção D4 na decomposição não teve efeito: com e sem D4, a faixa de 80% do Pi tem n = 392 e 21,6 ms.

## R4. Viés de seleção do Pi em alta carga: confirmado, e o que ele cobre

- Em 2.775 decisões com a CPU de referência do Pi entre 80 e 90%, o Pi só foi escolhido (392 vezes) quando a política ainda via a leitura antiga, de 44–47%. Isso confere com a auditoria.
- Verificações independentes minhas, com código próprio sobre o pacote:
  - As 392 escolhas caem de 0 a 29 s depois da troca para o regime alto (mediana de 5,7 s).
  - A CPU de referência **durante a execução** teve mediana de 80,8%. O Pi executou de fato sob carga alta, e não depois de a carga cair.
  - A execução **não** varia com o tempo decorrido desde a troca: 22,0 ms de 0 a 5 s, 21,3, 21,0, 20,7 e 22,1 ms nas faixas seguintes, e 22,9 ms de 25 a 30 s.
  - Os regimes do traço `regime_switch` são curtos: duração média de 15,2 s no piloto, com máximo de 52 s. A janela observada, portanto, cobre a maior parte do tempo em regime alto.
- **Leitura:** a observação de um serviço barato sob CPU alta é direta e não parece vir de um transitório. Mesmo assim, não foi aleatorizada: os momentos são escolhidos pela política e se concentram no início dos regimes. A Aira está certa de que nenhuma comparação de rotas do piloto estima o custo do Pi nas outras 2.383 decisões. O diagnóstico de rotas fixas resolve isso por desenho.

## R5. Revisão da proposta de rotas fixas e ajustes de implementação

- **Aceito sem mudança:**
  - 4 sementes (83101–83104) com 4 braços cada;
  - a ordem de Williams do CSV: cada braço uma vez por posição, e cada uma das 12 transições ordenadas uma vez, conferido em teste;
  - T = 30 s, sem sondas de decisão, 1 req/s, 1.300 pontos, prazo de 130 ms;
  - os perfis de carga do piloto;
  - o caminho completo, com emulação de 80 ms da nuvem;
  - o contraste primário por semente (LV − Pi fixo) sem tratar requisições como réplicas.
- **Ajuste 1, sombra com trabalho idêntico:**
  - O braço fixo é uma subclasse de `last_value_v2`. Ele calcula os mesmos custos, consome os mesmos sorteios de desempate e registra a escolha do LV (`shadow_node`) antes de trocar **só** o destino.
  - O braço LV registra a própria escolha como sombra. Com isso, o trabalho dentro da trava de decisão é igual nos quatro braços. O tempo de decisão é medido com relógio monotônico (`decision_compute_mono_ms`).
- **Ajuste 2, a sombra não é contrafactual:**
  - A rota fixa altera a CPU medida no nó, porque o próprio serviço conta, e isso altera a telemetria que a sombra lê.
  - No smoke em loopback, a sombra dos braços fixos divergiu do braço LV (39/0 contra 30/9). No smoke físico ficou próxima (14/21/24 contra 14/20/25).
  - A sombra será reportada só como descrição, nunca como "o que o LV teria feito".
- **Ajuste 3, comparação casada por requisição entre execuções (descritiva):**
  - Dentro de um bloco, as quatro execuções têm as mesmas requisições, os mesmos tempos programados e a mesma carga alinhada.
  - Para cada `req_id`, as três rotas fixas dão a latência observada nos três destinos, em execuções diferentes. Daí saem a melhor rota fixa por requisição e a distância do LV até ela.
  - O ruído entre execuções não é separável com uma execução por braço. Por isso esses números são descritivos e o contraste primário continua sendo o da Aira.
- **Definições registradas:**
  - "Regime programado" = valor do traço registrado no instante programado da requisição (t0 + aquecimento + offset) ≥ nível do perfil.
  - O serviço é cruzado com a CPU de referência corrigida por D4 no início da execução.
- **Observação sem ajuste:**
  - Pelas sementes, sem nenhuma calibração, o pico do Pi no regime alto vai de 76 a 90%, e a fração da janela acima do nível vai de 30 a 74%. Nenhum cenário foi alterado por causa disso.
  - A geração detectou um erro **meu** no script de registro (nível passado em % em vez de fração). Foi corrigido antes de registrar, e os traços agora vêm do próprio `loadgen.py --emit-trace`, a mesma chamada da campanha.
- **Expectativa declarada antes dos dados:** pelo piloto, o Pi fixo deve dominar nos dois regimes, e o diagnóstico tende a virar um controle de dominância, como prevê o item 6 da proposta. Se isso acontecer, é um resultado a preservar, e não um motivo para mudar o cenário.

## R6. Pequenas divergências de implementação, sem efeito numérico

- O `clock_corrector` da Aira usa o tempo sem correção quando não há estimativa de offset a até 30 s. A análise registrada conta esses casos como sem cobertura e reprova a verificação. No piloto não houve nenhum caso, então os resultados coincidem.
- A Aira usa a CPU de referência no início da decisão. Na análise das rotas fixas uso o início da execução, que é a escolha certa para descrever o serviço. Para o custo que a política enfrenta, o início da decisão é o certo. A diferença é ≤ 1 amostra de 250 ms.
