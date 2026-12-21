# Estado do projeto em 21/12/2026 (após a E0.6b)

**Artigo:** *Context and Uncertainty-Aware Service Binding in the IoT Computing Continuum* (título revisado em 21/12). FreshBind é só o identificador interno do projeto.

**Branch experimental:** `freshbind/e04-e1`, publicada no GitHub. A chave SSH `luffyub-sbrc2027` foi instalada pelo pesquisador. A `main` é do manuscrito e não é alterada por este trabalho.

## Dispositivos (verificação de 21/12; ver `reports/OPERATIONAL_BLOCKERS.md`)

- **ROS** (Pi 4, Python 3.13.5): SD em rw, 0 erros ext4, sem erros de I/O, `throttled=0x0`.
  - Teve **desligamentos abruptos recorrentes** (boots de 11, 14 e 20/12), com recuperação limpa. A causa não foi identificada.
- **Jetson Nano** (Python 3.6.9, modo de 5 W): ok.
  - O código novo roda com paridade numérica.
  - Ollama 0.5.13 na LAN.
- **LuffyUB** (controlador e Cloud; o processo vê 8 CPUs): Ollama 0.40.13 só no endereço de LAN do LuffyUB (porta 11434; ver `ollama_url` no inventário local), na GPU R9700.
- **Relógios:** ROS −1,9 ms e Jetson −2,1 ms frente ao LuffyUB. A meta da E1 é 1 ms; falta apontar o NTP dos nós para o LuffyUB (sudo).

## Linha experimental

| Etapa | Situação |
|---|---|
| E0.1 | piloto |
| E0.2 | 5 campanhas (desenvolvimento) |
| E0.3/E0.4 (exploratórias) | GB A3 escolhido; o histórico não contribuía |
| **E0.5** (confirmatória, pré-registrada) | **negativa**: os modelos v0 não generalizam para outros níveis de CPU (GB A3 +2,35 pp contra Age-only, 0/9 blocos) |
| **E0.6a** (exploratória; reutiliza a E0.5) | estimadores v1 de incerteza com features **relativas**; `reports/E06A_RESULTS.md` |
| **E0.6b** (confirmatória, pré-registrada) | **P1 reprovado, P2 aprovado** (`reports/E06B_RESULTS.md`). 120/120 execuções válidas. TE-B −3,80 pp contra Age-only em 12/12 blocos (ECE 0,24 pp), mas sem redução detectável de regret (IC contêm 0). Pela tabela pré-registrada, a incerteza vira **braço secundário** na E1. Errata da regra de decisão (exceção "só (b)" e promoção cruzada TE-A→TE-B) em `reports/E06B_PROTOCOL_ERRATUM.md`, **sem impacto**. A função de decisão v2 (`experiments/e06b/decision_v2.py`) é separada e testada nas 32 combinações. |
| Replay de atualização seletiva (Aira, exploratório) | integrado em 21/12 (`reports/REFRESH_SCREEN.md`). **Auditoria independente** em `reports/REFRESH_SCREEN_AUDIT.md`: implementação correta e reprodução byte a byte, mas (A1) no replay a telemetria periódica mais frequente domina a sondagem com reutilização, (A2) o ganho vem de ~1% das decisões em CPU ≥ 95% e (A3) o Jetson quase nunca é escolhido. |
| **Piloto de atualização seletiva** (exploratório, 16 execuções) | canal de sondagem, armazenamento de observações e reutilização implementados e testados. Protocolo registrado **antes** da coleta (`experiments/refresh_pilot/PILOT_PROTOCOL.md`). Coleta aguarda o NTP (sudo do pesquisador) e a bancada sem carga interativa. |
| E1–E4 | matriz v5 proposta (`reports/E1_E4_PROTOCOL.md`), **precisa de revisão final à luz da E0.6b**. **Não autorizada.** |

## E0.6a em uma linha por achado

- **Auditoria.**
  - O LOGO e o LODO tinham **vazamento de agendamento exógeno** entre dispositivos (o agendamento da E0.5 não depende do dispositivo). Foram preservados, e acrescentei o LOSO e o LODSO, sem vazamento.
  - Causalidade, regularidade da amostragem e equivalência entre a implementação offline e o dispositivo (≤ 0,20 pp) foram verificadas.
  - O grid de GB ficou no limite.
