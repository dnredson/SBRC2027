# FreshBind E0.3 — resultados exploratórios de 07/12/2026

A Random Forest produziu o menor MAE nas seis combinações de cenário e janela. Com o histórico disponível ao orquestrador (A, janela de 10 s), o MAE médio por campanha foi 13,90 pp, uma redução de 4,86 pp (25,9%) diante do Age-only. A telemetria local de alta frequência (B) reduziu o MAE da mesma configuração em mais 0,55 pp, com melhora nas cinco campanhas. O efeito em RMSE foi menor, de 0,25 pp em média, e houve piora de 0,84 pp na seed 102.

## Comparação completa

MAE em pontos percentuais, com peso igual por campanha física. Cada configuração usou as mesmas 681.192 decisões simuladas provenientes de cinco campanhas. As decisões repetem os traços em diferentes fases e períodos.

| Modelo | A 10 s | A 30 s | A 60 s | B 10 s | B 30 s | B 60 s |
|---|---:|---:|---:|---:|---:|---:|
| Constante | 21,41 | 21,41 | 21,41 | 21,41 | 21,41 | 21,41 |
| Age-only | 18,76 | 18,76 | 18,76 | 18,76 | 18,76 | 18,76 |
| Idade e volatilidade | 18,75 | 18,41 | 17,99 | 17,64 | 16,30 | 16,26 |
| Ridge multivariado | 19,25 | 18,84 | 18,37 | 18,85 | 18,05 | 18,02 |
| Random Forest | 13,90 | 13,91 | 13,95 | 13,35 | 13,67 | 13,54 |
| Gradient Boosting | 14,61 | 14,66 | 14,59 | 14,21 | 14,22 | 14,16 |

| Configuração | RMSE médio (pp) | R² médio | Faixa de MAE por campanha (pp) |
|---|---:|---:|---:|
| Constante | 25,58 | −0,002 | 20,82–22,05 |
| Age-only | 23,90 | 0,126 | 18,07–19,78 |
| A, Random Forest, 10 s | 20,37 | 0,365 | 13,22–14,89 |
| A, Gradient Boosting, 10 s | 20,56 | 0,353 | 14,00–15,67 |
| B, Random Forest, 10 s | 20,12 | 0,380 | 12,39–14,39 |
| B, Random Forest, 60 s | 19,92 | 0,392 | 12,57–14,93 |
| B, idade e volatilidade, 60 s | 21,75 | 0,276 | 15,71–17,10 |

O melhor MAE exploratório da floresta ocorreu em B, 10 s. B, 60 s teve RMSE menor e R² maior. Em A, a diferença de MAE entre as três janelas da floresta ficou abaixo de 0,06 pp. Em B, a maior redução de MAE frente à mesma janela em A foi de 2,11 pp no modelo de idade e volatilidade com 30 s. Na floresta essa redução variou entre 0,23 e 0,55 pp.

## Onde os modelos erraram

- Ridge multivariado com 10 s teve MAE maior que Age-only em A e B. O modelo estatístico de A com 10 s trouxe uma redução inferior a 0,01 pp.
- Em A/10 s, o desvio-padrão histórico ficou indisponível em 49,53% das decisões simuladas com período de 5 s e em todas com períodos de 15 ou 30 s. Em B/10 s a cobertura desse descritor foi integral.
- O perfil estável permaneceu difícil para preditores que só conhecem idade. A/10 s Random Forest reduziu seu MAE, no período de 30 s, de 21,99 a 1,01 pp. Nesse mesmo período, o perfil periódico ainda teve MAE de 26,42 pp. B/10 s piorou no perfil estável em todos os períodos, embora tenha reduzido o MAE agregado.
- A/10 s Random Forest previu em média 3,12 pp na faixa [2, 5), com 3,82 pp observados. Na faixa [40, 60), as médias foram 46,87 e 44,97 pp. B/10 s agravou a subestimação da faixa [2, 5), com 3,35 pp previstos e 5,85 pp observados. A curva agrega decisões correlacionadas e o scatter mostra dispersão considerável dentro das faixas.
- Idade e última CPU dominam a importância por impureza das árvores em A. O desvio-padrão ganha peso em B. A comparação com Age-only inclui o efeito da última CPU e da classe do estimador. Uma ablação com as mesmas árvores usando somente idade e última CPU é necessária para atribuir o ganho de A ao histórico.

## Custo e recomendação

No LuffyUB, com 10 s em A, as medianas entre cinco folds para Random Forest foram 848.352 bytes serializados, 0,881 ms por chamada individual e 0,405 µs por decisão em lote. Para Gradient Boosting, foram 86.939 bytes, 0,172 ms e 0,242 µs. O modelo de idade e volatilidade ocupou 1.541 bytes e mediu 0,162 ms individualmente. Os tempos são indicativos devido à execução concorrente de configurações no desktop. Medir novamente de forma isolada no hardware de implantação antes da escolha operacional.

O Gradient Boosting em A é o candidato inicial para o protótipo FreshBind. Na janela de 10 s, seu MAE ficou 0,71 pp acima da floresta, com cerca de um décimo do tamanho. Manter Age-only como referência leve e Random Forest como referência de acurácia. Testar em separado o modelo estatístico no cenário B caso haja interesse em uma opção de footprint mínimo com telemetria enriquecida. O ganho adicional de B na floresta foi pequeno frente ao custo de 28 bytes por atualização para uma janela, sem contabilizar enquadramento, computação no agente e quantização. Manter B na avaliação experimental. Os resultados atuais oferecem pouca motivação para ampliar a busca a uma MLP.

Antes de integrar decisões reais de binding, congelar as configurações e a ablação, coletar campanhas independentes com dinâmicas adicionais e validar a previsão, a latência em hardware-alvo e o efeito em decisões sob um mesmo orçamento de monitoramento. Os traços atuais são de um nó e cargas sintéticas controladas. A simulação assume entrega instantânea, sem perda ou desordenação.

[Tabelas completas](../analysis/e03) · [comparação](../analysis/e03/comparison.png) · [calibração](../analysis/e03/calibration.png) · [scatter](../analysis/e03/scatter.png) · [importância](../analysis/e03/importance.png) · [protocolo e reprodução](../experiments/e03/README.md)
