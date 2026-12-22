# O limite d\* ≤ R_h: hipóteses, demonstração, condições de igualdade, contraexemplos e generalização

22/12/2026. Este texto aprofunda `CONTINUUM_V2_DSTAR_ANTICIPATION.md`.
- Os números vêm de `analysis/continuum_v2/dstar_theory.json`, produzido por `experiments/continuum_v2/dstar_counterexamples.py`.
  Os cálculos são **exatos**: exponenciais de matriz do gerador de cadeias de nascimento e morte, sem Monte Carlo.
- Os dados empíricos vêm de `analysis/continuum_v2/e1_E1-S20261222.json` e de `analysis/continuum_v2/dstar.json`.

> Regra deste documento: **a demonstração não depende dos números**. Os números ilustram os casos em que as hipóteses
> valem ou falham. Que um valor medido coincida com R_h não demonstra nada.

## 1. Modelo

- Uma requisição chega em t = 0. X_t é o estado do sistema; a própria requisição não faz parte dele enquanto não for despachada.
- A é o conjunto finito de destinos. c_a(x) ≥ 0 é o tempo de conclusão contado a partir do despacho para a, no estado x.
- g: ℝ₊ → ℝ é o custo do tempo ponta a ponta. O FreshBind usa g(e) = e + w·max(0, e − D), com w ≥ 0.
- Um decisor **bloqueante** de latência D (D ≥ 0, possivelmente aleatória) despacha a ação â em t = D. Seu custo é
  J_dec = g(D + c_â(X_D)).
- φ(x) := min_a g(c_a(x)) é o valor do Oracle instantâneo no estado x.
- J\*(d) := E[min_a g(d + c_a(X_d))] é o Oracle clarividente que só pode despachar depois de d. Logo J\*(0) = E[φ(X_0)].
- Uma heurística imediata h tem regret R_h := E[J_h] − J\*(0).
- d\* é a latência na qual o Oracle atrasado empata com h: J\*(d\*) = E[J_h].

**Hipóteses**

- **A1 (bloqueio aditivo, sem interferência).** O tempo ponta a ponta é D + c_â(X_D), e o processo X não depende de o
  decisor estar computando.
- **A2 (estacionariedade marginal em d).** E[φ(X_d)] = E[φ(X_0)]. Só se exige isso para a função φ e para o d considerado.
  Vale, por exemplo, quando X é estacionário e a chegada da requisição é independente do estado (PASTA).
- **A3 (inclinação ≥ 1).** g(e + δ) − g(e) ≥ δ para todo e, δ ≥ 0, isto é, g − id é não decrescente. Vale para
  g(e) = e + w(e − D)⁺ com qualquer w ≥ 0.

## 2. Resultado principal

**Lema 1 (pontual).** Sob A3, para todo x e d ≥ 0: min_a g(d + c_a(x)) ≥ φ(x) + d.
*Prova.* Para cada a, g(d + c_a(x)) ≥ g(c_a(x)) + d ≥ φ(x) + d. Basta tomar o mínimo em a. ∎

**Proposição 1.** Sob A1–A3, todo decisor bloqueante de latência fixa d satisfaz
E[J_dec] ≥ J\*(d) ≥ J\*(0) + d. Portanto E[J_dec] − E[J_h] ≥ d − R_h, e d\* ≤ R_h.

*Prova.*
1. Por A1, J_dec = g(d + c_â(X_d)) ≥ min_a g(d + c_a(X_d)) **pontualmente**, qualquer que seja a regra de escolha do decisor,
   mesmo que ela dependa de X_d.
2. Pelo Lema 1, esse mínimo é ≥ φ(X_d) + d.
3. Tomando esperança e usando A2: E[J_dec] ≥ E[φ(X_0)] + d = J\*(0) + d. Subtraindo E[J_h] = J\*(0) + R_h, obtém-se a desigualdade.
4. Em d = d\*, J\*(d\*) = E[J_h] = J\*(0) + R_h ≥ J\*(0) + d\*. ∎

