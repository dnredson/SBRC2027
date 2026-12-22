# Triagem de oportunidade de decisão em demanda média: resultados (22/12/2026)

**Resultado: negativo.** Neste cenário, a nuvem (80 ms de RTT emulado) domina as três rotas fixas em **6 de 6 blocos**, nos dois regimes de carga do Pi. A economia retrospectiva G_b ficou entre 0,05 e 0,38 ms (média com pesos iguais 0,18 ms). A referência de relevância é de ~4,3 ms. **O critério registrado não foi atendido** (0/6 blocos; nenhuma troca de vencedor entre regimes). Por isso, **não preparei a proposta da calibração física de 5.100 pontos**, conforme a condição da solicitação.

- **Protocolo:** `experiments/medium_routes/PROTOCOL.md` (Aira, `e25bba5`), integrado por fast-forward depois da revisão independente (`reports/MEDIUM_ROUTES_REVIEW.md`).
- **Cronologia verificada nos metadados.** O primeiro `run.json` registra `8b3ffa6`. Os outros 17 registram `b13827d`, que acrescentou apenas `extras.py` e `reproduce_from_archive.py`. Esse commit é das 08:14:45 de Brasília, durante a preparação da primeira execução, antes do início programado da carga às 08:15:00 e da primeira requisição às 08:16:01. A matriz, o executor e a regra de triagem permaneceram iguais.
- **Coleta:** 22/12, de 08:14:07 a 10:20:23. 18/18 execuções, rc 0, 0 paradas de segurança, sem `failures.jsonl`.
- **Dados brutos sanitizados:** `data/medium-routes/` (`ARCHIVE.sha256` = `b7d74ead…`).
- **Resumos derivados:** `analysis/medium-routes/`.
- **Figuras:** `analysis/medium-routes/figures/`.

O cenário, a demanda, o prazo, as cargas e o critério **não foram alterados** depois do smoke nem depois da coleta.

## 1. Condições de aceitação

Todas foram atendidas na campanha principal.

| Verificação | Resultado |
|---|---|
| Execuções válidas (DONE, manifesto, plano, topologia, ordem) | 18/18 |
| Requisições planejadas e bem-sucedidas | 299 por execução, 5.382 no total, 0 falhas |
| Tripletos pareados completos | 299 por bloco, 1.794 no total |
| Sobreposição no cliente (`screen.py`) | 0 |
| Sobreposição no worker (`inflight_at_arrival` > 1) | 0 |
| Violações do prazo de 500 ms | 0 (maior latência observada: 352,6 ms, Jetson) |
| Parâmetros completos por tarefa (semente da tarefa, rota, sonda, nó de resposta) | conferidos pelo `screen.py` em todas as requisições |
| Paradas do supervisor | 0 |

**Nota sobre R-A6:** a revisão dizia "`inflight_at_arrival > 0`". Como o contador inclui a própria requisição, a contagem correta é `> 1`, e é essa que `extras.py` implementa desde `b13827d`.

## 2. Latência por destino e bloco

Latência monotônica no cliente (`e2e_mono_ms`), em ms. O serviço é `exec_mono_ms`. A espera é `t_exec_start − t_worker_recv` (`screen.py`).

| Bloco | Pi média / p95 | Jetson média / p95 | Nuvem média / p95 |
|---|---|---|---|
| S85101 | 100,9 / 116,9 | 268,8 / 330,2 | 86,4 / 89,2 |
| S85102 | 102,1 / 121,2 | 274,0 / 323,0 | 86,7 / 89,4 |
| S85103 | 98,4 / 111,1 | 285,2 / 340,1 | 86,7 / 89,4 |
| S85104 | 102,8 / 116,7 | 275,1 / 333,0 | 86,8 / 90,0 |
| S85105 | 98,6 / 114,2 | 282,2 / 320,5 | 86,8 / 89,4 |
| S85106 | 102,1 / 117,4 | 278,0 / 324,6 | 87,0 / 90,3 |

### Serviço e espera

Médias por bloco, em ms (faixa entre blocos).

| Destino | Serviço | Espera antes da execução | Mediana / p95 de `queue_mono` |
|---|---|---|---|
| Pi | 84,9–87,1 | 1,41–1,61 | ~0,97 / 4,0–4,6 |
| Jetson | 261,0–276,8 | 2,02–2,47 | ~1,8 / 2,8–7,0 |
| Nuvem | 4,8–5,2 | 0,29–0,32 | ~0,31 / ~0,38 |

A espera é de poucos milissegundos em todos os destinos: com 1 req/s e nenhuma sobreposição, **não há fila**. A diferença entre destinos é toda do serviço (CPU sob carga) e do RTT emulado da nuvem.