- **Estimação (LOSO).** TE-A, TE-B e GB relativo reduzem o MAE frente ao Age-only em **2,5–3,1 pp em 14/14 grupos**. No esquema mais estrito (LODSO), o **TE-A sem parâmetros empata ou vence o GB**.
- **A CPU absoluta prejudica sob mudança de nível** (LOLO: 13,6–17,3 pp contra ~9,7 das variantes relativas).
- **Não há ganho nas rajadas nem no perfil aleatório.** O ganho vem de reconhecer regimes calmos e periódicos, a partir de 5 s.
- **Utilidade decisional** (simulação offline, 3 nós, 30 s; regret frente ao Oracle):
  - Last Value: 73,6%;
  - incerteza TE-B (7 B): 49,9%;
  - CPU reconstruída: 40,1%;
  - **CPU reconstruída + incerteza: 31,7%**;
  - v0: 88,3%.
- **Custo.**
  - TE-A/TE-B: 3–102 µs por chamada no Jetson/Pi; atualização do descritor de 56 µs por amostra no Jetson; payload de 7 B.
  - GB v1: 1,2 ms (Pi) e 3,8 ms (Jetson).

## Artefatos congelados (somente leitura)

- `models/freshbind-v0`: GB A3, RF A3, GB A6, Stat e referências. Reprovados na E0.5.
- `models/freshbind-v0-addendum`: Age-only Ridge e constante.
- **`models/freshbind-v1`**: Age-only v1, TE-A, TE-B (7 B), GB-rel-B (primário), GB-rel-A (secundário) e CPU-GB. Congelados **antes** de qualquer dado da E0.6b; hashes em `MANIFEST.json`.

## Testbed

O testbed implementa os 6 componentes; o runner tem isolamento entre execuções e aleatorização. Itens novos:

- descritor local no agente (`--local-descriptor`);
- políticas v1 de custo esperado sob incerteza (`unc_age`, `unc_te_a`, `unc_te_b`, `unc_gb_rel`, `cpu_gb`, `cpu_unc_te_b`);
- **decisor LLM via Ollama** (`llm`), chamado fora do lock, com tempo de decisão registrado à parte da execução do serviço e fallback declarado.

Smoke do LLM, com decisão a quente:

| Modelo | Onde | Tempo por decisão | Concordância com a política de custo esperado |
|---|---|---:|---|
| qwen2.5 1.5B | GPU do LuffyUB | 91 ms | 0/15 |
| qwen3.6 35B (`think=false`) | GPU do LuffyUB | 253 ms | 10/10 |
| qwen2.5 1.5B | Jetson | **74,6 s** | — |

O smoke integrado a 10 req/s saturou o decisor de 35B, então a E4-LLM foi fixada em 2 req/s.

## Pendências do pesquisador

1. Revisar `reports/E06B_RESULTS.md`.
2. Aplicar os comandos de `reports/CLOCK_SYNC_COMMANDS.md` (NTP dos nós no LuffyUB); depois verifico offsets ≤ 1 ms.
3. Investigar os desligamentos do ROS e fazer imagem preventiva do SD (cartão de 11/2018).
4. Revisão final da matriz E1–E4 v5, com a incerteza como braço secundário, e decisão sobre a proposta adaptativa (`reports/ADAPTIVE_BINDING_PROPOSAL.md`). Nenhuma das duas foi iniciada.
5. Endereços de LAN removidos dos arquivos atuais em 21/12 (o histórico do git não foi reescrito). Os endereços ficam no inventário local, fora do git (`configs/testbed/inventory.json`: `ollama_url` e `ssh`), e em variáveis de ambiente (`FRESHBIND_OLLAMA_URL`, `FRESHBIND_SSH_ROS`, `FRESHBIND_SSH_JETSON`, além das de `CLOCK_SYNC_COMMANDS.md`).
6. **Bancada liberada para o outro projeto em 21/12:** nenhum processo do FreshBind nos 3 dispositivos e nenhum modelo carregado no Ollama. A E1 não começa sem a aprovação da nova matriz.

Uso de IA registrado em `reports/AI_USAGE.md`.
