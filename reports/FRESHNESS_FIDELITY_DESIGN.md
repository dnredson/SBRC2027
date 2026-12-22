# Desenho proposto: interação entre frescor da informação e fidelidade do modelo (rascunho para discussão, 22/12/2026)

> **Atualização (22/12/2026):** revisado em `FRESHNESS_FIDELITY_PILOT_PROPOSAL.md`, com um piloto fatorial 2 × 2 de variabilidade. Depois da calibração (`SERVICE_CALIBRATION_RESULTS.md`), a regra de cenário **falha com 1.300 pontos** (o ŝ prevê 0% de troca do melhor destino). Por isso o piloto não deve ser feito nesse cenário.

**Situação:** proposta. **Não autorizada.** Depende de dois passos: o diagnóstico de rotas fixas, que dá a variabilidade entre blocos e mostra se há um problema de decisão, e a calibração de serviço, que dá o modelo validado ŝ (`SERVICE_CALIBRATION_PROTOCOL.md`).

## Motivação

- No piloto, com o modelo v2, o reúso de sondas reduziu o regret **do modelo** (−8,1 ms em T30) e **aumentou** a latência real (+1,4 ms em T30-d0).
- Leitura possível: com um modelo infiel, informação mais fresca faz a política seguir o erro do modelo com mais fidelidade. No piloto, uma leitura antiga e baixa do Pi compensou uma curva que exagera a desaceleração (R4 da revisão).
- **Hipótese de interação (H-FF):** o efeito do frescor sobre a latência real depende da fidelidade do modelo. Ele é ≤ 0 (piora ou empata) com v2 e > 0 (ajuda) com ŝ validado.
- A alternativa nula também é informativa: se o frescor não ajuda nem com ŝ, o ganho da atualização seletiva não depende do modelo, e a linha de pesquisa precisa de outro cenário.

## Fatores centrais (2 × 2, mesmo calendário de sondas)

| | P4-descarta | P4-reúsa |
|---|---|---|
| **Modelo v2** | A | B |
| **ŝ validado (congelado)** | C | D |

- **Contraste de interação, por bloco:** I = (D − C) − (B − A), sobre a e2e do cliente. Também se reportam as violações de prazo e as falhas.
- **Efeitos simples:** reúso sob v2 (B − A) e reúso sob ŝ (D − C).
- **Ao lado:** a fidelidade realizada de cada braço, isto é, o erro do modelo no destino escolhido e a ordenação correta medida nas rotas fixas do mesmo bloco.

## Controles no mesmo bloco

1. **Melhor rota fixa**, escolhida **nos dados de desenvolvimento** (o diagnóstico e as sessões de calibração), nunca no teste.
2. **Telemetria periódica com orçamento de bytes no fio comparável** ao P4-reúsa: LV com o T que iguala os bytes/s medidos. A taxa de mensagens também é reportada, porque não é igualada.
3. **`none`** (LV com T = 30 s), como no piloto.

Com 6 braços por bloco, a ordem segue um quadrado de Williams de 6, com cada braço uma vez por posição e cada transição uma vez em 6 blocos. Se o número de blocos não for múltiplo de 6, a ordem do quadrado é aleatorizada por semente registrada.

## Cenário (regra registrada antes, sem ajuste para favorecer resultado)

- O experimento só faz sentido se **existir um problema de decisão**, isto é, se o melhor destino real mudar com a carga. Se o diagnóstico mostrar dominância do Pi em todos os regimes com 1.300 pontos, esse cenário serve só como controle de dominância.
- **Regra de escolha do cenário:** usando **só** os dados de desenvolvimento, escolher a demanda (e, se a calibração justificar, o mecanismo de carga M1 ou M2) em que o ŝ prevê troca do melhor destino em ≥ 20% do tempo do traço. A escolha deve ser justificável pela aplicação: tarefas maiores de análise agrícola, ou contenção real com outros serviços no nó de borda. Se nenhum cenário plausível atender à regra, o experimento **não é feito**, e isso é registrado.
- **Carga:** mesma família e06b, com sementes inéditas por bloco e traços registrados (`register_traces.py`).
- **Taxa:** 1 req/s. Uma condição de taxa maior só entra depois da fase de capacidade registrada, para testar *herding* e requisições em voo.

## Tamanho e análise

- **Unidade:** o bloco (semente), sem requisições como réplicas.
- **Margem prática:** definida antes da coleta a partir do diagnóstico. Proposta: |I| ≥ max(3 ms, 5% da e2e média do melhor braço), revista com a variabilidade observada.
- **Número de blocos:** com o desvio-padrão entre blocos dos contrastes do diagnóstico (σ_b), n ≥ (2,5 · σ_b / margem)², arredondado para múltiplo de 6, com mínimo de 6. Se n passar de 18 (cerca de 13,5 h de bancada com 6 braços × 7,5 min), o desenho é revisto antes da coleta, e não durante.
- **Análise:**
  - contrastes por bloco, média com pesos iguais, contagem de sinais e teste de aleatorização exato sobre os sinais dos blocos, só se este experimento for promovido a confirmatório com registro próprio;
  - latência por regime programado;
  - falhas e violações sempre ao lado.
- **Pré-requisitos:** relógios conforme D4 (monitor), bancada exclusiva e preflight antes e depois.

## Riscos e decisões em aberto

- **Ponto de partida:** se a calibração mostrar que a CPU não acrescenta informação (modelo constante ≥ empírico), C e D ficam idênticos por construção. Nesse caso a hipótese H-FF fica sem objeto, e a pergunta passa a ser **que sinal** de contexto prediz o serviço.
- **Circularidade:** o ŝ não pode ser ajustado com dados deste experimento. Ele fica congelado, com hash registrado.
- **Validade externa:** carga sintética de burners. A contenção M2 aproxima, mas não reproduz, cargas reais de borda.
- **Reúso de decisões de LLM:** continua fora, como na proposta de 21/12. Ele herda a mesma dependência de um custo validado.
