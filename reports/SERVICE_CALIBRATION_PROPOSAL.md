# Quando uma leitura mais fiel leva a uma decisão pior?

Auditoria exploratória do piloto de 21/12/2026 e proposta para a bancada. Base `a67a9fc`. O desenho abaixo é um rascunho. Nenhuma nova execução física ou alteração nos dados congelados integra esta análise.

## O que as medições permitem afirmar

Com 1 requisição/s e 1.300 pontos, a fórmula de serviço superestima o tempo de execução observado em alta utilização nos dois nós de borda quando recebe a CPU de referência. O efeito sobre a escolha depende também da leitura que a política recebeu. O piloto observou somente um destino por requisição. Não conhecemos o tempo que os outros dois levariam para concluir a mesma requisição.

A análise usa os [dados brutos](../data/refresh-pilot/freshbind-refresh-pilot-raw.tar.gz) e confere as 16 médias de latência e as 16 médias de regret corrigidas com D4 contra o [sumário publicado](../analysis/refresh-pilot/refresh_summary.json). Os 4.784 registros são medidas repetidas de uma única semente. Os contrastes a seguir são descritivos e pós-hoc.

### Um caso em que dois erros se compensam

Em 2.775 decisões a última amostra de referência do Pi antes do início da decisão estava entre 80% e 90% de CPU. A tabela agrupa as requisições pelo destino efetivamente escolhido. A última coluna mede a resposta do destino escolhido, incluindo espera pela sonda quando houve. As colunas de custo estimado sempre se referem ao Pi, incluindo RTT nominal.

| Destino | Pedidos | CPU do Pi vista pela política, mín.–máx. | Custo do Pi no controlador | Custo do Pi com CPU de referência | Latência real do destino |
|---|---:|---:|---:|---:|---:|
| Pi | 392 | 43,88–46,53% | 32,28 ms | 87,38 ms | 34,58 ms |
| Jetson | 744 | 79,59–81,63% | 87,54 ms | 87,58 ms | 75,52 ms |
| Nuvem emulada | 1.639 | 79,59–81,63% | 87,51 ms | 87,57 ms | 86,32 ms |

Neste recorte, a leitura baixa levou a um custo estimado próximo do observado no Pi. A política deixou de escolher o Pi sempre que recebeu a leitura alta. Essa separação impede estimar por simples comparação das rotas quanto o Pi teria custado nos outros 2.383 casos. A diferença pode envolver transições de carga, decisão de sondar, tempo da sonda e seleção das requisições. A hipótese de que informação defasada compensou a curva incorreta é testável. Recomendar monitoramento mais lento seria prematuro.

### Comparação de serviço sem a rede

Para cada requisição atendida, calculamos três médias usando os mesmos casos em cada linha. A primeira usa o relógio do próprio worker. A segunda retira o RTT nominal do custo registrado no snapshot do destino selecionado. A terceira recalcula o serviço com a amostra de CPU independente mais recente, alinhada por D4 ao início da decisão. A amostra de 4 Hz é uma referência discreta e pode anteceder o despacho e a execução.

| Nó e CPU média de referência | n | Execução medida | Serviço no snapshot | Serviço segundo v2 com CPU de referência |
|---|---:|---:|---:|---:|
| Pi, 44,79% | 1.588 | 19,67 ms | 29,60 ms | 29,55 ms |
| Pi, 80,73% | 392 | 21,62 ms | 29,58 ms | 84,68 ms |
| Jetson, 60,58% | 129 | 72,37 ms | 71,34 ms | 128,98 ms |

Os 48 e 111 ms da [decomposição anterior](../experiments/refresh_pilot/latency_breakdown.py) descrevem outra conta. Ela ancora a curva na mediana do serviço abaixo de 50% e usa a média da CPU por faixa, sem correção D4 nessa decomposição. Aqui aplicamos a fórmula operacional a cada amostra antes de fazer a média, com os coeficientes de cada execução. Serviço em ms = pontos × microssegundos por ponto × c_v2(CPU) / 1.000. Os 84,68 ms são uma reavaliação com a CPU de referência. O controlador usou 29,58 ms de serviço nessas 392 decisões.

