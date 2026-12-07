# FreshBind — estado em 07/12/2026 (atualizado após E0.4 e preparação da E1)

Branch de continuidade: `freshbind/e04-e1`, criada a partir de `dad2f72c0285a00c287d91c7e722b1d7bc65fc39`. Os commits anteriores (E0.1–E0.3, Codex) foram preservados sem alteração.

## Equipamentos e ambiente

- **LuffyUB** (Cloud e controlador): Ryzen 9 9950X. O ambiente de execução vê **8 CPUs** (afinidade 0–7). O repositório fica em `~/freshbind-recovery/SBRC2027`, com o venv do projeto em `.venv` (versões da E0.3). Python 3.9 (uv) é usado para emular os nós.
- **ROS** (Raspberry Pi 4, Mist): **inacessível** em 07/12. Sem resposta ARP, ping ou SSH. Nenhuma intervenção foi feita. O procedimento seguro de recuperação do SD está em [OPERATIONAL_BLOCKERS](reports/OPERATIONAL_BLOCKERS.md), complementando a [proposta anterior](reports/ROS_RECOVERY_PROPOSAL.md).
- **Jetson Nano** (Fog): **não identificado**. Não há alias, endereço ou usuário configurado, e a varredura da sub-rede não encontrou host com SSH. O pesquisador precisa informar o acesso.

## Dados e auditoria

E0.1 (seed 42) continua piloto. E0.2 tem 5 campanhas (seeds 101–105) com hash conferido. Ver [auditoria E0](reports/E0_AUDIT.md).

## E0.3 (Codex) e E0.4 (Claude Code), exploratórias

- E0.3: GB A/10 s teve MAE de 14,61 pp; RF 13,90; Age-only 18,76. Ver [relatório](reports/E03_RESULTS.md).
- **E0.4**: a ablação mostra que o ganho sobre Age-only vem da combinação **idade + última CPU** (A3: GB 14,62, RF 13,96). O histórico em janela (A4–A6, janelas de 10/30/60 s) muda o MAE em ≤ 0,08 pp, com sinal inconsistente. O histórico das últimas 3 mensagens (A7, post hoc) reduz 0,13 pp (GB, 4/5 campanhas) e 0,22 pp (RF, 5/5). O ganho de A3 se concentra no perfil estável (identificação do nível sintético). **Não há evidência de aprendizado da dinâmica temporal**, e a H2 do protocolo v0.1 não foi sustentada nesses dados. A6/10 s reproduziu a E0.3 exatamente. Ver [relatório E0.4](reports/E04_RESULTS.md) e [tabelas e figuras](analysis/e04).

## Candidatos congelados (`models/freshbind-v0`, manifesto e SHA-256)

- **FreshBind-ML**: GB com `age_s, last_cpu` (`freshbind-ml-gb-a3`), exportado como pickle sklearn e JSON portátil em Python puro (diferença ≤ 4×10⁻¹⁴ pp; ~15 µs por inferência no desktop).
- **FreshBind-Stat**: lookup idade × CPU × volatilidade das mensagens (7 kB; ~1 µs; MAE LOSO 14,96).
- Referências: RF A3 (acurácia), lookup só de idade (AoI-Aware), GB A6 (candidato da E0.3) e GB A7 (sensibilidade).
- Todos foram treinados só nas campanhas E0.2. Nenhum dado confirmatório foi usado.

## Testbed (`freshbind/testbed`)

O testbed tem agente (UDP), worker (TCP), controlador com 7 estratégias, gerador de requisições, carga de fundo, ground truth independente, calibração, runner de campanhas (ordem aleatória, checkpoint, retomada sem sobrescrever, manifestos, versões, falhas) e análise. O código dos nós usa só a biblioteca padrão e é compatível com Python ≥ 3.6. Duas campanhas de smoke em nós emulados no LuffyUB tiveram 18/18 execuções completas. O smoke mostrou *herding* sem contabilização de requisições em voo, que passou a ser fixa. Ver [smoke e calibração](reports/E1_PREP_SMOKE_CALIBRATION.md).

## Próxima etapa

1. Pesquisador: recuperar ou substituir o SD do ROS conforme o procedimento; informar o acesso SSH do Jetson; configurar chrony.
2. Calibrar os nós reais (`calibrate.py node` e `net`), definir as demandas e ρ e preencher `configs/testbed/inventory.json`.
3. **Revisão científica** da [proposta E1–E4](reports/E1_E4_PROTOCOL.md), incluindo a E0.5, que confirma a previsão em campanhas novas com dinâmicas e níveis diferentes.
4. Só depois disso, executar as campanhas. Nenhuma campanha confirmatória foi iniciada.

Uso de IA registrado em [AI_USAGE](reports/AI_USAGE.md).
