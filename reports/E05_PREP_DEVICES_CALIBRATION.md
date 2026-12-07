# Dispositivos, calibração física e smoke distribuído (07/12/2026)

Os três nós foram verificados a partir do LuffyUB. Todas as medições abaixo são **físicas**; os resultados emulados de `reports/E1_PREP_SMOKE_CALIBRATION.md` não são usados como evidência de desempenho.

## 1. Diagnóstico dos dispositivos (somente leitura)

| | ROS (Mist) | Jetson Nano (Fog) | LuffyUB (Cloud e controlador) |
|---|---|---|---|
| Acesso | SSH por chave, `dener@ROS` | identificado por OUI NVIDIA na LAN e pelo link USB device-mode (mesma chave de host, que já constava do `known_hosts`); SSH por chave como `dener`, hostname `dener-desktop` | local |
| Sistema | Debian 13 (trixie), kernel 6.18.50-rpi | Ubuntu 18.04.5, L4T R32.7.6, kernel 4.9.337-tegra | Ubuntu, kernel 7.0 |
| Python | 3.13.5 | **3.6.9** | 3.14.4 (sistema), 3.9 (uv) |
| CPU | 4× Cortex-A72, ondemand, 1,0–1,5 GHz | **modo de 5 W (nvpmodel 1): 2 núcleos, 921,6 MHz**, schedutil | Ryzen 9 9950X; o processo vê 8 CPUs (afinidade 0–7) |
| Armazenamento | SD 32 GB, `/dev/mmcblk0p2` ext4 **rw,noatime**; contador de erros ext4 = 0 | SD 128 GB, ext4 rw; contador de erros = 0 | NVMe |
| Térmico e energia | 37–50 °C; `get_throttled=0x0` em todas as leituras | CPU-therm 27–29 °C (sem flag de throttling exposta) | k10temp 38–65 °C sob carga |
| Relógio | systemd-timesyncd (pool NTP), sincronizado | systemd-timesyncd, sincronizado | chrony |

**Cartão SD do ROS após a reinicialização.**

- O boot atual teve o fsck da raiz feito pelo initramfs (`systemd-fsck-root` pulado por condição), *orphan cleanup on readonly fs* e remontagem em r/w, o que é sinal de desmontagem não limpa. O FAT de boot passou no fsck.
- O journal do boot anterior termina em 04/12 às 07:17. Os erros de escrita daquele dia não foram persistidos porque a raiz estava somente leitura, e **a causa segue sem diagnóstico**.
- Não houve intervenção. As recomendações de `reports/OPERATIONAL_BLOCKERS.md` continuam válidas (imagem preventiva, cartão novo *high endurance*, journald volátil). O testbed não grava dados no SD: os únicos arquivos escritos foram o código (736 kB em `~/freshbind-tb`) e os `.pyc`.

**Compatibilidade real.**

- No **Python 3.6.9** do Jetson e no 3.13.5 do ROS, todos os módulos dos nós compilam e importam.
- Os 6 modelos congelados reproduzem as previsões do desktop em 500 amostras com ausências: diferença máxima de 4×10⁻¹⁴ pp no Jetson e 0 no ROS.

**Sincronização** (`calibrate.py net`, offset no decil de menor RTT, 300 sondas):

- ROS: **+5,1 ms** [5,05; 5,19];
- Jetson: **+2,0 ms** (LAN) e +1,85 ms (USB).

Os dois ficam acima da meta de 1 ms da E1 porque os nós usam o pool público e não o LuffyUB. Isso não afeta a E0.5, cujo replay usa o relógio local de cada dispositivo. **Para a E1, é preciso apontar o timesyncd ou o chrony dos nós para o LuffyUB (requer sudo, a cargo do pesquisador).**

**GitHub.** O remote foi trocado para SSH por decisão do pesquisador, e a chave de host do GitHub foi verificada pela impressão digital publicada. A única chave disponível no agente (`placement-e2`) **não é aceita** pelo GitHub, então o push segue bloqueado.

## 2. Calibração física (`analysis/e05-prep/calibration/*.json`)

Tempo de serviço isolado de `agri_ts` (p50 em ms; 15 repetições; demandas provisórias de 2.000, 8.000 e 24.000 pontos):

| Nó | baixa | média | alta | `synthetic` 2M | ms/1.000 pontos |
|---|---:|---:|---:|---:|---:|
| ROS | 24,1 | 100,4 | 301,2 | 940 | 12,55 |
| Jetson (5 W) | 77,7 | 313,0 | 950,4 | 1.477 | 39,1 |
| LuffyUB (1 núcleo) | 1,6 | 6,3 | 19,0 | 81 | 0,79 |

