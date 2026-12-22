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

---

# Revisão (fase 2, após a auditoria independente da Aira)

Os números desta parte vêm de `analysis/continuum_v2/dstar_revision.json`, produzido por
`experiments/continuum_v2/dstar_revision_checks.py` com cálculo exato. A auditoria cruzada está em
`CONTINUUM_V2_E1_CROSSAUDIT.md`.

## 8. Errata das seções 1–7

| Onde | Texto original | Correção |
|---|---|---|
| §2, igualdade | "J\*(d) = J\*(0) + d **se e somente se Γ(d) = 0 e Δ(d) = 0**" | **Falso fora de A2.** Pela identidade (I), J\*(d) = J\*(0) + d se e somente se **Γ(d) = Δ(d)**, e d\* = R_h se e somente se Γ(d\*) = Δ(d\*). Só sob A2 isso se reduz a Γ = 0. Contraexemplo verificado da revisão: um sítio determinístico, prazo 100, w = 1, serviço 120 − 0,5d. Resulta J\*(0) = 140, E[J_h] = 150 e Γ(10) = Δ(10) = 10, logo d\* = R_h = 10 com as duas parcelas positivas. |
| §3, Lema 2 | "Logo κ₊ ≤ 1" | **Falso com penalidade.** O tempo de conclusão cai no máximo 1 ms por ms, mas φ = min g(c) pode cair a taxa até sup g′ = 1 + w. Exemplo: c = 120 − s, prazo 100, w = 1 ⇒ φ cai a 2 ms/ms, enquanto J\*(d) = g(d + c) permanece **constante** (esperar é grátis durante a drenagem). Continua válido, e é o conteúdo útil do lema: d + c_a(X_d) ≥ c_a(X_0) pontualmente, logo J\*(d) ≥ J\*(0) pontualmente. |
| §3, Teorema 2 | κ₊ como supremo de derivadas | Exige regularidade (m diferenciável). Substituído pela versão por **cordas** (§9), que não exige derivadas. Os κ₊ numéricos de §4 eram máximos de inclinações entre pontos de uma malha. São ≥ a inclinação da corda a partir de 0, então o limite numérico permanece conservador **na malha**. |
| §3 e §6, Δ no E1 | Δ apresentado como "deriva do estado durante a espera" | No E1, Δ compara a chegada na execução **instantânea** com o despacho na execução **atrasada**, duas trajetórias diferentes. Logo inclui o **histórico de roteamento**. Ver §10. |
| §7, antecipação | "o Oracle antecipado decide sobre X_{t−ℓ}; seu regret S(ℓ) é o custo **mínimo** da antecipação" | **Falso.** O vencedor do estado anterior não é limite inferior para decisões antecipadas. Ver §11. |
| §6, d\* | d\* definido como "o ponto em que empata" | Esse ponto pode não existir ou não ser único. Ver §12. |

## 9. Limite por cordas (sem derivadas)

Seja m(s) := E[φ(X_s)] e suponha A1 e A3.

**Proposição 3.** Se existem κ < 1 e d₁ := R_h/(1 − κ) tais que Δ(d₁) = m(0) − m(d₁) ≤ κ·d₁, então o **primeiro
cruzamento** d\* := inf{d ≥ 0 : J\*(d) ≥ E[J_h]} satisfaz d\* ≤ d₁.

*Prova.* Por (I) e Γ ≥ 0: J\*(d₁) ≥ J\*(0) + d₁ − Δ(d₁) ≥ J\*(0) + (1 − κ)d₁ = J\*(0) + R_h = E[J_h]. ∎

**Consequências:**
- Basta controlar Δ **em um único ponto** (d₁), não em todo o intervalo, e não se exige diferenciabilidade.
- Com κ = 0, isto é, A2 apenas em d₁ = R_h, a Proposição 1 vale na forma "primeiro cruzamento ≤ R_h".
- Com penalidade (w > 0), a queda de φ não é limitada por 1, porque a cota natural é 1 + w. Logo **o limite é vazio quando
  κ ≥ 1**, e em filas FIFO com prazo isso pode ocorrer. O que permanece é a cota pontual J\*(d) ≥ J\*(0) (§8): esperar
  nunca vence o Oracle instantâneo, mas **pode empatar com ele**.

