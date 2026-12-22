# Quanto vale conhecer a classe da requisição?

Revisão de 22/12/2026 sobre `2242cb8`. **Análise exploratória posterior aos resultados.** A triagem de 5.100 pontos permanece negativa (0/6). Nenhum tráfego misto foi executado e nenhuma política foi aprovada para implantação.

## Conferência independente

Reprocessei as requisições e decisões dos dois pacotes sanitizados, verificando seus SHA-256 e excluindo smoke e braços dinâmicos. São 12 execuções fixas da demanda baixa e 18 da média, com 299 pedidos por execução. Os 8.970 registros formam 1.196 trios na demanda baixa e 1.794 na média. O pareamento exige o mesmo ID, deslocamento programado e parâmetros da tarefa **dentro do bloco**. Cada destino tem o mesmo peso por bloco e cada bloco tem peso igual dentro de sua classe. A unidade para comparações é o bloco.

Usei a latência monotônica do cliente. Na demanda média, as médias por destino, vitórias e G por bloco coincidem com [o resumo registrado](../analysis/medium-routes/medium-summary.json). O Pi ganhou 104 pedidos, a nuvem 1.690 e o Jetson nenhum. Escolher depois de ver os três resultados economizaria em média 0,1773 ms frente à nuvem fixa. Na demanda baixa, o Pi venceu os 1.196 trios.

## Separar o valor da classe do valor de escolher dentro da classe

| Classe | Pi (ms) | Jetson (ms) | Nuvem emulada (ms) | Escolha pela classe |
|---|---:|---:|---:|---|
| 1.300 pontos, janela 24 | 32,37 | 75,16 | 83,34 | Pi |
| 5.100 pontos, janela 48 | 100,82 | 277,20 | 86,74 | Nuvem |

Retirei um bloco de cada vez **dentro de cada classe**, escolhi o destino com a menor média nos demais blocos daquela classe e usei a latência observada do destino escolhido no bloco retirado. A escolha permaneceu a mesma em 4/4 blocos de baixa e 6/6 de média. É uma verificação de estabilidade. A hipótese da classe surgiu depois de vermos os resultados.

Se p for a proporção de pedidos médios, para cada destino n a média hipotética é (1 − p) × latência de baixa demanda(n) + p × latência de demanda média(n). O controle mais exigente é a menor dessas médias entre os três destinos, com conhecimento da composição. Para a regra por classe, combinamos as duas médias dos blocos retirados com os mesmos pesos. A última coluna mostra a diferença da regra por classe até o mínimo por ID em retrospectiva.

| Pedidos médios | Melhor destino único | Fixo (ms) | Pela classe (ms) | Redução (ms) | Redução relativa | Restante até o mínimo (ms) |
|---:|---|---:|---:|---:|---:|---:|
| 10% | Pi | 39,21 | 37,80 | 1,41 | 3,59% | 0,018 |
| 25% | Pi | 49,48 | 45,96 | 3,52 | 7,11% | 0,044 |
| 50% | Pi | 66,59 | 59,55 | 7,04 | 10,57% | 0,089 |
| 75% | Pi | 83,70 | 73,15 | 10,56 | 12,61% | 0,133 |
| 90% | Nuvem | 86,40 | 81,30 | 5,10 | 5,90% | 0,160 |

Nessa interpolação das médias, o melhor destino único troca perto de 78,36% de requisições médias. É um ponto de equilíbrio descritivo. Não usar essa fração para escolher a composição de um teste a fim de maximizar o efeito.

## Limites

