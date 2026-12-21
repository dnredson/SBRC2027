# Quando vale consultar a borda e por quanto tempo a resposta ajuda?

**Estudo exploratório posterior à E0.6b.** Esta análise reutiliza os 120 traços publicados. Não altera o pré-registro, a análise confirmatória, a errata ou as regras de promoção de políticas. Não autoriza coleta. A E0.6b manteve P1 reprovado e P2 aprovado. O ganho de 3,80 pp no MAE do TE-B avalia a estimação do erro da telemetria. A utilidade para escolher o destino continua em aberto.

## Achado para orientar o piloto

Na demanda de 1.300 pontos, com atualizações de base a cada 30 s e uma consulta paralela à borda que leva 6,1 ms, a reutilização reduziu o tempo médio modelado de **56,245 para 51,712 ms**. A diferença média de 4,533 ms corresponde a 8,06% do custo sem reutilização. As duas políticas consultaram os mesmos nós nos mesmos instantes, 1.480 pares de sondas em 6.000 requisições por pareamento. A versão sem reutilização usa a resposta na requisição atual e depois a descarta. A outra guarda o valor com o instante de medição e o substitui quando chega uma observação mais recente.

Os cinco pareamentos deram diferenças de 3,027 a 5,901 ms nesse cenário. Cada pareamento reutiliza os mesmos traços. Essa faixa mede sensibilidade à composição dos trios e às fases, sem interpretação de intervalo de confiança. O contraste de reutilização foi adicionado **após** inspecionar o primeiro replay de fluxo. O cenário destacado é ilustrativo, selecionado após a análise. As tabelas completas acompanham o código.

### Custo médio modelado em ms, 1.300 pontos, T = 30 s

| Política | Pares de sondas por 100 requisições a 6,1 ms | Custo com sonda de 6,1 ms | Custo com sonda de 26,1 ms |
|---|---:|---:|---:|
| Último valor | 0 | 56,82 | 56,82 |
| EWMA | 0 | 61,55 | 61,55 |
| Sondar a cada requisição | 100 | 53,97 | 73,97 |
| Sondar a cada quatro, descartar após a decisão | 24,67 | 56,25 | 61,18 |
| Sondar a cada quatro, reutilizar | 24,67 | 51,71 | 56,65 |
| Idade com reutilização | 5,77 | 53,15 | 54,31 |
| Diferença de custo com reutilização | 1,03 | 56,32 | 56,52 |
| Idade e diferença com reutilização | 0,36 | 56,37 | 56,45 |
| Gatilho experimental com TE-B e reutilização | 1,65 | 55,66 | 56,70 |

A regra por idade teve a menor média do quadro quando a sonda custou 26,1 ms. O gatilho TE-B consumiu 0,34 pares por 100 requisições nessa condição. As políticas seletivas têm o mesmo teto de sondas, mas o consumo efetivo varia. A linha TE-B ainda requer o descritor nas mensagens de base. Evitar alegações de equivalência em bytes.

### Sensibilidade ao serviço e à frequência

Economia média em ms por requisição obtida ao guardar a resposta, mantendo idênticas as sondas periódicas adicionais. Os dois RTTs dão a mesma diferença por construção, pois ambos os braços pagam o mesmo atraso e o modelo mantém a CPU fixa durante a ida e volta.

| Pontos | T = 5 s | T = 15 s | T = 30 s |
|---|---:|---:|---:|
| 1.300 | 0,399 | 2,369 | 4,533 |
| 5.100 | 0,137 | 0,386 | 1,068 |
| 20.000 | 0,137 | 0,191 | 0,681 |

Em 1.300 pontos, T = 30 s, limitar o fator de custo em 20 altera a economia de 4,533 para 2,820 ms. A magnitude depende da modelagem perto da saturação. Em 20.000 pontos e T = 30 s, um pareamento mostrou piora de 0,228 ms com reutilização. Em 1.300 pontos e T = 5 s, mesmo reutilizando, a consulta a cada quatro requisições custou 51,19 ms contra 50,71 ms do último valor, com RTT de 6,1 ms. A decisão de consultar requer uma análise além do efeito isolado de guardar a resposta.

## Como os números foram obtidos

