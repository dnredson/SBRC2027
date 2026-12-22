# Rotas fixas com demanda média • diagnóstico de desenvolvimento

Protocolo de 22/12/2026, preparado antes da coleta. O único experimento previsto aqui é a triagem de demanda média. Esta versão registra a análise e as entradas. Ainda faltam as verificações físicas, o smoke e a coleta no LuffyUB. Nenhuma medida sintética dos testes integra a análise.

## Pergunta e escopo

Com a classe [medium](../../freshbind/testbed/apps.py) já definida para agri_ts, qual é a economia de latência disponível para uma escolha por requisição em comparação com a melhor rota fixa de cada bloco? O vencedor médio muda entre regimes de carga programada no Pi?

O diagnóstico anterior de 1.300 pontos continua como controle de dominância. Em medium mudam os pontos e a janela. Uma diferença entre campanhas não identifica o efeito isolado do número de pontos. Não extrapolar o service-v1 nem atribuir a uma política o ganho calculado a posteriori. A escolha dinâmica registrada em sombra pelo braço fixo é somente instrumentação.

## Matriz antes dos dados

- [Matriz](../../configs/testbed/matrix.medium-routes.json) de 18 execuções. Seis blocos com sementes 85101–85106. Em cada um, as três rotas fixas recebem o mesmo plano. Cada uma das seis permutações aparece uma vez, em ordem embaralhada com a semente 22122026. Cada rota ocupa cada posição duas vezes.
- [Smoke](../../configs/testbed/matrix.medium-routes-smoke.json) separado, semente 85190, três rotas com 20 s de aquecimento, 60 s medidos e 5 s finais. Fica fora do diagnóstico.
- 5.100 pontos, janela 48, prazo de 500 ms, chegadas periódicas de 1 req/s. Na campanha principal são 60 s de aquecimento, 300 s medidos e 20 s finais. O gerador agenda de 1 a 299 s. São 299 pedidos por braço, 1.794 trios planejados e 5.382 pedidos principais. Tempo nominal de 1 h 54 min, acrescido de alinhamento, verificação e smoke.
- Reutilizar o inventário local das rotas fixas na ordem mist-ros, fog-jetson, cloud-luffyub. Pi 4, Jetson Nano a 5 W, nuvem emulada no núcleo 7 com RTT de 80 ms e atraso de telemetria de 40 ms. T = 30 s, nenhuma sonda de decisão. Mesmos slots e serviços ativos do diagnóstico anterior.
- M1, gerador e06b em todos os nós. Regime alternado no Pi e no Jetson com parâmetros (65, 18) e (45, 18). Triangular na nuvem com (30, 8). Verificar a aplicação dos geradores e os traços de verdade na coleta. Os hashes dos comandos reproduzidos conferem o plano, sem provar que o SO executou a carga.

| Semente | 1ª rota | 2ª rota | 3ª rota |
|---|---|---|---|
| 85101 | Jetson | Nuvem | Pi |
| 85102 | Pi | Nuvem | Jetson |
| 85103 | Jetson | Pi | Nuvem |
| 85104 | Nuvem | Jetson | Pi |
| 85105 | Pi | Jetson | Nuvem |
| 85106 | Nuvem | Pi | Jetson |

## Antes de ligar os geradores

Na raiz do clone experimental, executar as verificações offline. O screen usa campaign.execute em modo dry com inventário de teste e chama somente os geradores locais com --emit-trace. Os arquivos expected.json registram impressões digitais SHA-256 de JSON canônico, incluindo as sementes do conteúdo de cada tarefa. A execução normal do campaign.py não verifica automaticamente esses valores.

```bash
python3 -m unittest -v experiments.medium_routes.test_screen
python3 experiments/medium_routes/screen.py --smoke
python3 experiments/medium_routes/screen.py
python3 experiments/medium_routes/audit_previous.py
```

No LuffyUB, conferir SHA do código, versões implantadas, inventário, CPU disponível, workers, rede, espaço, exclusividade e monitoramento D4 como no [protocolo anterior](../fixed_routes/PROTOCOL.md). Usar diretórios novos separados para smoke e campanha. Guardar os logs no controlador. Conferir se outras tarefas ocupam a bancada antes de chamar campaign.py, pois ele faz limpeza de processos do testbed. Preservar sessões alheias. Confirmar localmente o inventário e as variáveis abaixo antes da execução física.

O runner pode continuar após uma exceção. Usar o supervisor local para interromper em caso de erro, perda de controle ou sinal de segurança e verificar cada processo. Reutilizar os limites da [calibração](../service_calibration/PROTOCOL.md), inclusive throttling, temperatura do Pi acima de 75 °C, subtensão, erros de disco e perda de controle. O modo e06b não possui todas as proteções internas do gerador step. Não confiar em uma execução sem supervisão. Não alterar o governador de frequência.

