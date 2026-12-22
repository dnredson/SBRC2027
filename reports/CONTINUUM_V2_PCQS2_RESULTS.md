# P-CQS v2: resultados do piloto físico (sessão `PCQS2-S20261222`, 22/12/2026)

> **Protocolo:** congelado e publicado antes da coleta (`df4f1c2`; hashes em `configs/continuum_v2/pcqs2.freeze.json`).
> A correção de sinal de C1/C2 e as demais correções de implementação estão registradas no §10 do
> [protocolo](CONTINUUM_V2_PCQS2_PROTOCOL.md), antes da primeira execução.
>
> **Análise:** `pcqs2_analyze.py`, congelado e executado sem alterações. Saída em
> `analysis/continuum_v2/pcqs2_PCQS2-S20261222.json`.
>
> **Dados brutos:** `data/continuum_v2/pcqs2/PCQS2-S20261222/`, com 28 arquivos gzip, `run_log.jsonl` (sha256 por
> arquivo) e `console.log`.
>
> **Bancada:** Pi 4 (borda, Wi-Fi) e Jetson Nano (névoa, Ethernet) na rede real. O LuffyUB foi apenas controlador e
> gerador de carga. Sem sudo, netem, atraso artificial, API, VM ou GPU.

## 1. Execução

| Item | Resultado |
|---|---|
| Execuções | **28/28**: 8 dev, 12 screen e 8 de instrumentação (4 pares ABBA), na ordem do plano (`c891b5f2…`) |
| Duração | ≈ 2 h 40 min (378–386 s por execução principal; 168–170 s por execução de instrumentação) |
| Falhas de pedido | **0** em todas as execuções (limite: 1%) |
| Violações de invariante | **0** (`n_run ≤ 1`; `n_run + n_wait + n_end = q_n` em todas as mensagens) |
| Temperatura máxima | Pi 48,2 °C, Jetson 45,0 °C (limite: 80 °C); sem throttling corrente |
| Interrupções | Nenhuma |
| Integridade | 28/28 arquivos conferem com o sha256 registrado na coleta |
| Reprodutibilidade | A reanálise produziu o JSON **byte a byte idêntico** (sha256 `7489452ab08574e9…`) |
| Carga realizada (execução 0, ρ = 0,8, pi_heavy) | Utilização Pi 0,79 e Jetson 0,30, como planejado |

## 2. Mitigação da porta FIFO: implementação e validação

- **Implementação:**
  - a porta explícita foi removida e os pedidos entram direto na fila interna do pool, que fica preservada;
  - cada processo filho grava o início e o fim do job num arquivo próprio em tmpfs, com uma `pwrite` de 64 bytes e o
    token repetido;
  - o worker lê esses registros a cada leitura de fila e observa os estados aguardando, executando e encerrado.
- **Testes:** 111 testes passam. Incluem carga concorrente com 150 leituras e o invariante exato em todas, além da
  remoção do diretório no SIGTERM. A sintaxe é compatível com Python 3.6.
- **Validação nos dispositivos:** o invariante vale nos dois. O diretório tmpfs é removido ao parar o worker e não
  restam processos.
- **Implantação:** rollback `20261222-pcqs2`.

## 3. Custos reais da instrumentação (bloco I, ρ = 0,8 balanced, 4 pares ABBA)

| Custo | Desligada | Ligada | Diferença |
|---|---|---|---|
| Bytes por mensagem de telemetria | 386–396 | 606–621 | **+57%** |
| Tempo da estimativa (mediana por par) | — | Pi 73–106 µs; Jetson 175–423 µs | — |
| CPU do agente | Pi 0,7%; Jetson 1,4–1,9% | Igual | não detectável |
| Execução por pedido (ligada − desligada, IC 95%) | | | Pi −0,15 [−0,31; 0,02] e −0,48 [−1,39; 0,44] ms; Jetson −0,43 [−1,04; 0,18] e −1,44 [−4,46; 1,59] ms |
| **Latência do cliente** (16 pares, site × classe) | | | **−93,6 [−149; −38] ms** |

- **Latência do cliente: a diferença não é atribuível à instrumentação.**
  - Na condição escolhida para o bloco I, as filas a ρ = 0,8 explodem por rajadas: G médio de 2,1 s nas execuções
    screen dessa condição.
  - A diferença vem toda da espera, enquanto a execução não muda. Por par, site e classe, os ICs individuais vão de
    ±150 a ±200 ms.
  - Conclusão: o bloco I **não tem resolução** para um custo da ordem de 3 ms. O critério (a) passa formalmente
    (média < 3 ms) e também pela via alternativa ("mitigação implementada e testada"). O que se pode afirmar é
    **ausência de custo detectável na execução (|Δ| ≲ 1,5 ms)** e ausência de aumento na CPU do agente.
