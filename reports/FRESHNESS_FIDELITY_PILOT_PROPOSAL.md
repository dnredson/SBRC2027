# Proposta de piloto: variabilidade da interação frescor × fidelidade (22/12/2026)

**Situação:** proposta. **NÃO executado e NÃO autorizado.** Revisa `FRESHNESS_FIDELITY_DESIGN.md` para um piloto fatorial pequeno, anterior ao dimensionamento confirmatório.

**Conclusão adiantada (seção 7):** depois da calibração, **o piloto não deve ser rodado com 1.300 pontos**. O pré-requisito de cenário (troca do melhor destino em ≥ 20% do tempo, prevista por ŝ) **falha**: o ŝ calibrado prevê troca em 0% do domínio. O piloto fica condicionado a um cenário que passe na regra.

## 1. Objetivo (e o que o piloto não é)

- **Objetivo:**
  - estimar o desvio-padrão entre blocos do contraste de interação, σ_I, com I = (D − C) − (B − A);
  - verificar a viabilidade operacional: política nova, orçamento de telemetria, falhas e estabilidade em 4 braços seguidos.
- **O piloto não testa a H-FF:**
  - não gera valor-p nem afirmação de efeito;
  - os blocos do piloto **não entram** no estudo confirmatório, que usa sementes inéditas;
  - o confirmatório só é registrado depois do piloto, com n calculado pela regra da seção 4, fixada **agora**.

## 2. Desenho

| | P4-descarta | P4-reúsa |
|---|---|---|
| **Modelo v2** | A | B |
| **ŝ congelado (`models/service-v1`, hash registrado)** | C | D |

- **Braços do piloto:** só as 4 células.
  - Os controles (melhor rota fixa, telemetria periódica com os mesmos bytes e `none`) ficam de fora para encurtar o piloto.
  - A variabilidade desses controles já é conhecida pelo diagnóstico de rotas fixas e pelo piloto de atualização.
  - Eles voltam no confirmatório.
- **Ordem:** quadrado de Williams 4 × 4, balanceado para resíduo de primeira ordem.
  - Sequências ABDC, BCAD, CDBA e DACB.
  - Cada braço aparece uma vez por posição, e cada transição ordenada uma vez por quadrado.
- **Blocos:**
  - **8** preferidos (2 quadrados completos): cerca de 8 × (4 × 7,5 min + 3 × 1 min de intervalo) ≈ 4,4 h, mais preflight;
  - **4** no mínimo (1 quadrado): ≈ 2,2 h;
  - sequências sorteadas por semente registrada;
  - cada bloco com semente de carga própria e inédita, da família e06b (`register_traces.py`).
- **Braço:**
  - 30 s de aquecimento e 7 min medidos a 1 req/s;
  - demanda do cenário escolhido pela regra do `FRESHNESS_FIDELITY_DESIGN.md`, calculada **só com dados de desenvolvimento**;
  - calendário de sondas idêntico nos 4 braços.
- **Unidade:** o bloco. Os contrastes por bloco usam a e2e média do cliente em cada braço. Requisições não são réplicas.

## 3. Medidas

- **Por braço:**
  - e2e do cliente (média, p50 e p95);
  - violações de prazo, falhas e timeouts;
  - sondas enviadas e reutilizadas, e bytes no fio;
  - erro do modelo no destino escolhido (previsto − observado);
  - fração de decisões por destino;
  - frequência da CPU dos nós (ver seção 7).
- **Por bloco:** I, B − A, D − C e o efeito principal do modelo, ((C + D) − (A + B))/2.

## 4. Estimativas e regra de dimensionamento (fixadas antes do piloto)

- **Estimativa:** σ̂_I = desvio-padrão de I entre os blocos, com gl = n_piloto − 1.
- **Limite superior conservador:** σ_U = σ̂_I · √(gl / χ²_{0,20; gl}), o limite de 80% unilateral.
  - Com 8 blocos (gl = 7), o fator é **1,353**.
  - Com 4 blocos (gl = 3), o fator é **1,728**.
