# Opções de VM real para o site `cloud` • 22/12/2026

**Estado:** proposta. Nada foi contratado, nenhuma conta foi acessada e nenhuma credencial foi lida.

## 1. Requisitos do site `cloud` (protocolo e arquitetura)

1. É uma **VM de provedor com propriedades de nuvem** (NIST SP 800-145: autoatendimento, pool de recursos, elasticidade, medição). Uma máquina física do laboratório não serve.
2. Tem 2 vCPU **sem crédito de burst**, porque instâncias burstáveis (t3/B-series) mudam de desempenho ao longo da campanha. Isso seria uma variável não controlada. Tem ≥ 4 GiB de RAM, Linux e Python 3, e não tem GPU: o serviço agri_ts é CPU.
3. **Caminho WAN real até o controlador.** O ideal é Internet ou backbone acadêmico, sem VPN com shaping. O RTT de aplicação é medido, nunca configurado.
4. A evidência de identidade fica registrada fora do git: provedor, tipo, região, zona e ID da instância com hash, além do recibo de sessão (`receipt_cli`) e do `tc` limpo.
5. Acesso só por SSH com chave dedicada e porta de serviço restrita ao IP do laboratório (security group/firewall). Nenhum dado pessoal: as séries do agri_ts são sintéticas.
6. Paridade numérica: os recibos exigem saídas idênticas às da referência. Em Graviton (aarch64), isso tem de ser verificado antes; Pi e Jetson já são aarch64 e passaram.

## 2. Candidatos

| Opção | Tipo sugerido | Região | Preço on-demand (USD/h) | Evidência do preço | Prós | Contras |
|---|---|---|---:|---|---|---|
| **OpenStack institucional** (universidade ou RNP), se existir | flavor de 2 vCPU dedicadas | campus/backbone acadêmico | ~0 (cota) | a confirmar com a TI | sem custo; dados ficam na instituição; nuvem privada no sentido NIST | disponibilidade e prazos desconhecidos; RTT possivelmente parecido com LAN (ainda é WAN real se estiver em outro campus) |
| **AWS EC2** | c7g.large (Graviton3, 2 vCPU, 4 GiB) | sa-east-1 (São Paulo) | 0,1111 | rastreadores secundários (DoiT, aws-pricing.com) | não burstável; barato; IPv4 público a 0,005/h | Graviton é aarch64 (paridade a verificar); preço precisa ser confirmado no AWS Pricing Calculator |
| AWS EC2 | t3.medium | sa-east-1 | 0,0672 | idem | mais barato | **burstável**, não recomendado (requisito 2) |
| AWS EC2, segundo nível de distância | c7g.large | us-east-1 | 0,0725 | AWS Price List citado pela CloudRoute | RTT transcontinental (~120–150 ms estimados) como segundo nível de transporte | mais um site para registrar |
| **Google Compute Engine** | e2-standard-2 (2 vCPU, 8 GiB) | southamerica-east1 | ~0,106 | rastreadores (gcloud-compute.com, Spare Cores) | x86, sem créditos de burst | a família e2 pode migrar entre plataformas de CPU; preço a confirmar |
| **Azure VM** | D2as_v5 (2 vCPU, 8 GiB) | Brazil South | 0,138–0,23 (fontes não conciliam) | Azure Hub, servercostcalculator | x86 AMD | região mais cara; preço incerto |

Armazenamento e tráfego (sa-east-1, rastreadores): EBS gp3 ~0,152 USD/GB-mês; saída para a Internet ~0,15 USD/GB, depois da franquia; IPv4 público 0,005 USD/h. Azure zona 3: ~0,181 USD/GB depois de 100 GB grátis. GCP Premium: ~0,12 USD/GB (exemplo de us-central1).

**Ressalva sobre as fontes.** As páginas oficiais de preço não puderam ser abertas por busca nesta sessão. Os números da AWS, GCP e Azure vêm de rastreadores secundários com data de nov./dez. de 2026 e precisam ser **confirmados na calculadora oficial** antes de qualquer contratação. Mesmo um erro de 2× não altera a decisão, porque o custo de VM fica entre unidades e dezenas de dólares (ver custos).

## 3. Recomendação

1. **Primeira escolha:** OpenStack institucional, se a TI fornecer 2 vCPU dedicadas com IP alcançável a partir do laboratório. Pergunta ao pesquisador: **há nuvem institucional disponível e com que prazo?**
2. **Alternativa imediata:** AWS c7g.large em sa-east-1, com disco gp3 de 30 GB e security group restrito, por ~0,12 USD/h no total. Matriz B por ~3 USD e matriz A por ~17 USD.
3. **Opcional, alto valor científico e custo baixo:** um segundo site em us-east-1 transforma o RTT de WAN num **fator real de dois níveis** (~10–30 ms × ~120–150 ms), sem nenhuma emulação. Recomendado se a matriz A for aprovada.
4. Evitar instâncias burstáveis e spot, porque interrupções invalidariam blocos.

## 4. Passos depois da aprovação, não executados

1. Criar a instância, com tags e evidência (tipo, região, ID com hash) num inventário privado.
2. Implantar o código desta branch, rodar `receipt_cli` e validar contra controller, mist e fog.
3. Medir o RTT de aplicação por 10 min (distribuição) e o tempo de serviço isolado por classe.
4. Rodar a triagem (protocolo §10, etapa 2). Desligar a instância entre sessões e destruí-la no fim, conferindo a fatura.