## 10. Evolução temporal × histórico de roteamento

Em malha fechada, atrasar **todas** as decisões muda a trajetória inteira. Sejam:
- B = E[φ(chegada)] na execução **instantânea**;
- A = E[φ(chegada)] na execução **atrasada**;
- F = E[φ(despacho)] na execução **atrasada**.

Então:

  Δ_publicado = B − F = (B − A) + (A − F) = **histórico de roteamento** + **deriva durante a espera**.

| Comparação | Termo relevante | Interpretação |
|---|---|---|
| desvio de um único pedido (os demais inalterados), em avaliação *open loop* | A − F | Só a deriva. É a A2 da Proposição 1. |
| política inteira atrasada (*closed loop*) | B − F | Inclui o efeito acumulado das decisões sobre as filas. |

A identidade de sistema fica

  J\*_sist(d) − J\*_sist(0) = d + Γ − (B − A) − (A − F).

**E1** (`e1_crossaudit.json`): na semente 203, com 200 ms, 0,799 = −0,873 (histórico) + 1,673 (deriva). Os dois termos
têm magnitude comparável e sinais opostos. Portanto o "Δ pequeno e positivo" de §6 **não identifica** deriva do estado:
os componentes foram registrados, mas o mecanismo continua não identificado.

## 11. Referencial preditivo

Seja I_s a informação **disponível ao controlador** no instante s: a telemetria recebida, o histórico de decisões e as
respostas. Um pedido usa a decisão no instante t. Defina:
- **Oracle instantâneo (clarividente):** O(t) := E[min_a g(c_a(X_t))]. Conhece o estado verdadeiro no uso e, no
  simulador, também as chegadas exógenas até o pedido alcançar o sítio.
- **Vencedor do estado anterior:** a_v(t − ℓ) := argmin_a g(c_a(X_{t−ℓ})). É uma regra **particular**, mensurável em
  σ(X_{t−ℓ}).
- **Decisor preditivo ótimo (Bayes) com a informação 𝓘:** a_B(𝓘) := argmin_a E[g(c_a(X_t)) | 𝓘], com valor
  B(𝓘) := E[min_a E[g(c_a(X_t)) | 𝓘]].

**Proposição 4 (hierarquia, avaliação por desvio de um pedido).**
1. Para toda regra 𝓘-mensurável r: E[J_r] ≥ B(𝓘).
2. Se 𝓘 ⊆ 𝓘′, então B(𝓘) ≥ B(𝓘′) ≥ O(t). As duas desigualdades vêm de E[min] ≤ min E e da propriedade da torre.
3. Em particular, E[J_vencedor(ℓ)] ≥ B(σ(X_{t−ℓ})). A desigualdade pode ser **estrita e grande**, de modo que o fracasso
   do vencedor anterior **não** limita as demais regras antecipadas.

Exemplo da revisão: custos A = 10, B = 100 no contexto, e uma transição conhecida para A = 100, B = 10 no uso. O vencedor
paga 100 e Bayes paga 10.

**Proposição 5 (quando a antecipação pode vencer).** Seja h uma regra imediata baseada em I_t e uma regra antecipada
baseada em I_{t−ℓ}. Defina:
- **lacuna de modelo de h:** M_h := E[J_h] − B(I_t) ≥ 0;
- **custo de envelhecimento da informação:** 𝒜(ℓ) := B(I_{t−ℓ}) − B(I_t) ≥ 0.

Então E[J_ant] − E[J_h] ≥ 𝒜(ℓ) − M_h. Portanto **uma decisão antecipada só pode superar uma heurística imediata com a
mesma fonte de informação se a heurística estiver longe do ótimo preditivo (M_h > 𝒜(ℓ))**.
- A antecipação nunca ganha **por informação**, porque I_{t−ℓ} ⊆ I_t. Só pode ganhar **por modelo**.
- É o análogo preditivo de d\* ≤ R_h: R_h (regret contra o clarividente) dá lugar a M_h (regret contra Bayes com a mesma
  informação), e d dá lugar a 𝒜(ℓ).