- **Margem prática:** δ = max(3 ms; 5% da e2e média da melhor célula do piloto). A média serve só para escalar δ, nunca para escolher direção.
- **Tamanho confirmatório:** n = ⌈(2,5 · σ_U / δ)²⌉, arredondado para cima ao múltiplo de 4 (quadrados completos), com mínimo de 8.
- **Teto de viabilidade:**
  - se n > 24 (≈ 13 h de bancada), o confirmatório **não** é registrado como está;
  - a decisão volta aos autores: mudar a margem com justificativa, ou abandonar o experimento;
  - os dados não são olhados para reformular.
- **Critérios de parada operacionais no piloto:**
  - falhas acima de 1% em qualquer braço;
  - perda de telemetria por mais de 30 s;
  - os mesmos critérios de segurança da calibração: `throttled ≠ 0x0`, Pi acima de 75 °C, erros de I/O, ext4 ou subtensão.

## 5. Pré-requisitos (não atendidos hoje)

1. **Política `last_value_s`:**
   - igual ao `last_value`, mas o termo de serviço vem do ŝ congelado, avaliado no sinal de CPU telemetrado;
   - fora do domínio calibrado, usa a constante calibrada e registra o evento;
   - **não implementada.** Precisa de testes unitários e de smoke em loopback.
2. **Regra de reúso do P4:** idêntica entre v2 e ŝ. Só o modelo de custo muda.
3. **Relógios:** monitor D4 ativo, e comparações do lado do nó feitas no mesmo domínio de relógio.
4. **Bancada:** exclusiva, sem trabalho concorrente no núcleo 7 do LuffyUB.
5. **Cenário:** aprovado pela regra de troca de destino (seção 7).

## 6. Hipóteses de leitura do piloto (sem inferência)

- **σ_I pequeno frente a δ:** o confirmatório fica viável com 8–12 blocos.
- **σ_I grande:** a interação, se existir, não é detectável com o orçamento de bancada razoável. Isso deve ser registrado como limite de detecção, e não como ausência de efeito.

## 7. Depende da calibração: situação após `SERVICE_CALIBRATION_RESULTS.md`

- **Existe ŝ elegível:** pwl no Pi e no Jetson (M1 e M2) e constante na nuvem. Com isso, a objeção "C ≡ D por construção" **não** se aplica de modo geral.
- **A regra de cenário falha com 1.300 pontos:**
  - pelo ŝ, o Pi custa ≤ ~53 ms (rede + serviço) em todo o domínio, contra ≥ ~67 ms no Jetson e ~82,5 ms na nuvem;
  - o melhor destino **nunca** muda, ou seja, 0% < 20%;
  - o replay da Aira com o custo calibrado confirma: o ganho máximo da atualização perfeita e gratuita é 0.
- **Consequência registrada:** o piloto **não é feito com 1.300 pontos**. Rodá-lo mediria só o custo das sondas e a perda de seguir o v2. Isso já está estimado pelas rotas fixas (+17,6 ms, observado) e pela reanálise do piloto (~26 ms, modelado).
- **Caminho para tornar o piloto possível, cada passo com autorização própria:**
  1. escolher uma demanda (ou outro cenário justificável pela aplicação) em que ŝ preveja troca;
  2. **calibrar de novo nessa demanda**, porque a escala por pontos não foi validada e não extrapolo. Demanda de 8.000 pontos ou rampa de capacidade não estão autorizadas hoje;
  3. aplicar a regra de ≥ 20% sobre essa calibração;
  4. só então registrar este piloto.
- **Nota de fidelidade:** no Pi, o serviço depende sobretudo do estado de frequência (600 contra 1.500 MHz). Se o cenário novo tiver períodos ociosos no Pi, o ŝ baseado só em CPU erra no degrau (LOLO no nível 0: 20–25 ms). Recomenda-se, antes do piloto, registrar um ŝ que use frequência ou um indicador de ociosidade, e validá-lo da mesma forma.
