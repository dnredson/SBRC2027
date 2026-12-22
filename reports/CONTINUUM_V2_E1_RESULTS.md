# E1: resultados do replay exploratório de decisões antecipadas

- **Sessão:** `E1-S20261222`, 22/12/2026.
- **Protocolo:** `CONTINUUM_V2_E1_PROTOCOL.md`, registrado e publicado no commit `f150050` **antes** da execução.
- **Dados:** `data/continuum_v2/e1/E1-S20261222/`.
- **Análise:** `analysis/continuum_v2/e1_E1-S20261222.json`, gerada por `e1_analyze.py` com sementes fixas, que a reproduz.
- **Figuras:** `reports/figures/e1_regret_E1-S20261222.png` e `e1_validity_E1-S20261222.png`.
- **Natureza:** exploratório, em mundo sintético. **Não é evidência física.**

## Resultado principal (negativo)

**Nenhuma forma de decisão com LLM superou a melhor heurística imediata. A antecipação também não superou o limite,
nem com decisor perfeito.**

O pré-registro define "antecipação supera" como J(A_LLM_g) < J(H_imm), com o IC95 da diferença pareada inteiramente
abaixo de 0. Isso **não ocorreu em nenhum gatilho**. Nos três gatilhos, o IC95 ficou inteiramente **acima** de 0.

## Tabela agregada (3 sementes, 843 requisições por política)

| Política | J (ms) | e2e p95 | Violação de prazo | Latência no caminho crítico | Reúso | Validade | Chamadas LLM/req | GPU-s/req |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| O_inst | 94,6 | 131 | 0,0% | 0 | — | — | — | — |
| **H_imm** (`ewma`) | **108,6** | 174 | 0,4% | 0 | — | — | — | — |
| A_H_ttl | 110,6 | 200 | 0,4% | 0 | 100% | 0,65 | — | — |
| A_O_unc | 112,3 | 195 | 0,6% | 0 | 56% | 0,73 | — | — |
| A_O_ctx | 112,4 | 219 | 0,6% | 0 | 78% | 0,73 | — | — |
| A_O_ttl | 115,5 | 254 | 0,4% | 0 | 100% | 0,71 | — | — |
| A_LLM_unc | 121,2 | 211 | 0,7% | 0 | 56% | 0,62 | 1,67 | 0,54 |
| A_LLM_ctx | 122,5 | 271 | 0,9% | 0 | 77% | 0,66 | 0,82 | 0,27 |
| A_LLM_ttl | 125,5 | 271 | 0,9% | 0 | 100% | 0,61 | 1,21 | 0,40 |
| O_sync_lat | 1182 | 884 | 28,0% | 718 ms | — | — | — | — |
| LLM_sync | 1220 | 915 | 35,1% | 718 ms | — | — | 1,00 | 0,35 |

Notas:
- **Validade:** concordância do rótulo em cache com o Oracle no instante do despacho.
- **Reúso:** fração de requisições atendidas pelo cache. O restante foi para o *fallback* `H_imm`.
- **LLM:** latência p50 de 315–324 ms e p95 de 360–374 ms. Nenhuma resposta foi inválida.
- **Frequência de atualização:** 3,1/s (TTL), 2,1/s (CTX) e 4,3/s (UNC).

## Contrastes pareados (diferença de J em ms, IC95 por bootstrap em blocos de 30 s)

| Contraste | Diferença | IC95 | Leitura |
|---|---:|---|---|
| H_imm − O_inst | +14,0 | [10,1; 18,5] | regret da melhor heurística (R_h) |
| A_LLM_ttl − H_imm | +16,9 | [10,5; 24,8] | pior que a heurística |
| A_LLM_ctx − H_imm | +13,9 | [6,3; 23,3] | pior |
| A_LLM_unc − H_imm | +12,6 | [4,0; 26,5] | pior |
| A_O_ttl − H_imm | +6,9 | [4,0; 10,0] | **nem o Oracle antecipado vence** |
| A_O_ctx − H_imm | +3,8 | [0,4; 7,8] | idem |
| A_O_unc − H_imm | +3,7 | [−0,0; 9,1] | idem (IC toca 0) |
| A_O_g − O_inst (antecipação/obsolescência) | +17,7 a +20,9 | ≥ 12,2 | custo de decidir com estado de ~0,3–1,3 s atrás |
| A_LLM_g − A_O_g (qualidade sob antecipação) | +8,9 a +10,1 | TTL/CTX > 0; UNC [−1,6; 22,8] | o LLM decide pior que o Oracle |
| A_H_ttl − A_LLM_ttl (qualidade, mesmo cronograma) | **−14,9** | [−22,6; −8,6] | **a heurística decide melhor que o LLM** |
| O_sync_lat − O_inst (latência síncrona) | +1088 | [417; 2452] | domina tudo |
| LLM_sync − O_sync_lat (qualidade síncrona) | +37,7 | [31,5; 44,9] | |
| LLM_sync − A_LLM_g (benefício da antecipação para o LLM) | +1094 a +1099 | ≥ 424 | antecipar resolve o problema da latência… |