- Como M_h ≤ R_h, a cota preditiva é **mais apertada**.
- Para um decisor bloqueante com latência d, sob estacionariedade e A3: E[J_dec] − E[J_h] ≥ d + 𝒜(d) − M_h.

**Horizonte fundamental:** ℓ\*\*(h) := inf{ℓ : B(I_{t−ℓ}) ≥ E[J_h]}.
- Nenhuma regra antecipada de idade ≥ ℓ\*\* vence h, no sentido do desvio de um pedido.
- Se B(σ(X_{t−ℓ})), com o estado verdadeiro, é usado no lugar de I, obtém-se uma cota inferior válida para toda regra
  baseada em telemetria, porque a telemetria é uma função do passado e X é de Markov.

**Exemplo exato** (duas filas M/M/1, §4). A heurística é *last value* com telemetria de idade τ.

| Idade ℓ (s) | 0 | 0,05 | 0,1 | 0,25 | 0,5 | 1 | 2 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Vencedor do estado em t − ℓ (ms) | 125,45 | 135,30 | 142,17 | 154,84 | 165,79 | 175,98 | 183,37 |
| Bayes com X_{t−ℓ} (ms) | 125,45 | 135,00 | 138,28 | 139,88 | 140,00 | 140,00 | 140,00 |

- *Last value* com τ = 0,25/0,5/1 s custa 154,8/165,8/176,0 ms. Esse é exatamente o vencedor na idade τ.
- Bayes **satura em 140 ms**, o custo do melhor destino constante. Por isso ℓ\*\* = ∞: aqui uma decisão antecipada
  ótima vence a heurística em **qualquer** idade.
- O motivo é que a heurística é pior que uma constante (M_h ≥ 15 ms), e não qualquer benefício intrínseco da
  antecipação.
- **Consequência para os experimentos:** a referência imediata precisa incluir o melhor destino constante e um preditor
  causal razoável. Comparar só com *last value* inflaria artificialmente o espaço para a antecipação.

**Ressalvas:**
- As Proposições 4 e 5 tratam do **custo por pedido**, com os demais pedidos inalterados.
- Com reúso de uma decisão por k pedidos, o alvo passa a ser argmin_a E[Σ_j g(c_a(X_{t_j})) | I].
- Com filas endógenas, a regra míope não é a ótima do sistema: um MDP pode preferir espalhar carga. Logo B(·) **não**
  limita o desempenho de sistema em malha fechada. O E2 mede essa diferença em separado.

## 12. Existência e unicidade de d\*

- **Definição adotada:** primeiro cruzamento, d\* := inf{d ≥ 0 : J\*(d) ≥ E[J_h]}.
- **Existência:** sob A3, g(e) ≥ g(0) + e, logo J\*(d) ≥ d + g(0) → ∞. O conjunto é não vazio e d\* < ∞.
- **Atingimento:** se X tem trajetórias càdlàg, g e c são contínuas e há dominação, J\* é contínua à direita e
  J\*(d\*) ≥ E[J_h].
- **Saltos:** J\* pode saltar à esquerda; o estado oculto em degrau do benchmark sintético dá um salto em 50 ms. Nesse
  caso pode não existir d com igualdade.
- **Monotonicidade em filas FIFO** com serviço independente do estado: d + c_a(X_d) é não decrescente em d pontualmente.
  Logo J\* é não decrescente e o conjunto de cruzamento é um intervalo, o que dá unicidade do primeiro cruzamento.
  J\* pode ser **constante** em trechos (esperar grátis), então a igualdade pode valer num intervalo inteiro.
- **Sob estacionariedade forte** (lei de X_t invariante) e A3: J\*(d) − d é não decrescente, J\* é estritamente
  crescente e o cruzamento é único.
- **Sem essas hipóteses** (serviço dependente do estado, como a CPU em `snapshot.py` e no E1), J\* pode não ser
  monótona. Exemplo exato: serviço 200 ms até s = 50 ms e 60 ms depois, com E[J_h] = 230. Há cruzamentos em
  d = 30, 50 e 170 ms. O primeiro cruzamento (30 = R_h) obedece ao limite, mas o Oracle esperando **50 ms** volta a
  vencer h.
