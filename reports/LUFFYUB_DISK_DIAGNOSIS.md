# Diagnóstico do disco do LuffyUB (dependência D5) • 22/12/2026

Somente leitura. **Nada foi excluído, movido nem limpo.** O levantamento usou `df`, `du -x`, `stat`, `find -printf`, `snap list`, `journalctl --disk-usage` e a API local do Ollama (`/api/tags`, `/api/ps`). Não usou `sudo`. Diretórios de outros projetos foram só medidos, sem abrir conteúdo.

## Situação

`/` (`nvme1n1p2`): 468 G, com **437 G usados e 6,8 G livres (99%)**. A 99%, gravações de logs, do ledger SQLite, do Ollama e do apt podem falhar no meio de uma campanha. A meta é ficar abaixo de 90–95% (≥ 25–50 G livres). O continuum-v2 em si ocupa pouco: o repositório tem 1,6 G, `data/` tem 26 M, e a matriz B deve gerar dezenas a centenas de MB.

| Local | Tamanho | Observação |
|---|---:|---|
| `~/ai/ComfyUI` | 151 G | modelos 134 G (checkpoints 59 G, diffusion_models 46 G, text_encoders 26 G) e `.venv` 17 G. Outro projeto. |
| `~/.ollama` (repositório do **usuário**) | 38 G | **não é o servido** (ver abaixo) |
| `/usr/share/ollama` (repositório do **serviço**) | 24 G | o que o `ollama serve` ativo usa |
| `~/Downloads` | 32 G | `P4Docker.ova` 8,3 G; `promptsurvey/` 11 G; ISO Ubuntu 26.04.1 2,7 G; outros |
| `~/OpenStack_Backup` | 28 G | modificado em 16–17/12. Outro projeto, ativo. |
| `~/.steam` | 31 G | pessoal |
| `~/VirtualBox VMs/P4Docker` | 24 G | VM importada; o `.ova` de origem continua em Downloads |
| `~/.cache` | 22 G | uv 17 G (ver ressalva), pip 2,2 G, runtimes do Codex 1,5 G, Chrome 1,2 G |
| `/var` | 21 G | snaps 14 G, journal 2,6 G, apt 1,9 G, `/var/tmp/.guestfs-0` 1,8 G |

## Duplicação no Ollama

O serviço ativo lista `qwen3.6:35b`, `qwen2.5:1.5b-instruct-q4_1`, `qwen3-embedding:0.6b` e `placement-ctl-qwen3-1.7b-q4km`. É o repositório `/usr/share/ollama`. O repositório `~/.ollama` tem `qwen3.6:35b`, `qwen3-embedding:0.6b` e `qwen3.5:27b`, e **não é servido**.

- **21,66 GiB** são blobs idênticos (mesmo digest) presentes nos dois repositórios. Estão em cópias separadas (`nlink = 1`), então ocupam espaço duas vezes. São o qwen3.6:35b e o embedding.
- **16,28 GiB** existem só em `~/.ollama`, principalmente o qwen3.5:27b (manifesto de 15/12).

## Oportunidades de liberação, por risco

Nenhuma foi executada. Tudo depende de aprovação. Os comandos são indicativos.

| Item | Ganho estimado | Risco e reversibilidade | Quem decide |
|---|---:|---|---|
| Revisões **desativadas** de snaps (22 revisões) | 4,1 G | Baixo. São revisões antigas mantidas para rollback. `snap remove <snap> --revision=<rev>`, ou `snap set system refresh.retain=2`. Requer sudo. | admin |
| Journal do systemd | ~2 G | Baixo. `journalctl --vacuum-size=500M`. Perde logs antigos. Requer sudo. | admin |
| Cache do apt | 1,9 G | Nulo. `apt clean`. Requer sudo. | admin |
| `/var/tmp/.guestfs-0` | 1,8 G | Baixo. Cache do appliance do libguestfs, recriado sob demanda. Requer root. | admin |
| Cache do pip | 2,2 G | Nulo. `pip cache purge`. | usuário |
| Lixeira | 0,1 G | Nulo | usuário |
| **Subtotal seguro** | **≈ 12 G** | leva o uso a ~96% | |
| `~/.ollama` (repositório não servido) | 21,7 G (só duplicatas) a 38 G (tudo) | Médio. Se o qwen3.5:27b for necessário, primeiro trazê-lo para o repositório do serviço (+16 G lá), depois remover `~/.ollama/models` (ganho líquido ≈ 22 G). Se não for necessário, o ganho é de 38 G. É reversível por novo `pull`, ao custo de banda. | pesquisador |
| `P4Docker.ova` (VM já importada) | 8,3 G | Médio. Só se a VM importada for a cópia de trabalho. Projeto P4Docker. | dono do projeto |
| ISO do Ubuntu 26.04.1 | 2,7 G | Baixo. Pode ser baixada de novo. | pesquisador |
| ComfyUI, OpenStack_Backup, Steam, VirtualBox, `promptsurvey` | até ~250 G | Fora do escopo do FreshBind: são outros projetos e uso pessoal, alguns ativos (OpenStack_Backup modificado há 5 dias) | donos |

