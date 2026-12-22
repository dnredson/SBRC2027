# Revisão independente da triagem de demanda média (Aira, `e25bba5`) e complementos registrados antes da coleta (22/12/2026)

**Escopo:** leitura integral de:
- `reports/DECISION_OPPORTUNITY_REVIEW.md`;
- `experiments/medium_routes/PROTOCOL.md`, `screen.py`, `audit_previous.py` e `test_screen.py`;
- matrizes, `expected.json` e o código do testbed que esses arquivos usam.

A integração foi feita por fast-forward em `freshbind/e04-e1` (a5736f4 → e25bba5) depois desta revisão. A `main` e os artefatos congelados estão intactos: E0.6b `55f08c5a` / `2903f6a4` / `42a82a1b`, além dos dados e modelos da calibração.

## 1. Reprodução

| Verificação | Resultado |
|---|---|
| `test_screen` | 8/8 ok |
| `screen.py --smoke` e `screen.py` | impressões digitais idênticas às de `expected.json`: matriz, chegadas, traços de carga dos 3 nós e run IDs |
| `audit_previous.py` | `different_task_seed` = 4.784/4.784, `matches_float` = 4.784, `other_fields_match` = 4.784, 1.196 IDs pareados. Reproduz o relatado |
| `decision_opportunity.py` | **falha como publicado**, com "Model artifact mismatch" (ver R-A1). Com uma cópia do modelo acrescida de `\n`, a saída é **byte a byte idêntica** a `analysis/fixed-routes/decision_opportunity.json` |

## 2. Divergência das sementes da campanha anterior: causa confirmada

- **Mecanismo:**
  - `reqgen.make_trace` semeia o RNG com a *string* `"reqgen-%s-%s-%s-%s" % (rate, duration, demand, seed)`;
  - `register_traces.py` chamou `make_trace(..., 300, ...)`, gerando `"…-300-…"`;
  - o `reqgen` real faz o parse de `--duration` com `type=float`, gerando `"…-300.0-…"`.
- **Efeito:**
  - com chegadas periódicas, o RNG só é consumido para `params.seed` (o conteúdo da tarefa). Offset, demanda, prazo e IDs coincidem;
  - os quatro braços de cada bloco receberam as **mesmas** tarefas entre si, então o contraste pareado por bloco é válido;
  - o desvio é de fidelidade ao plano registrado, não de pareamento;
  - com chegadas de Poisson, os offsets também divergiriam. Nenhuma campanha usou Poisson com traços registrados.
- **Calibração de 22/12:** **não** foi afetada. Ela não compara contra traços registrados, e o `reqgen` gerou as tarefas a partir do próprio CLI.
- **Novo analisador:** `screen.py` obtém o plano esperado chamando os geradores reais com `--emit-trace`, pelo mesmo parser, e confere cada pedido (incluindo `params.seed`) contra os logs. Isso fecha a classe de erro.

## 3. Achados

**Não bloqueantes; nenhum altera o desenho.**

- **R-A1, hash do modelo em `decision_opportunity.py`.**
  - O hash esperado (`3f902054…`) corresponde a `service_models.json` **com um `\n` final a mais**. O arquivo versionado tem `451c7c86…`. A reprodução no repositório falha.
  - O conteúdo dos coeficientes é o mesmo. Provavelmente a cópia de trabalho da Aira ganhou uma quebra de linha.
  - Não alterei o script da Aira; recomendo corrigir o hash na branch dela.
- **R-A2, critério de triagem não implementado.**
  - `screen.py` produz as métricas, mas não aplica a regra "≥ 4 de 6 blocos com G ≥ referência e a mesma troca de vencedor estrito entre regimes, sem falhas nem sobreposições".
  - Implementei a regra literalmente em `criterion.py`, com testes (6 casos sintéticos), **antes** da coleta.
  - Interpretação adotada:
    - "vencedor médio estrito" = argmin único da média pareada no regime;
    - o par ordenado (baixo → alto) tem de ser o mesmo nos ≥ 4 blocos qualificados;
    - G ≥ referência no mesmo bloco;
    - falhas e sobreposições são contadas em toda a campanha.
- **R-A3, supervisor exigido, mas inexistente.**
  - O protocolo manda usar um supervisor, porque o `campaign.py` continua depois de exceções e o gerador e06b não tem guarda de processo-pai.
  - Implementei `supervise.py`. Ele reutiliza sem alterações o `Monitor` e os limites da calibração:
    - `throttled` ≠ 0x0, Pi acima de 75 °C, novos erros de kernel, I/O, ext4 ou subtensão, e silêncio SSH acima de 60 s;
    - silêncio do worker da rota acima de 30 s dentro da janela medida;
    - qualquer linha em `failures.jsonl`.
  - Ao disparar: SIGINT e depois SIGKILL no grupo do `campaign.py`, parada de todos os loadgens e componentes, e `SAFETY_STOP.json`. Sem reexecução.
  - **Instrumentação acrescentada:** um `info` a cada 10 s, só para o worker da rota e só na janela medida (≤ 30 por execução). É uma mensagem de controle, fora do pool de tarefas, a mesma usada em todos os passos da calibração.
- **R-A4, burners e06b sem guarda de processo-pai.**
  - Eles terminam no próprio prazo, no máximo 380 s na campanha e 85 s no smoke, mesmo se o controlador perder a conexão.
  - Não alterei o `loadgen` para manter o código implantado idêntico ao do diagnóstico anterior. O supervisor cobre a parada antecipada.
