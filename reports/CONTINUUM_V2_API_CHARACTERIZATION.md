# Campanha de caracterização da API Anthropic — PREPARADA, NÃO EXECUTADA • 22/12/2026

Exploratória, não confirmatória. Nenhuma chamada foi feita, nem paga nem gratuita. Plano: `configs/continuum_v2/api_campaign.draft.json` (`status: draft`). Script: `experiments/continuum_v2/api_campaign.py`.

## Objetivo

Medir, para um decisor remoto, as quantidades que o benchmark local mediu na R9700, **nos mesmos estímulos**:

- latência ponta a ponta controlador → provedor, separando conexão nova de keep-alive;
- validade das respostas;
- escolhas;
- custo real por decisão;
- efeito de decisão a mesmo atraso.

A latência medida é o d da análise de d\*, o que permite comparar o decisor por API com os ~350 ms do qwen3.6:35b e com d\* ≈ 12 ms.

## Equivalência com o benchmark local

- **Os mesmos 120 snapshots:** `bench.json`, semente 1, verificado contra o digest do `MANIFEST.json` antes de cada uso.
- **O mesmo `snapshot.render()`** nos três níveis de informação. As dicas de incerteza vêm de `uncertainty_hints`. Teste: o texto é idêntico ao do benchmark.
- **O mesmo schema de saída** `{"site": A|B|C}` (`output_config.format`, schema JSON).
- **Registros no formato do `calls.jsonl` local:** o `analyze_bench.py` processa a sessão da API sem mudanças (testado). O decomposto custo temporal / efeito de decisão sai igual.
- **Nada do testbed é enviado:** só texto sintético. O RTT da nuvem nos snapshots é hipotético, como no benchmark local.

## Células

| Célula | Modelo e configuração | Estímulos | Chamadas | O que mede |
|---|---|---|---:|---|
| H-cold | Haiku 5.5, `thinking: disabled`, effort `low`, schema, `max_tokens` 32 | 10 snapshots, nível convencional, **conexão nova** por chamada, intervalo de 20 s | 10 | custo de TCP+TLS e de compilação da gramática do schema (1ª chamada) |
| H-warm | idem, keep-alive | 120 × 3 níveis, ordem aleatória com semente, 1 chamada/s | 360 | latência quente, validade, viés de posição, cópia da dica, efeito de decisão |
| H-free | idem, **sem schema** | 120, nível temporal | 120 | validade com JSON livre (configuração do `probe` da Aira) |
| H-conc4 | idem | 40, nível temporal, 4 chamadas simultâneas em 4 conexões | 40 | se o provedor serializa (local: lote limitado, latência ×2) |
| H-think | `thinking: adaptive`, effort `low`, `max_tokens` 1024 | 30, nível temporal | 30 | custo e benefício de raciocinar (local: ~18 s e 55% de inválidas) |
| H-slot | como H-warm | 60, nível temporal, sessões S2 e S3 com ≥ 4 h de distância | 120 | variação de d por horário |
| S-warm (opcional) | Sonnet 5.6, `thinking` omitido (`disabled` causaria 400), effort `low`, 1024 | 60, nível temporal | 60 | modelo maior. Exige aprovação à parte. |

## Custo (preços oficiais conferidos em 22/12/2026)

| | Chamadas | Limite superior (reservado pelo ledger) | Esperado |
|---|---:|---:|---:|
| Obrigatórias | 680 | **US$ 0,125** | **US$ 0,038** |
| Opcional (Sonnet 5.6) | 60 | US$ 0,79 | US$ 0,29 |

- **Limite superior:** bytes UTF-8 + 512 tokens de entrada, mais o `max_tokens` inteiro de saída por chamada (`RemoteBackend.estimate`).
- **Esperado:** as contagens de tokens do Qwen × 1,30 (o tokenizer do Claude 4.7+ conta cerca de 30% mais tokens) e 8 tokens de saída (400 nas células com raciocínio).
- **Ledger proposto:** campanha `api-char-v1`, orçamento de US$ 0,20, teto de 680 chamadas e de 60 por minuto. A célula opcional exige `resume()` com novo limite, aprovado à parte.
- **Pré-checagem gratuita, opcional:** `/v1/messages/count_tokens` é gratuito, mas tem limite de taxa e também envia os prompts sintéticos. Ele substituiria o limite superior por contagens exatas. Fica igualmente sujeito à aprovação.

## Execução, quando aprovada

1. O pesquisador revisa o plano e altera `status` para `approved`.
2. Configura no Console um limite de gastos ≤ US$ 0,20 no workspace de pesquisa.
3. Roda `claude_access probe --live`, com `FRESHBIND_ALLOW_PAID_API=1` só nesse processo, e espera `mode=live` e `reason=ok`.
4. Abre o ledger: `python3 experiments/continuum_v2/api_campaign.py open-ledger`.
5. Executa a sessão S1: `FRESHBIND_ALLOW_PAID_API=1 python3 experiments/continuum_v2/api_campaign.py run --session S1 --out data/continuum_v2/api_char/S1 --confirm`.
6. Executa as sessões S2 e S3 em outros horários, com `--cells H-slot`.
7. Acompanha com `api_campaign.py status` e, se preciso, interrompe com `api_campaign.py stop`.
8. Analisa com `python3 experiments/continuum_v2/analyze_bench.py data/continuum_v2/api_char/S1`.

**Garantias:**

- sem retentativas automáticas;
- retomável, porque chaves já cobradas são puladas;
- a primeira `BudgetStop` encerra a sessão e grava o motivo no `session.json`;
- falhas ambíguas contam como gasto até conciliação.

