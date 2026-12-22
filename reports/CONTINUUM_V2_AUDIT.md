# Auditoria independente da revisão de escopo e da bancada • continuum-v2 • 22/12/2026

**Estado:** auditoria concluída. Nenhuma campanha confirmatória foi iniciada. Nenhum recurso foi contratado e nenhuma API paga foi usada.
**Branch:** `freshbind/continuum-v2`, criada a partir de `origin/freshbind/site-replication` (`7d03354`). O histórico é linear: `e04-e1` ⊂ `demand-review` ⊂ `site-replication`. Por isso, todas as alterações da revisão da Aira foram incorporadas sem conflito. A `main` e a `paper/testbed-scope` não foram tocadas.

## 1. O que foi verificado e como

| Item | Método | Resultado |
|---|---|---|
| Reprodução de `analysis/review/local_scope.json` | `python3 experiments/review/local_scope.py \| cmp -` | **idêntico byte a byte** |
| Testes de `site_check` | `python3 -m unittest experiments.review.test_site_check` | 9/9 ok |
| Recálculo independente das rotas fixas | script novo, sem reutilizar o código da Aira: [`experiments/continuum_v2/audit_historical.py`](../experiments/continuum_v2/audit_historical.py) → [`analysis/continuum_v2/audit_historical.json`](../analysis/continuum_v2/audit_historical.json). Mesmos arquivos com hash fixado e os **três** braços. | ver §2 |
| Configuração da bancada hoje | diagnóstico SSH somente leitura dos três equipamentos (§4) | ver §4 |
| Código de decisão LLM, controlador e runner históricos | leitura do código | ver §3 |

## 2. Cálculos da Aira: corretos, mas o recorte omite o resultado que mais importa

Os números Pi × Jetson da Aira estão corretos: 1.196 e 1.794 pares, com o Pi vencendo todos e G = 0 nos dois casos. O recorte, porém, **exclui o braço do desktop**, e esse é o braço que decide a interpretação:

| Demanda (blocos registrados) | Pi exec / ponta a ponta (ms) | Jetson exec / p.a.p. | Desktop exec / p.a.p. | Sleep programado do desktop | Vencedor por requisição, 3 braços | **Sem o sleep** |
|---|---:|---:|---:|---:|---|---|
| low (1.300 pts, 4 blocos, 1.196 req.) | 20,19 / 31,86 | 67,50 / 74,61 | **1,31** / 82,79 | 80 ms | Pi 1.196/1.196 | **desktop 1.196/1.196** |
| medium (5.100 pts, 6 blocos, 1.794 req.) | 86,08 / 100,28 | 268,86 / 276,65 | **4,91** / 86,18 | 80 ms | desktop 1.688, Pi 106 | **desktop 1.794/1.794** |

Achados:

- **A1. A oportunidade de decisão histórica era produzida pelo atraso artificial.** Sem os 80 ms, a CPU x86 do controlador domina as duas placas ARM por 15× a 55× em todos os 2.990 pares. Com os 80 ms, o vencedor passa a ser uma função quase determinística da classe de demanda. Na demanda baixa, o Pi domina. Na média, o desktop vence 94%. O pequeno G da demanda média (0,05–0,38 ms) aparece só quando o sleep existe. Conclusão: nenhum resultado histórico de "oportunidade", "ganho adaptativo" ou "escolha de infraestrutura" sobrevive à remoção do atraso. Isso reforça a suspensão proposta pela Aira e vai além dela. O problema não é só o rótulo "nuvem". **A heterogeneidade física sozinha não cria problema de binding com 1 req/s.** A oportunidade real só pode vir de filas e concorrência, de RTT real de WAN ou de variação de carga.
- **A2.** A frase "o Pi teve a menor latência em todos os 2.990 pares" é verdadeira só dentro do recorte de dois nós. O relatório deve dizer explicitamente que, na demanda média, o braço excluído venceu 94% das requisições, mesmo com o sleep. Sem isso, um leitor pode concluir que o Pi é o melhor destino da bancada.
- **A3.** O desktop tinha um slot e afinidade à CPU 7, mas compartilhava a máquina com o cliente, o controlador e o servidor de verdade. A execução de 1,3 ms é otimista em relação a uma VM com vCPU compartilhada. Portanto, a comparação local também não prevê o desempenho de uma nuvem real.
- **A4. A sensibilidade de P2 (E0.6b) no subconjunto Pi/Jetson está correta.** TE-A −3,85, TE-B −3,84 e GB-rel-B −2,62 pp, com 8/8 blocos. Isso continua sendo **MAE da CPU estimada, não qualidade de binding**. P1 (regret) foi reprovada. A recomendação de manter a incerteza como braço secundário continua válida.
- **A5.** O resumo E-S (média das medianas por passo) confere. A ressalva de não transportar `service-v1` para destinos novos é correta.

## 3. Limitações da verificação estática (`site_check.py`) e do decisor LLM histórico

