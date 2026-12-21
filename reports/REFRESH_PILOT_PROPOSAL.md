# Valor da telemetria para uma sequência de requisições

**Proposta de piloto físico para revisão.** Complementa a [proposta adaptativa](ADAPTIVE_BINDING_PROPOSAL.md). Não altera a numeração histórica nem autoriza E1–E4. O [replay exploratório](REFRESH_SCREEN.md) foi executado somente com dados de desenvolvimento para esta nova pergunta. O teste independente precisa de novas cargas e novas sementes.

## Pergunta

Com um orçamento de comunicação fixo, em quais condições uma consulta adicional a nós de borda compensa o atraso da consulta quando a resposta pode ser reutilizada por outras requisições? Quanto a variabilidade da CPU acrescenta a uma decisão que já considera idade, custo da sonda, diferença entre candidatos e taxa de chegada?

A E0.6b não demonstrou ganho ao penalizar o destino pela incerteza. Mantemos essas políticas como secundárias na E1. Aqui a intervenção é consultar ou não consultar. O teste do TE-B como gatilho é uma hipótese nova e exploratória.

## Trabalhos que delimitam a contribuição

Revisão direcionada e não exaustiva. As diferenças abaixo orientam controles. Não constituem uma reivindicação de prioridade.

| Trabalho | Evidência já publicada | Implicação experimental |
|---|---|---|
| [Ouyang et al., RTSS 2019, CERP](https://doi.org/10.1109/RTSS46320.2019.00041) | Sondagem sequencial com custo, parada ótima e aprendizado no offloading de borda, com protótipo. | Comparar a uma regra de parada com custo. A seleção de recursos por sondagem já tem precedentes. |
| [Beraldi et al., Computer Networks 2022](https://doi.org/10.1016/j.comnet.2022.108935) | Compara sondagem e encaminhamento sequencial sob atraso entre observação e uso. | Variar a razão entre atraso e serviço e medir a idade no despacho. |
| [Hellemans e Van Houdt, Performance Evaluation 2022](https://doi.org/10.1016/j.peva.2021.102259) | Investiga políticas de balanceamento com memória dos identificadores de servidores ociosos. | Isolar o efeito de conservar informação com os instantes de sonda fixos. Aqui a memória guarda uma medição datada que pode perder validade. |
| [Ferguson e Kleinrock, JSAIT 2023](https://doi.org/10.1109/JSAIT.2023.3344760) | Otimiza o instante de atualização diante de informação envelhecida e custos de atualização. | Medir o benefício acumulado até a informação ser substituída. Comparar a uma regra de idade. |
| [Fodor e Sonkoly, NOMS 2025, AdaMC](https://doi.org/10.1109/NOMS57970.2025.11073663) | Ajusta frequência de coleta em microsserviços edge-cloud. | Comparar com atualização periódica mais frequente sob o mesmo orçamento de rede. |
| [Hamid et al., Network 2026, PDASS](https://doi.org/10.3390/network6030069) | Agentes tomam decisões de migração com carga prevista a partir de observações periódicas. | Manter EWMA e CPU-GB como referências de predição. Nenhuma é reprodução integral do PDASS. |
| [Sun et al., IEEE TVT, DOI de 2025](https://doi.org/10.1109/TVT.2025.3612207) | Investiga offloading e alocação conjunta com LLM em computação de borda via satélites. | O uso de LLM por si só não estabelece novidade. Medir o benefício incremental do contexto e a latência do decisor. |

A contribuição a testar é a interação entre **custo de obter a amostra, capacidade de reutilizá-la antes da próxima atualização e erros de decisão em nós heterogêneos**, com orçamento de rede e prazos explícitos. O pareamento entre descarte e reutilização permite separar o benefício da requisição atual do benefício acumulado. Não chamar uma regra simplificada de reprodução do CERP sem validar equivalência.

## Estimando o valor de uma consulta

Seja H uma janela fixa comum aos braços, escolhida antes da validação. Para um mesmo fluxo de chegadas, calcular a soma das latências fim a fim no braço sem consulta menos a soma no braço com consulta, dividida pelo número de chegadas. Valores positivos representam economia média. O tempo pago por esperar a resposta já entra na latência e deve ser contado uma única vez. Calcular separadamente a proporção de requisições que não terminam até o prazo, incluindo falhas. Em presença de censura, usar um horizonte de espera comum declarado e relatar latência truncada em conjunto com falhas.

A política online pode estimar quantas requisições reutilizariam uma resposta pela taxa passada multiplicada pelo tempo até a próxima atualização, limitado por uma validade determinada em desenvolvimento. Para evitar informação futura, a política recebe apenas o histórico disponível no instante de decisão. Uma consulta não deve ser lançada se o orçamento acabou. Se o prazo da requisição atual não permite esperar, despachar imediatamente e registrar a possibilidade de consulta assíncrona como variante futura. Não empregar a distribuição de escores de todo o fluxo do diagnóstico offline como regra online.

## Piloto curto, com finalidade operacional

- Executar após configurar NTP e medir os offsets nos dois nós, com meta de módulo até 1 ms. Verificar exclusividade da bancada, integridade do Pi, modelo de energia do Jetson, afinidade do controlador e da nuvem, ausência de tráfego concorrente de outras campanhas. Guardar inventário fora do Git.
- Cenário inicial de ponte com o replay. Pi, Jetson e nuvem emulada, serviço de 1.300 pontos, uma chegada periódica por segundo, T de 5 ou 30 s e atraso adicional da sonda de 0 ou 20 ms por ida e volta. Medir o RTT realizado e não somar duas vezes o atraso. Gerar carga inédita por dispositivo com mudanças de regime e registrar a sequência e as sementes antes do piloto.
- Quatro estratégias por condição. **LV** sem sondas, **P4-descarta** consulta as duas bordas em paralelo nas requisições 4, 8, 12 etc. e descarta a resposta após a escolha, **P4-reúsa** faz as mesmas consultas e conserva o valor até chegar medição mais recente, **idade** consulta ao alcançar T/2 na borda mais desatualizada, com teto de um par a cada quatro chegadas. O teto não iguala consumo real. Usar a mesma contabilidade de trabalho em voo e o mesmo custo por nó para todas.
- **16 execuções** (4 × 2 × 2), uma por célula, ordem aleatória dentro do bloco com a mesma sequência de chegadas e carga de fundo para as quatro estratégias. Com a estimativa histórica de 7,5 min/execução, cerca de 2 h, além de preparação. Esta estimativa pressupõe que o canal de sondagem esteja pronto. Um piloto não tem réplicas suficientes para testar hipóteses.
- As chegadas devem continuar mesmo enquanto há sondas pendentes. Usar ID de requisição, ID de sonda, timestamps de medição e recepção, número de sequência e origem de cada valor. Descartar respostas antigas que chegam fora de ordem. Registrar resposta repetida do coletor de 4 Hz. Permitir que uma resposta só seja usada depois de recebida. Fixar timeout e fallback antes dos testes. Uma falha de estratégia é um resultado.
- Verificações de aceitação operacional. Confirmar o mesmo calendário de sondas nos dois controles P4, ausência de uso de amostras futuras ou retrocesso de versão no cache, número de sucessos, falhas e requisições pendentes conciliado com as chegadas, contabilização de bytes bidirecionais e persistência do histórico. Registrar o número de usos por resposta, a fração de respostas repetidas e a distribuição dos destinos mesmo se a seleção for trivial.
- O serviço real altera o estado da CPU. Parear cargas exógenas, não exigir igualdade das trajetórias endógenas. Nenhum resultado do piloto será incorporado à inferência.

## Validação posterior e braço com IA

1. Dimensionar blocos independentes a partir de uma estimativa externa de variabilidade e de uma diferença mínima de interesse, com justificativa. Randomizar ordem, reservar sementes novas, congelar código e protocolo. Definir antes dos dados o contraste primário de reutilização e a interação com T, e separar efeitos de RTT e taxa de chegada. Evitar tratar requisições ou pareamentos de um replay como réplicas físicas.
2. Comparar aquisição seletiva, idade, diferença de custo, idade + diferença, todos sob demanda e monitoramento periódico de orçamento equivalente. Incluir referência aleatória com a mesma taxa de sondas. Para isolar TE-B, usar a mesma regra base com o descritor ligado e desligado. Adicionar TE-A como controle sem payload adicional. Calibrar os limites em dados próprios de desenvolvimento e congelar. Igualar bytes totais por segundo, incluindo pedidos, respostas, descritores e cabeçalhos. Registrar desvios e também a curva latência × bytes. Comparar o envio real em JSON com o formato binário antes de atribuir 7 bytes à sobrecarga.
3. Distinguir a decisão da requisição atual da atualização assíncrona para as próximas. Incluir TTL, número de reutilizações e taxa de chegada como fatores. Quantificar em quais condições o cache induz concentração de tráfego ou decisões piores. A heterogeneidade física e o RTT de nuvem emulado devem permanecer explícitos.
4. Avaliar a LLM em um bloco separado, sob o mesmo contexto e restrições de uma regra determinística. Para isolar incerteza, adicionar apenas o descritor mantendo previsão e custos idênticos. Para isolar contexto, alterar só a informação contextual e incluir placebo com contexto embaralhado. Aplicar restrições duras por verificador externo. Registrar fila, inferência, fallback e prazo fim a fim. Os 253 ms preliminares do 35B já ultrapassam o prazo de 130 ms da classe leve. Incluir classes com folga real e medir quanto tempo resta no despacho.

Este documento foi elaborado com assistência de IA após a coleta da E0.6b. Nenhum novo mecanismo teve seu ganho confirmado fisicamente.
