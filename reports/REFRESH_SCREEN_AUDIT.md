# Auditoria independente do replay de atualização seletiva (Aira, commit `f32892b`)

**Escopo:** `reports/REFRESH_SCREEN.md`, `reports/REFRESH_PILOT_PROPOSAL.md`, `experiments/adaptive/refresh_screen.py`, `experiments/adaptive/test_refresh_screen.py` e `analysis/adaptive/refresh_screen/`.

**Quem e quando:** Claude Code, 21/12/2026. Os resultados da Aira não foram presumidos corretos.

**Código da auditoria:** `experiments/adaptive/audit_refresh_screen.py`, com saída em `analysis/adaptive/refresh_screen_audit/audit.json`. O script reexecuta o replay com saídas por decisão, a partir de uma cópia instrumentada de `stream()`, e confere que os agregados são **idênticos** aos da função original.

## Veredito

- **Implementação correta.** Não encontrei erro de código, e a causalidade é respeitada.
- **Os números reproduzem byte a byte.**
- **A interpretação é cautelosa na maior parte**: cenário escolhido depois, pareamentos que não são réplicas, modelo de custo que não mede latência.
- **Três limitações mudam a leitura** e devem orientar o piloto e o próximo experimento:
  - (A1) no replay, **enviar telemetria periódica com mais frequência domina** sondar e reutilizar;
  - (A2) o ganho da reutilização vem quase todo de **~1% das decisões, na região convexa de custo (≥ 95% de CPU)**;
  - (A3) **o Jetson é praticamente irrelevante** para a escolha com 1.300 pontos.
- **Integração:** os artefatos foram integrados à `freshbind/e04-e1` por fast-forward, com o histórico da Aira preservado. A `main` não foi tocada.

## 1. Reprodução

- **Arquivo de dados:** `data/e06b/freshbind-e06b-raw.tar.gz`, SHA-256 `1a9464e0…`, igual ao publicado.
- **Testes:** `test_refresh_screen.py` com 5/5 aprovados.
- **Saídas:** `ranking.csv` e `stream.csv` **idênticos byte a byte** (`cmp`) aos publicados, mesmo com Python 3.14.4 e NumPy 2.5.4. A Aira usou 3.12.16 e 2.3.5.
- **Valores conferidos na tabela de fluxo**, para 1.300 pontos e T = 30 s:
  - média de 56,82 ms no LV;
  - 56,25 ms no P4-descarta e 51,71 ms no P4-reúsa (diferença de 4,53 ms, 8,06%);
  - faixa de 3,03 a 5,90 ms entre os 5 pareamentos;
  - 24,67 pares por 100 requisições;
  - idade com 5,77 pares por 100 a 6,1 ms e o menor custo a 26,1 ms (54,31 ms).

## 2. Causalidade e correção

- **Janela do descritor:** `curves()` produz `val[j]` sobre as amostras `j … j+479` (120 s). Portanto, `curve[..., obs-479]` é a janela que **termina** na observação.
- **TE-B:** interpolação por lags em ticks, linear até 0 abaixo do primeiro lag, valor mantido além de 30 s e quantização em 0,5 pp. Bate com `freshbind/dfunction.py`.
- **TE-A:** D_A × idade/T, como especificado.
- **Fluxo (`stream`):**
  - a sonda lê a amostra **do tick corrente**, nunca uma futura;
  - a verdade só entra na pontuação depois da ação;
  - o cache só é substituído por uma observação mais recente (`max(cached, obs)`);
  - os dois braços P4 usam o mesmo calendário, e o teste `test_static_and_quota` cobre isso.
- **Testes de causalidade:** `test_future_invariance` zera o futuro e verifica que as decisões anteriores não mudam.
- **Contagens:** 6.000 decisões por pareamento (40 trios × 150) e 1.480 pares de sondas = 40 × 37. As duas batem com o relatório.
- **Diagnóstico de ordenação:** usa quantis do conjunto todo, isto é, conhecimento posterior. Está declarado como diagnóstico, e assim deve ser mantido.

## 3. Achados críticos

### A1. Telemetria periódica mais frequente domina a sondagem com reutilização (no replay)

Mensagens por trio-segundo: telemetria 3/T, e cada par de sondas = 2 pedidos + 2 respostas. Regra v2, 1.300 pontos, sonda de 6,1 ms:

| Estratégia | T | Custo modelado (ms) | Mensagens/s |
|---|---:|---:|---:|
| LV | 5 s | **50,71** | **0,60** |
| P4-reúsa | 30 s | 51,71 | 1,09 |
| P4-reúsa | 15 s | 51,62 | 1,19 |
| Idade (reúsa) | 30 s | 53,15 | 0,33 |
| LV | 15 s | 53,83 | 0,20 |
| LV | 30 s | 56,82 | 0,10 |