## Validação offline feita

`test_api_campaign.py` (7 testes) roda o pipeline inteiro com transporte simulado (sem chave e sem rede) e verifica:

- 560 chamadas registradas e confirmadas no ledger;
- uma segunda execução não paga nada de novo;
- o `analyze_bench` consome a saída;
- orçamento pequeno resulta em parada persistente, sem novas chamadas depois;
- falhas ficam `unknown` e são contadas;
- a execução real sem aprovação é bloqueada.

Também houve uma execução simulada via CLI no scratchpad: 370 chamadas confirmadas.

## Limitações

- A latência vale para o caminho LuffyUB → `api.anthropic.com` naquele horário e rede. A variação por horário é amostrada em H-slot, mas não por região.
- Prompts curtos (~300–600 tokens): o cache de prompt (mínimo de 512 tokens no Haiku 5.5) não entra no desenho.
- Os snapshots formam um conjunto de **caracterização** balanceado e selecionado, não uma carga representativa, como no benchmark local.

## Terceira etapa (22/12/2026): chamada real de integração e pré-registro

### Chamada de integração autorizada

- **Execução:** `FRESHBIND_ALLOW_PAID_API=1 python3 experiments/continuum_v2/api_campaign.py probe --live`, que agora passa pelo
  ledger persistente. A campanha `api-char-v1` tem teto de US$ 0,50 **incluindo esta chamada** e no máximo 681 chamadas
  (680 + 1 sonda).
- **Credencial:** veio exclusivamente de `key_store`. Não houve leitura direta do arquivo nem impressão de variáveis.
- **Requisição:**
  - modelo `claude-haiku-5-5`, `anthropic-version: 2026-10-21` (a versão atual);
  - `thinking: disabled`, `output_config.effort: low`, `output_config.format` (json_schema), `max_tokens` 32;
  - prompt sintético `s0000/temporal` do benchmark.
- **Resultado: HTTP 400 `invalid_request_error`**, "Your credit balance is too low to access the Anthropic API".
  - Latência da resposta: 399 ms.
  - Por ser HTTP 400, o ledger classificou a chamada como **não cobrada** e liberou a reserva: gasto US$ 0, 0 chamadas
    contabilizadas, estado `released`.
  - Registro: `data/continuum_v2/api_char/probe/` (sem segredos; `request-id` ausente nessa resposta).

**O que foi e o que não foi verificado:**

| Item | Situação |
|---|---|
| Autenticação | **Provável, não comprovada.** Uma chave inválida resulta em 401 `authentication_error`. Aqui a recusa foi por saldo, o que indica chave reconhecida. Não tratamos isso como prova de que o corpo seria aceito. |
| Validade da resposta, tokens, latência de inferência | **não verificados** (sem resposta de modelo) |
| Contabilização financeira | **verificada no caminho de falha:** reserva → HTTP 400 → liberação, gasto 0. O caminho de sucesso (commit com `usage`) segue verificado apenas com transporte simulado. |
| Compatibilidade de `output_config` e `thinking` com 2026-10-21 | **não verificada**: a recusa por saldo pode ocorrer antes da validação do corpo |
| Limite de gasto do workspace e recarga automática | **não confirmados.** Não há como consultá-los sem chave de administrador. Exige confirmação no Console. |

**Consequência:** a condição autorizada ("se o teste passar e o limite do workspace estiver confirmado") **não foi
satisfeita**. **A campanha de 680 chamadas não foi iniciada.** Nenhuma nova chamada paga foi tentada.

Para destravar, cabe ao pesquisador:
1. adicionar crédito à organização da API (o Console indica mínimo de US$ 5);
2. fixar no Console um limite de gasto do workspace ≤ US$ 0,50, se possível;
3. manter a recarga automática desligada.

Depois disso, uma nova sonda (1 chamada, dentro do mesmo teto) decide se a campanha roda.

### Pré-registro

- `configs/continuum_v2/api_campaign.draft.json` está com status `preregistered` desde 22/12/2026,
  SHA-256 `c6812eff69c7114dd62926f8686c37ddbbda60cafb7d88c605a84a8779a8171d`.
- O comando `plan` se recusa a regenerar um plano que não esteja em rascunho, e `run` exige status `approved`. Assim, o
  pré-registro congela o desenho sem autorizar a execução.
- Conteúdo congelado: células, prompts (idênticos ao benchmark local), ordem, limites, versão da API, teto de US$ 0,50 e
  agenda proposta.
- A análise é a mesma de `analyze_bench.py`: latência ponta a ponta e TTFT por célula, decomposição warm/conc, taxa de
  rótulos válidos, custo por chamada a partir de `usage` e confronto com o ledger.

### Agenda proposta para variabilidade temporal (H-slot, 60 chamadas por sessão)

Horários em BRT (UTC−3), em dias distintos, com pelo menos 4 h de intervalo:

| Sessão | Horário (BRT) | Horário (UTC) | Contexto esperado | Células |
|---|---|---|---|---|
| S1 | 20:00–21:00 | 23:00 | tarde nos EUA | todas as obrigatórias |
| S2 | 11:00–12:00 do dia útil seguinte | 14:00 | manhã na costa leste dos EUA e tarde na Europa (provável pico) | H-slot |
| S3 | 03:00–04:00 do dia seguinte | 06:00 | madrugada nos EUA (provável vale) | H-slot |

- Evitar 24–26/12 e 31/12–01/01. Se não for possível, registrar o feriado como covariável.
- Com três janelas de um dia cada, o resultado é **descritivo**: mostra a amplitude da variação, mas não permite
  afirmar periodicidade diária.