**Ressalva importante, que evita uma estimativa errada:** os 17 G do cache do uv **não liberam espaço**. 16,07 GiB estão em hardlink com as venvs (`nlink > 1`), e só 0,01 GiB é exclusivo do cache. Limpar o cache só desfaria os links.

## Recomendação para o D5

Para uma sessão da matriz B, o subtotal seguro (≈ 12 G) mais a remoção das duplicatas do Ollama (≈ 22 G) levam o uso a ~92%, com ~40 G livres. Isso é suficiente para o continuum-v2 sem tocar em projetos de terceiros. A decisão sobre o `~/.ollama` depende de o qwen3.5:27b ainda ser usado por algum projeto.

## Confirmação dos modelos e blocos recuperáveis (terceira etapa, 22/12/2026)

O levantamento foi feito somente com leitura: API do Ollama, `journalctl -u ollama`, manifestos, `stat` e `sha256sum`. Nenhum
arquivo foi excluído, movido nem religado. Os tempos de acesso foram lidos **antes** do cálculo dos hashes, porque a
leitura do hash atualiza o `atime`.

### Modelos efetivamente usados pelo serviço

O único servidor em execução é `/usr/local/bin/ollama serve` (usuário `ollama`). Não há segundo `ollama serve` e o
`lsof` não mostra nenhum arquivo aberto em `~/.ollama`. O serviço lê apenas `/usr/share/ollama/.ollama/models`.
Agora não há modelo carregado (`/api/ps` vazio).

A tabela relaciona cada modelo servido ao blob de pesos, segundo `/api/show`, e às cargas registradas no journal do serviço
desde 23/10/2026.

| Modelo servido | Blob de pesos | Tamanho | Cargas no journal |
|---|---|---:|---|
| `qwen2.5:1.5b-instruct-q4_1` | `9b159c656c44` | 0,95 GiB | o mais carregado (336 menções ao blob) |
| `qwen3.6:35b` | `d372de8e9348` + projetor `a62390d25b4b` | 20,23 + 0,84 GiB | 130 + 56 menções |
| `placement-ctl-qwen3-1.7b-q4km:latest` | `d2387ca2dbfe` | 1,19 GiB | 8 menções |
| `qwen3-embedding:0.6b` | `06507c7b4268` | 0,60 GiB | nenhuma carga registrada no período |

O manifesto do `placement-ctl` não é legível pelo meu usuário. Por isso a primeira varredura classificou seu blob de
1,19 GiB como "órfão". **Esse resultado estava errado.** A consulta a `/api/show` confirmou que o blob é o peso do modelo
servido. **Não existem blobs órfãos no repositório do serviço.**

### Duplicatas confirmadas byte a byte

Os três blobs grandes presentes nos dois repositórios foram verificados por SHA-256. Nos dois lados, o hash do conteúdo
coincide com o nome do arquivo, então as cópias são idênticas.

| Blob | Tamanho | Repositório do serviço | `~/.ollama` | Inodes |
|---|---:|---|---|---|
| `d372de8e9348` (qwen3.6:35b) | 20,23 GiB | referenciado | referenciado | distintos, `nlink = 1` |
| `a62390d25b4b` (projetor qwen3.6) | 0,84 GiB | referenciado | referenciado | distintos, `nlink = 1` |
| `06507c7b4268` (embedding) | 0,60 GiB | referenciado | referenciado | distintos, `nlink = 1` |
| 8 blobs pequenos (< 1 MiB: config/template/licença) | — | — | — | — |

O total duplicado é de **21,66 GiB alocados duas vezes**. Esses são os únicos blocos de armazenamento cuja recuperação
não exige remover nenhum modelo: os modelos continuam disponíveis com uma única cópia física.

`~/.ollama` também guarda 16,28 GiB exclusivos, essencialmente o `qwen3.5:27b`, que **deve ser preservado**. Esse
repositório não é servido, mas foi lido recentemente: o `atime` do blob do `qwen3.5:27b` é 15/12 19:18 e o do qwen3.6:35b
em `~/.ollama` é 14/12 22:46. Logo, algum processo usou esse repositório na semana passada, provavelmente um
`ollama serve` de usuário ou outro projeto. **Não é seguro tratar `~/.ollama` como abandonado.**

### Recuperável, sem excluir modelos (não executado)

| Opção | Ganho | Risco | Observação |
|---|---:|---|---|
| Substituir as 3 cópias de `~/.ollama` por **hardlinks** para os blobs do serviço | 21,66 GiB | baixo | Os dois repositórios continuam íntegros. Os blobs são imutáveis e endereçados por conteúdo. Um `ollama rm` em um repositório apenas remove um nome. Exige que os arquivos do serviço sejam legíveis pelo usuário (são) e que os dois diretórios estejam no mesmo sistema de arquivos (estão, `nvme1n1p2`). |
| Apontar o uso de `~/.ollama` para o repositório do serviço e então retirar as duplicatas | 21,66 GiB | médio | Requer saber quem usa `~/.ollama`. |
| Itens regeneráveis já listados acima (snaps desativados, journal, apt, guestfs, pip, lixeira) | ~12 GiB | baixo | Independe do Ollama. |

O **hardlink** é a forma de recuperar os 21,66 GiB preservando os dois repositórios e todos os modelos ativos e o
`qwen3.5:27b`. A execução depende de autorização explícita. Nada foi feito nesta etapa.
