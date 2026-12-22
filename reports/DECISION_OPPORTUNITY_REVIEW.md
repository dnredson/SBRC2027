# Quanto a escolha dinâmica pode economizar?

Revisão exploratória após a calibração de 22/12/2026. Base `a5736f4`. A análise abaixo não altera o protocolo, os resultados registrados ou a elegibilidade de qualquer cenário. Não houve execução na bancada nem ajuste de modelos.

## Resultado principal para os autores

Na demanda baixa, o Pi obteve a menor latência de cliente em todos os 1.196 conjuntos de requisições pareadas entre as três rotas fixas. A calibração melhora a previsão do serviço de borda, mas a rota fixa já esgota a oportunidade de redução de latência nessa tabela. O resultado é restrito a esta configuração de hardware, rede, carga e aplicação.

Fizemos uma segunda comparação, pós-hoc, para entender a regra que exige variação do melhor destino. Consideramos apenas Jetson e nuvem, simulando a restrição de elegibilidade do Pi. Não houve indisponibilidade física. O Pi continua no resultado principal. Esta comparação usa os mesmos dados e não pode selecionar uma hipótese confirmatória sem validação independente.

| Bloco | Jetson fixo (ms) | Nuvem fixa (ms) | Vitórias da nuvem | Menor tempo por ID (ms) | Economia sobre Jetson (ms) |
|---|---:|---:|---:|---:|---:|
| S83101 | 73,07 | 83,45 | 39/299 | 72,46 | 0,61 |
| S83102 | 77,20 | 83,48 | 75/299 | 75,99 | 1,21 |
| S83103 | 75,64 | 83,01 | 72/299 | 74,46 | 1,18 |
| S83104 | 74,71 | 83,41 | 58/299 | 73,84 | 0,88 |
| Média com pesos iguais | 75,16 | 83,34 | 244/1.196 no total | 74,19 | 0,97 |

Em cada bloco, o Jetson foi a melhor rota fixa elegível nesse recorte. A nuvem venceu em 20,4% dos pedidos, com vantagem de pelo menos 3 ms em 156/1.196 (13,0%). Houve 243 mudanças de vencedor em 1.192 pares consecutivos dentro dos blocos. A fração do tempo em que uma rota vence e a taxa de mudança de vencedor são grandezas distintas. Nenhuma delas mede diretamente o ganho em milissegundos. Os 20,4% observados também não equivalem ao critério de 20% **previsto** pelo modelo no desenho proposto.

As médias estimadas de economia foram 0,970 ms pelo relógio do cliente, 0,970 ms pelo relógio monotônico do cliente e 0,964 ms pelo intervalo monotônico de despacho do controlador. Cada estimativa escolhe retrospectivamente a menor latência na respectiva métrica. As três leituras utilizam os mesmos pedidos.

## O que o cálculo representa

Para um bloco, seja L(i,n) a latência da requisição i na execução fixa do nó n. Calculamos

    G = min_n média_i L(i,n) − média_i min_n L(i,n).

O primeiro termo usa uma rota única no bloco. O segundo escolhe depois de observar todos os resultados. G é o espaço disponível nessa tabela para melhorar a média frente à melhor rota fixa do bloco, sem cobrança de sondas. Para comparar com uma política implantável, a rota de referência deve ser escolhida em desenvolvimento e congelada antes do teste.

O emparelhamento usa ID, instante programado, tarefa, parâmetros, demanda e prazo. As execuções são distintas. Ruído de medição pode favorecer o mínimo por ID, e a escolha dinâmica pode mudar o estado dos nós. G não é uma medição física de uma política com informação perfeita, nem um limite universal para outro regime de filas. Mesmo uma política com CPU instantânea não conhece a latência futura. O desenho continua exploratório com quatro sementes.

Em uma projeção separada de Jetson e nuvem, substituímos a decisão por argmin do tempo de serviço do modelo congelado M1 mais o respectivo net_ms. Usamos para cada candidato o último valor de CPU visto em sua própria execução fixa com T = 30 s. Não há uma visão simultânea dos nós. Nenhuma entrada de CPU saiu do intervalo numérico calibrado, mas os perfis são dinâmicos e o treino usou degraus estacionários. Essa projeção retorna 78,69 ms, 3,53 ms acima de Jetson fixo. Esse número ilustra uma perda que uma política mal informada pode criar. Não representa o desempenho de um controlador implantado.

## Implicações para o desenho frescor × fidelidade

