# Registro de uso de ferramentas de IA (para a declaração exigida pelo Manual de Publicações da SBC)

Este arquivo registra, por etapa, o uso de assistentes de IA no desenvolvimento e na análise experimental do FreshBind. A responsabilidade científica pelas decisões, pela verificação dos resultados e pelo texto final é dos autores.

| Período | Ferramenta | Etapas | Natureza da assistência | Verificação humana pendente/realizada |
|---|---|---|---|---|
| até 07/12/2026 | OpenAI Codex | E0.1–E0.3: auditoria dos traços, replay causal, treino e avaliação exploratória | geração de código, execução de scripts, redação de relatórios (ver histórico de `freshbind/e03`) | registrada nos commits do Codex |
| 07/12/2026 | Anthropic Claude Code (modelo Claude Opus 5.5) | E0.4 (ablação, custo, congelamento), testbed distribuído (`freshbind/testbed`), calibração e smoke test locais, proposta E1–E4, relatório de bloqueios | geração e execução de código, análises estatísticas descritivas, figuras, redação de relatórios técnicos e do protocolo proposto | **pendente**: revisão científica da matriz E1–E4 e dos relatórios E0.4 pelo pesquisador |
| 07/12/2026 | Anthropic Claude Code (Claude Opus 5.5) | diagnóstico dos dispositivos, calibração física, smoke distribuído, protocolo/campanha/análise da E0.5, matriz E1–E4 v3 | execução remota por SSH de coletores e calibração, geração de código, análises estatísticas, figuras e relatórios | **pendente**: revisão do pesquisador de E05_RESULTS e da matriz v3 |
| 08–21/12/2026 | Anthropic Claude Code (Claude Opus 5.5) | E0.6a (diagnóstico da E0.5, features causais, validação agrupada, auditoria de vazamento, simulação de decisão, congelamento v1), integração das políticas v1 e do decisor LLM (Ollama) ao testbed, proposta E0.6b, matriz E1–E4 v4 | geração e execução de código, análises, figuras, relatórios; consulta ao artigo de Hamid et al. (2026) para descrevê-lo corretamente | **pendente**: revisão do pesquisador de E06A_RESULTS, da proposta E0.6b e da matriz v4 |
| 21/12/2026 | Anthropic Claude Code (Claude Opus 5.5) | E0.6b: execução da coleta confirmatória aprovada (120 execuções), análise pré-registrada sem alterações (`analyze.py`), secundários descritivos pós-resultado (`secondaries.py`), empacotamento dos dados brutos, relatório E06B_RESULTS | execução de código e análises; redação do relatório | **pendente**: revisão do pesquisador de E06B_RESULTS e da matriz E1–E4 v5 |
| 21/12/2026 | Anthropic Claude Code (Claude Opus 5.5) | Errata da E0.6b (achado do Dot, confirmado pela Aira), função de decisão v2 com testes exaustivos e remoção de endereços de LAN dos arquivos versionados | código, testes e redação | **pendente**: revisão do pesquisador da errata e da v2 |
| 21/12/2026 | Anthropic Claude Code (Claude Opus 5.5) | Auditoria independente do replay de atualização seletiva (Aira), integração por fast-forward, implementação do canal de sondagem, armazenamento de observações e reutilização no testbed, registro e execução do piloto de 16 execuções, proposta de reutilização de decisões de LLM | código, testes, execução e redação | **pendente**: revisão do pesquisador |
| 21/12/2026 | Anthropic Claude Code (Claude Opus 5.5) | Piloto de atualização seletiva: verificação da bancada e dos relógios, monitor de offset e correção na análise (desvio D4, registrado antes da coleta), execução das 16 execuções, análise registrada, decomposição pós-hoc da latência, empacotamento sanitizado e relatório | código, execução, análise e redação | **pendente de revisão humana** |
| 21/12/2026 | Anthropic Claude Code (Claude Opus 5.5) | Revisão crítica e reprodução da auditoria da Aira (`freshbind/service-calibration`), integração por fast-forward, implementação do braço de rota fixa e da instrumentação monotônica, registro de traços e do protocolo antes da coleta, smokes, execução das 16 medições diagnósticas, análise registrada, empacotamento sanitizado, relatório e rascunhos dos protocolos de calibração e frescor × fidelidade | código, testes, execução, análise e redação | **pendente de revisão humana** |
| 22/12/2026 | Anthropic Claude Code (Claude Opus 5.5) | Calibração noturna do modelo de serviço: instrumentação (CPU de processo, tempos monotônicos, CPU por núcleo, frequência, afinidade), protocolo definitivo registrado antes da coleta, testes e smokes, execução autônoma das 108 configurações com monitor de segurança, análise registrada, congelamento dos modelos, figuras, reanálises exploratórias, sensibilidade de relógio das rotas fixas, empacotamento sanitizado e proposta de piloto frescor × fidelidade (não executado) | código, testes, execução, análise e redação | **pendente de revisão humana** |
| 22/12/2026 | Anthropic Claude Code (Claude Opus 5.5) | Triagem de oportunidade de decisão em demanda média (protocolo da Aira, `e25bba5`): revisão independente e reprodução, integração por fast-forward, supervisor de segurança, aplicação literal do critério, preflight, smoke, execução supervisionada das 18 medições físicas, análise registrada, figuras, empacotamento sanitizado com reprodução byte a byte e relatório (resultado negativo; proposta de 5.100 pontos não preparada, por não atender ao critério) | código, testes, execução, análise e redação | **pendente de revisão humana** |

