# E1: auditoria cruzada da revisão independente (Aira, `ca3a756`)

**Data:** 22/12/2026.
- **Script:** `experiments/continuum_v2/e1_crossaudit.py`.
- **Resultado:** `analysis/continuum_v2/e1_crossaudit.json`, reprodutível com `python3 -m experiments.continuum_v2.e1_crossaudit`.
- **Dados e código congelados:** a revisão não alterou dados nem `e1_sim.py`/`e1_analyze.py`. O script verifica os
  prefixos SHA-256 registrados em `f150050`.
- **Integração:** os três commits da revisão (`45457d9`, `4c83f52`, `ca3a756`) entraram na branch experimental por
  *fast-forward*, sem alteração.

## Método

1. **Reprodução literal.** Rodei `python3 -m experiments.continuum_v2.e1_scope_audit` num worktree limpo de `ca3a756`.
   A saída é **byte a byte idêntica** a `analysis/continuum_v2/e1_scope_audit.json`.
2. **Reprodução independente.** Escrevi outro script, que não reutiliza nenhuma classe da revisão e usa métodos
   diferentes:
   - taxas recalculadas por semente, com três exposições explícitas;
   - ocupação do decisor medida pelos intervalos (t_ctx, wall);
   - um rastreador próprio para os cronogramas;
   - um replay com cronograma imposto em que a ordem de eventos no mesmo instante é **descoberta**, testando as duas
     ordens e mantendo a que reproduz o hash do prompt registrado (a revisão inferia essa ordem da fila de eventos).

## Verificação ponto a ponto

| Ponto | Revisão (Aira) | Reprodução independente | Veredito |
|---|---|---|---|
| Denominador das frequências | Agregador soma 3 sementes e divide por 330 s | Confirmado no código (`e1_analyze.summarise`: `len(calls)/(WARMUP+DURATION)` sobre chamadas concatenadas). Valores publicados 3,10/2,10/4,26 Hz = total/330. | **Confirmado.** Erro meu. |
| Aquecimento e encerramento | Chamadas fora de [30, 330) s entram na conta | TTL: 30 + 93 de 1023; CTX: 20 + 70 de 692; UNC: 49 + 145 de 1407 | **Confirmado** |
| Frequência correta (inícios na janela / 900 s) | 1,000 / 0,669 / 1,348 por s | idêntico | **Confirmado** |
| Inícios por pedido | 1,068 / 0,714 / 1,439 | idêntico. O publicado (1,21 / 0,82 / 1,67) incluía as chamadas fora da janela. | **Confirmado** |
| `LLM_sync` | não tratado | Publicado 2,55 Hz; correto **0,937 inícios/s** (843/900, a taxa de chegada) | **Achado adicional**, mesmo erro |
| Tempo de parede × ocupação da GPU | wall_ms não mede a GPU | Os logs só têm `wall_ms`, tokens, rótulo e hash; **nenhum campo de GPU**. Sem sobreposição de chamadas. Fração do tempo com o decisor ocupado: TTL 0,32–0,33, CTX 0,19–0,25, UNC 0,36–0,53, síncrono 0,32–0,34. | **Confirmado.** A coluna "GPU-s/req" do relatório original estava **mal rotulada**: é tempo de parede do decisor, não ocupação da GPU. |
| Divergência de cronogramas | TTL coincide; CTX e UNC divergem | TTL: 341 = 341 instantes, idênticos nas 3 sementes. CTX: 189–221 instantes comuns de 210–253. UNC: só 98–204 comuns de 401–559. | **Confirmado.** A afirmação do protocolo e do relatório ("mesmos gatilhos e mesma sequência de latências" ⇒ mesmo cronograma) é **falsa** para CTX e UNC. |
| Esgotamento das latências | 21 vezes, todas após o último pedido | 5 + 4 + 12 = 21. Nenhuma antes do último pedido e **nenhum pedido usou uma decisão de latência zero** (verificado pelo instante de contexto efetivamente usado). | **Confirmado**, sem impacto em J |
| Controles com cronograma fixado | médias 110,63/115,51 (TTL), 109,18/113,04 (CTX), 109,96/115,12 (UNC) | Idênticas. O replay do LLM reproduz os registros publicados nas 9 execuções; no TTL, os dois controles reproduzem **exatamente** os publicados. | **Confirmado** (os IC diferem só pela semente do bootstrap) |
| Decomposição de Δ (histórico + deriva na execução) | semente 203, 200 ms: 0,799 = −0,873 + 1,673 | idêntico | **Confirmado** |

## Achados adicionais desta auditoria

1. **Artefato de empate no gatilho de contexto (código meu).**
   - **Causa:** o refresh por idade máxima é agendado em t_ctx + 5 s. Quando o refresh anterior foi disparado por uma
     entrega, t_ctx + 5 s coincide **exatamente** com outra entrega do mesmo sítio, porque o intervalo é de 1 s.
   - **Efeito:** pela ordem de inserção na fila de eventos, o refresh roda antes da entrega e não a vê. Em seguida a
     entrega pode invalidar a decisão em voo.
   - **Frequência:** 45 de 692 refreshes (21/12/12 por semente).
   - **Avaliação:** não é erro de correção (é causal), mas desperdiça atualizações. O tratamento de empates da revisão
     está correto: a ordem que eu descobri pelos hashes coincide com a dela.
   - **Ação:** no E2, as idades máximas não serão múltiplos do intervalo e o desempate será explícito.
