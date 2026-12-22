# E1 · Revisão independente do escopo dos resultados

Reanálise exploratória de `0ce0e12` sobre a sessão E1-S20261222. O registro original permanece intacto. Os novos contrastes foram definidos depois da leitura dos resultados. Usei o simulador e o bootstrap já publicados. A independência aqui é de revisão e cálculo de controles, com as mesmas fontes de dados e implementações de base. Não houve tráfego de API, execução de LLM, nova coleta física ou execução de E2.

## Resultado que permanece

O custo J soma latência ponta a ponta e uma penalidade por excesso de prazo, em ms equivalentes. Entre os braços testados, EWMA imediata obteve o menor J médio dentre as políticas operacionais, 108,60. Nos 843 pedidos simulados, Qwen 35B antecipado teve excesso de 16,89 ms com TTL, 13,91 ms com gatilho de contexto e 12,57 ms com gatilho de incerteza. Os três IC95 do protocolo excluem zero. O resultado se aplica a este modelo e cenário, com tráfego simulado e inferência medida. A configuração associa uma única semente a cada RTT, logo não separa efeito de RTT e variação entre sementes.

Reproduzi 30 médias por braço e semente, 19 contrastes com os IC originais e 27 células da decomposição. No replay de nove execuções antecipadas, as impressões digitais dos prompts (prefixo SHA-256 de 16 caracteres registrado pelo simulador) e os registros de pedidos conferem com os arquivos publicados. As escolhas e durações vieram dos arquivos, sem novas inferências. Os 12 controles antecipados históricos reproduziram todos os seus registros.

## Contabilidade das chamadas

O agregador original concatena as chamadas das três sementes e divide por 330 s. Também inclui chamadas fora da janela de chegadas. A tabela mede **inícios de inferência**, pelo instante t_ctx em [30, 330) s em cada semente, sobre 900 s de exposição. São três denominadores diferentes para frequência, por pedido e duração em segundos por pedido.

| Gatilho | Hz publicados | Inícios na janela | Inícios/s | Inícios/pedido | Tempo de parede das inferências por pedido (s) |
|---|---:|---:|---:|---:|---:|
| TTL | 3,10 | 900 | 1,000 | 1,068 | 0,348 |
| Contexto | 2,10 | 602 | 0,669 | 0,714 | 0,236 |
| Incerteza | 4,26 | 1.213 | 1,348 | 1,439 | 0,469 |

O último indicador soma wall_ms das chamadas iniciadas na janela. Não mede tempo ocupado da GPU. A contagem de atualizações efetivamente publicadas exigiria observar conclusões e invalidações. A correção de exposição não altera J. O custo de 1.220 ms de LLM_sync inclui penalidade e fila do decisor, com uma chamada de 19,9 s na semente 201. Não interpretar a diferença agregada de J como tempo típico de inferência.

## Cronogramas e controles

No replay original, passar a mesma lista de latências não impõe os mesmos instantes de atualização quando a política altera a fila que determina o gatilho. O TTL coincidiu nas três sementes. Contexto e incerteza divergiram em todas. Ao esgotar a lista, o simulador usa 0 s. Isso ocorreu 21 vezes, todas após o último pedido, sem impacto direto nesses pedidos.

Na sensibilidade abaixo fixei os horários de início e disponibilidade e a indicação de uso do cache ou fallback a partir de cada execução do LLM. Preservei a ordem entre chegada de telemetria e decisão em caso de empate. Cada controle voltou a fazer as próprias escolhas e a evoluir suas filas. O TTL reproduziu exatamente as duas referências existentes. Os demais resultados constituem uma análise condicional ao calendário realizado pelo LLM, sem pretensão de reproduzir uma política adaptativa autônoma.

| Gatilho | Qwen | EWMA antecipada | Escolha ótima no estado anterior | EWMA antecipada − Qwen, IC95 |
|---|---:|---:|---:|---:|
| TTL | 125,49 | 110,63 | 115,51 | −14,86 [−21,76, −8,52] |
| Contexto | 122,51 | 109,18 | 113,04 | −13,34 [−22,94, −5,62] |
| Incerteza | 121,17 | 109,96 | 115,12 | −11,21 [−25,07, −2,00] |