Diretrizes adotadas:

- Nenhum dado experimental foi gerado por IA. Os traços vêm de coletas físicas (E0.1/E0.2/E0.5), e as previsões, de modelos treinados por código versionado e reproduzível.
- Resultados negativos foram mantidos.
- O acesso aos dispositivos usou as chaves SSH já configuradas no LuffyUB (via agente SSH). Nenhuma credencial foi lida, criada ou registrada no repositório.
- Sugestão de texto para o artigo, a ajustar conforme a versão vigente do manual: "Ferramentas de IA generativa (OpenAI Codex e Anthropic Claude Code) foram utilizadas como assistentes no desenvolvimento de software experimental, na automação de análises e na redação de relatórios técnicos internos. Todos os resultados foram verificados pelos autores, que assumem integral responsabilidade pelo conteúdo."

## 22/12/2026 • revisão de escopo da infraestrutura

O assistente OpenAI Codex revisou o código e os registros das rotas de CPU, preparou e executou o recálculo descritivo dos subconjuntos, escreveu uma verificação estática com testes e preparou a proposta em `reports/SITE_REPLICATION.md`. Também revisou as seções de arquitetura, método e resultados em `paper/testbed-scope`. Aguardam revisão dos autores. Nenhuma coleta física, contratação ou consulta experimental a API externa nesta etapa.

## 22/12/2026 • continuum-v2 (auditoria, arquitetura, protocolo, caracterização exploratória)

O assistente Anthropic Claude Code (modelo Claude Opus 5.5) executou, a pedido do pesquisador:

- a auditoria independente da revisão da Aira (Codex), com recálculo por script novo;
- o diagnóstico não destrutivo dos três equipamentos via SSH, usando as chaves já configuradas;
- o desenvolvimento de `freshbind/continuum/` e `experiments/continuum_v2/`, com testes e mocks;
- os recibos de identidade nos três equipamentos, a partir de diretório temporário removido em seguida;
- o benchmark exploratório do decisor local na R9700, com gate contra uso concorrente da GPU;
- smoke local;
- a pesquisa de preços públicos;
- a redação dos relatórios `CONTINUUM_V2_*`, `LOCAL_LLM_CHARACTERIZATION`, `CLOUD_DEPLOYMENT_OPTIONS`.

Nenhuma credencial foi lida ou criada. Nenhuma API paga foi chamada. Nenhum recurso foi contratado. Nenhuma configuração administrativa foi alterada. Nenhum processo ou sessão de outro projeto foi interrompido. Nenhum dado experimental foi enviado a terceiros: a pesquisa de preços usou apenas buscas públicas, sem dados do projeto. Os resultados aguardam revisão dos autores. A auditoria de um assistente sobre o trabalho de outro tem independência parcial.

## 22/12/2026 • acesso local à API na continuum-v2

Codex preparou, em branch separada, a opção de armazenar a chave localmente, o teste sintético individual com autorização explícita e os testes de sessão, reserva de custo e redação de erros. Ver `reports/CONTINUUM_V2_CLAUDE_ACCESS.md`. A validação usou um diretório temporário com credenciais fictícias e transporte simulado. Nenhuma credencial real foi recebida, nenhum serviço foi contratado e nenhuma chamada paga foi executada. Revisão dos autores pendente.

## 22/12/2026 • continuum-v2, segunda etapa (Claude Code, Claude Opus 5.5)

A pedido do pesquisador, o assistente:

- auditou a implementação de acesso local à API feita pela Aira, verificando a chave **só** pela interface `claude_access check` e `mock`, sem ler o arquivo de credenciais nem listar o ambiente;
- implementou o ledger financeiro persistente, a telemetria de filas e a matriz B v2;
- preparou a campanha de caracterização da API sem executá-la;
- diagnosticou o disco do LuffyUB em modo somente leitura;
- formalizou e validou em replay a latência de equilíbrio d\*;
- redigiu a proposta de decisões antecipadas e reúso condicionado.

As consultas à documentação oficial da Anthropic (preços, schema de saída, effort, versões da API, contagem de tokens) não enviaram dados do projeto. O único acesso aos dispositivos foi a análise sintática do código pelo Python do Jetson, via stdin, sem gravar arquivos. Nenhuma chamada de API foi feita, nem paga nem gratuita. Nenhum arquivo foi excluído, exceto dois `__init__.py` que o próprio assistente criou por engano minutos antes. Nenhum recurso foi contratado e nenhuma campanha foi iniciada. Os resultados aguardam revisão dos autores.

