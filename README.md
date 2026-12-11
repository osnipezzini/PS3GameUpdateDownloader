**English** | [Português (Brasil)](README.pt-BR.md)

# PS3GameUpdateDownloader
Downloads PS3 game updates from the official Sony servers, and can push them to a jailbroken PS3.

## Features
- Qt (PySide6) desktop UI for Windows and Linux, localized
- Search by Title ID or by game name (every matching region variant is checked)
- Download queue with SHA-1 verification of every download
- Scan the games on your console over FTP (webMAN MOD, IRISMAN and multiMAN) and find the updates that are missing or outdated
- Upload `.pkg` files to the console over FTP and trigger the install through webMAN MOD
- Power controls for the console (restart, hard restart, shutdown)
- Import installed games from an RPCS3 `games.yml`
- Queue export for [JDownloader](https://jdownloader.org/download/index) (see below)
- Automatic update check for the program itself

## Getting started
Grab the latest release from the [releases page](https://github.com/shinrax2/PS3GameUpdateDownloader/releases/latest) and check the [Getting Started](https://github.com/shinrax2/PS3GameUpdateDownloader/wiki/Getting-Started) page on the wiki.

### Run from source
Requires Python 3.11 or newer.

```bash
python -m venv .venv
.venv/bin/pip install -e .        # Windows: .venv\Scripts\pip install -e .
.venv/bin/python -m ps3gud
```

For development (tests), install the dev extras instead: `pip install -e ".[dev]"`, then run `python -m pytest`.

### Build
```bash
python build.py            # see `python build.py --help` for source / compiled / release / zip options
```

## Console notes
- **HEN:** after every console reboot, enable HEN again before using FTP or webMAN features.
- **Do not install while transfers run:** avoid starting an install on the console while an FTP upload or download is still in progress.
- **FTP security:** the console FTP server (as provided by webMAN MOD / IRISMAN / multiMAN) typically accepts anonymous logins without encryption. Only use it on a trusted home network, and disable FTP on the console when you are not using it.

## JDownloader PKG renaming
If you want to use the queue export feature and download the updates with [JDownloader](https://jdownloader.org/download/index), import `ps3gud_jdownloader_renamepkgs.packagizer` into your packagizer settings and make sure to set the following rule order:

![JDownloader rule order](https://github.com/shinrax2/PS3GameUpdateDownloader/raw/master/screenshots/jdownloader_order.png)

## Backups
Sony closed the PS3 store in 2021 and later reversed that decision, but some game updates were deleted in between. Back up the updates you download.

## Contributions
Contributions in the form of translations and bug fixes are welcome.

## License
GPL-3.0-or-later. See [LICENSE](LICENSE).

## Disclaimer
This program isn't supported by or affiliated with Sony.

## Screenshots
![Main window](https://github.com/shinrax2/PS3GameUpdateDownloader/raw/master/screenshots/main.PNG)
![Config window](https://github.com/shinrax2/PS3GameUpdateDownloader/raw/master/screenshots/config.PNG)
![Queue window](https://github.com/shinrax2/PS3GameUpdateDownloader/raw/master/screenshots/queue.PNG)
![Update select window](https://github.com/shinrax2/PS3GameUpdateDownloader/raw/master/screenshots/select.PNG)
