# FreshBind — estado em 07/12/2026, 23h (após calibração física e E0.5)

Branch `freshbind/e04-e1`. Commits desde `dad2f72`: `259a819` (E0.4 e testbed), `fefaf18` (**pré-registro da E0.5**, antes da coleta), `94c5a3b` (calibração física e smoke) e o commit desta atualização. **Ainda não publicados**: o GitHub não aceita a chave SSH disponível no LuffyUB.

## Dispositivos ([diagnóstico e calibração](reports/E05_PREP_DEVICES_CALIBRATION.md))

- **ROS** (Pi 4, Debian 13, Python 3.13.5): SD com raiz rw, sem erros ext4 e `throttled=0x0`. O boot atual fez recuperação após desmontagem não limpa, e a causa dos erros de 04/12 segue sem diagnóstico. Não houve intervenção.
- **Jetson Nano** (L4T R32.7.6, **Python 3.6.9**, modo de 5 W com 2 núcleos a 921,6 MHz, mantido por decisão do pesquisador): acesso SSH por chave. Código e modelos rodam com paridade numérica.
- **LuffyUB**: controlador e nó Cloud; o processo vê 8 CPUs.
- **Relógios**: offsets de +5,1 ms (ROS) e +2,0 ms (Jetson) frente ao LuffyUB. Corrigir antes da E1.
- O código fica em `~/freshbind-tb` nos nós. Os dados são transmitidos ao LuffyUB, sem gravação no SD.

## Calibração e smoke físico

- Serviço `agri_ts` (média): ROS 100 ms, Jetson 313 ms, LuffyUB 6,3 ms. Demandas recalibradas para 1.300, 5.100 e 20.000 pontos.
- RTT: 2,7 ms (ROS) e 6,1 ms (Jetson).
- GB A3 portátil: 106 µs (ROS), 405 µs (Jetson), 13 µs (LuffyUB).
- Smoke distribuído **v1 inválido**: falta de isolamento entre execuções, preservado como evidência. Após a correção, **v2: 7/7 execuções, 100% de sucesso**. A heterogeneidade torna o binding trivial com o custo antigo.

## Modelos (somente leitura)

`models/freshbind-v0` (E0.4) e `models/freshbind-v0-addendum` (Age-only Ridge e constante, congelados antes da E0.5). Nenhum foi alterado ou reajustado.

## E0.3 / E0.4 / E0.5

- E0.3/E0.4 (exploratórias, E0.2): o histórico não contribui; o ganho vinha de idade + última CPU.
- **E0.5** ([resultados](reports/E05_RESULTS.md), [protocolo pré-registrado](experiments/e05/PROTOCOL.md), [dados](data/e05)): 108 execuções físicas, 107 válidas. **Negativa.**
  - GB A3 − Age-only = **+2,35 pp** (0/9 blocos; Holm p = 0,027); FreshBind-Stat, +2,26 pp. O critério de utilidade **não foi atendido**.
  - Os modelos com última CPU acertam perto de 50%, o único nível do treino, e superestimam o risco a 20% e 75%, ficando piores que a constante.
  - O histórico piora sob mudança de distribuição (GB A6 − GB A3 = +0,95 pp).
  - O Age-only generaliza melhor, mas fica descalibrado nos intervalos longos.
  - **Não há suporte para alegar aprendizado de dinâmica temporal.**

## E1–E4

**Matriz v3** proposta ([protocolo](reports/E1_E4_PROTOCOL.md)):

- 360 execuções, ~45 h;
- estratégias RR, LV, EWMA, AoI-Aware e Oracle, com os FreshBind v0 só num bloco secundário pareado;
- nuvem de 1 núcleo com 80 ms de RTT emulado e custo por tempo esperado;
- taxas calibradas (85 req/s no centro).

**Aguardando aprovação científica. Nada da E1 foi executado.**

## Pendências do pesquisador

1. Cadastrar uma chave SSH do LuffyUB no GitHub (ou outra autenticação) para publicar os commits.
2. Apontar o NTP do ROS e do Jetson para o LuffyUB.
3. Decidir se haverá um FreshBind-ML v1 (treino em E0.2 + E0.5, com features invariantes ao nível), o que exigiria uma nova campanha confirmatória (E0.6).
4. Aprovar a matriz v3 ou a variante com 2 réplicas. Também é recomendável fazer uma imagem preventiva do SD do ROS.

Uso de IA registrado em [AI_USAGE](reports/AI_USAGE.md).