- Cada um dos cinco pareamentos aleatórios forma 40 trios, um traço por tipo de dispositivo, sem reposição dentro de cada pareamento. São janelas de tempo relativo alinhadas em uma grade de 250 ms. Os três nós não executaram juntos essas requisições. Não há filas, despachos em voo, interferência da aplicação, perda, custo de processamento do decisor ou atualização em trânsito.
- Cada nó transmite a cada T em uma de quatro fases sorteadas. As fases podem coincidir. Há 150 s de história antes da primeira decisão. A consulta adicional lê a amostra corrente do Pi e do Jetson em paralelo. O valor do desktop continua sujeito ao intervalo de base. O tempo de sondagem é somado integralmente ao custo dessa requisição. A resposta exata e a ausência de envelhecimento durante a consulta são simplificações otimistas.
- Custo em ms por nó igual ao RTT mais pontos vezes µs/ponto divididos por 1.000 e multiplicados pelo fator de carga. Usa os valores de planejamento de [E1–E4](E1_E4_PROTOCOL.md), na ordem Pi, Jetson e nuvem emulada. RTTs de 2,7, 6,1 e 80,2 ms. Custos de 12,55, 39,1 e 0,79 µs/ponto. A regra v2 segue 100/(100−u) até 95% e depois 20 + 4(u−95), com u em %. A sensibilidade cap95 mantém o fator em 20 acima de 95%. Nenhuma das duas é uma medição de latência.
- No fluxo causal há uma chegada por segundo em cada trio. A média resume as médias dos cinco pareamentos com pesos iguais. Cada p95 no CSV corresponde a um pareamento. EWMA usa peso 0,3 para a observação nova. O limite seletivo é um par de sondas a cada quatro chegadas, com capacidade de um par e saldo inicial zero. O braço que sempre consulta não tem esse limite. Os controles de idade e diferença disparam, respectivamente, se a idade máxima entre as bordas alcança T/2 ou se a diferença entre os dois menores custos é até 10 ms. A combinação exige ambos. Os limiares são escolhas exploratórias.
- O gatilho TE-B perturba a carga do vencedor provisório para cima e a dos concorrentes para baixo pelo D estimado na idade da observação, apenas nas duas bordas consultáveis. Sonda se a vantagem de trocar de nó nesse cenário ultrapassa o RTT da sonda. É uma heurística de cenário adverso. D estima magnitude média de mudança e não fornece uma probabilidade de inversão nem um limite de erro.
- Em um diagnóstico separado, cada instante de 250 ms é avaliado isoladamente. Para cotas exatas de 10% e 25%, a seleção usa a ordenação dos escores no conjunto todo. Essa ordenação exige conhecer a distribuição futura dos escores e serve apenas para diagnóstico. A regra combinada ordena por idade máxima das bordas dividida por (diferença em ms + 1). A referência privilegiada usa o ganho observado. Com 1.300 pontos, T de 30 s, 6,1 ms e 25% de consultas, o escore idade/diferença economizou 3,94 ms por decisão frente ao último valor, contra 2,94 ms com TE-B e 1,62 ms com TE-A. A escolha de escore e o reaproveitamento são dimensões distintas. As tabelas de fluxo e ordenação têm grades e políticas diferentes.

## Reprodução

Executar na raiz da branch com Python 3.12.16 e NumPy 2.3.5, versões usadas nesta execução. O script valida o SHA-256 do arquivo, os 120 identificadores distintos de agendamento, o formato dos registros e os dados numéricos. Os testes locais passaram (5/5).

```bash
python3 experiments/adaptive/test_refresh_screen.py
python3 experiments/adaptive/refresh_screen.py > /tmp/ranking.csv
python3 experiments/adaptive/refresh_screen.py --stream > /tmp/stream.csv
cmp /tmp/ranking.csv analysis/adaptive/refresh_screen/ranking.csv
cmp /tmp/stream.csv analysis/adaptive/refresh_screen/stream.csv
```

[Resultados do fluxo](../analysis/adaptive/refresh_screen/stream.csv) · [Diagnóstico de ordenação](../analysis/adaptive/refresh_screen/ranking.csv) · [Código](../experiments/adaptive/refresh_screen.py) · [Protocolo original](../experiments/e06b/PROTOCOL.md) · [Errata](E06B_PROTOCOL_ERRATUM.md)

Autoria e ferramentas. Análise e código exploratórios preparados com assistência de IA (ChatGPT) após a E0.6b. Revisão humana e validação física pendentes.
