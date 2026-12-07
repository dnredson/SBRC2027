# E0.3 — Telemetry Risk Prediction

Experimento exploratório de replay em CPU. A pergunta é se descritores do histórico melhoram a previsão do erro absoluto de manter a última utilização de CPU conhecida. A saída estima esse erro em pontos percentuais. E0.1, seed 42, permanece piloto. E0.2 fornece cinco campanhas físicas, seeds 101–105.

## Relógio e origem

Cada CSV de perfil define um eixo temporal monotônico independente. Nas grades de 1, 5, 15 e 30 s, com fases 0, ¼, ½ e ¾ do período, cada mensagem contém a última amostra concluída até o instante programado. A entrega simulada é instantânea e o orquestrador pode decidir em cada timestamp de amostra bruta. Uma mensagem em empate temporal chega antes da decisão. A idade é decisão menos timestamp da observação, mesmo se a amostra antecede o envio. O alvo é a diferença absoluta entre CPU observada nessa decisão e CPU da amostra entregue.

Por linha, o dataset preserva a campanha física, seed, perfil, período, fase, membro do arquivo de origem e linhas CSV da decisão e da observação (base 1, contando o cabeçalho). Também preserva timestamps de decisão, observação e mensagem em segundos desde o início do perfil. O arquivo de origem é autenticado pelo hash fixado do E0.2. A configuração A/B e a janela aparecem no nome de cada NPZ.

## Histórico e preditores

As estatísticas usam amostras no intervalo fechado à esquerda e aberto à direita, de t_observação − janela até t_observação. Em A, a disponibilidade é restrita às observações enviadas na mesma grade e fase. Em B, a origem é a amostragem local de aproximadamente 4 Hz. A utilização da última observação é um preditor em separado. Os descritores são média, desvio-padrão populacional, média das mudanças absolutas consecutivas, inclinação linear em pp/s e diferenças assinadas entre a última observação e a observação disponível mais recente até t_observação − lag, para lags de 1, 5 e 10 s. Uma amostra de referência fora da janela deixa a diferença indisponível. Na combinação janela 10 s e lag 10 s, uma referência precisa cair exatamente na borda, o que limita fortemente a cobertura.

Cada decisão entra na análise se a **última amostra transmitida** ocorreu no mínimo 60 s após a primeira amostra bruta do perfil. Esse aquecimento comum fornece as mesmas decisões para A, B e as três janelas candidatas. Ele é adicional ao aquecimento da coleta descrito nos metadados. Histórico vazio e diferenças sem referência produzem NaN. Desvio, mudança e inclinação requerem duas observações. Em períodos longos, os históricos de A podem ficar vazios mesmo depois do aquecimento. O treino imputa pela mediana, usa zero nas colunas inteiramente vazias do fold e adiciona indicadores de ausência disponíveis no treino, via SimpleImputer.

A entrada dos modelos é uma lista explícita de campos causais. Seed, perfil, período, fase, horários absolutos, linhas de origem e programação de carga servem à auditoria. Seis modelos foram fixados antes de observar o desempenho externo. O constante usa a média do alvo em treino. Age-only usa regressão Ridge com idade, log(1 + idade) e raiz da idade. O estatístico acrescenta volatilidade histórica e interação da volatilidade com a raiz da idade. O Ridge multivariado recebe idade, última CPU e descritores históricos. Random Forest e Gradient Boosting têm profundidade, número de árvores e demais hiperparâmetros fixos no código. As previsões são limitadas ao suporte físico [0, 100].

## Validação e custo

Cada previsão publicada é fora da amostra da campanha correspondente. Leave-one-seed-out usa quatro campanhas para treinar e uma para testar. Imputação e escalonamento são ajustados em cada treino. As 36 combinações de cenário, janela e modelo são relatadas integralmente. As janelas são configurações exploratórias comparadas sobre a mesma amostra, sem seleção em teste para gerar um estimador final. Pontos, fases e perfis de uma mesma campanha são correlacionados. O resumo prioriza a média de métricas das cinco campanhas e mantém os resultados de cada uma. O R² por campanha usa a variância do alvo daquela campanha. Calibração usa médias e contagens em faixas fixas de risco previsto. A importância de árvores vem da redução de impureza e é descritiva, especialmente sob colinearidade.

Os tempos de inferência incluem pré-processamento do estimador, chamada de previsão e clipping em lote e na mediana de 31 chamadas individuais por fold, com um thread na CPU. Excluem a construção de características, serialização, I/O e rede. O tamanho é o número de bytes do pipeline em pickle protocolo 5, sem compressão. O cenário B transmite sete campos float32 por mensagem para uma janela, com NaN representando ausência. Isso estima 28 bytes adicionais por mensagem, ou 28, 5,6, 1,87 e 0,93 bytes/s nos quatro períodos. O replay avalia as características em float64. O cálculo é de payload incremental e ainda requer validação de quantização, protocolo e custo de computação no agente.

## Reprodução

Ambiente da execução de treino: Python 3.14.4, AMD Ryzen 9 9950X, numérico e sklearn fixados em requirements.txt. A renderização foi executada com Matplotlib 3.11.2 e NumPy 2.5.5 em outro ambiente Python 3.14 instalado no desktop. A semente das árvores e da amostragem visual é 2027.

A partir da raiz do repositório, com originais locais e dependências instaladas:

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python -m unittest discover -s experiments/e03 -p 'test_*.py'
python experiments/e03/audit.py analysis/e0 \
    ~/Downloads/freshbind-e0-pilot-42.tar.gz ~/freshbind-e02.tar.gz ~/SBRC2027-ROS-backup.tar.gz
python experiments/e03/build_dataset.py ~/freshbind-e02.tar.gz results/e03/dataset
python experiments/e03/train.py results/e03/dataset results/e03/predictions
python experiments/e03/evaluate.py results/e03/dataset results/e03/predictions analysis/e03
```

O terceiro tarball é opcional para a auditoria. Os NPZs locais contêm dados derivados e previsões e podem ser recriados a partir dos originais. O diretório `analysis/e0` contém metadados selecionados, qualidade, confronto com o backup e reprodução independente dos resumos. Em `analysis/e03`, as tabelas incluem estratos por campanha, perfil e período, diferenças pareadas B − A, cobertura das características, calibração, custos e importância. As figuras usam uma amostra determinística para o scatter e o conjunto inteiro para as agregações. Valores de tempo variam entre execuções.

Resultados condicionados às quatro cargas controladas, ao hardware da coleta e a um replay sem atrasos, perdas ou desordenação. Esta etapa mede previsão do erro de CPU, sem avaliação do desempenho de binding. Uma avaliação confirmatória deve congelar o procedimento e utilizar novas campanhas físicas.