- As duas classes foram medidas em campanhas distintas, em horários diferentes, com diferenças de instrumentação, incluindo aquecimento dos workers e verificações de controle. Pontos e janela mudam juntos. Nenhum bloco de uma classe foi pareado com outro da outra classe.
- O cálculo supõe que os tempos condicionais se mantenham ao intercalar tarefas e ao dividir o tráfego. Ociosidade, frequência, despertar do processador e fila podem mudar. A taxa que chega a cada nó pode cair mesmo com o mesmo total de pedidos. Esses efeitos exigem medição física.
- O mínimo por ID explora resultados em execuções distintas e pode favorecer extremos de ruído. O resíduo de 0,089 ms na composição 50/50 não mede o valor causal de uma sonda nem limita toda política futura. A comparação não estima p95 misturando percentis.
- A regra requer a classe antes do despacho. A aplicação já a fornece. As campanhas mantiveram a telemetria ativa. Nenhuma economia de bytes foi medida ao deixar de consultar a CPU.

## Proposta para revisão dos autores

A pergunta para um novo registro é a seguinte. Em tráfego intercalado real, a classe informada pelo cliente permite superar ambas as rotas fixas competitivas, preservando os prazos de cada classe?

1. Congelar três braços antes da coleta. Enviar tudo ao Pi, tudo à nuvem e rotear baixa ao Pi e média à nuvem. Justificar a ausência do Jetson fixo pela dominância observada nas duas classes de desenvolvimento. Manter o Jetson e os agentes ativos no ambiente. Nenhum braço usa a CPU para selecionar a rota. A mesma telemetria permanece nos três para isolar a seleção.
2. Usar 50/50 como ponto central simétrico de diagnóstico, sem alegar representatividade de produção. Por bloco, permutar exatamente 150 tarefas de cada classe, gerar os parâmetros uma vez e repetir o plano nas três rotas. O gerador atual sorteia a classe a cada pedido para `low+medium`, sem garantir equilíbrio. Implementar a opção de plano explícito e testar as sementes pelo CLI real antes de registrar.
3. Manter 1 req/s, M1, RTT emulado de 80 ms, prazos de 130 e 500 ms e T de 30 s. Para obter 300 pedidos periódicos com o gerador atual, usar uma janela de 301 s. Seis blocos inéditos, um por permutação dos braços, com ordem sorteada. Separar smoke e diagnóstico. Publicar previamente o identificador de cada plano, o critério de falha e a análise. Manter o supervisor físico.
4. Contrastes pareados por bloco da média do cliente em Pi fixo menos regra de classe e nuvem fixa menos regra de classe. Ganho frente aos dois exige sinais positivos em ambos. Fixar a margem prática e a regra de interpretação antes de coletar. Apresentar p95 e violações dentro de cada classe, falhas como violações, frequência, carga e espera. Apresentar desvios frente à projeção de 7,04 ms. Evitar tratar requisições como réplicas.
5. Estes dados seriam de desenvolvimento. A pergunta de utilidade incremental da telemetria pede outro contraste, com a mesma informação sobre a classe em ambos os braços e uma política de telemetria elegível. O cenário médio isolado não foi aprovado para nova calibração. Não iniciar o fatorial, E1–E4 ou LLM com base nesta interpolação.

## Reprodução e correção de proveniência

Na raiz, com Python 3.9+ e biblioteca padrão, executar

```bash
python3 experiments/fixed_routes/decision_opportunity.py > /tmp/opportunity.json
cmp /tmp/opportunity.json analysis/fixed-routes/decision_opportunity.json
python3 experiments/medium_routes/demand_mix.py > /tmp/demand_mix.json
cmp /tmp/demand_mix.json analysis/medium-routes/demand_mix.json
```

O [script](../experiments/medium_routes/demand_mix.py) registra os hashes de entrada e as estatísticas por bloco na [saída](../analysis/medium-routes/demand_mix.json). A revisão R-A1 corrigiu a impressão digital do arquivo congelado de modelos em `decision_opportunity.py` e na saída correspondente. A cópia local original continha uma quebra de linha extra. O hash de referência passou a ser o do arquivo Git, sem normalização. O script rejeita a cópia divergente. Não houve alteração em coeficientes, estimativas ou dados originais.

Análise e proposta preparadas com auxílio de IA para revisão humana.
