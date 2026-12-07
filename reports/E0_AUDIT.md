# Auditoria FreshBind E0 — 07/12/2026

## Recuperação

Os três tarballs passaram na leitura integral da listagem tar e em `gzip -t`. Os hashes publicados anteriormente para o piloto e para E0.2 coincidem. O hash registrado para o backup é uma referência desta recuperação. A cópia recuperada do repositório passou em `git fsck --full`. As 36 entradas dos tarballs experimentais, incluindo dados brutos, metadados e resumos, coincidem byte a byte com os membros correspondentes do backup do ROS. As cópias smoke do backup ficaram fora das análises de efeito e de previsão.

| Arquivo | Localização no LuffyUB | SHA-256 |
|---|---|---|
| freshbind-e0-pilot-42.tar.gz | Downloads | f711cd2f16e3ec6823d4cfb8fbbd771de28796c721b7380460d77f98e6cf9423 |
| freshbind-e02.tar.gz | diretório pessoal | 150a2bdf4a43e8c5ec4c028a8f4e725afd36fce3e148aca13990ee7acb8c60c9 |
| SBRC2027-ROS-backup.tar.gz | diretório pessoal | c31412481b57150408c4d9022705d1be2d74cc00e79212b1cd8ddc61cb0a84e9 |

## Qualidade da coleta

| Medida | E0.1, piloto | E0.2 |
|---|---:|---:|
| Campanhas físicas | 1 | 5 |
| Amostras por perfil e campanha | 4.800 | 2.400 |
| Amostras brutas totais | 19.200 | 48.000 |
| Menor a maior distância entre amostras (s) | 0,244200–0,255813 | 0,244487–0,255514 |
| Temperatura observada (°C) | 40,894–52,095 | 40,894–52,095 |
| Faixa das médias de CPU por perfil e campanha (%) | 50,006–50,033 | 49,997–50,105 |
| Frequências por núcleo (MHz, valores observados) | sem coleta | 700, 800, 900, 1.000, 1.500 |
| Firmware, flags iniciais e após cada perfil | sem coleta | 0x0 em todas as leituras |

As séries apresentaram ordem estritamente crescente de tempo monotônico e tempo civil dentro de cada perfil. Nenhum intervalo ultrapassou 0,375 s e nenhuma medida numérica esperada de CPU, alvo de carga, tempo, janela de coleta ou temperatura estava ausente. E0.2 teve frequência disponível nos quatro núcleos em cada amostra. O firmware foi consultado nos limites de perfil e de campanha conforme o coletor. Mudanças de frequência foram observadas e a leitura nos limites tem resolução temporal diferente da série de CPU.

Todas as médias ficaram dentro de 5 pp do alvo nominal de 50%. A inspeção dos timestamps civis mostrou campanhas sequenciais sem sobreposição. As 24 séries de CPU têm sequências distintas. Essa verificação sustenta a identificação física das campanhas registrada nos metadados.

## Reprodução do resumo legado

Uma implementação independente em NumPy reconstruiu 384 combinações campanha–perfil–período–fase. Todas as contagens coincidiram e o maior desvio absoluto em qualquer campo numérico frente aos resumos arquivados foi 7,11 × 10⁻¹⁵. A reprodução usa a regra legada de descartar decisões anteriores a 30 s e o percentil de posto discreto. Cada fase reutiliza o mesmo traço bruto.

MAE do valor de CPU mantido pelo orquestrador em pp, média descritiva das quatro fases, com peso igual por campanha em E0.2.

| Campanha(s) | Perfil | 1 s | 5 s | 15 s | 30 s |
|---|---|---:|---:|---:|---:|
| Piloto 42 | stable | 1,235 | 1,138 | 1,144 | 1,122 |
| Piloto 42 | periodic | 8,015 | 34,419 | 31,657 | 30,253 |
| Piloto 42 | burst | 4,960 | 19,403 | 29,014 | 26,573 |
| Piloto 42 | random | 6,012 | 23,396 | 35,216 | 36,408 |
| E0.2 | stable | 1,101 | 1,042 | 1,059 | 1,084 |
| E0.2 | periodic | 5,623 | 17,752 | 29,421 | 30,440 |
| E0.2 | burst | 5,645 | 18,175 | 25,698 | 25,914 |
| E0.2 | random | 6,072 | 20,155 | 33,054 | 34,878 |

No perfil estável, os quatro períodos produzem MAE semelhante. No piloto periódico, 5 s produz erro maior que 15 s e 30 s. Esse resultado acompanha o traço e a relação entre período de atualização e periodicidade da carga. E0.2 amplia as condições temporais, mas os cinco traços físicos por perfil ainda sustentam apenas conclusões exploratórias. Os dados detalhados e a comparação byte a byte estão em [analysis/e0](../analysis/e0).
