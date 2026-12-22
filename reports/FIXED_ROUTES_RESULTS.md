# Diagnóstico de rotas fixas: resultados (21/12/2026)

Diagnóstico exploratório pré-registrado em `experiments/fixed_routes/PROTOCOL.md` (commit `9d4a6ec`, publicado antes da coleta). Ele responde a uma pergunta deixada pelo piloto de atualização seletiva: sem o viés de seleção da política, quanto custa mandar cada requisição a cada destino, em cada regime de carga?

- **Coleta:** 21/12/2026, das 20:55 às 22:48, sem outro experimento na bancada.
  - 16/16 execuções válidas, 0 falhas, todas as verificações registradas ok.
  - Execuções: `results/fixed-routes/campaign` (fora do git).
- **Pacote bruto sanitizado:** `data/fixed-routes/freshbind-fixed-routes-raw.tar.gz`, sha256 `3b7cad87…` (`ARCHIVE.sha256`).
  - Contém hashes dos 600 arquivos brutos (`RAW_SHA256SUMS`) e a lista dos 103 arquivos sanitizados: endereços de LAN viraram `<controller-lan>`/`<ros-lan>`/`<jetson-lan>` e `/home/<usuário>` virou `~`.
- **Resumo:** `analysis/fixed-routes/fixed_routes_summary.json`.
  - Reproduzido a partir do pacote: contrastes, checagens e métricas por execução são idênticos.
  - A única diferença é o comando do reqgen, por causa dos caminhos sanitizados.
- **Script de análise:** `experiments/fixed_routes/analyze.py`, registrado antes da coleta e **sem alterações**.

## Desenho (resumo)

- **Blocos:** 4 sementes novas (S83101–S83104), cada uma com traço de chegada e de carga próprio, registrado com hash antes da coleta.
- **Braços:** em cada bloco, 4 braços na ordem de Williams da proposta da Aira.
  - `last_value_v2` (LV), que é dinâmico;
  - Pi fixo, Jetson fixo e nuvem fixa.
- **Braços fixos:** calculam exatamente a mesma decisão do LV, que fica registrada como "sombra", e só trocam o destino.
- **Parâmetros:** demanda `low`, 1 req/s periódica, 300 s medidos (299 requisições), deadlines `e1`, carga e06b como no piloto.
- **Unidade de réplica:** o **bloco** (semente).
  - Requisições individuais não são tratadas como réplicas.
  - Valores por requisição só aparecem como descrição dentro de um bloco.

## 1. Latência e2e por bloco e braço (ms, média sobre as 299 requisições do bloco)

| Bloco | LV | Pi fixo | Jetson fixo | Nuvem fixa | C = LV − Pi fixo | Destinos do LV (Pi/Jetson/Nuvem) |
|---|---:|---:|---:|---:|---:|---|
| S83101 | 32,1 | 32,2 | 73,1 | 83,4 | **−0,08** | 299/0/0 |
| S83102 | 55,3 | 31,3 | 77,2 | 83,5 | **+23,94** | 149/60/90 |
| S83103 | 53,0 | 31,9 | 75,6 | 83,0 | **+21,12** | 179/90/30 |
| S83104 | 59,7 | 34,1 | 74,7 | 83,4 | **+25,62** | 115/119/65 |
| Média com peso igual (DP entre blocos) | 50,0 (12,3) | 32,4 (1,2) | 75,2 (1,7) | 83,3 (0,2) | **+17,65** (12,0) | |

- **p95 por bloco:**
  - Pi fixo: 40,5–43,5 ms;
  - LV: 41,0 ms em S83101 e 83,6–85,7 ms nos demais blocos;
  - Jetson: 88,6–91,2 ms;
  - nuvem: 84,8–85,8 ms.
- **Falhas:** 0 em todas as execuções.
- **Violações de deadline:** 1 em 4.784 requisições, no LV de S83103. Com estes deadlines (`e1`) a restrição praticamente não atua.
- **Sinal de C:** positivo em 3 de 4 blocos, mín. −0,08 e máx. +25,62 ms.
  - Em S83101 o LV mandou 299/299 requisições ao Pi, ou seja, a mesma rota do braço fixo. A diferença de −0,08 ms é ruído entre duas execuções da mesma rota.
  - Nessa semente a carga programada do Pi vai só até 75,9%. Nas outras vai até 85,5–89,5%, e só acima de ~80% o custo v2 do Pi passa o dos outros nós (seção 3).
- **Variabilidade entre blocos:**
  - Os braços fixos são estáveis: DP de 1,2 ms no Pi e 0,2 ms na nuvem.
  - A variabilidade de C (DP 12,0 ms) vem quase inteira de o LV sair ou não do Pi, o que depende da faixa de carga de cada semente.