- **Correção de linguagem:** o relatório deve dizer "primeiro cruzamento". Esperar deliberadamente é uma ação distinta,
  fora do espaço de ações da Proposição 1.

## 13. Valor da informação, valor da previsão e custo da decisão (quarta etapa)

A motivação é a revisão da Aira (`CONTINUUM_V2_PCQS_REVIEW.md`) e a auditoria cruzada (`CONTINUUM_V2_PCQS_CROSSAUDIT.md`).
A verificação exata está em `experiments/continuum_v2/voi_exact.py` e `analysis/continuum_v2/voi_exact.json`.

**Objeto.** Uma decisão aplicada no instante t usa:
- um **conteúdo** de telemetria 𝓘^k, com k = 0 para a contagem (convencional) e k = 1 para contagem + trabalho
  remanescente, sendo 𝓘⁰ ⊆ 𝓘¹;
- observado com **idade** ℓ (intervalo, entrega e antecipação);
- por uma **regra** r: uma função 𝓘-mensurável, com estimativas ĉ_a dos custos;
- com um **tempo de decisão** d, que é bloqueante quando soma d à latência, ou antecipado quando apenas aumenta ℓ.

Com B(𝓘, ℓ) := E[min_a E[J_a(t) | 𝓘_{t−ℓ}]] (§11), definimos:

| Quantidade | Definição | Sinal |
|---|---|---|
| **Valor da informação** adicional na idade ℓ | VoI(ℓ) := B(𝓘⁰, ℓ) − B(𝓘¹, ℓ) | ≥ 0 (monotonicidade da informação) |
| **Envelhecimento** do conteúdo k | 𝒜_k(ℓ) := B(𝓘^k, ℓ) − B(𝓘^k, 0) | ≥ 0 sob Markov e estacionariedade; não decrescente em ℓ |
| **Perda de previsão** de r | P_r := E[J_r] − B(𝓘_r, ℓ_r) | ≥ 0 |
| **Valor da previsão** de r sobre h (mesma informação) | VoP(r; h) := P_h − P_r | qualquer sinal |
| **Custo da decisão** bloqueante | C_dec(d) := E[J_r com latência d] − E[J_r sem ela] | ≥ d sob A3 |

**Proposição 6 (decomposição exata).** Seja h uma regra com 𝓘⁰ na idade ℓ₀ (a imediata convencional) e r uma regra
com 𝓘¹ na idade ℓ ≥ ℓ₀, com tempo de decisão bloqueante d. Então

  E[J_h] − E[J_r] = VoI(ℓ₀) − [𝒜₁(ℓ) − 𝒜₁(ℓ₀)] + (P_h − P_r) − C_dec(d).

*Prova.* Some e subtraia B(𝓘⁰, ℓ₀), B(𝓘¹, ℓ₀) e B(𝓘¹, ℓ). Todos os termos são definições. ∎

**Consequências:**

1. **O contraste observado entre duas regras plug-in não identifica o valor da informação.** Com ℓ = ℓ₀ e d = 0:
   - J_h − J_r = VoI + (P_h − P_r);
   - "trabalho perde para contagem" pode ocorrer **com VoI > 0**, quando a regra que usa o trabalho prevê pior
     (P_r > P_h + VoI).
2. **Limite da decisão bloqueante (generaliza d\* ≤ R_h).** Sob A3, C_dec(d) ≥ d e 𝒜₁ ≥ 0. Logo
   E[J_h] − E[J_r] ≤ VoI(ℓ₀) + P_h − d, e o ganho só é possível se
   d < d\*\* := VoI(ℓ₀) + P_h = E[J_h] − B(𝓘¹, ℓ₀).
   - d\*\* ≤ R_h = E[J_h] − O, porque B ≥ O. A informação ou o modelo do decisor só "compram" tempo de decisão até a
     distância entre a heurística e o **Bayes com a informação dele**, não até o Oracle.