- O LV com T = 5 s tem **custo menor com cerca de metade das mensagens** do P4-reúsa a 30 s, e não paga a espera da sonda no caminho da requisição.
- A reutilização é, na prática, um aumento da frequência de atualização das bordas para ~1/4 s, com o custo cobrado da requisição que sonda.
- **Ressalvas:**
  - os tamanhos das mensagens diferem (a resposta de sonda pode ser menor que a mensagem periódica com descritor);
  - o replay não tem custo de transmissão no nó.
- Ainda assim, a pergunta "sondar sob demanda compensa?" só é informativa **contra a telemetria periódica de orçamento equivalente em bytes**. A proposta deixa essa comparação para a validação posterior. Ela deve entrar já no piloto (ver a recomendação).

### A2. O ganho da reutilização está concentrado na região de custo convexo

No cenário destacado (T = 30 s, 6,1 ms):
- **72–81% da economia** vem das decisões em que o braço sem reutilização escolhe um nó com CPU verdadeira ≥ 95%. Elas são **0,9–1,3% das decisões**.
- A reutilização melhora 5,0–5,8% das decisões, piora 1,1–1,3% e deixa as demais iguais.
- Com o fator de custo limitado a 20 (cap95), a economia cai de 4,53 para 2,82 ms. A própria Aira reportou isso.

**Conclusão:** a magnitude depende da forma do custo perto da saturação e da presença de episódios ≥ 95% nos traços. A latência física nessa região é exatamente o que o replay não mede.

### A3. A decisão é, na prática, Pi contra nuvem

Destinos no cenário destacado:

| Política | Pi | Jetson | Nuvem |
|---|---:|---:|---:|
| Oracle | 83,5% | 1,5% | 15,0% |
| LV | 84,7% | 1,4% | 13,9% |
| P4-reúsa | 83,8% | 1,5% | 14,7% |

- Com 1.300 pontos, o custo do Jetson (≥ 57 ms) raramente fica abaixo do da nuvem (~81 ms) **e** do Pi.
- Sondar o Jetson quase nunca altera a decisão, mas custa bytes.
- A alegação de "nós heterogêneos" fica fraca nesse cenário. Uma carga em que o Jetson compita, ou uma demanda diferente, é necessária para testar a heterogeneidade. No piloto, a carga do Jetson foi escolhida para que ele vença a nuvem quando o Pi estiver alto.

### A4. Limitações do replay (reconhecidas pela Aira, com consequências precisas)

- **Sem carga endógena, filas ou despachos em voo:** o risco principal da reutilização, o **efeito manada** (várias requisições confiando no mesmo valor guardado), não é testável a 1 req/s com serviços de 16–50 ms. O piloto também não o testa.
- **A sonda devolve a CPU exata no tick da decisão,** sem envelhecer durante a consulta. Isso é otimista. No sistema real, a amostra tem até 250 ms (4 Hz) e o serviço começa depois.
- **Custo modelado, não latência medida.**
- **Os 5 pareamentos reusam os mesmos 120 traços.** A faixa entre eles mede sensibilidade, não incerteza amostral, como o relatório diz.
- **O cenário foi destacado depois** e o contraste de reutilização foi acrescentado após o primeiro replay. Isso foi declarado, e o resultado deve ser tratado como **gerador de hipótese**.

### A5. Pontos menores

- O braço "sondar a cada requisição" não tem teto, e as políticas seletivas consomem orçamentos diferentes. Isso foi declarado. As comparações de média não são de orçamento igual.
- O gatilho TE-B é uma heurística de cenário adverso, e D não é uma probabilidade de inversão. Está declarado.
- A tabela de sensibilidade por pontos (5.100 e 20.000) mostra economias pequenas (0,14–1,07 ms). Uma piora de 0,228 ms num pareamento a 20.000 pontos indica que o sinal depende do regime.

## 4. Consequências para o piloto e o próximo experimento

1. **Incluir no piloto a comparação com telemetria periódica mais frequente.** O piloto registrado (`experiments/refresh_pilot/PILOT_PROTOCOL.md`) já permite o contraste entre blocos "P4-reúsa com T = 30 s" contra "LV com T = 5 s", com a mesma carga e as mesmas chegadas, declarado antes dos dados.
2. **Medir bytes reais** dos dois lados (telemetria e sondas). O replay conta mensagens, não bytes.
3. **Separar o efeito fora da saturação.** A carga do piloto não leva o Pi a ≥ 95%. Se ainda houver ganho, ele não vem só da convexidade do custo.
4. **Numa validação futura:**
   - taxa de chegada maior, para medir o efeito manada da reutilização;
   - variação da demanda, para tornar o Jetson competitivo;
   - TTL explícito, com orçamento de bytes igualado à telemetria periódica.