Médias de J em ms equivalentes. IC exploratórios sem ajuste de multiplicidade, reamostragem dos blocos de 30 s dentro das três sementes, condicionais aos cenários. O contraste histórico A_O_unc − H_imm foi +3,71 com IC95 [−0,021, 9,123]. Evitar inferir inferioridade estatística desse braço a partir do sinal da média. Com horários fixados, EWMA antecipada tem menor média que a escolha ótima antiga nas três linhas. O intervalo desse contraste inclui zero no gatilho por incerteza.

## Correções à teoria de d*

1. **A escolha ótima no passado não é limite inferior para políticas antecipadas.** O código usa o estado no contexto e fator de serviço 1, sem conhecer a realização futura do pedido. Em dois destinos, suponha que no contexto os custos sejam A=10, B=100 e que no uso, após uma transição determinística conhecida, passem a A=100, B=10. Selecionar o vencedor passado custa 100. Uma previsão causal custa 10. Um controle que escolhe aleatoriamente paga 55 em esperança. Logo o fracasso do vencedor passado não exclui ganho antecipado. O próprio contraste com EWMA mostra o problema na E1. Para uma única escolha futura sob informação I, o referencial preditivo é minimizar sobre a o custo condicional esperado no uso dado I. Para vários reúsos e filas endógenas, explicitar também os efeitos sobre pedidos posteriores.
2. **Igualdade.** A Proposição 1 vale nas hipóteses declaradas. Sob A2, Δ=0 e a igualdade requer Γ=0. Fora de A2, a identidade exige Γ=Δ, que podem ser positivos. Exemplo com prazo 100, peso 1 e menor tempo de serviço 120−0,5d no trecho de interesse. Em d=0 o ótimo custa 140. Para d=10, o serviço leva 115, o custo sem espera é 130 e com espera é 150. Resultam Γ=Δ=10. Uma heurística imediata com serviço 125 custa 150, portanto R_h=d*=10 apesar de ambas as parcelas serem positivas.
3. **FIFO.** O trabalho pendente cai no máximo 1 ms por ms no modelo do Lema 2. Com g(e)=e+w(e−prazo)⁺, seu custo pode cair até 1+w. Exemplo com um destino, prazo 100 e w=1. Se o tempo de conclusão a partir do despacho cai de 120 para 119 em 1 ms, φ cai de 140 para 138, com taxa 2. Assim, κ₊≤1 não decorre das hipóteses. A desigualdade direta d+c(X_d)≥c(X_0) continua válida no cenário do lema. Para usar o supremo das derivadas, exigir regularidade suficiente, por exemplo continuidade absoluta. Alternativamente usar o supremo das quedas por intervalo dividido pela duração. Sem monotonicidade da curva, registrar cruzamentos e definir explicitamente o primeiro cruzamento e a interpolação.
4. **Trajetórias.** Em E1 o Δ publicado usa a chegada na execução instantânea e o despacho em outra execução. Por identidade, se B é o custo ótimo médio à chegada na execução instantânea, A o correspondente à chegada na execução atrasada e F o correspondente ao despacho atrasado, B−F = (B−A)+(A−F). A primeira diferença inclui o histórico de roteamento. Na semente 203 e atraso de 200 ms, o total de +0,799 ms se divide em −0,873 ms de histórico e +1,673 ms dentro da execução. Esses componentes são descritivos. Usar símbolos distintos para prazo e atraso aleatório.

## Próximo teste proposto

Antes de uma nova bateria com LLM, cruzar sementes novas com todos os RTTs em simulação e fixar os critérios antes da avaliação. Comparar EWMA imediata, vencedor do contexto anterior e um preditor causal simples do custo no uso. Separar cronograma fixado de política autônoma. Na bancada, medir primeiro filas e transporte com rotas fixas e heurísticas sob demanda calibrada. Registrar a conectividade Wi-Fi/cabo. Não inferir que um ponto de equilíbrio sintético se transfere para a bancada.

## Reprodução

Na raiz da branch de revisão, com Python 3 e biblioteca padrão, executar

```bash
set -o pipefail
python3 -m experiments.continuum_v2.e1_scope_audit | cmp - analysis/continuum_v2/e1_scope_audit.json
```

[Script](../experiments/continuum_v2/e1_scope_audit.py) · [Resultados](../analysis/continuum_v2/e1_scope_audit.json) · [Relatório E1 original](CONTINUUM_V2_E1_RESULTS.md) · [Teoria original](CONTINUUM_V2_DSTAR_THEORY.md)

Revisão e código preparados com OpenAI Codex. Pendentes de conferência pelos autores.
