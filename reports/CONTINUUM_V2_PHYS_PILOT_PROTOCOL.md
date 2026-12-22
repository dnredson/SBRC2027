# Revisão da matriz B e piloto físico P-CQS (preparado, **não executado**)

- **Data:** 22/12/2026.
- **Insumos:** E1 e as auditorias (`CONTINUUM_V2_E1_RESULTS.md`, errata; `CONTINUUM_V2_E1_CROSSAUDIT.md`), a teoria
  revisada (`CONTINUUM_V2_DSTAR_THEORY.md` §8–12) e o E2 (`CONTINUUM_V2_E2_RESULTS.md`).

## 1. O que muda na matriz B

| Item da matriz B v2 (rascunho) | Evidência | Revisão proposta |
|---|---|---|
| Braços LLM (`llmq_temp`, `llmq_unce`) como foco | E1: o LLM foi pior que H_imm e que a EWMA antecipada sob o mesmo cronograma. E2: nenhuma regra causal antecipada vence a melhor imediata, e o horizonte com estado verdadeiro é ≤ 1 s | **Reduzir a 1 braço LLM** (`llmq_unce`), mantido como teste de replicação física do resultado negativo, **condicionado ao piloto** (§4) |
| Controle `pd_*` (vencedor ou atraso pareado) | Auditoria: o vencedor anterior não é limite inferior. O contraste relevante é a **mesma regra imediata antecipada** sob o mesmo cronograma | Substituir `pd_qlv_temp` por **`fs_ewma`**: EWMA calculada no instante do contexto do LLM e aplicada nos mesmos usos (cronograma fixado). Manter `pd_qpu_temp` como controle de atraso puro |
| Heurística de referência `q_pred_unc` | E2: BEST depende do cenário e o melhor constante custa só +4,4 ms. Destino constante pode ser competitivo | Incluir **`fixed_best`** (o destino constante escolhido no piloto) como braço. Selecionar a melhor imediata **no piloto**, nunca na campanha |
| Telemetria de fila em número de jobs | E2: a lacuna BEST → BAYES@0 (≈ 22 ms) vem do que a contagem não informa | Adicionar **trabalho remanescente estimado** (soma dos serviços esperados dos jobs em fila, ou idade do job em serviço) à telemetria, como **condição** (`queue_work_ms`). Requer mudança no agente, a ser feita e testada antes da campanha |
| Intervalo T = 5 s | E2: com T alto a informação já é velha e BEST piora (R aumenta) | T ∈ {1; 0,25} s, se o overhead permitir: a leitura de fila custou +0,3% de núcleo no Pi e +0,7% no Jetson a 1 Hz; ver o bloco Q do piloto |
| RTT da nuvem | E1 confundia RTT e semente. E2 estimou o efeito do RTT com sementes comuns (+9 ms de regret por +30 ms) | Cruzar RTT com blocos de carga com a mesma semente exógena. Sem VM: o substituto é emulação no controlador (§3), declarado como emulação |
| 12 blocos fixos | E2: o desvio-padrão entre sementes varia de 0 (sem trocas) a 20 ms por célula | Dimensionar pelo piloto, regra de §6. Excluir **antes** da campanha (pelo piloto) os cenários sem oportunidade de troca, para não gastar blocos |

Resultado: proposta **B v3**, com os braços `fixed_best`, `q_lv`, `ewma_q`, `q_pred_unc`, `llmq_unce`, `fs_ewma` e
`pd_qpu_temp`, e `queue_work_ms` como fator de 2 níveis. **Não gerada nem registrada.** Será construída com
`make_matrices.py` depois do piloto, porque as taxas, a melhor imediata e o tamanho dependem dele.

## 2. Pergunta do piloto

**Há, no hardware real, contenção, filas e oportunidades de troca de destino suficientes para que qualquer decisão
(imediata ou antecipada) importe?** O E2 mostra que, sem oportunidade de troca (por exemplo, quando a nuvem domina),
todas as regras empatam.

**Grandezas físicas medidas**, análogas às do E2:

| Grandeza | Bloco |
|---|---|
| Inflação do serviço sob carga e o tempo de permanência como função da fila (inclinação em ms por job) | C |
| Autocorrelação da fila, permanência dos regimes e previsibilidade R²(h) da fila em h ∈ {0,1; 0,25; 0,5; 1; 2} s | Q |
| Ganho de troca O_INST − CONST e seu decaimento com a idade da decisão (vencedor de t − ℓ) | S |

