# Chave local da API Anthropic para o FreshBind

Extensão da `freshbind/continuum-v2` (base `6ba9ba0`). Use o repositório principal do experimento no LuffyUB, sem mesclar a implementação paralela `freshbind/claude-api`. Requer Linux, Bash e Python 3 no controlador, sem novas dependências.

## Configuração pelo pesquisador

No terminal do LuffyUB em que já exportou a variável do projeto, entre na raiz do código atualizado e execute

```bash
python3 -m experiments.continuum_v2.claude_access save &&
unset FRESHBIND_ANTHROPIC_API_KEY FRESHBIND_ALLOW_PAID_API &&
python3 -m experiments.continuum_v2.claude_access check
```

Se a variável exportada não estiver disponível, `save` solicita a chave sem eco em um terminal interativo. Use um terminal pessoal, fora da interface do agente. Evite gravação de terminal, depuração de shell e passagem do valor em argumentos. A sessão anterior pode continuar com a variável caso o comando rode em outra janela. Remova-a lá também.

O arquivo de texto `~/.config/freshbind/anthropic.key` é local, sem criptografia. A pasta requer modo 0700 e o arquivo 0600. Outros processos do mesmo usuário e o administrador podem lê-lo. Não sincronize o arquivo, não o envie para nós, nem o inclua em pacotes de dados. A chave deve estar vinculada a um workspace de pesquisa com limite financeiro. Use o gerenciador de segredos da instituição quando exigido.

Para rotação, remova a variável antiga do shell, use `save --replace` e revogue a chave antiga no Console. Para abandonar o armazenamento local, remova o arquivo e a variável. Excluir a cópia não revoga uma credencial no provedor.

## Verificações sem custo em qualquer sessão do mesmo usuário

```bash
python3 -m experiments.continuum_v2.claude_access check
python3 -m experiments.continuum_v2.claude_access mock
python3 -m unittest experiments.continuum_v2.test_claude_access experiments.continuum_v2.test_continuum
```

`check` verifica apenas o arquivo, a propriedade, as permissões e o formato. A saída de `mock`, inclusive custo e tempos, é simulada. Não é evidência de autenticação, latência remota nem preço de uma campanha.

## Uma chamada real, exclusivamente após autorização

O comando abaixo envia apenas um cenário sintético gerado no momento, sem traços de laboratório. Pode consumir créditos. Não há retentativa automática.

```bash
FRESHBIND_ALLOW_PAID_API=1 python3 -m experiments.continuum_v2.claude_access probe --live
```

O teste usa Claude Haiku 5.5 com até 64 tokens de saída. `mode=live`, `reason=ok` e a escolha de uma opção válida indicam sucesso. Não registre o corpo de erros HTTP. Confira a cobrança no Console. Para uma nova campanha, verifique [preços](https://platform.claude.com/docs/en/about-claude/pricing) e [opções do modelo](https://platform.claude.com/docs/en/models/haiku-5-5/whats-new-haiku-5-5). A provisão local do teste individual é de US$ 0,01. Ela usa os preços de referência para prompts curtos da API padrão em 22/12/2026.

## Para o integrador

- O processo `llm_v2` usa `AnthropicBackend`. Configure `kind=anthropic` e `key_env=FRESHBIND_ANTHROPIC_API_KEY` nos parâmetros do backend, jamais o valor da chave. A variável dedicada, se presente, tem prioridade. Quando ausente, só esse par de provedor e nome habilita a leitura do arquivo no diretório pessoal. O login do Claude Code é independente.
- As travas originais continuam exigindo autorização no código, `FRESHBIND_ALLOW_PAID_API=1` no processo e orçamento positivo com preços válidos. Não exporte a autorização em perfis permanentes. As matrizes rascunho continuam sem aprovação.
- O controle por instância reserva uma estimativa antes de cada requisição, inclusive as simultâneas, contabilizando bytes do prompt mais uma margem e o máximo de saída. Em falhas ambíguas mantém a reserva. O cálculo não reproduz o tokenizer nem cobre toda modalidade de cobrança. O orçamento não persiste entre processos ou reinícios. Para 1.000 decisões, implementar primeiro contador e orçamento compartilhados e persistentes, incluindo retomadas, limites do workspace e uma regra de parada. Esta mudança não autoriza essa campanha.
- O arquivo não é um isolamento contra agentes com acesso irrestrito à mesma conta Linux. Não peça ao agente para inspecionar a chave ou listar o ambiente. Use apenas `check` e `mock` para preparar a próxima sessão.

## Complemento da integração (Claude Code, 22/12/2026)

O texto acima, da Aira, foi preservado. Auditoria completa em [CONTINUUM_V2_CREDENTIAL_AUDIT.md](CONTINUUM_V2_CREDENTIAL_AUDIT.md). O pedido do item "Para o integrador" foi atendido:

- **Orçamento persistente e compartilhado:** `freshbind/continuum/ledger.py`. Opções `RemoteBackend(..., ledger=, campaign=)` e `decide(prompt, request_key=)`; no `llm_v2`, `backend.ledger_campaign`. Inclui retomada idempotente, teto de chamadas e por minuto, parada automática persistente, recuperação de órfãos e conciliação de falhas ambíguas. O limite de gastos do workspace no Console continua sendo a rede de segurança externa.
- **Transporte keep-alive** `PersistentHTTPS`, para medir a latência quente separada do custo de TCP+TLS.
- **`AnthropicBackend`:** novas opções `thinking`, `effort` e `structured`. O padrão (`auto`, sem effort, sem schema) reproduz exatamente o comportamento descrito acima.
- **Campanha preparada:** `experiments/continuum_v2/api_campaign.py`. Detalhes em [CONTINUUM_V2_API_CHARACTERIZATION.md](CONTINUUM_V2_API_CHARACTERIZATION.md). Não foi executada.

A verificação desta sessão usou apenas `claude_access check` (resultado `Arquivo local OK (0600)`) e `mock`. O arquivo não foi lido diretamente, e o ambiente não foi listado.
