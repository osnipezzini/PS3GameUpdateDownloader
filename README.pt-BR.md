[English](README.md) | **Português (Brasil)**

# PS3GameUpdateDownloader
Baixa atualizações de jogos de PS3 dos servidores oficiais da Sony e pode enviá-las para um PS3 com jailbreak.

## Recursos
- Interface desktop (PySide6) para Windows e Linux, com localização
- Busca por Title ID ou por nome do jogo (todas as variantes regionais encontradas são verificadas)
- Fila de download com verificação SHA-1 de cada download
- Escaneia os jogos do console via FTP (webMAN MOD, IRISMAN e multiMAN) e encontra as atualizações que estão faltando ou desatualizadas
- Envia arquivos `.pkg` para o console via FTP e dispara a instalação pelo webMAN MOD
- Controles de energia do console (reiniciar, reinício forçado, desligar)
- Importa jogos instalados a partir de um `games.yml` do RPCS3
- Exportação da fila para o [JDownloader](https://jdownloader.org/download/index) (veja abaixo)
- Verificação automática de atualização do próprio programa

## Primeiros passos
Baixe a versão mais recente na [página de releases](https://github.com/shinrax2/PS3GameUpdateDownloader/releases/latest) e consulte a página [Getting Started](https://github.com/shinrax2/PS3GameUpdateDownloader/wiki/Getting-Started) na wiki.

### Executar a partir do código-fonte
Requer Python 3.11 ou superior.

```bash
python -m venv .venv
.venv/bin/pip install -e .        # Windows: .venv\Scripts\pip install -e .
.venv/bin/python -m ps3gud
```

Para desenvolvimento (testes), instale os extras de desenvolvimento: `pip install -e ".[dev]"`, depois execute `python -m pytest`.

### Build
```bash
python build.py            # veja `python build.py --help` para as opções de código-fonte / compilado / release / zip
```

## Observações sobre o console
- **HEN:** após cada reinicialização do console, ative o HEN novamente antes de usar os recursos de FTP ou webMAN.
- **Não instale enquanto há transferências em andamento:** evite iniciar uma instalação no console enquanto um upload ou download FTP ainda está em progresso.
- **Segurança do FTP:** o servidor FTP do console (fornecido pelo webMAN MOD / IRISMAN / multiMAN) normalmente aceita logins anônimos sem criptografia. Use-o apenas em uma rede doméstica confiável e desative o FTP no console quando não estiver usando.

## Renomeação de PKGs para o JDownloader
Se você quiser usar o recurso de exportação da fila e baixar as atualizações com o [JDownloader](https://jdownloader.org/download/index), importe o arquivo `ps3gud_jdownloader_renamepkgs.packagizer` nas configurações do packagizer e certifique-se de definir a seguinte ordem de regras:

![Ordem das regras do JDownloader](https://github.com/shinrax2/PS3GameUpdateDownloader/raw/master/screenshots/jdownloader_order.png)

## Backups
A Sony encerrou a loja do PS3 em 2021 e depois reverteu essa decisão, mas algumas atualizações de jogos foram apagadas nesse intervalo. Faça backup das atualizações que você baixar.

## Contribuições
Contribuições na forma de traduções e correções de bugs são bem-vindas.

## Licença
GPL-3.0-or-later. Veja [LICENSE](LICENSE).

## Aviso legal
Este programa não é suportado nem afiliado à Sony.

## Capturas de tela
![Janela principal](https://github.com/shinrax2/PS3GameUpdateDownloader/raw/master/screenshots/main.PNG)
![Janela de configuração](https://github.com/shinrax2/PS3GameUpdateDownloader/raw/master/screenshots/config.PNG)
![Janela da fila](https://github.com/shinrax2/PS3GameUpdateDownloader/raw/master/screenshots/queue.PNG)
![Janela de seleção de atualização](https://github.com/shinrax2/PS3GameUpdateDownloader/raw/master/screenshots/select.PNG)
