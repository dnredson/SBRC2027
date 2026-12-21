# Bloqueios operacionais — verificação de 07/12/2026 (Claude Code, a partir do LuffyUB)

## Estado verificado

| Item | Verificação real | Resultado |
|---|---|---|
| Repositório local | `~/freshbind-recovery/SBRC2027`; índice local idêntico à árvore de `dad2f72`; branch `freshbind/e04-e1` criada a partir desse commit | OK |
| Dados preservados | `~/freshbind-e02.tar.gz` (hash E0.2 conferido por `build_msg_history.py`), backups do ROS e do piloto no diretório pessoal, `results/` locais da E0.3 | OK |
| LuffyUB (Cloud/controlador) | Ryzen 9 9950X; **o processo de execução vê 8 CPUs (afinidade 0–7)**, e não 32. Custos e calibração refletem essa restrição. A GPU não foi usada. | OK, com ressalva |
| Rede local | gateway alcançável; LuffyUB na mesma sub-rede dos nós previstos | OK |
| **ROS (Raspberry Pi 4, Mist)** | o nome resolve pela configuração local de hosts. `ssh dener@ROS` (BatchMode) → *connection timed out*; TCP/22 → *No route to host*; ping 0/2; **sem resposta ARP**; o vizinho ficou em estado STALE/FAILED | **inacessível** na camada de enlace: desligado, travado ou fora da rede |
| **Jetson Nano (Fog)** | não há alias SSH, entrada de hosts ou documento com endereço e usuário. A varredura de ping na sub-rede local encontrou apenas o gateway, o LuffyUB e um único outro host, que **recusa TCP/22** | **não identificado**. Nenhum endereço ou usuário foi presumido. |

Consequência: as Frentes E e F foram executadas apenas no LuffyUB, com calibração do nó Cloud e smoke test com três nós emulados por conjuntos disjuntos de núcleos. Nenhuma medição em Pi ou Jetson foi feita. Nenhuma ação foi tomada sobre o ROS: sem remontagem, fsck, formatação ou reinício.

## Procedimento seguro para o ROS (executado pelo pesquisador)

Objetivo: preservar evidências e dados antes de qualquer reparo e continuar usando cartão SD com menor risco.

**0. Antes de tudo.** Os erros de escrita em SD de Pi 4 frequentemente vêm de **subtensão**. Use a fonte oficial de 5,1 V/3 A e cabo curto.

**1. Diagnóstico sem escrita**, pelo console (HDMI + teclado ou serial), se o sistema ainda responder:

```bash
findmnt -no SOURCE,OPTIONS /          # confirma ro / emergency_ro
dmesg -T | grep -iE 'mmc|ext4|I/O error|undervolt' | tail -50
vcgencmd get_throttled               # bit 0/16 = subtensão (atual/ocorrida)
```

Não execute `mount -o remount,rw` nem `fsck` com o sistema montado.

**2. Desligamento**: `sudo poweroff` se houver shell; caso contrário, desligar da tomada. Essa decisão é do pesquisador.

**3. Imagem do cartão no LuffyUB**, antes de qualquer reparo:

```bash
# desativar automontagem (ex.: GNOME: gsettings set org.gnome.desktop.media-handling automount false)
lsblk -o NAME,SIZE,MODEL,SERIAL,TRAN,MOUNTPOINTS   # identificar o leitor USB; conferir tamanho/serial DUAS vezes
sudo apt install gddrescue                          # se necessário
sudo ddrescue -d -r3 /dev/sdX ~/ROS_SD/ros-sd.img ~/ROS_SD/ros-sd.map
sha256sum ~/ROS_SD/ros-sd.img > ~/ROS_SD/ros-sd.img.sha256
```

**4. Análise sobre uma cópia**, nunca sobre o cartão nem sobre a imagem original:

```bash
cp --reflink=auto ~/ROS_SD/ros-sd.img ~/ROS_SD/work.img
LOOP=$(sudo losetup -fP --show ~/ROS_SD/work.img)
sudo e2fsck -fn ${LOOP}p2           # somente leitura: inventário dos danos
sudo e2fsck -fy ${LOOP}p2           # reparo na CÓPIA de trabalho
sudo mount -o ro ${LOOP}p2 /mnt && rsync -a /mnt/home/dener/ ~/ROS_SD/recovered-home/
```

