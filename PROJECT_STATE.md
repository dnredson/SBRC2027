# FreshBind — estado em 07/12/2026

## Equipamentos e ambiente

- **LuffyUB.** Desktop confirmado, com execução em CPU no Ryzen 9 9950X. A cópia Git do backup fica no workspace de recuperação. A referência remota `main` foi consultada pelo conector GitHub, pois a resolução DNS do Git direto falhou.
- **ROS.** Raspberry Pi 4 identificado no protocolo e nos metadados históricos. O nome resolve via configuração local. O socket SSH foi bloqueado no ambiente e o estado atual da montagem segue sem confirmação. A recuperação do SD está descrita em [proposta separada](reports/ROS_RECOVERY_PROPOSAL.md).
- **Jetson Nano.** Nó Fog previsto no protocolo. A pesquisa na configuração local e nos documentos disponíveis ficou sem confirmação de alias, endereço, usuário ou configuração ativa. O acesso não foi testado.

## Dados e auditoria

E0.1, seed 42, permanece piloto. E0.2 tem cinco campanhas físicas com seeds 101–105, 48.000 amostras brutas e o hash esperado. Os três tarballs originais foram preservados. Todos os 36 membros experimentais coincidem com as cópias do backup e as 384 linhas dos resumos legados foram reproduzidas independentemente. E0.2 teve 2.400 amostras por perfil e campanha, com temperatura de 40,894–52,095 °C e flags 0x0 nas leituras disponíveis. Ver [auditoria](reports/E0_AUDIT.md) e [manifestos e tabelas](analysis/e0).

## Referências Git

Base original de `main` verificada no GitHub e no backup: `7b1804299ff1069fd76b1345b6790f7d5dbf7216`.

Commit de auditoria e implementação E0.3: `bd87b4a10f0c020c39ace0742ffabd1e5c71bb38`. Commit com os resultados consolidados: `952181cbe8a16cfc5bdddcfff29eaaf1795a5421`. [Histórico de freshbind/e03](https://github.com/dnredson/SBRC2027/commits/freshbind/e03/)

## Desempenho exploratório de E0.3

Leave-one-seed-out nas cinco campanhas E0.2, 36 configurações e 681.192 decisões correlacionadas por configuração. Para a janela de 10 s, MAE médio por campanha de 21,41 pp no constante, 18,76 no Age-only, 14,61 no Gradient Boosting A, 13,90 na Random Forest A e 13,35 na Random Forest B. O Ridge com 10 s piorou frente ao Age-only nos dois cenários. B acrescenta 28 bytes por mensagem para uma janela e, na floresta de 10 s, reduziu MAE em 0,55 pp. O ganho em RMSE variou entre campanhas. Experimento executado em CPU. [Relatório, limitações e recomendação](reports/E03_RESULTS.md)

## Próxima etapa

Levar Gradient Boosting A ao protótipo confirmatório, com Age-only e Random Forest A como comparadores. Verificar por ablação quanto do ganho vem do histórico, testar calibração e custo em campanhas independentes e medir binding com orçamento fixo de monitoramento. A avaliação atual tem cinco repetições físicas do mesmo ambiente de coleta e entrega simulada instantânea. O armazenamento do ROS e as credenciais/configuração de acesso do Jetson continuam sendo dependências operacionais para testes distribuídos. Campanhas distribuídas e reparos ficaram fora desta execução.
