# Reutilização de decisões contextualizadas produzidas por LLM: proposta metodológica para discussão

**Status:** proposta, **não implementada** e não autorizada para coleta (21/12/2026). Estende a pergunta do piloto de atualização seletiva, "quanto tempo uma informação continua útil?", de *observações* para *decisões*. Não altera a E1–E4 nem a campanha adaptativa.

## 1. Motivação, com dados já obtidos

- **Custo de decisão:** o decisor de 35B (`think=false`) levou **253 ms** por decisão a quente na GPU do LuffyUB. Isso já excede o prazo de 130 ms da classe leve. O modelo de 1,5B levou 91 ms, mas concordou 0/15 com a regra de custo esperado. No Jetson, levou **74,6 s**.
- **Saturação:** a 10 req/s, 56% das decisões do 35B caíram no fallback por timeout, com filas de 2,3 a 28 s. Por isso a E4-LLM foi fixada em 2 req/s.
- **Implicação:** chamar o LLM **por requisição** é inviável justamente onde o contexto mais muda (taxa alta). Reutilizar uma decisão enquanto o contexto que a justificou continua válido é a forma natural de amortizar a inferência. Reutilizar uma decisão velha, porém, é a mesma armadilha da telemetria velha, só que em outro nível.

## 2. Objeto reutilizado

O LLM não devolve só um destino. Ele devolve uma **decisão estruturada com condições de validade**, verificável por código:

```
{ "ranking": ["mist-ros", "cloud-luffyub", "fog-jetson"],
  "valid_while": {"mist-ros.u_max": 75, "max_age_s": 10},     # opcional, proposto pelo LLM
  "rationale_tag": "edge_calm" }
```

- O controlador aplica o ranking **filtrado por restrições duras**, avaliadas por um verificador externo: nó ativo, prazo factível com o custo previsto e limite de despachos em voo.
- O LLM **nunca** é a última barreira de segurança.
- `valid_while` proposto pelo LLM é um **fator experimental**, não uma premissa. Compara-se com validade definida por regra.

## 3. Regras de validade (fatores candidatos)

Uma decisão guardada D, tomada no instante t_D com o contexto C_D, é reutilizável no instante t para a requisição q somente se **todas** as condições ativas se mantiverem:

| Condição | Definição | Racional |
|---|---|---|
| Validade temporal (TTL) | t − t_D ≤ τ, com τ ∈ {T/2, T, 2T} | liga a validade ao ritmo da telemetria |
| Mudança de contexto | ‖φ(C_t) − φ(C_D)‖ ≤ δ, com φ = utilização por nó (em faixas), idade, despachos em voo e classe de demanda | invalida quando o estado que justificou a decisão mudou |
| Inversão de ranking | a regra determinística barata, aplicada a C_t, não inverte os dois primeiros de D por mais que a margem m (ms) | sentinela barata para a troca de vencedor |
| Prazo | folga(q) = prazo − custo previsto(destino) − tempo de decisão. Reutiliza sempre que uma nova inferência não caberia na folga | nunca esperar o LLM se o prazo não permite |
| Nova observação relevante | chegou uma observação (periódica ou de sonda) do destino de D, ou do segundo colocado, posterior a t_D | combina com o armazenamento de observações do piloto |
| Contagem | número de reutilizações de D ≤ k_max | limita o efeito manada |

Quando a decisão é invalidada, há duas variantes:
- **(i) síncrona:** chamar o LLM se a folga permitir; senão, usar o fallback determinístico;
- **(ii) assíncrona:** usar o fallback agora e atualizar D em segundo plano, separando a decisão corrente da atualização para as próximas, como no piloto.

## 4. Hipóteses (para discussão; nenhuma pré-registrada)

- **H-R1, viabilidade:** com reutilização, a fração de requisições que esperam inferência cai a ponto de eliminar os fallbacks por fila, mantendo o regret próximo ao do LLM chamado a cada requisição.
- **H-R2, validade:** a invalidação por contexto (mudança de contexto ou inversão de ranking) tem menor regret por unidade de inferência que um TTL fixo com o mesmo número de chamadas.
- **H-R3, atribuição:** o ganho do LLM com reutilização, frente à regra determinística com a **mesma** reutilização e as mesmas condições de validade, é ≤ 0 até prova em contrário. O teste central é se o LLM agrega algo além da regra.
- **H-R4, prazo:** a regra de folga reduz as perdas de prazo sem aumentar o regret mais que um TTL equivalente.

## 5. Desenho metodológico

### 5.1 Modo sombra (contrafactual)

Em execuções físicas a taxa baixa (≤ 0,5 req/s, abaixo da saturação medida), o LLM é chamado **em toda requisição**, mas a requisição usa a decisão indicada pelo braço sob teste.