```bash
# Exemplos para o supervisor local. Definir INVENTORY e OUT no LuffyUB.
python3 freshbind/testbed/campaign.py --inventory "${INVENTORY:?}" \
  --matrix configs/testbed/matrix.medium-routes-smoke.json --out "${OUT:?}/smoke"
python3 experiments/medium_routes/screen.py --smoke --campaign "${OUT:?}/smoke" \
  > "${OUT:?}/smoke-summary.json"
```

Iniciar a matriz principal somente após verificar o smoke. Exigir três execuções completas, sem falhas de serviço, sem sobreposição de pedidos, com destinos corretos, instrumentação e controles de segurança válidos. Um prazo perdido com resposta válida deve ser relatado. Se o smoke indicar fila ou sobreposição, documentar e revisar o desenho antes de iniciar. Não reduzir a demanda nem a taxa para obter um resultado desejado.

```bash
python3 freshbind/testbed/campaign.py --inventory "${INVENTORY:?}" \
  --matrix configs/testbed/matrix.medium-routes.json --out "${OUT:?}/campaign"
python3 experiments/medium_routes/screen.py --campaign "${OUT:?}/campaign" \
  > "${OUT:?}/medium-summary.json"
```

Usar os manifestos originais localmente antes da sanitização. Na publicação incluir um manifesto do pacote sanitizado e validar sua reprodução em separado. Não publicar inventário, endereços privados, chaves ou caminhos pessoais. Preservar os brutos e os registros históricos. Nenhuma reexecução automática após falha de segurança. Preservar e relatar tentativas interrompidas. Uma falha real de serviço não pode ser descartada nem substituída.

## Medida e interpretação

A unidade de análise é o bloco. Para cada ID parear fase, offset programado, demanda, tarefa, parâmetros completos e prazo nas três rotas. A métrica primária é a latência de cliente em relógio monotônico. A análise usa apenas as trincas completas com sucesso para a comparação pareada. Falhas e prazos são relatados sobre todos os pedidos de cada braço. Se houver falha, não publicar o agregado principal como se a campanha estivesse completa. Violações incluem todas as falhas e as respostas acima de 500 ms. Uma decisão ou linha de log ausente impede certificar o bloco e exige investigação separada, sem apagar o caso.

Para cada bloco b, L(i,n) é a latência do pedido i na execução fixa de n. A economia retrospectiva é

    G_b = min_n média_i L(i,n) − média_i min_n L(i,n).

A referência fixa é a melhor média do bloco, escolhida a posteriori. A segunda parcela também usa o futuro e pode beneficiar-se de ruído entre execuções. Reportar os seis G_b e a média de pesos iguais. G não é uma estimativa causal do efeito do frescor. A seleção real tem custos e também pode alterar as filas. Não usar os 5.382 pedidos como réplicas independentes.

Por braço, relatar média, p95 entre sucessos, falhas, violações, serviço, espera entre recepção e início da execução e sobreposições do cliente. A espera inclui inicialização e fila. Por bloco relatar vitórias estritas por ID e empates. Repetir a comparação pareada separando, pelo plano, carga do Pi abaixo de 65% e a partir de 65% em t0 + aquecimento + offset. Não condicionar o regime à CPU observada após escolher o nó.

**Critério de triagem exploratório proposto nesta versão.** Mostrar separadamente a frequência de vitórias e o ganho em ms. Usar como referência prática por bloco max(3 ms, 5% da média da melhor rota fixa). Recomendar estudar uma nova calibração se, em pelo menos quatro dos seis blocos, G atingir a referência e houver a mesma mudança de vencedor médio estrito entre baixo e alto, com o mesmo par ordenado de destinos. Exigir também ausência de falha e de sobreposição para essa leitura de baixa concorrência. Explicitar blocos sem vencedor único ou sem ambos os regimes. Se os critérios não forem atingidos, relatar dominância ou heterogeneidade, sem ajustar cenários. A regra é uma decisão de planejamento, não um teste estatístico. Não substitui a regra de cenários do estudo fatorial nem autoriza outras campanhas.

## Nota sobre a rastreabilidade da campanha anterior

O [auditor](audit_previous.py) lê apenas o pacote de rotas fixas de baixa demanda e seus registros. A semente textual de make_trace incorpora a duração. O registrador chamou a função com 300, enquanto o parser do gerador converteu a duração em 300.0. Verificação em 16 execuções resultou em 4.784 sementes internas das tarefas diferentes das registradas. Os outros campos conferiram. As 4.784 tarefas são reproduzidas com 300.0 e os quatro braços de cada bloco concordam nos 1.196 IDs pareados. Resta preservado o contraste por bloco. Registrar o desvio de fidelidade do plano original sem substituir os arquivos.

O novo analisador usa o parser de verdade do gerador e verifica o plano completo contra os logs. Para a campanha nova, não usar o register_traces.py antigo como fonte de sementes das tarefas.

Preparação com auxílio de IA. Esta triagem deixa fora a calibração de 5.100 pontos, a demanda de 8.000, rampas, ensaio fatorial, E1–E4 e LLM.