3. **Condição suficiente com erro de estimação.** Se r é a regra de substituição (*plug-in*)
   argmin_a g(ĉ_a) e g tem constante de Lipschitz L_g = 1 + w, então P_r ≤ 2·L_g·ε_r, com
   ε_r := E[max_a |ĉ_a − E[c_a | 𝓘¹]|] (cota padrão de argmin sobre estimativas). Se 𝒜₁ tem módulo de cordas κ_A (§9),
   o benefício é garantido quando

     VoI(ℓ₀) + P_h > 2(1 + w)·ε_r + κ_A·(ℓ − ℓ₀) + C_dec(d).

   Do lado esquerdo está o **ganho potencial**: informação mais lacuna da heurística. Do lado direito, os três custos:
   **erro de estimação**, **envelhecimento** e **tempo de decisão**.
4. **Decisão antecipada (d não bloqueante).** C_dec = 0, mas ℓ ≥ d. O limite passa a ser
   VoI(ℓ₀) + P_h > 𝒜₁(ℓ₀ + d) − 𝒜₁(ℓ₀) + P_r.
   - É a versão preditiva de §11 com conteúdo adicional.
   - O **LLM** entra aqui como uma regra r de P_r possivelmente menor que o da heurística (VoP > 0), cuja latência
     aumenta ℓ.
   - O controle correto é **h antecipada no mesmo cronograma** (EWMA ou contagem): ele isola VoP de 𝒜, como no E1
     com cronograma fixado. O vencedor do estado anterior **não** é esse controle (§11).

**Propriedades que *não* valem em geral** (verificadas no exemplo exato):
- **VoI não é monótono na idade.** Sem penalidade, VoI(0) = 0,317 < VoI(1) = 0,324 tick. A informação adicional
  pode valer mais um pouco depois. Só B(·, ℓ) é monótono.
- **O contraste entre regras plug-in troca de sinal.** No cenário `load_swap`, VoI ≥ 0 em todas as idades, mas a
  regra "trabalho reportado sem correção de idade" fica pior que a "contagem × tamanho médio" a partir de ℓ = 4 ticks
  (100 ms). Com ℓ = 8: J_c = 5,139 e J_w = 5,258, enquanto VoI = 0,023 e P_w − P_c = 0,142. É exatamente o padrão
  "o trabalho perde a 1 s" da revisão, **explicado por previsão e não por informação**.
- **A correção de idade só ajuda se o modelo de dinâmica estiver certo.** A regra "trabalho − ℓ + entrada esperada"
  fica a 0,001–0,005 do Bayes no cenário `load_swap`. No cenário principal, com ℓ = 16, ela é **pior** que a regra
  sem correção (P = 1,21 contra 0,16), porque o modelo de entrada ignora o buffer finito.

**Exemplo exato** (duas filas FIFO de 1 slot, tick = 25 ms, jobs de tamanho 1 ou 6 ticks, 4 na fila no máximo,
91 estados por sítio, distribuições estacionárias exatas; `voi_exact.json`):

| ℓ (ticks) | 0 | 1 | 2 | 4 | 8 | 16 | 32 |
|---|---:|---:|---:|---:|---:|---:|---:|
| VoI, cenário com penalidade | 0,346 | 0,353 | 0,355 | 0,338 | 0,280 | 0,147 | 0,037 |
| B(contagem) − O | 0,346 | 0,544 | 0,733 | 1,051 | 1,535 | 2,041 | 2,337 |

Decisão bloqueante, cenário com penalidade:
- o ganho só é positivo em d = 0 (+0,35 tick ≈ 9 ms);
- já em d = 1 tick é −0,85, abaixo da cota VoI + P_h − d = −0,65;
- d\*\* < 1 tick ≈ 25 ms.

Todas as 39 verificações (monotonicidade da informação e da idade, identidade da Proposição 6, cota bloqueante)
passam em cada cenário.

**Implicações para o desenho experimental:**
- **Medir VoI exige um referencial preditivo**, não duas regras plug-in. Na bancada, a aproximação é contrastar
  regras com o **mesmo** modelo de previsão e conteúdos diferentes, por exemplo `count_mix` contra `work`, os dois
  com correção de idade. Também se pode reportar o erro de estimação ε (o MAE contra a espera realizada, medido no
  smoke test) separadamente.
- **O contraste "conteúdo × intervalo" depende da regra.** É preciso pré-registrar a regra e o modelo de previsão
  (P-CQS v2, §4).