- Assim, para cada requisição atendida por uma decisão reutilizada, existe também a decisão "fresca" do LLM **no mesmo contexto**.
- **Erro de reutilização** = custo(decisão reutilizada) − custo(decisão fresca), avaliado com a CPU verdadeira (fluxo de 4 Hz) e com a latência medida.
- Esse contraste pareado isola a validade temporal da qualidade do LLM.
- O modo sombra mede **qualidade**, não **carga**: a GPU atende todas as chamadas nos dois braços. O custo de inferência é medido à parte, no modo real (5.2).

### 5.2 Modo real (carga)

Taxa de chegada de 1 a 10 req/s e as políticas de reutilização de fato, para medir fila, tempo de decisão, fallbacks e prazo fim a fim.

### 5.3 Braços

| Braço | Decisor | Reutilização |
|---|---|---|
| LV / regra v2 | determinístico | — |
| Regra + reutilização | determinístico com a mesma interface de ranking | mesmas condições do LLM |
| LLM a cada requisição | LLM | nenhuma (referência; satura em taxa alta) |
| LLM + TTL | LLM | só TTL τ |
| LLM + contexto | LLM | mudança de contexto, inversão de ranking e prazo |
| LLM + validade proposta pelo LLM | LLM | `valid_while` |
| Placebo | LLM com contexto embaralhado entre nós | igual ao melhor braço |

**Isolamento:**
- o braço com contexto embaralhado testa se a interpretação do contexto importa;
- o braço "regra + reutilização" testa se a reutilização sozinha explica o ganho;
- os conjuntos de informação já implementados (convencional, temporal, temporal + incerteza) ficam como fator separado, fixado no conjunto vencedor da E4.

### 5.4 Fatores e níveis (proposta)

- **Taxa de chegada:** {0,5; 2; 5} req/s.
- **T:** {5, 30} s.
- **Validade:** τ ∈ {T/2, T}; δ em dois níveis, calibrados em dados de desenvolvimento e depois congelados.
- **Modelo:** {35B na GPU}. O 1,5B só entra como contraste de custo, porque não concordou com a regra.
- **Prazo:** classes com folga real (500 e 2.000 ms), além da de 130 ms, que mostra a inviabilidade.

### 5.5 Métricas

- **Decisão:** regret frente ao Oracle (modelado e medido), erro de reutilização (modo sombra), taxa de acerto do cache de decisões e idade da decisão no despacho.
- **Custo do LLM:** chamadas por requisição, tempo de fila e inferência, fallbacks, energia ou ocupação da GPU quando disponível, e tokens.
- **Sistema:** latência fim a fim (p50/p95), perdas de prazo, concentração de destinos (efeito manada) e bytes de telemetria.
- **Proveniência, como na E4:** digest do modelo, prompt, opções, timeout e política de fallback.

### 5.6 Análise

- **Blocos:** taxa × T, com várias réplicas independentes (traços novos).
- **Contraste primário candidato:** LLM + contexto contra regra + reutilização, com o mesmo orçamento de inferência por unidade de tempo.
- **Inferência:** em blocos/execuções, nunca em requisições.
- **Antes da coleta:** dimensionar com a variabilidade do piloto de atualização seletiva e da E4, e pré-registrar.

## 6. Riscos e pontos em aberto

- **Não determinismo:** temperatura 0 e semente fixa, mas a ordem dos lotes na GPU pode alterar as saídas. Registrar a concordância repetida em amostras de controle.
- **Contaminação do cache por saídas inválidas:** uma decisão só é guardada depois de passar pelo verificador.
- **Custo da sentinela:** a inversão de ranking usa a regra determinística. Se a sentinela decide sozinha quando o LLM importa, parte do mérito é da regra. Isso é exatamente o que H-R3 testa.
- **Ainda não existe dado que sustente vantagem do LLM.** O smoke mostrou concordância total (35B) ou nula (1,5B) com a regra, não superioridade.

## 7. Dependências e custo estimado

- **Dependências:**
  - o armazenamento de observações e o canal de sondagem do piloto (já implementados);
  - a interface de ranking estruturado no `llm_decider.py`;
  - o modo sombra no controlador;
  - o verificador de restrições.
- **Estimativa:**
  - implementação de 1 a 2 dias;
  - modo sombra com ~12 execuções curtas (~2 h);
  - modo real com ~36 execuções (~5 h), antes das réplicas confirmatórias.
- **Recomendação:** só iniciar depois da análise do piloto de atualização seletiva e da revisão da E4. A pergunta "quando reutilizar?" deve ser respondida primeiro para observações, mais baratas e verificáveis, e só depois para decisões.