**Condições de igualdade.** J\*(d) = J\*(0) + d se e somente se Γ(d) = 0 **e** Δ(d) = 0, com Γ e Δ definidos em (I) abaixo.
- **Γ(d) = 0** exige que, quase certamente, o destino a° ótimo após o atraso satisfaça g(d + c_{a°}) − g(c_{a°}) = d **e**
  φ(X_d) = g(c_{a°}(X_d)), ou seja, o mesmo destino é ótimo com e sem o atraso.
  Para g = e + w(e − D)⁺ com w > 0, a primeira condição equivale a c_{a°}(X_d) + d ≤ D: o atraso não leva o Oracle a
  cruzar o prazo. Com w = 0, ela vale sempre.
- **Δ(d) = 0** é A2.

Assim, d\* = R_h se e somente se as duas condições valem em d = d\*.

| Caso | d\*/R_h | Γ | Δ |
|---|---:|---:|---:|
| C0: fila estacionária, prazo folgado | 1,0000 | 2·10⁻¹² | 10⁻¹⁶ |
| C4: w = 20 com prazo justo | **0,09** | > 0 | — |

**Desigualdade estrita.** Se w > 0 e o Oracle cruza o prazo durante o atraso com probabilidade positiva, então Γ > 0 e
d\* < R_h.

## 3. Identidade de decomposição e generalização com evolução temporal

Para qualquer latência D ≥ 0, inclusive aleatória e dependente do estado,

**(I)** J\*(D) − J\*(0) = E[D] + Γ − Δ, com
- Γ := E[min_a g(D + c_a(X_D)) − φ(X_D) − D], que é ≥ 0 sob A3 pelo Lema 1, aplicado pontualmente;
- Δ := E[φ(X_0)] − E[φ(X_D)], que mede o deslocamento do estado durante a espera.

(I) é uma identidade, verdadeira por construção. O conteúdo está nos sinais: A3 ⇒ Γ ≥ 0, e A2 ⇒ Δ = 0.

**Teorema 1 (sem A2).** Sob A1 e A3, todo decisor bloqueante satisfaz E[J_dec] − E[J_h] ≥ E[D] − R_h − Δ_D.
Equivalentemente, d\* = R_h + Δ(d\*) − Γ(d\*) ≤ R_h + Δ(d\*).

**Teorema 2 (módulo de deriva).** Para d fixo, seja m(s) := E[φ(X_s)] e κ₊ := sup_{s∈[0,d]} max(0, −m′(s)), a maior
taxa de **melhora** esperada do estado.
- Então Δ(d) ≤ κ₊·d, logo J\*(d) ≥ J\*(0) + (1 − κ₊)·d e, **se κ₊ < 1, d\* ≤ R_h / (1 − κ₊)**.
- Se X é de Markov com gerador 𝒜, a fórmula de Dynkin dá m′(s) = E[(𝒜φ)(X_s)]. Na estacionariedade, E_π[𝒜φ] = 0, logo
  κ₊ = 0 e a Proposição 1 é recuperada.

**Lema 2 (filas FIFO conservativas).** Suponha c_a(x) = rtt_a + W_a(x) + s_a, com W_a o trabalho pendente, que diminui
a taxa ≤ 1, e s_a independente do estado.
- Então c_a(X_{t+d}) ≥ c_a(X_t) − d **pontualmente**, porque chegadas só aumentam W.
- Logo κ₊ ≤ 1 e, como g é não decrescente, J\*(d) ≥ J\*(0) **pontualmente**: esperar nunca supera o Oracle instantâneo.
- κ₊ = 1 é atingível com um único sítio ocupado, trabalho determinístico e nenhuma chegada. Nesse caso o Teorema 2 não
  limita nada.
- Quando o tempo de serviço depende do estado (CPU, como em `snapshot.py`), o Lema 2 deixa de valer: se a contenção
  termina, κ₊ pode passar de 1.

## 4. Busca de contraexemplos (cálculo exato)

O modelo tem dois sítios M/M/1 truncados em N = 25:
- sítio próximo: λ = 6/s, μ = 10/s, RTT 5 ms;
- sítio distante: λ = 20/s, μ = 40/s, RTT 90 ms.

A heurística h é o *last value* com relatório de 0,5 s de idade.