A antecipação resolve o problema da latência: com o mesmo modelo, J cai de 1220 para cerca de 122 ms. **Mas ela não
alcança H_imm**, por dois motivos de tamanho semelhante, ambos maiores que o ganho disponível (R_h = 14 ms):
1. **custo da obsolescência:** S ≈ 18–21 ms, mesmo com Oracle;
2. **qualidade inferior à da heurística:** ≈ 9–15 ms.

## Validade ao longo do tempo

Validade por idade da decisão no momento do uso (concordância com o Oracle no despacho):

| Política | 0–0,5 s | 0,5–1 s | 1–2 s | > 2 s |
|---|---:|---:|---:|---:|
| A_O_ttl | 0,71 | 0,74 | 0,65 | — |
| A_H_ttl | 0,64 | 0,66 | 0,64 | — |
| A_LLM_ttl | 0,61 | 0,60 | 0,60 | — |
| A_LLM_ctx | 0,71 | 0,62 | 0,60 | 0,72 |
| A_LLM_unc | 0,70 | 0,64 | 0,59 | 0,55 |

- Mesmo **decidida com o estado verdadeiro**, a escolha só coincide com a do Oracle no despacho em ~71% dos casos depois
  de 0–0,5 s. Com telemetria a 1 s, a vida útil de uma decisão é menor que a menor idade possível (latência do LLM
  ≈ 0,32 s mais o ciclo de atualização).
- As decisões do LLM perdem pouca validade com a idade, porque já começam baixas, perto de 0,6.

## Por semente (J em ms)

| Semente (RTT da nuvem) | O_inst | H_imm | A_H_ttl | A_O_ttl | A_O_ctx | A_O_unc | A_LLM_ttl | A_LLM_ctx | A_LLM_unc | LLM_sync |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 201 (60 ms) | 73,8 | 78,3 | 77,4 | 80,0 | 79,5 | 78,2 | 104,3 | 92,5 | 83,6 | 2709 |
| 202 (90 ms) | 99,4 | 112,0 | 115,1 | 128,1 | 123,6 | 123,4 | 122,6 | 124,7 | 114,6 | 565 |
| 203 (120 ms) | 107,9 | 131,4 | 134,9 | 133,7 | 129,8 | 130,8 | 146,6 | 146,2 | 160,0 | 583 |

- O padrão se repete nas três sementes.
- Única exceção descritiva: na semente 203, o Oracle antecipado CTX/UNC (129,8 e 130,8) fica um pouco abaixo de
  H_imm (131,4). Não há teste por semente.
- Na semente 201, `LLM_sync` reflete **uma** chamada real de 19,9 s, provavelmente uma interrupção do servidor local; a
  causa não foi determinada. Ela represou a fila do decisor. As sementes 202 e 203, sem esse evento, continuam piores
  que H_imm por um fator de 5.

## Teste da teoria

| Semente | R_h (ms) | d\* (ms) |
|---|---:|---:|
| 201 | 4,47 | 4,19 |
| 202 | 12,64 | 12,83 |
| 203 | 23,49 | 23,85 |

- Γ = 0 até 200 ms.
- Δ é pequeno: 5 de 24 IC excluem 0, todos positivos e ≤ 1,8 ms.
- d\* ≈ R_h, com excesso nominal de 0,2–0,4 ms em duas sementes, compatível com Δ > 0 pequeno.
- Detalhes em `CONTINUUM_V2_DSTAR_THEORY.md` §6.
- A violação nominal está **registrada**, como o protocolo exige.

## Desvio de protocolo (registrado)

- **O que aconteceu:** entre ~13:28 e 13:38:25, um processo de análise meu, com BLAS multithread, rodou ao mesmo tempo
  que o E1 no controlador. A p50 do LLM subiu de 310 para 365–402 ms.