| # | Limitação | Consequência | Correção no continuum-v2 |
|---|---|---|---|
| L1 | O recibo é gerado por outro processo Python, não pelo worker que atende a porta | Um worker de outra máquina pode responder durante a execução | O worker agora devolve `identity` (hash de boot_id e machine-id) e `apps_sha256` no `info`. O runner v2 confere essa identidade **a cada execução** (`guards.check_live_identity`) |
| L2 | Só boot_id. Não há machine-id nem modelo de hardware | Não confirma que "mist" é um Pi 4 | O recibo traz machine-id com hash e o modelo de placa/CPU. O inventário declara `hardware_pattern`, conferido por `check_expected_model` |
| L3 | Lista fixa de campos de injeção | Um campo novo (`jitter`, `netem`, `wan_rtt`) passaria | Varredura **recursiva por padrão de nome**, incluindo strings de linha de comando (`guards.scan_injection`) |
| L4 | Não verifica `tc qdisc` | Um netem ou tbf no sistema operacional passaria | O recibo inclui as disciplinas de shaping detectadas. O runner recusa netem, tbf, htb etc. no controlador e nos workers |
| L5 | Restrito a `rate == 1`, `slots == 1`, low/medium, nomes fixos | Impede justamente os regimes com filas, onde existe oportunidade (A1) | Papéis e camadas declarados no inventário v2. A taxa e a concorrência ficam livres e são definidas pelo protocolo |
| L6 | Não integrado ao orquestrador (a Aira declara isso) | Depende de disciplina manual | `experiments/continuum_v2/runner.py` torna as verificações **obrigatórias** antes e durante cada execução |
| L7 | Decisor LLM histórico usa nomes reais (`cloud-luffyub`, `fog-jetson`) e ordem fixa | Os nomes induzem prioridades ("cloud" = rápido). A posição introduz viés | Rótulos A/B/C com permutação balanceada. Nenhum nome de camada chega ao modelo (teste `test_prompt_has_no_tier_or_hidden_state`) |
| L8 | No nível "uncertainty", o LLM recebia o custo esperado do modelo v2, que a calibração E-S mostrou **não descrever a bancada** | A concordância de 10/10 com a política de custo mede só a cópia da dica | O protocolo separa concordância de benefício. A referência de custo precisa ser validada empiricamente antes do uso |
| L9 | Não havia controle de atraso pareado. `decision_delay` era constante | Não separava a qualidade da escolha do custo de esperar | Nova política `paired_delay`: mesma heurística, mesmo snapshot, aplicada após a latência medida do LLM na mesma requisição e no mesmo bloco |
| L10 | O pedido do LLM não informava o tamanho/classe da requisição | O LLM não tinha a informação que torna a decisão dependente da classe | O `llm_v2` informa tamanho e prazo |
| L11 | A concorrência no Ollama não era medida | Com 10 req/s, o decisor de 35B saturou (registrado), sem caracterizar a fila | O benchmark mede a concorrência 2 e 4. O Ollama desta bancada processa em lote de forma limitada: com 4 chamadas simultâneas, a vazão do 35B passa de 2,6 para 3,7 decisões/s, mas a latência por chamada dobra (ver `LOCAL_LLM_CHARACTERIZATION.md`) |

## 4. Estado da bancada hoje (diagnóstico não destrutivo, 22/12, ~11:42)

| | LuffyUB (controlador) | Pi 4 (Mist) | Jetson Nano (Fog) |
|---|---|---|---|
| SO / kernel | Ubuntu 26.04.1 / 7.0.0-48 | Debian 13 / 6.18.50-rpi | Ubuntu 18.04.5 / 4.9.337-tegra |
| CPU | 8 CPUs x86 (0,6–5,76 GHz, governor `powersave`) | 4× A72, `ondemand`, 1,0 GHz ocioso (máx. 1,5) | **2 núcleos online** (modo 5 W), 921,6 MHz fixos |
| Memória / disco | 29 GiB / **raiz com 99% de uso (6,6 GB livres)** | 3,7 GiB / 35% | 3,9 GiB / 28% |
| Temperatura / throttling | GPU 42–47 °C | 40 °C, `throttled=0x0` | 27–50 °C |
| Rede até o controlador | — | **Wi-Fi (wlan0)**, RTT ICMP 4,4/6,5/16,8 ms (mín./média/máx.) | Ethernet 1 Gb/s, RTT 0,69/0,73/0,84 ms |
| Relógio | chrony, estrato 3, desvio de 0,2 ms | timesyncd → LuffyUB, offset −0,76 ms, jitter de 1,0 ms | timesyncd ativo, sincronizado |
| Shaping (`tc`) | nenhum | nenhum | nenhum |
| Processos FreshBind | nenhum | 0 | 0 |
| Código implantado | — | `apps.py` com hash igual ao do repositório (`ef0e7c67…`) | igual |
| Python | 3.14.4 | 3.13.5 | 3.6.9 |
| Ollama | 0.40.13. Modelos: qwen3.6:35b (Q4_K_M), qwen2.5:1.5b (Q4_1), qwen3-embedding, `placement-ctl-qwen3-1.7b` (**de outro projeto, não usado**) | — | 0.5.13 |
| GPU | R9700 (gfx1201, 32 GiB). Ociosa e sem processos antes do benchmark | — | — |