## 22/12/2026 • continuum-v2, terceira etapa (Claude Code, Claude Opus 5.5)

A pedido do pesquisador, o assistente:

- verificou e publicou a branch experimental;
- fez **uma** chamada real à API da Anthropic (Haiku 5.5, prompt sintético, chave obtida só pela interface `key_store`, registrada no ledger persistente). A chamada foi recusada por falta de crédito e não houve cobrança;
- pré-registrou o plano da campanha, que **não** foi executada;
- implantou o código no Pi e no Jetson, preservando a instalação anterior para rollback, e fez testes físicos de telemetria de fila;
- confirmou em modo somente leitura os modelos e as duplicatas do Ollama;
- aprofundou a teoria de d\* com contraexemplos calculados exatamente;
- registrou o protocolo do E1, executou o E1 com o modelo local `qwen3.6:35b` sob a guarda de GPU e analisou os resultados.

Nenhum dado experimental saiu da máquina. Ao provedor foi enviado apenas um prompt sintético do benchmark. Nenhum arquivo foi excluído e nenhuma VM ou serviço foi contratado.

**Desvio:** um processo de análise do próprio assistente competiu por CPU com parte do E1. As execuções afetadas foram preservadas e repetidas, e o desvio está documentado em `reports/CONTINUUM_V2_E1_RESULTS.md`. Resultados e textos aguardam revisão dos autores.

## 22/12/2026 • continuum-v2, quarta etapa (Claude Code, Claude Opus 5.5)

A revisão independente do E1 feita pela Aira (`CONTINUUM_V2_E1_SCOPE_REVIEW.md`) declara ter sido preparada com o
OpenAI Codex. A pedido do pesquisador, o assistente:

- reproduziu essa revisão e a auditou com código próprio, integrando as correções por errata, sem alterar os dados e
  scripts congelados do E1;
- revisou a teoria de d\* com exemplos calculados exatamente;
- desenvolveu, pré-registrou (publicado antes da avaliação), executou e analisou o E2, um estudo **exclusivamente
  offline** em simulação;
- preparou, **sem executar**, a revisão da matriz B e o piloto físico.

**Não houve:**
- chamada de API, nem paga nem gratuita;
- uso de LLM no experimento;
- acesso aos dispositivos;
- uso de GPU;
- envio de dados a terceiros;
- exclusão de arquivos. A única remoção foi um diretório de sondagem de tempo (`data/continuum_v2/e2/timing-probe`),
  criado pelo próprio assistente segundos antes com uma semente fora do plano. Ele é mencionado aqui por transparência;
- contratação de recursos.

Resultados e textos aguardam revisão dos autores.

## 22/12/2026 • continuum-v2, quinta etapa (Claude Code, Claude Opus 5.5)

A pedido do pesquisador, o assistente:

- reproduziu e auditou com código próprio a revisão P-CQS da Aira (preparada com assistência de IA, conforme o
  relatório dela) e a integrou por *fast-forward*;
- implementou e testou a telemetria de trabalho remanescente;
- implantou o código no Pi e no Jetson, com uma nova cópia de rollback e sem remover a anterior;
- executou um smoke test físico de 15,4 min (limite autorizado: 30 min), com a bancada verificada livre antes;
- estendeu a teoria (§13) com um exemplo exato;
- preparou o protocolo P-CQS v2, **sem executá-lo**.

**Não houve:** `sudo`, `netem`, API, VM, uso de GPU, limpeza de disco, deduplicação, envio de dados a terceiros nem
exclusão de arquivos. A *worktree* temporária usada na reprodução foi removida pelo próprio git
(`git worktree remove`), sem afetar o repositório.

Resultados e textos aguardam revisão dos autores.


## Sexta etapa (22/12/2026): mitigação FIFO e piloto físico P-CQS v2

**O que o assistente (Claude Opus 5.5, Claude Code) fez, de forma autônoma e dentro da autorização:**

- implementou a mitigação da porta FIFO, preservando a fila interna do pool, com os testes correspondentes;
- corrigiu o sinal de C1/C2 no critério (c), apontado pela Aira, alinhando código e testes;
- registrou a correção da idade da informação, que foi erro dele;
- escreveu o orquestrador `pcqs2_run.py` e a análise `pcqs2_analyze.py`, congelados e publicados antes da coleta;
- implantou nos dispositivos com rollback;
- executou as 28 execuções aprovadas e a análise pré-definida;
- verificou a reprodutibilidade e redigiu `CONTINUUM_V2_PCQS2_RESULTS.md`.

**Limites respeitados:**

- Nenhum experimento, hipótese, fator ou nível foi acrescentado.
- A leitura descritiva usa apenas níveis já produzidos pela análise congelada.
- Os resultados negativos foram relatados integralmente.

**Não houve:** sudo, netem, atraso artificial, API, VM, uso de GPU, envio de dados a terceiros nem alteração de `main`
ou `paper/testbed-scope`. Os resultados aguardam revisão dos autores.
