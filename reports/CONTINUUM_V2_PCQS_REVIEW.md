# Revisão independente do piloto P-CQS e análise exploratória da E2

**Base** [69ccdea](https://github.com/dnredson/SBRC2027/tree/69ccdea282c243919819abf1c788cac1a71f9daa) • 22/12/2026 • Revisão assistida por IA, pendente de revisão humana.

**Recomendação.** Rever o protocolo antes de reservar a bancada. Manter a conclusão pré-registrada da E2 sobre antecipação. Investigar separadamente quanto vale conhecer o trabalho na fila em função da idade da informação e da classe do pedido. O ganho de um decisor com acesso ao estado atual não identifica o efeito de acrescentar um campo à telemetria periódica.

## Mesmas requisições, diferentes frequências de atualização da fila

Reanálise exploratória em malha aberta. A unidade da tabela é o excesso médio do custo J sobre o Oracle de um passo em **ms de custo penalizado**. Valores menores são melhores. A coluna de ganho subtrai o custo com trabalho exato do custo com contagem. Os dados são sintéticos.

| Informação da fila | Contagem × serviço da classe solicitada | Trabalho exato | Ganho |
|---|---:|---:|---:|
| No instante da decisão, sem atraso | 12,23 | 0,84 | +11,39 |
| Atualização a cada 250 ms | 21,59 | 17,20 | +4,38 |
| Atualização a cada 1 s | 31,37 | 32,33 | −0,96 |

O contraste entre os dois ganhos periódicos foi **5,34 ms**. O sinal do contraste foi positivo nas 12 células, com amplitude de 0,03 a 15,12 ms. O trabalho exato superou a contagem em 8/12 células a 250 ms e em 5/12 a 1 s. Não há teste confirmatório. As células compartilham sementes e diferem em vários fatores.

| Demanda | Ganho a 250 ms | Ganho a 1 s |
|---|---:|---:|
| Baixa | +8,60 ms | −1,48 ms |
| Média | +0,17 ms | −0,44 ms |

**Interpretação.** O cenário de demanda baixa merece um controle explícito de composição da fila. O gerador dimensiona as tarefas de fundo pelo serviço médio. A regra LV converte a fila inteira em tempo usando a classe do pedido que chega. Para o Pi, em repouso, essa conversão usa 20,2 ms em vez de 86,1 ms quando o pedido é leve. Os pedidos do próprio controlador também entram na fila. Atribuir a classe média a todos também pode errar. O fatorial fracionário original confunde efeitos de ordem superior. O contraste por demanda é descritivo.

**Método pareado.** Nas 12 células com T de 250 ms (389 combinações célula × semente, subconjunto das 805), o fluxo real do simulador segue BEST. Para cada pedido, mantive a mesma amostra de CPU, o mesmo estado do simulador, a mesma classe e o mesmo RTT. Variei só a informação de fila usada na avaliação de uma escolha alternativa. Para simular 1 s, conservei uma de cada quatro emissões programadas, incluindo as perdas originais, e fiz a média das quatro fases. A fase não é uma réplica. O período nominal difere da idade efetiva na decisão. O braço instantâneo recebe a fila no instante da decisão, mantendo a CPU reportada.

A regra compara RTT + serviço estimado do novo pedido + fila em ms. O trabalho exato é o tempo até o servidor esvaziar a fila admitida, congelando novas chegadas, no instante indicado. Usa tamanhos conhecidos pelo simulador, inacessíveis em geral ao agente. A tabela usa o último valor sem descontar o tempo decorrido. O mínimo de J de um passo considera o que ocorreria se apenas o pedido atual mudasse de destino. As escolhas alternativas não mudam as filas seguintes. O cálculo agrega por pedido dentro da semente, depois por semente dentro da célula e por célula com peso igual. Diferenças foram calculadas antes do arredondamento.

## Verificação do ponto de partida

- Reproduzi o contraste BEST − O_INST nas 24 células e 805 combinações da E2. A maior diferença absoluta de uma média de célula foi 7,11 × 10⁻¹⁵ ms. A média das células foi 22,49 ms. Não foram reexecutados todos os outros braços da E2.
- Nas 24 células originais agregadas, LV obteve 25,62 ms e a substituição da fila por trabalho exato no último relatório obteve 24,75 ms. A substituição simples ainda ficou acima de BEST. Usar contagem × serviço médio em toda fila deu 26,91 ms.
- Com o trabalho exato no instante da decisão e desconto do tempo estimado até a chegada ao nó, o custo excedente caiu para 0,75 ms. Esse diagnóstico privilegiado quantifica o espaço que existe na simulação sob informação quase perfeita. A política física teria que estimar esse trabalho, transmitir a leitura e conviver com novas chegadas.
- A comparação pareada anterior separa o intervalo de atualização dos outros fatores. A linha de 1 s daquela tabela é uma redução de frequência nas trajetórias de 250 ms, diferente das células originais de 1 s. Os braços com sufixo `_drain` na análise completa descontam a idade e metade do RTT sem modelar novas chegadas. Na análise pareada nenhuma linha faz esse desconto.

## O que bloquear antes da bancada

A revisão usa a versão `69ccdea`. Os exemplos de regressão congelados descrevem essa versão, inclusive os defeitos. Separar esses exemplos dos testes prospectivos para que uma correção futura possa mudar o comportamento.

| Ponto | Evidência reproduzível | Mudança proposta |
|---|---|---|
| Q • previsão | Uma série de 300 inteiros pseudoaleatórios, a 1 Hz, rende R² de persistência e de AR(1) igual a 1 para 100, 250 e 500 ms. A tolerância de meio intervalo aceita a própria amostra. A 4 Hz isso ocorre para 100 ms. | Exigir alvo estritamente posterior, erro de tempo limitado, e declarar horizontes sem suporte. Para horizontes menores usar registros independentes de chegada, início e fim. Ajustar AR em sementes distintas das de avaliação. O campo `rho` é o coeficiente angular. |
| S • idade da escolha | Com 150 sondas espaçadas em 2 s e vencedor alternado, o custo declarado é 150 ms para **todas** as idades de 0,25 a 2 s. Há zero pares a 0,5 s. Em dados irregulares a idade efetiva também é desconhecida sem conferir os tempos. | Usar as sondas de 2 s para a oportunidade retrospectiva. Para decisões causais, registrar instante de observação, entrega e uso. Uma opção é gerar pares separados por 0,5 s, com 4 s entre inícios de pares, e medir perturbação. Separar respostas tardias, perdas e falta de pares. |
| S • ganho | O protocolo exige O_INST − CONST ≥ 5 ms. A média dos mínimos é no máximo o mínimo das médias. O código usa o sinal oposto ao do documento. | Fixar **G = CONST − O_INST**, com os mesmos pedidos completos e o mesmo prazo. Harmonizar também o peso da penalidade, atualmente 3 no padrão de `switching` e 1 na E2. |
| S • LLM | O vencedor de uma sonda anterior depende de respostas que talvez ainda não chegaram. Mesmo conhecido, é uma regra específica. A E1 já mostrou que essa regra pode envelhecer pior que a EWMA. | Remover a regra de elegibilidade baseada no vencedor anterior. Se houver braço antecipado, avaliá-lo com EWMA em cronograma idêntico e com heurística imediata, incluindo atrasos, expirações e fallback. |
| S e Q • pareamento | As sementes de S para 60 ms são 930037–930039 e para 120 ms são 930040–930042. O plano também muda a semente com T em Q. | Manter identificadores únicos e sementes exógenas comuns entre condições pareadas. Verificar hashes de chegadas, tamanhos e carga de fundo. Randomizar ordem por bloco. |
| C • fila | `inflight_at_arrival` inclui a própria requisição. Usá-lo diretamente infla a estimativa do número à frente. | Separar admitidos antes da chegada, em serviço e em espera. Validar com início real no processo e espera monotônica. Com um slot, um pedido sozinho encontra zero à frente. |
| Implementação | Os comandos físicos e de análise da sessão ainda encerram sem executar. O plano Q não tem referência com instrumentação desligada. | Criar caminho de teste local, análise reprodutível do pacote sanitizado e comparação de overhead com referência. Manter bloqueio de coleta até revisão. |

## Desenho sugerido para o próximo protocolo

1. Começar com Pi e Jetson em rede real. Medir transporte, taxa de chegadas, serviço, fila e utilização por nó. Registrar Wi-Fi e Ethernet separadamente. O LuffyUB atua como controlador. Identificar explicitamente qualquer trabalhador de CPU local usado em análise adicional. Manter emulação de RTT em estudo de sensibilidade separado.
2. Calibrar em dados independentes. Cruzar **contagem versus estimativa causal do trabalho** com **T de 250 ms versus 1 s**. Manter o mesmo estimador de custo, demanda, informação de CPU, instrumentação e cronograma de pedidos entre comparações. Isolar o custo de instrumentar em teste à parte. Reportar bytes por segundo e CPU. Se necessário, adicionar controle com orçamento de bytes equiparado.
3. Para um slot, estimar serviço dos pedidos em espera com suas classes conhecidas e somar o residual condicional do pedido em execução dado o tempo já decorrido. Aprender a distribuição só em dados anteriores. Se não houver informação sobre início ou classe, registrar indisponibilidade e regra de retorno. Com múltiplos slots, estimar a primeira disponibilidade por escalonamento FIFO. O tempo total de trabalho pode ser muito diferente da espera do próximo pedido.
4. Verificar a causalidade alterando finais futuros e exigindo saída invariável até o instante do relatório. Guardar tempos reais de fim apenas para avaliação. Medir erro contra a espera observada na chegada e custo fim a fim para a aplicação. Um campo `queue_work_ms` estimado pode errar mesmo na origem.
5. Congelar destino fixo e melhor imediata em desenvolvimento. Manter ambas as referências. Usar a demanda-alvo nas sondas ou justificar e validar a equivalência. Sondas simultâneas alteram as filas e seu mínimo retrospectivo incorpora ruído. G mede oportunidade retrospectiva no regime sondado. Não é ganho implantável.
6. Pré-especificar o contraste de interação por semente entre conteúdo e intervalo. Dimensionar com a variabilidade **do contraste pareado** e a precisão desejada. Se a pergunta for de poder, especificar nível, poder e diferença mínima. A conta com 1,96 sozinha é de precisão aproximada. Tratar três repetições como triagem. Registrar cenários de dominância e reservar sementes novas para confirmação.

## Reprodução

Na raiz do projeto, com Python 3.12 e biblioteca padrão, sem acesso à bancada, GPU ou serviços externos, executar em uma sessão isolada. Os testes de regressão são específicos da base congelada.

```bash
python3 -m unittest experiments.continuum_v2.test_pcqs_review experiments.continuum_v2.test_phys_pilot -v
out=$(mktemp -d)
python3 -m experiments.continuum_v2.pcqs_work_review > "$out/work.json"
python3 -m experiments.continuum_v2.pcqs_nested_review > "$out/nested.json"
python3 - "$out" <<'PY'
import json, pathlib, sys
expected = json.loads(pathlib.Path("analysis/continuum_v2/pcqs_method_review.json").read_text())
for name in ("work", "nested"):
    actual = json.loads((pathlib.Path(sys.argv[1]) / (name + ".json")).read_text())
    assert actual == expected[name], name
    print(name, actual["seed_cell_runs"], "OK")
PY
```

Passaram oito verificações desta revisão e quatro do piloto original. A comparação exata de JSON pressupõe o mesmo ambiente numérico. Outputs por célula em [pcqs_method_review.json](../analysis/continuum_v2/pcqs_method_review.json). A revisão adiciona somente diagnósticos. Os arquivos originais permanecem inalterados.
