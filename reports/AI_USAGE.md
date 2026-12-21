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

Diretrizes adotadas:

- Nenhum dado experimental foi gerado por IA. Os traços vêm de coletas físicas (E0.1/E0.2/E0.5), e as previsões, de modelos treinados por código versionado e reproduzível.
- Resultados negativos foram mantidos.
- O acesso aos dispositivos usou as chaves SSH já configuradas no LuffyUB (via agente SSH). Nenhuma credencial foi lida, criada ou registrada no repositório.
- Sugestão de texto para o artigo, a ajustar conforme a versão vigente do manual: "Ferramentas de IA generativa (OpenAI Codex e Anthropic Claude Code) foram utilizadas como assistentes no desenvolvimento de software experimental, na automação de análises e na redação de relatórios técnicos internos. Todos os resultados foram verificados pelos autores, que assumem integral responsabilidade pelo conteúdo."