| Caso | Hipótese violada | R_h | d\* | d\*/R_h | Γ(d\*) | Δ(d\*) | κ₊ | d\* ≤ R/(1−κ₊)? |
|---|---|---:|---:|---:|---:|---:|---:|---|
| C0 estacionário, PASTA | nenhuma | 40,3 ms | 40,3 ms | 1,000 | 0 | 0 | 0 | sim |
| C1 seleção x₁+x₂ ≥ 6 | A2 | 49,6 ms | 62,1 ms | **1,25** | 0 | 12,5 ms | 0,26 | sim (67,0) |
| C1 seleção x₁+x₂ ≥ 10 | A2 | 23,7 ms | 32,8 ms | **1,38** | 0 | 9,1 ms | 0,31 | sim (34,4) |
| C5 tráfego de fundo cessa em t₀ | A2 (transiente) | 40,3 ms | 51,7 ms | **1,28** | 0 | 11,4 ms | 0,37 | sim (63,8) |
| C3a custo saturante g = min(e, 150 ms) | A3 | 10,0 ms | 12,2 ms | **1,21** | **−2,2 ms** | 0 | 0 | não (o Teorema 2 exige A3) |
| C3b só violação g = 1{e > 200 ms} | A3, unidades | 0,23 (prob.) | 60 ms | — | — | — | — | não comparável |
| C4 penalidade w = 20, D = 150 ms | nenhuma (estrita) | 659 ms | 60 ms | 0,09 | 599 ms | 0 | 0 | sim |

Além da tabela:

- **C2: latência correlacionada com a dificuldade.** Os estados são estacionários, mas o decisor leva 500 ms nos estados
  congestionados (x₁ + x₂ ≥ 6, 11% dos casos) e 50 ms nos demais, o que dá E[D] = 98,9 ms.
  - Resultado: J\*(D) − J\*(0) = 96,4 ms = E[D] − 2,5 ms.
  - Com as mesmas latências sorteadas independentemente do estado, o aumento é exatamente E[D].
  - A forma "em esperança de D" do limite é violada em 2,5 ms, por regressão à média.
- **C6: custo de oportunidade (interferência).**
  - Situação: a inferência roda no sítio distante e reduz μ₂ à metade durante d = 50 ms.
  - Resultado: J\*(d) passa de 175,5 para 181,3 ms.
  - Sob um acoplamento monótono, a interferência só piora o decisor, e o limite fica **mais apertado**.
- **Requisição isolada × esperança.** Mesmo em C0, onde vale a igualdade em esperança, **30%** das requisições pagam
  menos que d pela espera: a fila drena. A proposição não é pontual.

**Leitura dos contraexemplos.**
- Toda violação de d\* ≤ R_h encontrada vem de **Δ > 0** (falha de A2) ou de **Γ < 0** (falha de A3).
- Em todos os casos com A3, d\* ≤ R_h/(1 − κ₊) se manteve.
- Não foi encontrado contraexemplo para a Proposição 1 com A1–A3 satisfeitas. Isso era esperado, porque ela é um teorema.
  A busca serve para delimitar o seu domínio.

## 5. As sete questões pedidas

1. **Mudanças no estado durante a inferência.**
   - O decisor decide com o estado de t = 0 e executa em X_D. Isso só o piora em relação a J\*(D): o limite continua
     valendo, porque se apoia no Oracle em X_D.
   - O que muda o limite é a deriva **média** do estado, Δ (Teorema 1).
2. **Redução de filas durante a espera.**
   - Por requisição, ocorre sempre: 30% em C0, 16–30% no E1.
   - Em esperança, se compensa sob A2.
   - Fora de A2, por exemplo no fim de uma rajada (C5), Δ > 0 e d\* pode exceder R_h, mas só até R_h/(1 − κ₊).
   - Para filas FIFO conservativas, κ₊ ≤ 1 (Lema 2).
3. **Chegada de novas requisições.**
   - O tráfego de terceiros durante d já está na dinâmica de X.
   - Com chegadas independentes do estado (PASTA), A2 vale.
   - Com chegadas em rajada ou correlacionadas ao estado, a lei de Palm difere da lei estacionária e Δ pode ter qualquer sinal.
   - As requisições do próprio controlador, todas atrasadas pelo mesmo d, apenas deslocam o fluxo. No E1, Γ = 0 e Δ
     ficou pequeno (abaixo de 2 ms; ver §6).
   - Um decisor bloqueante único é uma fila: E[D] = s + λE[s²]/(2(1 − λs)) (M/G/1). A condição necessária E[D] < R_h + Δ
     impõe uma taxa máxima λ_max.
   - No E1, com s ≈ 0,32 s e R ≈ 14 ms, nenhuma taxa satisfaz a condição. Uma única chamada de 19,9 s gerou uma fila que
     dominou a semente 201.