### Mesmo calendário de sondas

Diferenças de médias entre P4-reúsa e P4-descarta, em ms. Um valor negativo indica redução. Em cada par houve 299 requisições com IDs, tarefas, parâmetros, prazos e tempos programados iguais, e 74 ocasiões de sondagem nos mesmos índices. As execuções ocorreram em horários distintos. Os dois atrasos são níveis experimentais diferentes.

| Telemetria | Atraso extra | Δ regret v2 | Δ latência do cliente |
|---|---:|---:|---:|
| 30 s | 0 ms | −8,10 | +1,41 |
| 30 s | 20 ms | −8,19 | +1,17 |
| 5 s | 0 ms | −1,37 | −2,39 |
| 5 s | 20 ms | −1,68 | −0,65 |

Em T30 sem atraso extra, 53 requisições que no descarte foram ao Pi passaram ao Jetson (34) ou à nuvem (19) no reúso. Outras 36 mudaram na direção inversa. No JSON, cada contribuição é a soma das diferenças de latência daquele par de destinos dividida por 299. As contribuições somam a diferença total, sem identificar efeitos causais de rota.

Correção de escopo para a reprodutibilidade descrita no [relatório](REFRESH_PILOT_RESULTS.md). Conferindo os IDs entre d0 e d20, a quantidade de destinos diferentes foi a seguinte.

| T | Sem sonda | Por idade | P4-descarta | P4-reúsa |
|---|---:|---:|---:|---:|
| 30 s | 0 | 15 | 1 | 0 |
| 5 s | 0 | 7 | 27 | 15 |

O exemplo de `none` está correto. A identidade das rotas não se estende a todos os braços. O protocolo exige pareamento da carga e do calendário P4. A variação de destinos entre atrasos não invalida essa verificação.

## Próxima medição proposta, com rotas fixas

**Pergunta.** Na mesma carga do piloto, o sistema ganha algo ao escolher um nó por requisição em comparação com enviar tudo ao Pi? O teste também mede o Jetson e a nuvem emulada sem o filtro de seleção do controlador.

1. Usar a [ordem proposta](../experiments/service_calibration/fixed_routes_draft.csv). Quatro sementes candidatas, quatro políticas em cada bloco, 16 execuções. Cada política aparece uma vez por posição e cada transição ordenada entre políticas distintas ocorre uma vez dentro dos blocos. A ordem usa o desenho de Williams com permutação de rótulos e linhas pela semente 21122026. Os 6.080 s nominais equivalem a 1 h 41 min 20 s, fora inicialização, testes e pausas. O CSV é uma especificação para revisão.
2. Implementar o destino fixo **somente na seleção do nó**. Preservar o caminho completo cliente, controlador, worker e resposta, incluindo emulação de RTT de 80 ms da nuvem. Manter todos os nós, geradores, slots e agentes ativos. Manter Jetson em 5 W, telemetria a 30 s, sem sondas de decisão, 1 req/s, tarefa agri_ts, 1.300 pontos, janela 24, prazo 130 ms. Comparador dinâmico original last_value_v2 sem sonda. Registrar sua escolha também em modo sombra nos braços fixos, sem despacho extra, separando o tempo de instrumentação.
3. Reproduzir o [protocolo original](../experiments/refresh_pilot/PILOT_PROTOCOL.md) para os perfis, com Pi em regime_switch 65 ± 18 pp, Jetson em regime_switch 45 ± 18 pp e nuvem em triangle 30 ± 8 pp. Regerar traços por dispositivo e semente. Conferir que as sementes são inéditas e que mudam os traços. Exigir os mesmos hashes de carga e plano entre os quatro braços de cada bloco. Registrar a matriz executável, hashes, versão de código e regras de falha antes da coleta. Separar o smoke com uma semente própria.
4. Usar os controles de identidade de worker, exclusividade, temperatura, alimentação e integridade do SD. Executar com dados no controlador, sem escrever no SD. Registrar relógios conforme D4, cobertura e lacunas. Medir durações locais por relógio monotônico quando possível. Reconciliar todos os IDs, registrar falhas, prazos perdidos e sobreposição. Preservar execuções interrompidas. Erro de instrumentação, destino incorreto ou conflito de bancada interrompe o bloco para diagnóstico. Falhas reais do serviço permanecem como resultados.
5. Contraste prioritário em cada semente = média ponta a ponta com last_value_v2 menos média com Pi fixo. Informar também médias de cada braço, p95, taxa de falha, violações de prazo e diferença por regime de carga **programado**. Identificar o denominador das latências entre sucessos e contar toda falha como violação. Se houver falhas diferenciais, evitar classificar políticas só pela latência. Exibir os quatro contrastes por bloco e a média com pesos iguais. Quatro blocos servem ao diagnóstico. Não usar os pedidos como réplicas independentes.
6. Se a mesma rota vencer em todos os regimes, manter esse cenário como controle de dominância. Se houver mudança de vencedor, localizar condições para uma validação independente. Se o resultado variar de forma instável, medir a variabilidade antes de escolher a campanha. Em todos os casos, preservar o achado de baixa demanda e justificar qualquer novo cenário pela aplicação.