### Por regime programado de carga do Pi (alto = nível do traço registrado ≥ 65%)

| Bloco | n alto/baixo | C no regime alto | C no regime baixo |
|---|---|---:|---:|
| S83101 | 222/77 | −0,33 | +0,63 |
| S83102 | 144/155 | +30,78 | +17,59 |
| S83103 | 90/209 | +20,28 | +21,47 |
| S83104 | 204/95 | +27,43 | +21,73 |
| Média (mín.–máx.) | | +19,54 (−0,33 a 30,78) | +15,36 (0,63 a 21,73) |

O LV perde também no regime **baixo**, onde a carga programada do Pi fica em 40–55%. Há duas explicações possíveis, que não decompus aqui:

- leituras de telemetria herdadas do regime alto anterior (dwell médio de 13–22 s);
- o modelo v2 já superestima o Pi a 45–55% de CPU (seção 3).

### Comparação casada por requisição (descritiva, dentro do bloco)

- Para cada `req_id`, o melhor destino fixo foi o Pi em **299/299 requisições nos 4 blocos**.
- Fração das requisições em que o LV escolheu esse destino:

| Bloco | Fração | Custo da rota escolhida pelo LV, medido nas execuções fixas, menos o melhor |
|---|---:|---:|
| S83101 | 1,00 | 0 ms |
| S83102 | 0,50 | +23,6 ms |
| S83103 | 0,60 | +16,0 ms |
| S83104 | 0,38 | +25,5 ms |

## 2. Regra de interpretação pré-registrada

O protocolo diz: "Se o Pi fixo vencer nos dois regimes, em todos os blocos, o cenário vira **controle de dominância**".

- Entre as rotas fixas, o Pi vence nos dois regimes, em todos os blocos e em todas as requisições.
- Contra o LV, o Pi fixo vence ou empata em todos os blocos. O único "empate" (S83101, −0,08 ms) é o bloco em que o LV seguiu exatamente a rota do Pi.
- **Conclusão pela regra:** este cenário (demanda `low`, 1 req/s, carga e06b, deadlines `e1`) é um **controle de dominância**.
  - A escolha dinâmica não tem o que ganhar aqui; ela só pode perder, e perde quando o modelo de custo a tira do Pi.
  - O resultado fica preservado, e nenhum cenário foi alterado para "dar espaço" à política.

**Ressalva sobre a leitura da regra:** o texto não definiu "vencer" para empates exatos de rota. Tratei S83101 como empate porque as rotas foram idênticas. Isso não muda a conclusão: nenhum destino alternativo foi melhor em nenhuma requisição.

## 3. Tempo de serviço contra CPU de referência, agora sem viés de seleção

**Medidas:**
- Execução no worker (`exec_ms`, relógio monotônico) nos braços fixos.
- CPU de referência no início da execução, com o relógio corrigido (D4).

Como cada braço fixo manda **todas** as requisições ao mesmo nó, estas medidas **não** sofrem o viés de seleção apontado pela Aira no piloto.

| Nó | Regime programado | Execução média por bloco (ms) | CPU de referência média (%) | Modelo v2 nas mesmas faixas (ms) |
|---|---|---|---|---|
| Pi (4 núcleos) | baixo | 18,7 / 17,8 / 18,5 / 19,9 | 42–55 | 27–35 |
| Pi | alto | 20,8 / 21,6 / 22,5 / 21,8 | 75–87 | **67–163** |
| Jetson (2 núcleos, 5 W) | baixo | 60,6 / 61,3 / 61,1 / 60,9 | 28–34 | 68–75 |
| Jetson | alto | 67,7 / 75,2 / 75,0 / 74,4 | 57–64 | **120–150** |
| Nuvem (núcleo 7 do LuffyUB) | — | 1,3 em todos | 30–33 | 1,4–2,9 |

**O que a tabela mostra:**
- **Pi:** a execução sobe só ~2–4 ms entre os regimes, enquanto o modelo v2 prevê 3 a 7 vezes o valor medido no regime alto.
  - Isso confirma, desta vez com destino aleatorizado por desenho, o achado do piloto: 19,7 ms com ~45% de CPU e 21,6 ms com ~81%.
  - O viés de seleção apontado pela Aira era real como objeção de método, mas **não explicava** o achado.
- **Jetson:** é mais sensível à carga (+7 a +14 ms), ainda assim bem abaixo do que o modelo prevê.
- **Nuvem:** constante.