## 3. Desenho (`experiments/continuum_v2/phys_pilot.py`; plano em `configs/continuum_v2/phys_pilot.plan.json`)

| Bloco | Sítios | Condições | Repetições | Execuções |
|---|---|---|---|---|
| C: contenção | Pi 4, Jetson | ρ ∈ {0,3; 0,6; 0,9} × fundo {sem; e06b}, T = 1 s | 2 | 24 |
| Q: dinâmica da fila | Pi 4, Jetson | e06b + Poisson ρ = 0,7, T ∈ {0,25; 1} s | 3 | 12 |
| S: oportunidade de troca | Pi 4 + Jetson + "nuvem" | carga do bloco Q nos dois dispositivos; sondas pareadas leves (1 pedido de demanda baixa a cada sítio no mesmo instante, a cada 2 s); RTT emulado ∈ {60; 120} ms | 3 | 6 |

- **Total:** 42 execuções de 300 s, mais 30 s de aquecimento. Cerca de **4,3 h** de parede.
- **Ordem:** balanceada por repetição, com hash determinístico. O sha256 do plano é registrado no arquivo.
- **"Nuvem":** worker em **CPU** no controlador, com atraso emulado por `tc netem`. É **emulação** e assim será
  declarada. Não há VM, LLM nem GPU. Exige `sudo` para o `netem`, o que será configurado e validado **na autorização**
  do piloto.

**Salvaguardas:**
- não executar com a GPU ou a CPU do controlador ocupadas por outros projetos;
- não interromper processos de outros projetos;
- os registros não guardam endereços;
- os dispositivos usam a implantação já validada (recibos de 22/12).

## 4. Critérios (definidos antes do piloto)

**Oportunidade de troca existe** em uma configuração quando:
- o ganho O_INST − CONST no bloco S for ≥ 5 ms, com IC95 entre repetições acima de 0;
- e o melhor sítio diferir do melhor constante em ≥ 10% das sondas.

**Seguir para a campanha B v3** somente se:
1. houver oportunidade em pelo menos um nível de RTT emulado;
2. no bloco C, a inclinação da permanência for > 0 com IC acima de 0 em pelo menos um dispositivo (há fila de fato);
3. o overhead da telemetria com T = 0,25 s for < 2% de núcleo nos dois dispositivos.

**Braço LLM na campanha:**
- **somente** se, no bloco S, o custo do vencedor de 0,5 s atrás (≈ latência do LLM) for menor que o custo de CONST;
- caso contrário, a antecipação com essa idade nem sequer empata com o destino fixo, e o braço LLM é retirado da
  campanha, com registro.

**Interrupção:**
- falha de saúde dos dispositivos (temperatura acima de 80 °C no Pi, *throttling* ou falha de recibo);
- perda de pedidos acima de 1%;
- divergência entre os contadores do agente e os do cliente.

## 5. Análise (funções puras já implementadas e testadas com dados sintéticos em `test_phys_pilot.py`)

- **`predictability(series)`**: R² da persistência e do AR(1) por horizonte, e ρ.
- **`switching(probes)`**: O_INST, CONST, ganho, fração "melhor ≠ constante", duração das sequências do melhor e custo
  do vencedor envelhecido.
- **`contention(requests)`**: percentis do serviço, distribuição da fila e regressão permanência ~ fila.

## 6. Dimensionamento posterior

Para a campanha B v3, o número de blocos por célula será n = ⌈(1,96·sd/δ)²⌉, com:
- sd entre blocos, medido no piloto (bloco S, contraste de braços aproximado pelo ganho de troca);
- δ = 5 ms;
- n limitado a [6, 16].

Se o resultado ultrapassar 16 blocos, a campanha não é viável no orçamento de tempo, e isso será registrado.

## 7. O que falta para executar (não feito, por instrução)

- **Autorização explícita** do piloto físico.
- **Caminho de execução** no `phys_pilot.py`: hoje o subcomando `execute` **recusa** sempre. Ele será ligado
  reutilizando `queue_phys_test.start_worker`, `drive` e `UDPSink`, mais as sondas pareadas, e revisado antes de rodar.
- **Configuração do `netem`** no controlador, com teste e reversão.
- **Campo `queue_work_ms` no agente**, com testes, para a campanha e não para o piloto.
