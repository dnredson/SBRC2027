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
