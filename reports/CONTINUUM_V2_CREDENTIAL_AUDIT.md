# Auditoria do acesso local à API Anthropic (commits da Aira até `d0cdb39`) • 22/12/2026

Escopo: `freshbind/continuum/key_store.py`, `experiments/continuum_v2/claude_access.py`, as mudanças em `freshbind/continuum/deciders.py`, `experiments/continuum_v2/test_claude_access.py` e `reports/CONTINUUM_V2_CLAUDE_ACCESS.md` (base `6ba9ba0`, seis commits). Auditor: Claude Code (Opus 5.5). A independência é parcial, porque um assistente audita o trabalho de outro.

Regras seguidas, conforme o pedido do pesquisador:

- O arquivo de credenciais não foi aberto, listado nem copiado.
- Nenhuma variável de ambiente foi impressa.
- Nenhum segredo foi registrado.
- A disponibilidade da chave foi verificada **só** pela interface implementada.
- Nenhuma chamada paga foi feita.

## 1. Verificações executadas

| Verificação | Resultado |
|---|---|
| `python3 -m experiments.continuum_v2.claude_access check` | `Arquivo local OK (0600). Autenticação remota não testada.` (saída 0). **A chave está configurada.** A validade no provedor não foi testada, porque isso exigiria chamada paga. |
| `... claude_access mock` | `mode=offline_mock`, `label=A`, `reason=ok` (custo e tempo simulados) |
| `test_claude_access` (10) e `test_continuum` (24) | 34/34 OK |
| Todas as suítes do repositório | OK. As de e04, e06a, e06b/analyze e medium_routes/criterion precisam da `.venv` (sklearn, scipy, matplotlib), como antes. A de e03 só roda do próprio diretório, como antes. |
| Formato de requisição contra a documentação oficial (22/12/2026) | Correto para o Haiku 5.5: `temperature` omitido (parâmetros de amostragem retornam erro nos modelos 4.7+), `thinking: disabled` válido até effort `high`, texto selecionado por `type == "text"` (a resposta pode começar com blocos `thinking`), `stop_reason` diferente de `end_turn` tratado como inválido. A versão `anthropic-version: 2023-06-01` continua aceita, e a atual é `2026-10-21`. Como não enviamos parâmetros de amostragem, a migração é opcional. |
| Preços usados na provisão (0,10 / 0,50 US$/MTok) | Conferem com a página oficial de preços do Haiku 5.5 (prompts < 100 k tokens). |

## 2. O que está bem feito

- **Armazenamento:**
  - O diretório exige modo 0700 e o arquivo exige 0600, ambos com o dono verificado.
  - A abertura usa `O_NOFOLLOW` e `nlink == 1`, o que recusa symlink e hardlink.
  - A gravação é atômica, com `mkstemp`, `fsync` e `link`, e nunca sobrescreve sem `--replace`.
  - O formato é validado: prefixo, ASCII imprimível e ≤ 4096 bytes. Uma linha `export` ou um arquivo `.env` são recusados.
  - O conteúdo nunca é executado.
- **Ordem das travas:** a chave só é lida depois das três autorizações (código, `FRESHBIND_ALLOW_PAID_API=1` e orçamento com preços), e há teste que verifica isso (`test_gates_before_read`).
- **Vazamento:**
  - Redirecionamentos não recebem cabeçalhos de credencial (`_NoRedirect`).
  - Erros HTTP viram só o código, e o corpo não é registrado.
  - Os testes buscam o valor fictício em toda a saída.
- **Custo:** reserva por estimativa antes de cada requisição, inclusive concorrentes (lock), e mantém a reserva em falhas ambíguas.

## 3. Achados e o que foi feito