- **A/B por loopback, antes da coleta (2 pares, apenas teste de software):** +0,16 e +2,8 ms na latência do cliente;
  inconclusivo.
- **Comparação com a v1 da instrumentação:** a porta FIFO custava +4–8 ms no smoke test. A mitigação elimina esse
  mecanismo, mas o piloto não mede o custo residual com precisão melhor que dezenas de ms.

## 4. Oportunidade de decisão (critério b)

Na tabela, G = J(melhor destino fixo) − J(oráculo por sonda), na média das execuções screen.

| Condição | G (ms) | Fração de sondas em que o melhor ≠ destino constante |
|---|---:|---:|
| ρ 0,5 balanced | 118 | 0,23 |
| ρ 0,5 pi_heavy | 77 | 0,56 |
| ρ 0,8 balanced | 2 114 | 0,44 |
| ρ 0,8 pi_heavy | 40 | 0,31 |

- **A oportunidade existe e é grande:** o critério (b) passa nas 4 condições.
- **Melhor fixo escolhido no dev:** borda (`fixed:mist`).
- **Melhor imediata convencional escolhida no dev:** `count_mix@0,25`, com diferença de 1,3 ms para `count_cls`.
- As regras de fila capturam a maior parte da oportunidade. No dev, os níveis de J são: as 4 regras a 0,25 s entre 509
  e 512 ms; `fixed:mist` 1 691 ms; `fixed:fog` 6 560 ms.

## 5. Hipóteses

C = J[a] − J[b] em ms; **positivo = vantagem do trabalho**. Valores: média das 3 execuções screen, com IC t de 95% e
p de Holm sobre C1–C4 por condição.

| Condição | C1 (0,25 s) | C2 (1 s) | C3 = C1 − C2 | C4 |
|---|---|---|---|---|
| ρ 0,5 balanced | −2,5 [−10,8; 5,8] | −23,9 [−61,2; 13,5] | +21,4 [−8,1; 50,8] | −4,8 [−15,8; 6,2] |
| ρ 0,5 pi_heavy | −3,2 [−17,1; 10,8] | **−29,6 [−31,8; −27,5]**, p_Holm 0,001 | **+26,4 [14,5; 38,4]**, p_Holm 0,032 | −5,7 [−17,6; 6,2] |
| ρ 0,8 balanced | +3,1 [−17,6; 23,9] | −8,4 [−28,3; 11,4] | +11,6 [−5,4; 28,5] | −0,6 [−24,3; 23,2] |
| ρ 0,8 pi_heavy | −2,2 [−10,7; 6,4] | −49,5 [−91,4; −7,7], p_Holm 0,125 | +47,4 [10,4; 84,3], p_Holm 0,125 | −4,2 [−10,1; 1,8] |

| Hipótese | Resultado |
|---|---|
| **H1:** `count_mix − work_age` > 0 a ρ 0,8 pi_heavy, para baixa e média | **Não sustentada.** C1 baixa −4,8 [−25,0; 15,4]; média +0,6 [−3,7; 4,9]. |
| **H2:** `count_cls − count_mix` > 0 na classe baixa, ≈ 0 na média | **Não sustentada.** Na classe baixa o sinal é oposto em 3/4 condições: a ρ 0,5 pi_heavy, −7,0 [−12,9; −1,1]. |
| **H3:** C3 ≤ 0 (a vantagem do trabalho não diminui com T) | **Refutada no sentido oposto.** C3 > 0 nas 4 condições; significativo após Holm a ρ 0,5 pi_heavy. A vantagem cai com T, porque `work_age` piora muito a 1 s. |
| **H4:** equivalência (\|C\| < 1 ms, TOST 90%) a ρ 0,5 balanced | **Equivalência não demonstrada.** C1 [−8,1; 3,1]; C2 [−49,2; 1,5]; C4 [−12,3; 2,6]. |
| **H5:** `work_age@1` ≤ `count_mix@T_eq` (T_eq = 0,75 s) | **Refutada.** `work_age@1` é 13–51 ms pior: +31,2 [28,6; 33,8] a ρ 0,5 pi_heavy; +51,4 [8,6; 94,2] a ρ 0,8 pi_heavy. |
| **H6:** vários slots | **Não testável no plano aprovado**, porque todas as execuções usam 1 slot. Resta só a evidência descritiva do smoke test. |