- **R-A5, fila.**
  - `screen.py` mede a espera como `t_exec_start − t_worker_recv`, ambos no relógio de parede do mesmo nó. É o mesmo domínio, e ela inclui o despacho ao pool.
  - Também relato, de forma descritiva, `queue_mono_ms` (monotônico, da instrumentação da calibração) e `inflight_at_arrival` do worker, para conferir filas do lado do servidor.
- **R-A6, sobreposição.**
  - `screen.py` detecta sobreposição só do lado do cliente: o pedido seguinte gerado antes da resposta anterior.
  - Acrescento, descritivamente, a contagem de `inflight_at_arrival > 0` no worker.
- **R-A7, regime do Pi.**
  - O traço `regime_switch(65, 18)` alterna entre 49,75% e 85,75% (verificado), e o limiar de 65% separa os dois estados sem ambiguidade.
  - O índice `warmup + offset` está correto porque o traço começa em t0, e o `reqgen` em t0 + aquecimento.
- **R-A8, publicação.**
  - `screen.analyze` exige os manifestos originais, como na calibração.
  - Para o pacote sanitizado, aplicarei a mesma certificação por `RAW_SHA256SUMS` (`reproduce_from_archive.py`), que só troca a verificação do manifesto.
- **R-A9, prazo.**
  - O Jetson isolado leva ~200 ms em medium, e sob o regime alto (63%) a fração de CPU medida na calibração foi ~0,6. Violações do prazo de 500 ms são possíveis.
  - Elas serão relatadas, sem ajuste de demanda, taxa ou prazo.

## 4. Observações sobre `DECISION_OPPORTUNITY_REVIEW.md`

- **Números reproduzidos:** G de 0,97 ms no recorte Jetson × nuvem e a projeção M1 em T30.
- **Concordo com a leitura:** o recorte sem o Pi é pós-hoc e não seleciona hipótese. Os 20,4% de vitórias não equivalem ao critério previsto pelo modelo.
- **Erro da calibração:** a nota está correta. O erro registrado é a média, entre dobras, do erro absoluto das medianas de passo. O ajuste é às medianas. Ajustarei a redação do meu relatório da calibração em uma próxima revisão.

## 5. Complementos registrados neste commit (antes do smoke e da coleta)

- `experiments/medium_routes/supervise.py`: supervisor de segurança.
- `experiments/medium_routes/criterion.py`: aplicação literal do critério de triagem.
- `experiments/medium_routes/plots.py`: figuras de publicação (PDF vetorial e PNG). São descritivas.
- `experiments/medium_routes/test_criterion.py`: 7 testes sintéticos, todos ok junto com os 8 de `test_screen`.

`screen.py`, as matrizes, `expected.json`, o protocolo e o código do testbed **não foram alterados**.

## 6. Preflight físico e smoke (22/12/2026, 07:59–08:06), antes da coleta principal

- **Preflight:**
  - **ROS:** 40,4 °C, `throttled=0x0`, 0 erros ext4, de I/O e de subtensão, SD em rw.
  - **Jetson:** modo 5 W (pmode 0001), CPUs 0–1, 0 erros de I/O.
  - **LuffyUB:** chrony sincronizado, sem processos FreshBind. O Chrome do usuário está aberto com carga leve (~15% de um núcleo somados). Não foi tocado, e fica registrado como condição da bancada.
- **Versões:**
  - os arquivos do testbed implantados no ROS e no Jetson são idênticos aos locais (worker `e424abcb`, truth `c2cdf9fd`, loadgen `7300c167`, agent `6c398fc4`, common, e06b_profiles e apps);
  - `DEPLOYED_COMMIT` = `2e6e99c`, e `freshbind/` não mudou desde esse commit;
  - Python 3.13.5 (ROS), 3.6.9 (Jetson) e 3.14.4 (controlador).
  - **Diferença em relação ao diagnóstico de 21/12:** o worker agora tem a instrumentação da calibração (CPU de processo, tempos monotônicos e aquecimento de 4 × slots). O comportamento de serviço não muda.
- **Inventário:** `inventory.refresh-pilot.json` (local e ignorado pelo git), na ordem mist-ros, fog-jetson, cloud-luffyub. Nuvem no núcleo 7, com RTT emulado de 80 ms.
- **Smoke S85190:** 3/3 execuções completas, e o `screen.py --smoke` aceitou tudo:
  - manifestos, ordem, plano, parâmetros completos de cada tarefa (incluindo `params.seed`), destino e identidade de resposta;
  - 0 falhas, 0 sobreposições no cliente e 0 violações de prazo;
  - `inflight_at_arrival` = 1 em 177/177 (só o próprio pedido), ou seja, sem fila no worker;
  - workers verificados por tag de execução (`verify_workers`) antes dos pedidos;
  - carga aplicada conforme o plano: a CPU verdadeira do Pi ficou a ±0,1 pp do traço nos dois regimes (48/84%). No Jetson ficou +2,5 a +6 pp, pela atividade de fundo, como na calibração;
  - Pi com no máximo 52,1 °C;
  - os tracebacks nos logs são só `KeyboardInterrupt` do encerramento normal.
  - Os números do smoke ficam fora do diagnóstico, e não houve nenhuma mudança de desenho a partir deles.
- **Teste do caminho de parada do supervisor (loopback, sem carga remota):**
  - com burners ativos nos núcleos 0, 1 e 7, um erro injetado em `failures.jsonl` parou a campanha, todos os loadgens e componentes, sem processos remanescentes, e gravou `SAFETY_STOP.json` com `cleanup=done`;
  - o primeiro teste revelou uma corrida: o processo principal saía antes do fim da limpeza, executada em thread. Corrigi antes da coleta.
