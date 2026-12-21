# Sincronização dos relógios com o LuffyUB (comandos com sudo, a executar pelo pesquisador)

Necessária para a E1–E4 (idade da telemetria medida entre relógios diferentes). **Não é necessária para a E0.6b**, porque o replay usa o relógio local de cada dispositivo.

Estado em 21/12/2026: offsets frente ao LuffyUB de **ROS −1,9 ms e Jetson −2,1 ms**. A meta é ≤ 1 ms.

| Máquina | Serviço NTP ativo | Configuração atual |
|---|---|---|
| LuffyUB | **chrony** (servidor, stratum 3) | sem `allow`: **não atende clientes**, nada escuta na UDP 123 |
| ROS (Debian 13) | `systemd-timesyncd` | padrão (pool Debian) |
| Jetson (Ubuntu 18.04, systemd 237) | `systemd-timesyncd` | `FallbackNTP` em `nv-fallback-ntp.conf` |

**Antes de executar**, defina no shell de cada máquina as variáveis abaixo, com os valores do inventário local (`configs/testbed/inventory.json`, fora do git). Os endereços não ficam versionados no repositório público.

```bash
export FRESHBIND_LAN_CIDR='<sub-rede do testbed, ex.: a.b.c.0/24>'   # só no LuffyUB
export FRESHBIND_LUFFYUB_IP='<endereço de LAN do LuffyUB>'            # no ROS e no Jetson
export FRESHBIND_JETSON_IP='<endereço de LAN do Jetson>'              # no LuffyUB (verificação)
```

Nenhum pacote é instalado ou atualizado; só são acrescentados drop-ins de configuração, que se revertem apagando o arquivo.

## 1. LuffyUB: atender a sub-rede do testbed

```bash
printf 'allow %s\nlocal stratum 10\n' "$FRESHBIND_LAN_CIDR" | sudo tee /etc/chrony/conf.d/freshbind-lan.conf
sudo systemctl restart chrony
ss -lun | grep ':123'                 # deve mostrar a escuta em UDP 123
chronyc -n tracking | head -3
```

`local stratum 10` mantém o serviço aos clientes mesmo se o upstream cair durante uma campanha. Com o ufw ativo, liberar também: `sudo ufw allow from "$FRESHBIND_LAN_CIDR" to any port 123 proto udp`. Hoje o firewall está inativo.

## 2. ROS e Jetson: apontar o timesyncd para o LuffyUB

```bash
sudo mkdir -p /etc/systemd/timesyncd.conf.d
printf '[Time]\nNTP=%s\nPollIntervalMinSec=16\nPollIntervalMaxSec=64\n' "$FRESHBIND_LUFFYUB_IP" | sudo tee /etc/systemd/timesyncd.conf.d/freshbind.conf
sudo systemctl restart systemd-timesyncd
timedatectl show-timesync --all 2>/dev/null | grep -E 'ServerName|ServerAddress|PollIntervalUSec' || timedatectl status   # o systemd 237 do Jetson não tem show-timesync
journalctl -u systemd-timesyncd -n 5 --no-pager                                                                           # deve mostrar "Synchronized to time server <endereço do LuffyUB>"
```

O `NTP=` tem precedência sobre o `FallbackNTP` do Jetson. O poll curto (16–64 s) reduz a deriva durante as campanhas.

## 3. Verificação, feita por mim a partir do LuffyUB depois dos comandos acima

```bash
.venv/bin/python freshbind/testbed/calibrate.py net --worker ROS:7100 --n 300          # com worker temporário, como em 21/12
.venv/bin/python freshbind/testbed/calibrate.py net --worker "$FRESHBIND_JETSON_IP":7100 --n 300
```

Critério: |offset| ≤ 1 ms no decil de menor RTT.

## Reversão

Apagar `/etc/chrony/conf.d/freshbind-lan.conf` no LuffyUB e `/etc/systemd/timesyncd.conf.d/freshbind.conf` nos nós, e reiniciar os respectivos serviços.