**Hipótese, não testada aqui:** com 4 núcleos, carga por ciclo de trabalho em fatias de 50 ms e um serviço curto (~20 ms), o worker do Pi raramente disputa o mesmo núcleo com um burner ativo. A CPU agregada não mede essa disputa. O mecanismo M2 do protocolo de calibração (worker preso a um núcleo carregado) foi desenhado para testar essa hipótese.

## 4. Sombra (descritiva, não contrafactual)

**Como a sombra se distribuiu:**
- A sombra dos braços fixos ficou próxima da escolha real do LV no mesmo bloco. Por exemplo, em S83104:
  - LV: 115/119/65 (Pi/Jetson/nuvem);
  - sombra no Pi fixo: 124/119/56;
  - sombra na nuvem fixa: 124/120/55.
- Em S83101 a sombra foi 299/0/0 em todos os braços.

**Por que não é contrafactual:** a rota fixa muda a CPU medida no destino. Por isso a sombra não é usada como estimativa do que o LV faria.

## 5. Validade operacional

- **Verificações registradas, todas ok em todas as execuções:**
  - IDs reconciliados com as chegadas registradas;
  - destino correto em 100% das requisições dos braços fixos;
  - traços de carga com hash igual ao registrado;
  - 0 sondas de decisão;
  - cobertura completa do relógio D4;
  - sem sobreposição entre execuções;
  - carga e plano idênticos dentro de cada bloco.
- **Tempo de decisão (monotônico):** p95 ≤ 0,05 ms, máximo de 0,10 ms. A e2e monotônica difere da e2e de parede em ≤ 0,002 ms na média por execução.
- **Bancada antes e depois** (`results/fixed-routes/preflight/`, incluído no pacote):
  - **Pi:** 42,8 → 44,8 °C, `throttled=0x0`, SD rw, 0 erros ext4/I/O, sem subtensão.
  - **Jetson:** modo 5 W, sem erros de I/O.
  - Nenhum processo do FreshBind ficou nos nós após a campanha. O processo `freshbind` restante no LuffyUB é a sessão tmux do pesquisador, que não foi tocada.

## 6. Desvios

- **Nenhum desvio na coleta nem na análise registrada.**
- Única nota de interpretação: a leitura de "vencer" em S83101 (seção 2).
- Os smokes físico e de loopback usaram sementes próprias (83190, 83191) e não entram nos resultados.

## 7. Limitações

- **Amostra pequena:** 4 blocos, uma única demanda (`low`), uma taxa (1 req/s) e uma família de carga. A conclusão de dominância vale só para este cenário.
- **Execuções sequenciais:** a ordem de Williams balanceia posição e transições, mas não elimina deriva lenta da bancada. Os braços fixos foram estáveis entre blocos (DP ≤ 1,7 ms).
- **Regime programado:** é o do traço registrado, não a CPU verdadeira. A CPU de referência no início da execução está na seção 3.
- **Deadlines `e1` folgados:** o diagnóstico não informa nada sobre cenários com restrição de prazo ativa.
- **Relógio do ROS:** oscila de −3 a +8 ms. A correção D4 vale para a CPU de referência; a e2e é medida no próprio cliente e não depende dela.

## 8. Recomendação crítica

1. **Não comparar políticas de atualização ou de incerteza neste cenário.** Com o Pi dominante, qualquer política que saia do Pi só pode perder, e o ganho de informação mais fresca vira perda (como no piloto). Um resultado assim mede o erro do modelo de custo, não o valor da informação.
2. **O próximo passo necessário é a calibração física do modelo de serviço** (`reports/SERVICE_CALIBRATION_PROTOCOL.md`, ~4,5 h de bancada, **não autorizada ainda**).
   - Os dados desta campanha entram ali só como ranking externo dos modelos candidatos, nunca para ajuste.
   - Em seguida, repontuar offline os resultados do piloto e da E0.6b com o ŝ validado.
3. **O estudo frescor × fidelidade (`reports/FRESHNESS_FIDELITY_DESIGN.md`) só deve rodar se a regra de seleção registrada nele apontar um cenário com problema real de decisão.**
   - A regra exige mudança do melhor destino em ≥ 20% do traço, julgada pelo ŝ validado e só em dados de desenvolvimento.
   - O documento foi redigido **durante** a coleta, antes destes resultados, e é publicado sem alterações.
   - Pelo que este diagnóstico mostra, o cenário atual provavelmente não passa nessa regra. Se nenhum cenário passar, o resultado correto a reportar é "não há problema de decisão nesta bancada", e não um cenário construído para isso.
4. **E1–E4, a campanha adaptativa e os experimentos com LLM continuam não autorizados.** A matriz E1–E4 deve ser revista à luz deste controle de dominância antes de qualquer aprovação.
