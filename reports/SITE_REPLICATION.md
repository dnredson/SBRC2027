# Correção de escopo e plano de repetição • 22/12/2026

**Estado** — revisão retrospectiva reproduzida. A repetição física, o uso de API e o provisionamento de recursos estão pendentes. Este documento substitui as interpretações de infraestrutura dos relatórios anteriores e mantém os originais como registro histórico. A proposta abaixo ainda requer fechamento do protocolo antes da coleta.

## O que foi medido

A aplicação [agri_ts](../freshbind/testbed/apps.py) gera séries a partir de uma semente e calcula estatísticas, previsão e recomendação em Python na CPU. Nas rotas fixas, o cliente, o controlador e o terceiro processo de serviço compartilhavam o LuffyUB. O processo tinha um slot e afinidade à CPU lógica 7. O identificador histórico `cloud-luffyub` designava esse processo. O controlador acrescentava 40 ms em cada sentido e o agente atrasava a telemetria em 40 ms. O tempo total contém uma espera programada. Subtrair 80 ms não recupera uma rede real, as filas ou as decisões que teriam ocorrido com outros tempos de comunicação.

A R9700 participou dos testes separados de inferência do decisor Ollama. Os números do serviço agrícola medem CPUs. A definição de nuvem privada exige infraestrutura de nuvem de uso exclusivo de uma organização, com as propriedades de provisionamento, acesso, compartilhamento de recursos, elasticidade e medição descritas em [Mell e Grance, NIST SP 800-145, pp. 2–3](https://doi.org/10.6028/NIST.SP.800-145). Potência computacional, localização ou posse de uma placa não estabelecem essas propriedades.

## Destino de cada resultado

| Material | Evidência preservada | Ação para a nova comparação |
|---|---|---|
| E0.1–E0.4 | Pilotos, caracterização do Pi, erros de CPU, ablações e validação interna | Manter, sem extrapolação de desempenho de infraestrutura |
| E0.5, E0.6a e E0.6b P2 | CPU dos equipamentos medidos. E0.5 negativa, E0.6a exploratória, P2 aprovada nos 12 blocos originais | Manter rótulo de desktop local. Validar estimadores congelados em traços novos se houver alegação de transferência ao novo destino |
| E0.6a e E0.6b P1, demais replays e mistura retrospectiva de demandas | Simulações condicionadas às respectivas hipóteses. P1 permanece reprovada | Suspender qualquer inferência sobre WAN, GPU, ganho de implantação ou escolha de infraestrutura. Refazer replays, regret, ganhos, figuras e decisões de avanço com dados da nova campanha. Não transplantar o ganho da mistura histórica |
| Calibração inicial e testes de integração | Evidências de execução, falhas de isolamento e correções de software | Repetir verificação de identidade, serviço, rede, capacidade e integração no ambiente novo |
| E-S com 1.300 pontos | 72 passos de CPU em Pi/Jetson e 36 no desktop, válidos nesse ambiente | Recalibrar em novas sessões, por máquina e demanda. Proibir uso automático do modelo v2, dos ajustes service-v1 ou de escala linear por pontos |
| Rotas fixas leves (16, incluindo LV), médias (18) e atualização seletiva (16) | 50 execuções históricas sob configuração local. Mantêm valor como controle e diagnóstico | Refazer blocos completos nos destinos novos, inclusive referências e braços locais. Primeiro validar as rotas fixas. Comparação dinâmica sem troca de vencedor serve só como controle de dominância |
| E1–E4, fatorial, adaptativo, estudo de LLM | Existem desenhos e testes preliminares, sem resultado confirmatório | Arquivar matrizes antigas como rascunhos. Redimensionar, registrar e gerar IDs novos antes de executar |
| Texto e figuras | A arquitetura é conceitual | Separar caso de uso, bancada, cenário emulado e serviço de inferência. Ver revisão do manuscrito na branch `paper/testbed-scope` |

## Reanálise executada

[Script](../experiments/review/local_scope.py) e [saída por bloco](../analysis/review/local_scope.json). A partir da raiz desta branch, com Python 3.9 ou superior, sem rede ou hardware especial, execute

```bash
set -o pipefail
python3 experiments/review/local_scope.py | cmp - analysis/review/local_scope.json
python3 -m unittest experiments.review.test_site_check
```

O script confere hashes dos pacotes de rotas, configurações, IDs, tarefas, parâmetros e horários agendados dos pares. Cada bloco de semente recebe o mesmo peso. O tempo do cliente é ponta a ponta. O tempo no trabalhador mede execução. Ambos usam relógios monotônicos locais.

| Pontos | Blocos | Pares | Pi execução / total (ms) | Jetson execução / total (ms) | Ganho retrospectivo máximo entre os dois |
|---|---:|---:|---:|---:|---:|
| 1.300 | 4 | 1.196 | 20,19 / 32,37 | 67,50 / 75,16 | 0,00 ms |
| 5.100 | 6 | 1.794 | 86,08 / 100,82 | 268,86 / 277,20 | 0,00 ms |

O Pi teve a menor latência em todos os 2.990 pares. Cada par compara execuções distintas. Os processos do desktop ainda estavam presentes e houve uma requisição por segundo. A seleção posterior de registros não recria uma campanha de dois nós nem estima o efeito de uma política em produção. As duas demandas vieram de campanhas distintas. Evitar atribuir causalmente a diferença apenas ao número de pontos.

P2 foi recalculada a partir dos MAEs por execução, conferindo as diferenças com os 12 blocos publicados. Na restrição exploratória aos 80 ensaios do Pi e Jetson, TE-A, TE-B e GB-rel-B reduziram o MAE ante Age-only em 3,85, 3,84 e 2,62 pontos percentuais, respectivamente, com melhora nos oito blocos para cada um. O subconjunto exclui o desktop da avaliação, sem refazer o desenvolvimento dos estimadores. Os testes e critérios pré-registrados se referem ao conjunto original. O resumo E-S recupera médias das medianas por passo para os dois equipamentos.

## Desenho proposto

**Pergunta principal.** Quanto custa decidir com telemetria que envelhece durante a própria decisão? Em que condições uma decisão mais informada compensa a espera?

1. **Execução de serviço.** Mesma versão do código de CPU e mesmos parâmetros nos trabalhadores. Pi e Jetson são destinos locais. Um terceiro destino opcional é uma VM de infraestrutura documentada, por exemplo uma instância institucional OpenStack com acesso privado. Medir o caminho real. Se estiver na LAN, reportar LAN. Identificar provedor, tipo de instância, localidade, vCPUs, limites, isolamento e qual evidência sustenta a classificação. Um servidor independente também serve para medir heterogeneidade, com o rótulo de servidor. A campanha de dois trabalhadores serve para controle. Não substitui a repetição com terceiro destino.
2. **Decisão.** LuffyUB coordena e pode executar um LLM na R9700. Verificar por chamada ou janela de teste o modelo, versão, quantização, alocação efetiva em GPU, memória, CPU, fila e concorrência do controlador. Um segundo braço opcional consulta uma API de inferência gerenciada com os mesmos dados autorizados e pseudonimizados. Uma API de chat decide um identificador de destino. Os trabalhadores continuam executando o código agrícola. Comparar provedores e modelos diferentes mede o pacote completo. Para isolar localização, usar o mesmo modelo, versão, quantização, runtime e limites, ou explicitar os fatores que continuam confundidos.
3. **Controle para o atraso.** Comparar regra determinística imediata, mesma regra com espera pareada ao tempo de inferência e LLM. A regra atrasada usa o mesmo retrato inicial sem atualização implícita. Começar com instantâneos idênticos em replay para separar escolha e atraso. Na avaliação ao vivo, parear cargas exógenas e sementes, sem forçar estados internos iguais. Registrar idade da observação na entrada e no despacho, tempo de decisão, destino, execução, ponta a ponta, p95, violações, falhas, fallback, bytes e custo por requisição. Separar inicialização a frio. Fixar prompts, ordem balanceada dos nomes neutros, prazo, política de falha e orçamento antes do piloto. Um ID inválido conta como falha mesmo quando o fallback conclui.
4. **Separação das alegações.** Caso o serviço em si passe a ser inferência ou ganhe uma implementação GPU, abrir outra campanha com tarefa e qualidade de saída comparáveis, nova calibração e prova do acelerador efetivo. Os dados de CPU não são uma linha de base de inferência.

## Ordem de execução na bancada

- Preparar inventário privado e matriz nova. Manter credenciais, endereços e recibos fora do git. Usar canal privado autenticado. Guardar versão dos processos, capacidade, distribuição do RTT de aplicação, perda e qualidade dos relógios. Sem atraso, perda ou limitação de rede sintética no braço físico. Conferir em separado qualquer emulação de sensibilidade.
- [Verificação estática](../experiments/review/site_check.py). Gerar um valor aleatório comum por sessão. Em cada máquina, na raiz do mesmo código, executar `python3 -m experiments.review.site_check --receipt "$NONCE"`. Centralizar as saídas no controlador como `controller.json`, `mist-ros.json`, `fog-jetson.json` e, se aplicável, `site-c.json`. Usar apenas esses arquivos no diretório de recibos. Recolher novamente após reinicialização. A ferramenta compara a versão do serviço, quatro respostas de referência e identificadores de kernel específicos da sessão.
- No controlador, rodar `python3 -m experiments.review.site_check --validate "$INVENTORY" "$MATRIX" "$RECEIPTS"`. Usar inventário e matriz compatíveis com `freshbind.testbed.campaign.expand`, nomes neutros dos recibos, SSH explícito, um slot, RTT de aplicação medido, rotas fixas, 1 req/s, T de 30 s, demanda low ou medium e exo_seed explícita idêntica dentro de cada bloco. Este utilitário é uma etapa separada. Não foi integrado ao orquestrador histórico. Verificar também os processos ativos, tags de execução, proveniência do ambiente, ausência de modelagem externa de tráfego e correspondência real entre recibos, SSH e destinos. Kernels distintos podem compartilhar uma máquina física.
- Repetir integração e calibração em sessões independentes. Medir frequência, aquecimento, execução, espera e transporte. Registrar análise, critérios de aceitação, tamanho de amostra e novas sementes antes dos dados. Repetir rotas fixas em ordem balanceada para 1.300 e 5.100 pontos. Incluir controles constantes e por classe de demanda. Para reivindicar valor do frescor, exigir ganho dentro da classe além da escolha que já conhece o tamanho do pedido.
- Só estimar benefício adaptativo se houver oportunidade operacional pré-especificada e replicada. Se houver dominância, reportá-la. Evitar escolher atraso, demanda ou carga em função de quem ganhou. Preservar o desfecho negativo. A latência da API pode ser estudada independentemente da oportunidade de roteamento, com escopo de custo do decisor.
- Não enviar dados a terceiros nem gerar custos até definir provedor, modelo, teto financeiro e permissões. Os testes aqui são locais. Nenhuma VM foi provisionada e nenhuma campanha nova foi executada.