- **Vazão na demanda média provisória, com 1/2/4 processos**: ROS 9,8/19,0/36,4 tarefas/s; Jetson 3,2/6,2 (2 núcleos); LuffyUB 150/304/532.
- O escalonamento é quase linear até o número de núcleos.
- O ROS chegou a 46,7 °C sob carga, sem throttling.

**Demandas recalibradas** (`apps.DEMANDS`) para ~50/200/800 ms no nó mais lento (Jetson): **1.300, 5.100 e 20.000 pontos**. O tempo previsto é de 16/64/251 ms no ROS e 1,0/4,0/15,8 ms no LuffyUB.

**RTT TCP** (abertura de conexão + eco, p50/p95/p99 em ms): ROS 2,69/4,34/5,86; Jetson LAN 6,12/9,04/9,75; Jetson USB 4,38/7,42/8,20; loopback 0,22/0,63/0,71.

**Custo de monitoramento.**

- Agente a 4 Hz, medido isoladamente durante 30 s: ROS 0,60–0,70%; **Jetson 2,8–3,1%**; LuffyUB 0,17% de um núcleo.
- Dentro do smoke distribuído (90 s): ROS 0,29%, Jetson 0,73%, LuffyUB 0,09%.
- Payload JSON por mensagem: 205–280 B, ou cerca de 250, 50, 17 e 8 B/s por nó nos intervalos de 1, 5, 15 e 30 s, somando ~28 B de cabeçalhos.

**Inferência dos modelos congelados** (`calibrate.py inference`, JSON portátil, carga medida à parte, warmup de 300, 3.000 chamadas; p50/p99 em µs):

| Modelo | ROS | Jetson | LuffyUB | Carga ROS / Jetson / LuffyUB (ms) |
|---|---:|---:|---:|---:|
| Age-only | 1,9 / 2,4 | 10,2 / 12,8 | 0,2 / 0,3 | 0,09 / 0,23 / 0,01 |
| FreshBind-Stat | 9,6 / 10,6 | 44,3 / 72,9 | 1,0 / 1,1 | 0,92 / 1,99 / 0,12 |
| GB A3 | 106,1 / 116,8 | 404,7 / 450,6 | 12,9 / 14,3 | 2,77 / 5,10 / 0,34 |
| RF A3 | 111,5 / 154,9 | 397,0 / 443,9 | 11,3 / 13,5 | 35,1 / 62,4 / 4,4 |
| GB A6 | 122,1 / 133,3 | 472,6 / 507,2 | 12,3 / 13,4 | 2,78 / 5,11 / 0,26 |

Um fator de ~35× separa o Jetson (Python 3.6, A57 a 921 MHz) do LuffyUB. Mesmo no Jetson, a inferência das árvores fica abaixo de 0,5 ms, desprezível frente aos intervalos de monitoramento (≥ 1 s). No controlador, que roda no LuffyUB, o custo de decisão medido no smoke foi de 15 µs (LV/EWMA), 40–48 µs (lookups) e 111 µs (GB A3) para 3 nós.

## 3. Smoke distribuído físico (3 workers reais; 7 estratégias × 60 s, 20 req/s, demanda média calibrada, rajadas a 50%, intervalo de 5 s)

- **v1: inválido.** Os workers temporários do teste de rede, e depois os da execução anterior, ocupavam as portas, e os novos workers falharam com *Address already in use*. Parte das requisições foi atendida por workers errados, e houve `Connection refused` no LV (54% de falhas) e no RR (67%). Isso expôs falta de isolamento entre execuções. Os dados foram preservados (`analysis/e05-prep/smoke-physical-v1-invalid`).
- **Correção:** limpeza pré-execução de componentes remanescentes em todos os nós (registrada em `preflight.log`), etiqueta da execução no worker verificada antes da carga, e encerramento remoto por SIGINT com espera da saída. Isso também trouxe de volta os resumos dos agentes remotos.
- **v2: 7/7 execuções completas, 1.232/1.232 requisições com sucesso** em todas, sem processos remanescentes. As estratégias sensíveis à carga enviaram **100% das requisições ao LuffyUB** (velocidade 15,9), com p95 de 11–13 ms. O Round Robin saturou o Jetson (p95 de 519 ms; p99 de 847 ms). Com nós tão heterogêneos e o custo adimensional atual, **o binding é trivial**. Isso motivou a revisão da matriz (custo em tempo esperado e nuvem distante; ver `reports/E1_E4_PROTOCOL.md`, v2).
