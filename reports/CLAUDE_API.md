# Claude como decisor de binding

Branch `freshbind/claude-api`, derivada de `freshbind/site-replication` em `7d033548`. Requer o controlador no desktop, Python 3.9+ e Bash. Usa apenas a biblioteca padrão. Nenhum destes passos provisiona uma máquina. A API devolve o ID de um destino. O código agrícola continua com os trabalhadores.

## Verificação local

Na raiz do repositório, execute

```bash
python3 -m unittest freshbind.testbed.test_claude_decider
bash scripts/check-claude.sh
```

O modo padrão `offline_mock` injeta uma resposta de teste. Seus tokens, status e tempos não são medições da Anthropic.

## Uma única chamada real opcional

Acesse [API keys](https://platform.claude.com/settings/keys) e crie uma chave em um workspace próprio para o SBRC. Verifique saldo e limite do workspace antes de usar. Mantenha a chave em um gerenciador de senhas, fora do Git e do histórico do shell. Nunca a cole em prompts, matrizes, URLs, arquivos de inventário ou logs. Evite sessões gravadas e compartilhamento de terminal.

Em um terminal Bash separado, na raiz do projeto, execute apenas se aceitar o consumo de API

```bash
bash scripts/check-claude.sh --live
```

O script lê a chave sem eco caso a variável não esteja definida. Exporta `FRESHBIND_ANTHROPIC_API_KEY` apenas no subshell e encerra junto com o processo. Uma variável que já existia no shell pai continua lá. Não use `ANTHROPIC_API_KEY` para este projeto, pois o Claude Code também a reconhece.

O teste envia uma única pergunta sintética, sem retentativa ou redirecionamento, com saída limitada a 64 tokens. O modelo inicial é `claude-haiku-5-5` com raciocínio adaptativo desligado. O processo retorna zero quando recebe uma escolha válida. Confira `mode=live`, `http_status=200` e `fallback_used=false`. Não use o retorno de uma única chamada para inferir desempenho. Um timeout ainda pode consumir créditos. Falhas HTTP 401 sugerem conferir a chave, 403 as permissões, 429 os limites. Nunca compartilhe a chave para diagnosticar.

Para manter a variável apenas no terminal de experimentos por mais de um comando, use

```bash
set +x
read -r -s -p 'API key do SBRC: ' FRESHBIND_ANTHROPIC_API_KEY
printf '\n'
export FRESHBIND_ANTHROPIC_API_KEY
# Execute aqui somente os comandos de experimento desejados.
unset FRESHBIND_ANTHROPIC_API_KEY
```

## Integração no controlador

As estratégias novas são `claude` e `ollama_paired`. A política histórica `llm` continua disponível. Abaixo estão campos para adicionar a braços de uma matriz revisada. Este fragmento não é uma matriz aprovada.

```json
{
  "arms": {
    "api": {"policy":"claude", "llm_model":"claude-haiku-5-5", "llm_info":"temporal", "llm_timeout":15, "claude_max_calls":1},
    "local": {"policy":"ollama_paired", "llm_model":"qwen3.6:35b", "llm_info":"temporal", "llm_timeout":15}
  }
}
```

- O processo `campaign.py` exige a autorização explícita `--claude-max-calls N` além do teto por execução. A soma dos tetos de todas as execuções expandidas precisa caber em N, inclusive réplicas e braços já concluídos. A autorização é por invocação. Reiniciar pode gerar novas cobranças. Para testar o planejamento, use `--dry-run` sem chave. O runner histórico pode consultar versões dos dispositivos nesse modo.
- O teto conta tentativas, inclusive erros, e não expressa dinheiro. Ao atingi-lo o controlador usa Round Robin com `error=call_limit`. Marque esses pedidos como fallback. Não os contabilize como escolhas do modelo. Uma campanha de uma chamada serve apenas para integração. Defina teto, timeout, taxa e critérios de falha antes de coletar. A saída DONE do runner não certifica qualidade de resposta.
- Na execução via CLI, a chave do projeto é retirada do ambiente do runner antes de iniciar subprocessos e repassada somente ao controlador Claude. O endpoint HTTPS é fixo. A entrada TCP de requisições para os dois decisores está restrita ao loopback. Mantenha os demais canais do testbed em rede privada. A chave não é aceita como argumento.
- Para o mesmo estado, ordem de inventário, semente, identificador do pedido e modo de informação, as políticas novas recebem o mesmo texto. Os destinos usam IDs temporários ordenados por uma permutação determinística. São enviados os pontos da tarefa e os valores numéricos de CPU, requisições em voo, slots e RTT. Forneça RTTs medidos. O modo `temporal` acrescenta histórico, idade e intervalo. `uncertainty` acrescenta erro estimado pelo TE-B e exige `local_descriptor=true` e descritores válidos. Não é enviado o custo v2. Uma mesma semente ao vivo não garante snapshots iguais. Para compará-los, confira `prompt_sha256`.
- O registro contém tempo de decisão, erro ou status, indicador de fallback, modelo e tokens disponíveis. A duração HTTP inclui transporte. O timeout do cliente vale por operação de socket e respostas tardias são descartadas. Prompt e resposta bruta não entram nos logs do adaptador. Os registros gerais do laboratório ainda requerem sanitização antes de publicação.
- Esta integração não valida rotas de nuvem, desempenho da GPU ou superioridade de um modelo. Verificar a alocação da GPU, a versão efetiva, os efeitos de ordem, as diferenças de modelos e o orçamento financeiro antes de qualquer campanha.

Documentação oficial em [workspaces e chaves](https://support.claude.com/pt/articles/9796807-criar-e-gerenciar-workspaces-no-console-claude), [Messages API](https://platform.claude.com/docs/en/api/messages) e [autenticação do Claude Code](https://code.claude.com/docs/en/authentication).