- **Correção:** as políticas afetadas foram **repetidas** depois que a interferência cessou, junto com os controles que
  reutilizam suas sequências de latência:
  - semente 201: A_LLM_{ttl,ctx,unc}, A_O_{ttl,ctx,unc} e A_H_ttl;
  - semente 202: LLM_sync, O_sync_lat, A_LLM_{ttl,ctx}, A_O_{ttl,ctx} e A_H_ttl.
- **Preservação:** as execuções contaminadas foram mantidas intactas em `data/continuum_v2/e1/E1-S20261222/contaminated/`.
  O efeito vai na mesma direção nas duas versões. Por exemplo, A_LLM_unc na semente 201 deu 93,0 contaminado e 83,6 limpo,
  ambos piores que H_imm (78,3).
- **Pendência:** a repetição sobrescreveu `meta.json`. As constantes e o hash do código são os mesmos; muda só o horário
  de início.
- **Prevenção:** o script de teoria agora fixa BLAS em uma thread.

## Implicações para a matriz B (revisão recomendada, não executada)

1. **Braços LLM síncronos** (`llmq_temp`, `llmq_unce`):
   - com d ≈ 0,32 s e d\* ≈ 4–24 ms, já se sabe que perdem;
   - recomendação: manter **um** deles como controle negativo e liberar o tempo dos demais.
2. **Braços antecipados:**
   - não incluir na matriz B confirmatória enquanto não houver indício de que S(ℓ) < R_h;
   - no E1, nem o Oracle antecipado chegou lá.
   - Antes, rodar um **E2 offline** barato, sem LLM:
     - curva S(ℓ) do Oracle antecipado com idade fixa;
     - telemetria mais frequente (0,25 s);
     - decisões *por classe/contexto*;
     - acionamento seletivo (só em S onde R_h(S) seja alto);
   - pré-registrar o E2 antes.
3. **Heurísticas `q_*` com telemetria de fila:** continuam sendo o braço com maior chance de valor prático. São a
   prioridade da matriz B.

## Limitações

- Mundo sintético, calibrado no treino apenas quanto à diversidade de escolhas do Oracle.
- Uma única classe de requisição, um único modelo LLM e uma execução por semente.
- O Oracle antecipado só limita a antecipação **com o mesmo cronograma**.
- O desvio descrito acima.

---

## Errata (22/12/2026, após a auditoria independente e a auditoria cruzada)

Detalhes em `CONTINUUM_V2_E1_CROSSAUDIT.md`. O texto acima é mantido como foi publicado.

1. **Frequência de atualização, chamadas/pedido e "GPU-s/pedido" estavam errados.** O agregador dividia as chamadas
   somadas das 3 sementes por 330 s e incluía aquecimento e encerramento.
   - Valores corretos, em inícios/s na janela: síncrono 0,937; TTL 1,000; CTX 0,669; UNC 1,348.
   - Inícios por pedido: 1,000; 1,068; 0,714; 1,439.
   - A coluna "GPU-s/pedido" é **tempo de parede do decisor**. A ocupação da GPU não foi registrada.
2. **"Mesma sequência de latências" não implica mesmo cronograma.** Só no TTL os cronogramas coincidiram. Em CTX e
   UNC os controles A_O_ctx e A_O_unc tiveram cronogramas próprios, de modo que as decomposições "antecipação ×
   qualidade" publicadas para esses gatilhos são inválidas. A análise substituta, com cronograma fixado, é condicional
   ao cronograma do LLM.
3. **"Nem o Oracle antecipado vence" foi retirado.** O controle era o vencedor no instante do contexto, que não é limite
   inferior para decisões antecipadas. Com cronograma fixado:
   - a EWMA antecipada ficou 3,9–5,2 ms abaixo desse controle;
   - e apenas +0,6 a +2,0 ms acima da EWMA imediata, com IC95 contendo 0.
   O custo de **antecipar** uma boa heurística foi pequeno, e o "custo da obsolescência de 18–21 ms" refletia sobretudo a
   regra do vencedor.
4. **Mantido:** o LLM (qwen3.6:35b, prompt *uncertainty*) foi pior que H_imm em todos os gatilhos e pior que a EWMA
   antecipada com o mesmo cronograma (−11 a −15 ms, IC < 0).
5. **Limitação:** o RTT está confundido com a semente (uma por RTT).
6. **Artefato do gatilho CTX:** o refresh por idade máxima (5 s, múltiplo do intervalo de 1 s) coincide com entregas e
   roda antes delas. Afetou 45 de 692 refreshes.