**Leitura descritiva**, a partir dos níveis já produzidos pela análise congelada; não é teste novo:

- **A perda a 1 s vem da correção de idade pré-registrada, `max(0, q_wnext − idade)`, e não da telemetria de
  trabalho.**
  - `work@1 − count_mix@1` fica entre −0,7 e −8,2 ms (o trabalho é um pouco melhor).
  - `work_age@1 − work@1` fica entre +16,6 e +50,2 ms.
  - Com informação de 1 s, subtrair a idade zera a espera estimada da borda carregada e atrai sondas para ela.
- **Qualidade da estimativa:** a mediana do MAE da espera, entre as execuções screen, cai com o trabalho
  remanescente.
  - Pi: 68 ms com trabalho contra 200 ms com contagem × serviço.
  - Jetson: 63 contra 91 ms.
  - **A estimativa melhor não se converte em decisão melhor:** a 0,25 s, `work − count_mix` fica entre −0,7 e
    −5,2 ms, dentro do ruído entre execuções.

## 6. Critérios de avanço (§7, sinal corrigido)

| Critério | Resultado | Leitura |
|---|---|---|
| **(a)** custo na latência do cliente < 3 ms, ou mitigação implementada e testada | **Passa formalmente** | A mitigação foi implementada e testada. A medição física não tem resolução (§3). |
| **(b)** G ≥ 5 ms em pelo menos uma condição | **Passa** | G de 40 a 2 114 ms. |
| **(c)** C1 ou C2 ≥ +1 ms em pelo menos uma condição | **Passa por um único ponto frágil** | C1 = +3,1 a ρ 0,8 balanced, com IC [−17,6; 23,9]. Nas outras 3 condições C1 < 0, e C2 < 0 nas 4. |
| **(d)** n ≤ 10 execuções por condição | **Reprovado** | O maior desvio-padrão entre execuções é 15,2 ms (C3, ρ 0,8 balanced). |
| **Avanço** | **REPROVADO** | Exige (a)–(d). |

## 7. Dimensionamento da confirmação

Fórmula pré-registrada: n = ⌈((z₀,₉₇₅ + z₀,₈)·sd / δ)²⌉ + 1, com δ = 2 ms.

| Base | sd (ms) | n por condição |
|---|---:|---:|
| C1, C2 e C3, máximo (critério pré-registrado) | 15,2 | **452** |
| Só C1, pior condição | 6,6 | ≈ 87 |
| Só C1, melhor condição | 2,7 | ≈ 16 |

- Com 4 condições e ~6,3 min por execução, a confirmação do critério pré-registrado custaria **≈ 190 h de bancada**.
- Mesmo restrita a C1 na pior condição, custaria **≈ 37 h**.
- O teto do protocolo era n ≤ 10 (≤ 4,5 h).

## 8. Recomendação consolidada

**Encerrar a linha "telemetria de trabalho remanescente como melhoria de decisão". Não executar a confirmação nem a
matriz B v3 condicionada a este piloto.**

**Fundamentos:**

1. **Critério de avanço reprovado.** O critério (d) falha por duas ordens de grandeza, e o (c) só passa por uma
   estimativa pontual cujo IC cruza zero.
2. **H1, H2, H3 e H5 não sustentadas, e H4 sem equivalência.** H3 e H5 são refutadas no sentido oposto ao proposto.
3. **A oportunidade de decisão é real (G ≥ 40 ms), mas a contagem simples a 0,25 s já a captura.** A informação mais
   rica melhora a estimativa da espera em 30–66% sem melhorar a decisão de forma detectável. Isso é coerente com o
   E2, em que a lacuna estava no modelo e não na contagem, e com a teoria (§13): VoI pequeno, perto do erro de
   estimação.
4. **A correção de idade pré-registrada é prejudicial com informação de 1 s.** É um resultado negativo útil para o
   artigo.

**Para o artigo** (escopo congelado), relatar o P-CQS v2 como resultado negativo pré-registrado:

- a oportunidade medida (G);
- a melhora da estimativa sem ganho de decisão;
- o custo da instrumentação (+57% bytes, < 0,5 ms de CPU de estimativa, nenhum custo detectável na execução);
- a refutação de H3 e H5;
- H6 como não testada.

Nenhum experimento adicional é proposto.