## Calibração e teste da hipótese

- Medir serviço com destino forçado nos três nós. Começar em 1.300 pontos, degraus nominais de 0, 25, 50, 75, 90 e 100% do ciclo de trabalho dos geradores. Contrastar o regime original com contenção controlada no mesmo núcleo, verificando a afinidade dos processos filhos do pool. Manter o número de slots e a afinidade comparáveis dentro de cada contraste e identificar qualquer alteração. Distinguir ciclo programado, utilização total observada, carga do núcleo e tempo de CPU do processo. Limitar a duração de saturação e interromper diante de throttling, erros de I/O ou perda de controle.
- Separar fila, serviço, rede, processamento no controlador e espera por sonda. Registrar tempo de CPU e tempo decorrido do worker, frequência, temperatura e concorrência. A explicação por escalonamento continua uma hipótese. Repetir em sessões e sementes distintas. Antes de aumentar a taxa, medir a capacidade e registrar uma fase própria para fila e concorrência.
- Comparar uma constante por nó e demanda, a curva v2 histórica e uma curva empírica simples por nó. Usar somente sinais disponíveis antes da decisão na política. Reservar sessões e níveis de carga inteiros para teste. Avaliar erro absoluto, viés por regime e ordenação dos destinos nos blocos de rota fixa. Se a CPU não acrescentar informação frente à constante, preservar esse resultado. Não selecionar parâmetros no teste.
- Para o próximo piloto independente, cruzar fórmula v2 e modelo validado com descarte e reúso, mantendo o calendário de sondas. Usar a diferença entre os efeitos do reúso sob os dois modelos como contraste de interação. Medir a latência do cliente e os prazos. Incluir melhor rota fixa escolhida no desenvolvimento e monitoramento periódico com orçamento de bytes no fio comparável, registrando também a taxa de mensagens. Definir margem prática e número de blocos com a variabilidade do diagnóstico antes de coletar.
- Reaplicar curvas nos traços antigos apenas como análise de sensibilidade versionada, com indicação dos domínios sem cobertura. Uma mudança de rota pode alterar filas e carga. Nenhum replay recupera a latência física de uma rota que não recebeu a requisição. Preservar P1 e P2 da E0.6b e o resultado do piloto. E1–E4, adaptação e LLM ficam fora deste diagnóstico.

## Reprodução

Na raiz do repositório, com Python 3.9 ou superior e biblioteca padrão, executar `python3 experiments/refresh_pilot/paired_audit.py > /tmp/paired_audit.json` e comparar com `cmp /tmp/paired_audit.json analysis/refresh-pilot/paired_audit.json`. O [script](../experiments/refresh_pilot/paired_audit.py) valida o SHA-256 do pacote sanitizado e falha se alguma média publicada não for reproduzida com tolerância de 10⁻⁸ ms. A [saída](../analysis/refresh-pilot/paired_audit.json) contém as faixas completas e a decomposição por rota.

Auditoria e desenho preparados com auxílio de IA após a leitura dos resultados. A atribuição de causa e o protocolo futuro exigem revisão dos autores.