4. **Custo de oportunidade.**
   - Custo monetário p por decisão, convertido por β (ms/US$): d\*_ef ≤ R_h − βp.
   - Interferência no próprio sistema: C6 (o limite fica mais apertado).
   - A antecipação amortiza o custo: s·f/λ por requisição, com f a frequência de atualização.
5. **Prazos e penalidades não lineares.**
   - Penalidades convexas e lineares por partes com w ≥ 0 satisfazem A3, com igualdade apenas sem cruzamento de prazo.
   - Penalidades saturantes violam A3 (C3a).
   - Objetivos de "taxa de violação" tornam R_h e d incomensuráveis (C3b). Nesse caso o análogo correto compara d com a
     folga até o prazo, não com R_h.
6. **Correlação entre dificuldade e duração.**
   - A forma correta usa Δ_D (Teorema 1).
   - Pensar mais justamente nos estados congestionados ganha a regressão à média: C2, 2,5 ms.
   - Pensar mais em estados prestes a piorar dá Δ_D < 0 e perde.
7. **Limite por requisição × em esperança.**
   - Por requisição, J\*(d) ≥ φ(X_0) + d falha com frequência.
   - Para um subconjunto S observável em t = 0, vale E[J_dec − J_h | S] ≥ d − R_h(S) − Δ(S).
   - **Consequência útil:** um decisor *acionado seletivamente* pode compensar em S mesmo com d > R_h global, desde que
     R_h(S) + Δ(S) > d. Isso exige que S seja identificável antes da decisão.

## 6. Confronto com os dados (não é demonstração)

**Benchmark sintético** (`dstar.json`, conjunto selecionado em t₀):
- Na classe medium, Γ = 0 e Δ ≤ 0 até 250 ms (−2,1 ms a 50–100 ms): o estado oculto **piora** em média. Logo, no conjunto
  completo, o limite vale.
- As "violações de até 0,195 ms" registradas antes vinham de **réplicas bootstrap**, isto é, de reamostragens em que
  Δ̂ ≠ 0. Elas aparecem junto ao degrau de 50 ms do estado oculto. **São efeito amostral, não contraexemplos.**

**E1** (mundo causal em malha fechada, chegadas Poisson):

| Semente | R_h (ms) | d\* (ms) |
|---|---:|---:|
| 201 | 4,47 | 4,19 |
| 202 | 12,64 | 12,83 |
| 203 | 23,49 | 23,85 |

- Γ = 0 até 200 ms. Γ > 0 aparece a partir de 350 ms, quando o atraso empurra requisições para além do prazo.
- Em 24 testes de Δ, 5 IC95 excluem 0, todos **positivos** (0,34–1,78 ms). É mais do que o acaso independente produziria
  (~1,2), mas os testes são correlacionados porque compartilham as trajetórias.
- Leitura: **evidência fraca** de um Δ pequeno e positivo no mundo em malha fechada, suficiente para que d\* exceda R_h
  em 0,2–0,4 ms em duas sementes. O mecanismo não foi identificado.
- **Não afirmamos que d\* = R_h no E1.** Afirmamos que d\* ≈ R_h, com diferença do tamanho da incerteza de Δ.

## 7. Implicações para a antecipação

- A antecipação **viola A1 de propósito**: a latência sai do caminho crítico, então a Proposição 1 não se aplica.
- O limite equivalente é a **obsolescência**: o Oracle antecipado decide sobre X_{t−ℓ}. Seu regret em relação ao Oracle
  instantâneo, S(ℓ), é o custo mínimo da antecipação com idade ℓ.
- A antecipação só pode vencer h se S(ℓ) < R_h. Existe portanto um **segundo ponto de equilíbrio**, ℓ\*, a idade em que o
  Oracle antecipado empata com h.
- No E1:
  - com idades de uso entre ~0,3 e 1,3 s, S ficou em 17,7–20,9 ms, acima de R_h = 14,0 ms;
  - ou seja, **nem a antecipação perfeita compensou**: ℓ é maior que ℓ\*;
  - ver `CONTINUUM_V2_E1_RESULTS.md`.
- Proposta, não executada: estimar a curva S(ℓ) com o Oracle antecipado de idade fixa, como foi feito para J\*(d).