2. **A latência p50 publicada do LLM** incluía as chamadas fora da janela. O efeito é desprezível (p50 315–324 ms em
   qualquer recorte), mas a definição foi corrigida.
3. **Nenhum erro foi encontrado na implementação da revisão.**
   - Revisões negativas: o replay com cronograma fixo dela e o meu coincidem; o tratamento de empates está correto; os
     contrastes reproduzem os IC publicados.
   - Ressalva de nomenclatura: a "escolha ótima no estado anterior" usa o contrafactual exato no instante de contexto.
     Por isso conhece também as chegadas exógenas até RTT/2 depois do contexto. É o "vencedor no contexto, com
     clarividência curta", não apenas o "vencedor do estado".

## O que muda nas conclusões do E1

| Afirmação original (`CONTINUUM_V2_E1_RESULTS.md`) | Situação |
|---|---|
| Nenhuma política com LLM supera H_imm (IC acima de 0) | **Mantida**, para este modelo, prompt e cenário |
| "**Nem o Oracle antecipado vence**" / "nem a antecipação perfeita compensou" | **Retirada.** O controle era o vencedor do estado no contexto, que **não é** limite inferior para decisões antecipadas (ver Fase 2). Com cronograma fixado, a **EWMA antecipada** fica 3,9–5,2 ms abaixo desse controle e apenas +0,6 a +2,0 ms acima da EWMA imediata, com IC contendo 0. |
| "Custo da obsolescência S ≈ 18–21 ms" | **Requalificada.** É o regret do vencedor-no-contexto, que mistura obsolescência e qualidade da regra. O custo de antecipar a **EWMA** foi de apenas ~0,6–2,0 ms. |
| Decomposição antecipação × qualidade nos gatilhos CTX e UNC | **Inválida como publicada**, porque os cronogramas divergiram. Substituída pela análise com cronograma fixado, que é condicional ao cronograma realizado pelo LLM. |
| Frequência de atualização, chamadas/pedido, GPU-s/pedido | **Corrigidas** (tabela abaixo) |
| A heurística decide melhor que o LLM no mesmo cronograma | **Mantida e estendida a CTX e UNC:** −13,3 [−22,3; −5,9] e −11,2 [−25,2; −2,0] |
| Uma semente por RTT | **Limitação confirmada:** RTT e semente confundidos. O E2 cruza os dois. |

### Métricas de custo corrigidas (janela de chegadas [30, 330) s, 3 sementes, 900 s de exposição, 843 pedidos)

| Política | Hz publicado | **Inícios/s** | Inícios/pedido (publicado → correto) | Tempo de parede do decisor por pedido (s) | Fração do tempo com decisor ocupado |
|---|---:|---:|---:|---:|---:|
| LLM_sync | 2,55 | **0,937** | 1,00 → 1,00 | 0,346 | 0,32–0,34 |
| A_LLM_ttl | 3,10 | **1,000** | 1,21 → 1,068 | 0,348 | 0,32–0,33 |
| A_LLM_ctx | 2,10 | **0,669** | 0,82 → 0,714 | 0,236 | 0,19–0,25 |
| A_LLM_unc | 4,26 | **1,348** | 1,67 → 1,439 | 0,469 | 0,36–0,53 |

### Cronograma fixado (médias de J em ms; diferenças pareadas com IC95 por bootstrap em blocos de 30 s)

| Gatilho | LLM | EWMA antecipada | Vencedor no contexto | EWMA ant. − LLM | EWMA ant. − vencedor | EWMA ant. − EWMA imediata |
|---|---:|---:|---:|---|---|---|
| TTL | 125,49 | 110,63 | 115,51 | −14,86 [−21,92; −8,56] | −4,88 [−8,31; −1,83] | +2,03 [−0,57; 4,48] |
| CTX | 122,51 | 109,18 | 113,04 | −13,34 [−22,27; −5,93] | −3,86 [−7,69; −0,41] | +0,58 [−0,15; 1,61] |
| UNC | 121,17 | 109,96 | 115,12 | −11,21 [−25,21; −2,00] | −5,16 [−13,06; 0,41] | +1,36 [−0,16; 3,14] |

Todas essas comparações são **post hoc e exploratórias**, sem ajuste de multiplicidade, e condicionais ao cronograma
realizado pelo LLM.

## Correções integradas

- Os dados e scripts congelados do E1 **não foram alterados**. As correções estão em scripts novos e neste relatório.
- `CONTINUUM_V2_E1_RESULTS.md` e `CONTINUUM_V2_DSTAR_THEORY.md` receberam seções de **errata** no fim, sem apagar o
  texto original.
- A revisão matemática (Fase 2) está em `CONTINUUM_V2_DSTAR_THEORY.md` §8–§12.
