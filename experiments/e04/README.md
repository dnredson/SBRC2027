# E0.4 — Ablação de características (exploratória)

Pergunta: quanto do ganho preditivo da E0.3 decorre do conhecimento da dinâmica temporal (histórico), em comparação com o ganho trazido pela classe do modelo e pela última utilização conhecida?

E0.4 reutiliza os dados de E0.2 (seeds 101–105), o replay causal, o alvo, o aquecimento, as partições e os hiperparâmetros de E0.3, e por isso continua **exploratória**. Nenhum dado novo foi coletado e nenhum hiperparâmetro foi ajustado.

## Conjuntos de características (cenário A, histórico visível ao orquestrador)

| Conjunto | Colunas, em ordem | Observação |
|---|---|---|
| A1 | `age_s` | somente Age of Information |
| A2 | `last_cpu` | somente a última utilização conhecida |
| A3 | `age_s, last_cpu` | AoI + última utilização |
| A4 | A3 + `mean_cpu, std_cpu` | estatísticas básicas, invariantes à ordem, janela de 10 s |
| A5 | A3 + `mean_abs_step, slope, delta_1s, delta_5s, delta_10s` | descritores temporais dependentes da ordem, em escalas de 1, 5 e 10 s |
| A6 | A3 + A4 + A5 (exatamente `FEATURES` da E0.3) | conjunto completo da E0.3 |
| A7 (suplementar) | A3 + `msg_delta1, msg_absdelta_mean, msg_std` | histórico das últimas K=3 **mensagens** entregues, sem janela em segundos |

Disponibilidade: as features de A4–A6 vêm da janela temporal da E0.3 calculada sobre as amostras **transmitidas** na mesma grade e fase. Com intervalo de monitoramento ≥ janela, não existe mensagem anterior dentro da janela e todas ficam ausentes (0% de disponibilidade em 15 e 30 s com janela de 10 s; ver `analysis/e04/availability.csv`). Para investigar essa indisponibilidade, A4–A6 também foram avaliados com janelas de 30 e 60 s, e foi construído A7 (`build_msg_history.py`), cujas features dependem apenas da contagem de mensagens e ficam disponíveis em 100% das decisões. A7 foi definido após a observação da indisponibilidade e é um **suplemento post hoc**: não sustenta nenhuma alegação confirmatória.

Privilégio de informação: todas as colunas usam apenas a mensagem atual e as mensagens anteriores entregues ao orquestrador até o instante da decisão. `build_msg_history.py` reproduz o relógio do replay da E0.3 e verifica o alinhamento linha a linha (seed, período, fase, linha de decisão, linha de observação) com `results/e03/dataset/A-10.npz`.

## Modelos e validação

- Gradient Boosting (60 árvores, profundidade 3, `min_samples_leaf=80`, subsample 0,5) e Random Forest (32 árvores, profundidade 8, `min_samples_leaf=80`, `max_samples=0,35`), ambos com `random_state=2027`, imputação pela mediana com indicadores de ausência e saída limitada a [0, 100]. São idênticos à E0.3.
- Leave-one-seed-out: cada fold deixa de fora uma campanha física inteira.
- Verificação de integridade: A6/10 s reproduz as previsões publicadas da E0.3 com diferença máxima de **0,0** (GB e RF).
- Referências estatísticas (`freshbind/stat_model.py`): tabelas de lookup com encolhimento (m=200) para a marginal de idade.
  - `stat_age`: idade;
  - `stat_age_last`: idade × faixa de última CPU;
  - `stat_age_last_vol`: idade × faixa de CPU × tercil de `msg_absdelta_mean`, com "ausente" como categoria própria. Esta é a referência **FreshBind-Stat**.
  As faixas de idade e de CPU são fixas; os tercis de volatilidade são estimados no treino de cada fold.

## Métricas

MAE, RMSE e R² por campanha e média entre campanhas (peso igual por campanha). Diferenças pareadas por campanha contra A3 do mesmo estimador. Estratos por perfil × intervalo × campanha. Disponibilidade por janela × intervalo. Calibração em faixas fixas de risco previsto (agregada e por campanha). Custo medido em execução isolada (`cost.py`): processo fixado em um núcleo, BLAS/OpenMP com 1 thread, 300 chamadas de aquecimento, 3.000 chamadas individuais (p50/p95/p99) e lotes do fold completo. O tempo de carga (unpickle/JSON) é medido separadamente. Decisões dentro da mesma campanha são correlacionadas: a unidade de replicação é a campanha (n=5).

## Reprodução

```bash
python3 -m venv .venv && .venv/bin/pip install -r experiments/e03/requirements.txt
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
# dataset E0.3 (se ainda não existir): experiments/e03/build_dataset.py ~/freshbind-e02.tar.gz results/e03/dataset
.venv/bin/python experiments/e04/build_msg_history.py ~/freshbind-e02.tar.gz results/e03/dataset/A-10.npz results/e04/dataset/A-msg.npz
.venv/bin/python experiments/e04/ablation.py results/e03/dataset results/e04/dataset/A-msg.npz results/e04/ablation --workers 7
.venv/bin/python experiments/e04/evaluate.py results/e04/ablation results/e03/dataset results/e03/predictions analysis/e04
.venv/bin/python experiments/e04/cost.py results/e03/dataset results/e04/dataset/A-msg.npz results/e04/ablation analysis/e04   # sozinho na máquina
.venv/bin/python experiments/e04/freeze.py results/e03/dataset results/e04/dataset/A-msg.npz ~/freshbind-e02.tar.gz models/freshbind-v0 --check-rows 50000
.venv/bin/python -m unittest discover -s experiments/e04 -p 'test_*.py'
```

`ablation.py` faz checkpoint por (configuração, modelo, fold) em `results/e04/ablation/folds/` e nunca recalcula nem sobrescreve um fold existente. Os arquivos em `results/` não são versionados (`.gitignore`) e podem ser recriados a partir do tarball E0.2 autenticado por hash.