Achados novos:

- **A6. O Pi está em Wi-Fi e isso não aparece em nenhum relatório** (busca por "wi-fi/wlan/wireless/sem fio" sem resultado). É plausível que essa já fosse a configuração das campanhas históricas: a diferença entre ponta a ponta e execução foi de 11,7 ms no Pi contra 7,1 ms no Jetson. Não é possível confirmar isso retrospectivamente. Para Mist, Wi-Fi é realista, mas precisa ser declarado como **fator de transporte**. A variância do RTT (até 17 ms) é da mesma ordem dos ganhos discutidos, e o meio sem fio confunde camada computacional com transporte.
- **A7.** O disco do LuffyUB está 99% cheio. Isso é um risco para campanhas longas e para baixar novos modelos. Nenhum modelo foi baixado.
- **A8.** A sessão tmux `treino` executa apenas `watch -n 2 date`. Não havia inferência concorrente na GPU. Nenhuma sessão de outro projeto foi interrompida.
- **A9.** O DVFS continua sendo o fator dominante no Pi (`ondemand`, 1,0 GHz ocioso hoje contra 600 MHz registrados na E-S). Os governors precisam ser registrados por sessão, sem alterá-los, porque mudar a configuração administrativa exige aprovação.

## 5. Classificação dos experimentos anteriores

Legenda: **V** válido sem mudança. **R** válido no escopo local, com reinterpretação obrigatória. **S** suspenso para qualquer alegação de infraestrutura, a refazer. **A** rascunho a arquivar.

| Experimento | Dependência da antiga "nuvem" | Classe | Ação |
|---|---|---|---|
| E0.1–E0.4 | Nenhuma (telemetria e estimação) | V | — |
| E0.5 (negativa), E0.6a, E0.6b P2 | O desktop aparece como dispositivo de **telemetria**, não de serviço | V/R | Manter. Chamar de "desktop x86", nunca de nuvem |
| Utilidade decisional da E0.6a (simulação com 3 nós) | Custos e RTT do nó "nuvem" | S | Refazer com perfis medidos no continuum-v2 |
| E0.6b P1 (regret, reprovada) | Destinos simulados | R | Manter a reprovação. Não reinterpretar como benefício |
| Replay e piloto de atualização seletiva | O desktop com sleep recebia as requisições "caras" | S | Valor apenas de mecanismo (reúso de observações). Sem alegação de ganho |
| Rotas fixas (low) e médias | Braço do desktop com 80 ms | S (3 braços) / R (Pi × Jetson) | O par Pi × Jetson é um controle de dominância descritivo. A oportunidade era artificial (A1) |
| Calibração E-S | Células do desktop | R (Pi/Jetson) / S (desktop) | Recalibrar por sessão nos destinos novos |
| Revisão de mistura de demanda | Ganho por classe vinha do sleep | S | Não transplantar |
| Smoke LLM (91 ms, 253 ms, 74,6 s) | Mede só o decisor | R | Substituído pela caracterização exploratória com anonimização |
| E1–E4 v1–v5, fatorial, adaptativo | Inventário com `emulated_rtt_ms: 80` | A | Arquivar. Matrizes novas em `configs/continuum_v2/` |

## 6. Vieses e riscos ainda abertos

1. **Seleção de cenário.** Agora que se sabe que a oportunidade exige filas, há o risco de escolher taxas e cargas "até o LLM ganhar". Mitigação: a taxa é fixada como fração **medida** da capacidade (ρ), por site, antes de qualquer execução com LLM. O critério de oportunidade é registrado (protocolo §6).
2. **Referência de regret.** O Oracle zero-latência usa o estado oculto. Na bancada física, o estado no despacho só é observável a posteriori, e a referência precisa ser validada empiricamente (rotas fixas pareadas no mesmo bloco).
3. **Modelo × local.** qwen3.6:35b local × modelo de API remota confunde modelo e localização. Isso está declarado na arquitetura. O controle parcial é o mesmo modelo local servido remotamente pela VM, se houver GPU, ou um modelo aberto equivalente em API.
4. **Snapshots sintéticos.** A caracterização da Fase 5 usa um gerador sintético balanceado por cota. Ele serve para medir latência, validade e viés do decisor, **não** para medir benefício de binding.
5. **Uso de IA.** Esta auditoria foi feita por um assistente (Claude Code) sobre o trabalho de outro assistente (Codex/"Aira"). A independência é parcial: a revisão dos autores continua obrigatória.

## 7. Reprodução

```bash
set -o pipefail
python3 experiments/review/local_scope.py | cmp - analysis/review/local_scope.json
python3 experiments/continuum_v2/audit_historical.py | cmp - analysis/continuum_v2/audit_historical.json
python3 -m unittest experiments.review.test_site_check experiments.continuum_v2.test_continuum
```
