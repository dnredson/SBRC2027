# Proposta de recuperação do armazenamento do ROS

## Estado conhecido em 07/12/2026

O histórico informado registra erros de escrita no cartão SD, interrupção do journal ext4 e montagem de emergência somente leitura. O LuffyUB resolve o nome ROS pela configuração local. O OpenSSH encontrou um arquivo de configuração de sistema com propriedade ou permissões incompatíveis. Uma segunda tentativa com configuração vazia, autenticação em modo batch e verificação estrita da chave de host terminou localmente com `socket: Operation not permitted`. A montagem atual, o journal e a disponibilidade do servidor SSH seguem sem confirmação. O backup existente contém 36 arquivos de campanha idênticos aos tarballs experimentais. O sistema original pode ter outros dados por recuperar.

## Procedimento para uma janela posterior e autorizada

1. Confirmar pelo console, em modo de leitura, o dispositivo da raiz, suas opções de montagem, os erros recentes de I/O e os arquivos eventualmente ausentes dos backups existentes.
2. Preparar destino externo com capacidade para a imagem integral, um cartão substituto e uma estação de recuperação. Identificar a mídia de origem por capacidade e identificadores locais antes de qualquer operação.
3. Coordenar a retirada do cartão em janela de manutenção e fazer a imagem em estação separada, com a origem desmontada e protegida contra escrita. Em caso de erros de leitura, usar ferramenta de imagem de recuperação com mapa de progresso persistido no destino. Registrar setores não recuperados e calcular o SHA-256 do melhor resultado.
4. Examinar uma cópia da imagem e extrair os arquivos recuperáveis. Qualquer reparo posterior do sistema de arquivos deve incidir sobre uma cópia de trabalho desmontada. Conferir os arquivos recuperados contra os manifestos.
5. Preparar e validar mídia nova antes de devolver o nó à coleta. Registrar configuração de software, estabilidade sob escrita, montagem, sensores, frequência de CPU e disponibilidade do relógio. Conservar a mídia danificada e a imagem de recuperação como evidência.

A etapa realizada em 07/12 consistiu em verificações locais e tentativas de leitura. Nenhuma campanha distribuída ou intervenção no armazenamento foi iniciada.