## 3. Vitórias, regimes e economia retrospectiva

### Frequência de vitória

Vencedor pareado por requisição, nos 6 blocos.

| Recorte | n | Pi | Jetson | Nuvem |
|---|---|---|---|---|
| Todos | 1.794 | 104 (5,8%) | 0 | 1.690 (94,2%) |
| Regime baixo do Pi (< 65%) | 916 | 104 (11,4%) | 0 | 812 (88,6%) |
| Regime alto do Pi (≥ 65%) | 878 | 0 | 0 | 878 (100%) |

O vencedor troca entre requisições consecutivas em 5,7–14,1% dos pares, conforme o bloco. É ruído de requisição a requisição dentro do regime baixo, não troca sistemática de regime.

### Diferenças por regime

Diferença de média pareada entre o regime alto e o baixo, em ms.

- **Pi:** +8,8 a +13,1 em todos os blocos. A carga alta encarece o Pi, como esperado.
- **Nuvem:** −0,26 a +0,20, isto é, insensível ao regime.
- **Jetson:** −12,1 a +7,1, sem sinal consistente. O regime é definido pelo traço do Pi, e o Jetson segue o próprio `regime_switch(45, 18)`, que não está alinhado a ele.

A diferença Pi − nuvem fica entre +6,9 e +11,3 ms no regime baixo e entre +16,2 e +22,3 ms no regime alto. **O Pi nunca vence em média em nenhum regime de nenhum bloco.**

### Economia retrospectiva e critério

| Bloco | G_b (ms) | Referência max(3 ms, 5%) | G ≥ referência | Vencedor baixo → alto |
|---|---|---|---|---|
| S85101 | 0,13 | 4,32 | não | nuvem → nuvem |
| S85102 | 0,13 | 4,33 | não | nuvem → nuvem |
| S85103 | 0,38 | 4,34 | não | nuvem → nuvem |
| S85104 | 0,05 | 4,34 | não | nuvem → nuvem |
| S85105 | 0,27 | 4,34 | não | nuvem → nuvem |
| S85106 | 0,11 | 4,35 | não | nuvem → nuvem |

- **G médio com pesos iguais:** 0,18 ms.
- **No regime alto,** G = 0 em todos os blocos.
- **Critério** (≥ 4/6 blocos com G ≥ referência e a mesma troca estrita de vencedor, sem falhas nem sobreposições): **0/6, não atendido.** `criterion.json` registra `recommend_new_calibration: false`.

## 4. Leitura

- **Ausência de evidência ou evidência de ausência?** Para *este* cenário, trata-se de evidência de ausência de oportunidade relevante, e não de falta de poder:
  - os 6 blocos concordam;
  - mesmo o oráculo retrospectivo, que conhece a latência de todas as rotas em cada requisição, economiza no máximo 0,38 ms, uma ordem de grandeza abaixo da referência;
  - a margem da nuvem sobre o Pi (≥ 6,9 ms em média no regime baixo) é maior que a variação entre blocos.
- **O alcance é limitado** à configuração medida: demanda medium (5.100 pontos), 1 req/s, prazo de 500 ms, nuvem com 80 ms de RTT emulado e 40 ms de atraso de telemetria, Jetson em 5 W com 2 núcleos, e as cargas M1 do e06b.
  - O resultado não diz nada sobre outras demandas, outros RTTs ou cargas sobre a nuvem.
  - Qualquer cenário alternativo exigiria um novo desenho pré-registrado, decidido pelos pesquisadores, e não um ajuste deste para produzir oportunidade.
- **Concordância com a previsão:** o resultado bate com o que ŝ (`models/service-v1`) previa para 1.300 pontos (0% de troca de destino) e com a leitura da Aira de que o recorte Jetson × nuvem era pós-hoc. Com o Pi a ~86 ms de serviço e a nuvem a ~5 ms + 80 ms de RTT, o Pi só poderia vencer com serviço abaixo de ~80 ms, o que acontece apenas em parte das requisições do regime baixo.
- **Consequência para o plano:** a calibração física de 5.100 pontos **não é recomendada** por este critério. A decisão sobre o próximo cenário fica com os pesquisadores.

## 5. Segurança e bancada