| # | Gravidade | Achado | Ação nesta etapa |
|---|---|---|---|
| A1 | Média (conhecida, declarada pela Aira) | O orçamento era por instância: não persistia entre processos nem reinícios, e não havia regra de parada. | **Implementado** o ledger persistente `freshbind/continuum/ledger.py` (seção 4). |
| A2 | Média | O transporte padrão (`http_json`) abre **uma conexão TCP+TLS por chamada**. Numa caracterização, isso mede sempre a latência a frio e superestima o d de um decisor por API. | **Implementado** `PersistentHTTPS`: keep-alive, um host, sem redirecionamento nem proxy, e marca `new_connection` por chamada. A campanha separa o custo frio do quente. |
| A3 | Baixa | Sonnet 5.6 e Opus 5.6 rejeitam `thinking: disabled` (400) e raciocinam por padrão. Com `max_output_tokens` de 16 ou 64, a resposta pode terminar antes do texto e virar "inválida". | Backend aceita `thinking` (`auto`, `disabled`, `adaptive` ou `omit`) e `effort`. `auto` preserva o comportamento da Aira: Haiku sem raciocínio, campo omitido nos demais. A célula opcional com Sonnet usa 1024 tokens. |
| A4 | Baixa | Sem saída estruturada, a validade depende de o modelo emitir JSON livre. O benchmark local usou schema, então não haveria paridade. | Opção `structured` (`output_config.format`, mesmo schema do Ollama). O padrão é desligado, para manter o `probe`. A campanha mede os dois casos (células `H-warm` e `H-free`). |
| A5 | Baixa | Todas as falhas retêm a reserva por instância, inclusive HTTP 400, 401, 403, 404 e 413, que certamente não são cobradas. A regra é conservadora e segura. | No ledger, as falhas certamente não cobradas liberam a reserva (`released`), e as ambíguas (timeout, 5xx, 529, queda de conexão) ficam como `unknown` e **contam como gasto** até conciliação no Console. O caminho por instância não mudou. |
| A6 | Informativa | O orçamento por instância soma floats e pode recusar uma chamada ~1e-17 US$ antes do limite. É conservador e inofensivo. | Sem mudança. No ledger, o mesmo defeito causaria recusas indevidas em testes concorrentes, e foi corrigido com tolerância de 1 nano-dólar. |
| A7 | Informativa | O arquivo de texto não protege contra processos do mesmo usuário Linux, como a própria Aira documenta. | Mantido como limitação declarada. Este agente não leu o arquivo. |

Nenhum achado invalida o trabalho da Aira, e nenhuma mudança dela foi revertida. As adições são retrocompatíveis: os 10 testes originais continuam passando sem alteração.

## 4. Controle financeiro persistente (tarefa 6)

Arquivo `freshbind/continuum/ledger.py`. Usa SQLite em WAL, com `synchronous=FULL` e uma conexão por thread. Os processos se serializam por `BEGIN IMMEDIATE`. O local padrão é `~/.local/state/freshbind/api_ledger.sqlite3`, com modos 0700 e 0600.

- **Campanha:** tem orçamento, teto de chamadas e teto opcional por minuto. O estado é `active` ou `stopped`, com o motivo.
- **Entrada por requisição:** a `request_key` é única por campanha. Por isso a retomada é idempotente: uma chave já `committed` gera `AlreadyDone` e não é paga de novo.
- **Reserva:** antes de enviar, verifica atomicamente: campanha ativa, chamadas abaixo do teto, e gasto + reservado + estimativa ≤ orçamento. Ao atingir o orçamento ou o teto, **a campanha é parada de forma persistente**, e todos os processos veem a parada na próxima reserva. A reabertura só acontece por `resume()`, com limites maiores, nunca abaixo do já gasto, e com motivo registrado.
- **Recuperação:** reservas de processos que morreram viram `unknown` e continuam contadas.
- **Integração:** `RemoteBackend(..., ledger=, campaign=)` e `decide(prompt, request_key=)`. Com ledger, ele é a autoridade do orçamento, mas preços, `allow_paid` e `FRESHBIND_ALLOW_PAID_API=1` continuam obrigatórios. Em `llm_v2`, use `backend.ledger_campaign`. A chave da requisição é `<run_id>/<req_id>`. Uma `BudgetStop` interrompe as chamadas pagas daquele processo; o restante da execução usa o fallback, com `reason=ledger_stop`, e é marcado para exclusão na análise.
- **Linha de comando:** `api_campaign.py open-ledger | status | stop`.
- **Testes** (`test_ledger.py`, 13):
  - 4 processos concorrentes fazem exatamente orçamento ÷ estimativa chamadas;
  - 6 threads da mesma instância também;
  - parada persistente, visível a outro processo;
  - retomada idempotente;
  - órfãos viram `unknown`;
  - teto de chamadas e teto por minuto (este é transitório e não para a campanha);
  - classes de cobrança (400 → `released`; 529 e timeout → `unknown`; conexão recusada → `released`);
  - o backend respeita o ledger;
  - o ledger dispensa orçamento por instância, mas não a autorização do processo.

**Limite:** o ledger não conhece o limite de gastos do workspace no Console. Esse limite é a rede de segurança externa e deve ser configurado pelo pesquisador, igual ou abaixo do orçamento do ledger.

## 5. Pendências

- Uma chamada `probe --live`, com aprovação, para confirmar a autenticação. Ela também confirmaria em produção o formato com `output_config` e `thinking`, que só foi validado contra a documentação.
- Configurar no Console o limite de gastos do workspace de pesquisa.
- Decidir se `anthropic-version` migra para `2026-10-21` (opcional; os testes cobrem o corpo, não o cabeçalho).