1. Preservar o cenário de 1.300 pontos como controle de dominância. Não promover a variante com dois nós com base na frequência de vitórias.
2. Separar três perguntas. Quanto a previsão de serviço melhora? Quanto uma escolha dinâmica pode economizar frente à melhor rota fixa? Quanto o reúso melhora ou piora o resultado de cada modelo? Uma interação grande pode surgir quando o reúso só corrige uma política ruim. Para alegar valor operacional, comparar também com a referência fixa fora da amostra, incluindo espera de sonda, bytes, falhas e prazos.
3. Antes de coletar, definir precisamente o denominador da regra de 20% e a margem de utilidade frente à rota fixa. Registrar G por bloco e por aplicação. A margem para a interação I é outro parâmetro. Não confundir uma margem de 3 ms para I com uma decisão sobre G. Preservar a regra original no histórico.
4. Na direção proposta de melhora da latência apenas sob o modelo calibrado, D−C < 0 e B−A ≥ 0, logo I = (D−C)−(B−A) < 0. Publicar os efeitos simples. Manter o custo de rede, fila, contabilidade de requisições em voo e calendário de sondas idênticos se a pergunta for sobre o modelo de serviço. Caso também se recalibre o termo de rede, declarar comparação entre modelos completos.
5. A proposta de confirmatório enumera quatro células e três controles, embora a conta de tempo use seis braços. Reconciliar braços, ordem balanceada e orçamento antes de dimensionar. O piloto de quatro braços tem outra duração.

## Próxima triagem proposta, sem execução

A aplicação já possui a classe [medium](../freshbind/testbed/apps.py) de 5.100 pontos, janela 48 e [prazo](../configs/testbed/deadlines.e1.json) de 500 ms. Os 8.000 pontos eram um valor provisório. Escolher medium antes dos resultados preserva uma classe existente e dispensa buscar uma demanda que faça a política vencer. Como a janela também muda, o contraste é entre classes de aplicação. Para isolar o efeito do número de pontos, manter a janela fixa em outro estudo.

- Primeiro medir somente rotas fixas em medium. A finalidade é identificar se muda o vencedor por regime programado, sem extrapolar o service-v1 e sem excluir o Pi. Usar M1, 1 req/s, 80 ms de RTT emulado e os perfis do diagnóstico anterior. Não introduzir sondas de decisão. Conferir no smoke se a taxa mantém o regime sem fila e registrar sobreposições.
- Sugestão de seis blocos independentes, cada um com as três rotas e planos idênticos de carga e requisições entre braços. Usar uma vez cada uma das seis permutações, sorteadas entre blocos. Com 60 + 300 + 20 s por execução, 18 execuções somam 1 h 54 min nominais, além de preparação e alinhamento. Registrar novas sementes, verificações e critérios de parada antes da coleta. Preservar os limites de segurança e a exclusividade da bancada.
- Reportar a média e o p95 de ponta a ponta, taxas de falha e de violação, tempos de serviço e de fila, o ganho G, a fração de vitória por destino, a taxa de transições e as diferenças por regime programado em cada bloco. Conferir se uma diferença persistente por regime excede o ruído antes de atribuir significado aos mínimos por ID. Declarar os denominadores em caso de falhas.
- Com dominância persistente, arquivar o resultado. Se houver oportunidade prática e troca estável, calibrar a nova demanda separadamente e aplicar a regra de cenário do estudo antes de um eventual piloto 2 × 2. Os dados desta triagem ficam fora da confirmação. A indisponibilidade do Pi e outras restrições de elegibilidade exigiriam justificativa própria de aplicação.

## Notas sobre a calibração

O [protocolo](../experiments/service_calibration/PROTOCOL.md) e o [código](../experiments/service_calibration/analyze.py) medem a mediana dos erros absolutos de requisição por degrau, seguida de média entre degraus da dobra. Os modelos são ajustados às medianas. Reportar essa distinção ao descrever os erros. O salto de frequência observado no Pi é compatível com a redução do tempo de CPU, mas o governador não foi manipulado para identificar o efeito causal. A marcação R1 permanece válida.

## Reprodução da triagem offline

A partir da raiz, com Python 3.9 ou superior, executar `python3 experiments/fixed_routes/decision_opportunity.py > /tmp/decision_opportunity.json` e `cmp /tmp/decision_opportunity.json analysis/fixed-routes/decision_opportunity.json`. O [script](../experiments/fixed_routes/decision_opportunity.py) verifica os hashes do arquivo de rotas e do modelo congelado. A [saída](../analysis/fixed-routes/decision_opportunity.json) separa os quatro blocos e as três métricas de tempo. A revisão da calibração usou os relatórios, o resumo publicado, os coeficientes e o código. O pacote bruto reprocessado foi o das rotas fixas. Análise exploratória preparada com auxílio de IA para revisão dos autores.