Confira os arquivos recuperados contra `analysis/e0/archives.sha256`. Os 36 arquivos de campanha já estão no backup.

**5. Retorno ao serviço**, preferencialmente com um **cartão novo** de linha *high endurance* (A1/A2). Mantenha o cartão danificado e a imagem como evidência. Antes de usar o cartão novo, valide-o com `f3write`/`f3read`. Depois de gravar o Raspberry Pi OS (mesma versão; não atualizar indiscriminadamente), reduza escritas:

- `/etc/systemd/journald.conf`: `Storage=volatile`, `RuntimeMaxUse=64M`;
- `fstab`: `noatime,commit=60` na raiz; `/tmp` em tmpfs; swap desativado (`dphys-swapfile swapoff && systemctl disable dphys-swapfile`);
- o testbed FreshBind **não grava no nó**: telemetria, ground truth e logs dos componentes são transmitidos ao desktop.

**6. Validação antes da coleta**:

- `vcgencmd get_throttled` deve retornar `0x0`;
- `python3 --version`;
- `timedatectl` com chrony sincronizado ao LuffyUB;
- teste de escrita curto;
- `python3 freshbind/testbed/calibrate.py node > /dev/stdout` redirecionado via SSH para o desktop.

## Para habilitar o Jetson Nano

1. Pelo console do Jetson, obter o endereço (`ip -br addr`) e confirmar a versão (`cat /etc/nv_tegra_release; python3 --version`). O código dos nós é compatível com Python 3.6, verificado por análise estática (vermin). Não foi possível testar com um interpretador 3.6 real.
2. No LuffyUB, criar um alias em `~/.ssh/config` (`Host jetson`, `HostName …`, `User …`) e instalar uma chave **específica do testbed**.
3. Testar com `ssh -o BatchMode=yes jetson true` e preencher `configs/testbed/inventory.json` (fora do git se contiver dados sensíveis), a partir de `configs/testbed/inventory.example.json`.

## Sincronização de relógios (pendente nos nós reais)

O LuffyUB deve ser o servidor chrony da rede de teste, e os nós clientes (`server <LuffyUB> iburst`). A qualidade é medida a cada sessão com `calibrate.py net --worker <nó>:7100`, usando o offset no decil de menor RTT. No smoke test local, o offset é trivialmente zero (mesmo relógio), e isso **não** conta como validação de sincronização.

## Verificação de 21/12/2026

| Item | Estado |
|---|---|
| GitHub | **Resolvido.** O pesquisador instalou a chave `luffyub-sbrc2027` e o remote SSH funciona. Os commits até `4997c9c` estavam publicados; a `main` (manuscrito) não foi tocada. |
| ROS (Pi 4) | SSH ok, Python 3.13.5, raiz rw, 0 erros ext4, nenhum erro de I/O no boot atual, `throttled=0x0`. **Desligamentos abruptos recorrentes**: os boots de 11, 14 e 20/12 terminaram sem shutdown (o journal para no meio do cron e do logrotate), e o boot atual registrou *orphan cleanup on readonly fs*. O sistema de arquivos se recupera sem erros, mas a causa (alimentação, travamento, desligamento manual) não foi identificada. Recomenda-se verificar a fonte e, preventivamente, fazer a imagem do SD (procedimento acima) antes das campanhas longas. |
| Jetson Nano | SSH ok, Python 3.6.9, raiz rw, 0 erros, modo de 5 W (2 núcleos, 921,6 MHz). `nvpmodel -q` imprime um erro cosmético de leitura do EMC, sem efeito no modo. Ollama 0.5.13 escutando na LAN. Todos os módulos novos (`dfunction`, `causal_features`, `portable_hgb`, `uncertainty`, políticas v1) rodam com paridade numérica. |
| Relógios | Offsets frente ao LuffyUB (decil de menor RTT): **ROS −1,9 ms, Jetson −2,1 ms**. Os nós ainda sincronizam com o pool público. Pendente: apontá-los para o LuffyUB (meta de 1 ms na E1). |
| Ollama no LuffyUB | 0.40.13, escutando **somente no endereço de LAN do LuffyUB** (porta 11434) (não em localhost), na GPU R9700. Modelos: qwen2.5:1.5b, qwen3.6:35b e placement-ctl-qwen3-1.7b. |