- **Temperaturas máximas:** Pi 56,5 °C (limite 75 °C); Jetson 42,5 °C.
- **Estado dos nós:** `throttled=0x0` em todas as leituras do Pi (o Jetson não expõe esse registro), e 0 erros novos de kernel, ext4, I/O ou subtensão nos dois nós.
- **Pós-campanha:** SD do ROS em rw, uso de disco de 35% no ROS e 28% no Jetson; 0 processos do FreshBind no ROS, no Jetson e no LuffyUB; a sessão tmux da coleta foi encerrada.
- **Relógios** (monitor passivo, 9.048 sondas):
  - Jetson: |offset| p50 0,14 ms, p99 0,68 ms;
  - ROS: p50 2,1 ms, p99 7,9 ms, máximo 30,0 ms;
  - ~3% das sondas falharam (sem resposta no prazo da sonda).
  - Essas medidas não afetam os resultados, porque a latência é monotônica no cliente e a espera usa um único relógio por nó.
- **Smoke** (07:59–08:06): aceito, e registrado em `MEDIUM_ROUTES_REVIEW.md` §6. Seus números não entram no diagnóstico.

## 6. Desvios e limitações

1. **Navegador do pesquisador:** o Chrome ficou aberto no LuffyUB durante a coleta, com carga leve. O controlador e a nuvem compartilham essa máquina (a nuvem está fixada no núcleo 7). A latência da nuvem variou só 0,6 ms entre blocos, então não vejo efeito, mas registro a condição.
2. **Pings de controle:** o supervisor enviou um `info` a cada 10 s ao worker da rota, só dentro da janela medida (R-A3). É uma mensagem de controle, fora do pool de tarefas, e não houve sobreposição no worker.
3. **R-A1.** Na publicação original, `decision_opportunity.py` falhava porque o hash esperado incluía uma quebra de linha extra no fim da cópia local do modelo. Na revisão posterior, `d4e482b` e `cd3e82c` corrigiram o hash esperado e o campo de proveniência da saída. O arquivo congelado e os valores das métricas permanecem idênticos.
4. **R-A2 a R-A9:** ver `reports/MEDIUM_ROUTES_REVIEW.md`. A nota de R-A6 está corrigida na §1 acima. As violações previstas em R-A9 não ocorreram (0/5.382).
5. **Sanitização:** 92 arquivos tiveram endereços de LAN e o caminho do usuário substituídos. A reprodução a partir do arquivo usa `reproduce_from_archive.py` (R-A8), que certifica cada arquivo sanitizado pelo hash bruto em `RAW_SHA256SUMS`. Resultado:
   - campanha principal: 408 arquivos idênticos ao manifesto e 78 certificados;
   - smoke: 69 idênticos e 12 certificados;
   - 0 rejeições.
   - O resumo principal, o do smoke e os descritivos de `extras.py` saem **byte-idênticos** aos originais.
6. **Redação da calibração:** em `reports/SERVICE_CALIBRATION_RESULTS.md` §3, corrigi a descrição do erro para "média, entre dobras, do erro absoluto das medianas de passo", como apontou a Aira. Os números não mudam.
7. **Correlação temporal:** as requisições dentro de uma execução são correlacionadas. A unidade de réplica é o bloco (n = 6), e a frequência de vitória por requisição é só descritiva.
8. **Rótulos das figuras:** o único ajuste em `plots.py` depois da coleta foi passar os rótulos de G para duas casas decimais (com uma casa, 0,05 aparecia como "0,1"). É cosmético; os dados e a escala não mudaram.

## 7. Reprodução

```bash
# a partir dos dados brutos locais (results/ fica fora do git)
.venv/bin/python experiments/medium_routes/screen.py --campaign results/medium-routes/campaign > medium-summary.json
.venv/bin/python experiments/medium_routes/criterion.py medium-summary.json
.venv/bin/python experiments/medium_routes/extras.py results/medium-routes/campaign medium-summary.json
.venv/bin/python experiments/medium_routes/plots.py medium-summary.json --outdir analysis/medium-routes/figures

# a partir do arquivo publicado
mkdir x && tar -xzf data/medium-routes/freshbind-medium-routes-raw.tar.gz -C x
.venv/bin/python -I experiments/medium_routes/reproduce_from_archive.py data/medium-routes x --campaign x/medium-routes/campaign
.venv/bin/python -I experiments/medium_routes/reproduce_from_archive.py data/medium-routes x --smoke --campaign x/medium-routes/smoke
```

### Hashes SHA-256 dos derivados

| Arquivo | SHA-256 |
|---|---|
| `medium-summary.json` | `96b77ebc…` |
| `medium-extras.json` | `0cf01ac5…` |
| `criterion.json` | `e5793a56…` |
| `smoke-summary.json` | `6c5c0913…` |

## 8. Não iniciado

Conforme a autorização, **não foram iniciados**:

- a calibração de 5.100 pontos;
- o piloto fatorial;
- E1–E4;
- rampas de capacidade;
- experimentos com LLM.
