#!/usr/bin/env python3
# -*- coding: UTF-8 -*-
#
# PS3GameUpdateDownloader downloads PS3 game updates from official Sony servers
# Copyright (C) 2023 shinrax2
#
# This program is free software: you can redistribute it and/or modify it under the terms of
# the GNU General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
# without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
# See the GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along with this program.
# If not, see <https://www.gnu.org/licenses/>.
"""Build script: compiled (PyInstaller) or source distribution, release or debug.

    python build.py -c -r -z      compiled release + zip
    python build.py -c -d         compiled debug (console window, debug titledb/release files)
    python build.py -s -r -z      source release + zip

Compiled layout (``dist/PS3GameUpdateDownloader[Debug]``)::

    ps3gud[.exe]            main app (PyInstaller one-folder, PySide6)
    _internal/              runtime libs + data (loc/, images/, titledb.json, release.json,
                            sony.pem)
    ps3gud-updater[.exe]    self-update helper (one-file, no Qt)
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import logging
import os
import platform
import shutil
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)

APP_DIR = "PS3GameUpdateDownloader"
LOC_DIR = "loc"
IMAGE_DIR = "images"
ARCHIVE_FORMAT = "zip"
MAIN_NAME = "ps3gud"
HELPER_NAME = "ps3gud-updater"  # keep in sync with ps3gud.usecases.self_update.HELPER_BASENAME
MAIN_ENTRY = ROOT / "ps3gud" / "__main__.py"
HELPER_ENTRY = ROOT / "ps3gud" / "updater_helper.py"
NOW = datetime.datetime.now()
SUFFIX = ".exe" if platform.system() == "Windows" else ""

# Qt modules the app never uses (PyInstaller's hooks would otherwise bundle them)
EXCLUDED_QT = [
    "QtWebEngineCore",
    "QtWebEngineWidgets",
    "QtWebEngineQuick",
    "QtWebChannel",
    "QtWebSockets",
    "QtWebView",
    "Qt3DCore",
    "Qt3DRender",
    "Qt3DInput",
    "Qt3DLogic",
    "Qt3DAnimation",
    "Qt3DExtras",
    "QtQuick",
    "QtQuick3D",
    "QtQuickWidgets",
    "QtQuickControls2",
    "QtQml",
    "QtQmlCore",
    "QtQmlModels",
    "QtQmlWorkerScript",
    "QtMultimedia",
    "QtMultimediaWidgets",
    "QtCharts",
    "QtDataVisualization",
    "QtGraphs",
    "QtPdf",
    "QtPdfWidgets",
    "QtSql",
    "QtTest",
    "QtBluetooth",
    "QtNfc",
    "QtSensors",
    "QtSerialPort",
    "QtSerialBus",
    "QtPositioning",
    "QtLocation",
    "QtRemoteObjects",
    "QtScxml",
    "QtStateMachine",
    "QtDesigner",
    "QtHelp",
    "QtUiTools",
    "QtTextToSpeech",
    "QtSpatialAudio",
    "QtHttpServer",
    "QtNetworkAuth",
    "QtOpenGL",
    "QtOpenGLWidgets",
    "QtShaderTools",
    "QtVirtualKeyboard",
    "QtPrintSupport",
    "QtSvgWidgets",  # QtDBus is deliberately kept (Linux platform theme / keyring)
]
EXCLUDED_OTHER = ["tkinter", "unittest", "pytest", "test", "PyInstaller", "setuptools", "pip"]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def validate_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except ValueError as err:
        sys.exit(f'JSON syntax error in "{path.name}": {err}')


def minify_json(files: list[Path], *, strip_loc_comments: bool, locdir: Path) -> None:
    for file in files:
        data = validate_json(file)
        if strip_loc_comments and file.parent == locdir:
            data = {k: {"string": v["string"]} for k, v in data.items()}
        file.write_text(json.dumps(data, sort_keys=True, ensure_ascii=False), encoding="utf8")


def remove_readonly(func, path, _exc) -> None:  # noqa: ANN001
    os.chmod(path, stat.S_IWRITE)
    func(path)


def fresh_dir(path: Path) -> Path:
    if path.exists():
        shutil.rmtree(path, onexc=remove_readonly)
    path.mkdir(parents=True)
    return path


def git_commit() -> str | None:
    git = shutil.which("git")
    if not git:
        return None
    try:
        out = subprocess.run(
            [git, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip() or None


def arch_name(compiled: bool, zipped: bool) -> str:
    libc = ""
    if platform.system() == "Linux":
        ver = platform.libc_ver()
        libc = f"{ver[0]}{ver[1]}-"
    ostype = {"Windows": "win", "Linux": "linux", "Darwin": "macos"}.get(
        platform.system(), platform.system().lower()
    )
    bits = "32" if platform.architecture()[0] == "32bit" else "64"
    py = ""
    if compiled and zipped:
        v = sys.version_info
        py = f"{platform.python_implementation()}{v.major}.{v.minor}.{v.micro}{v.releaselevel}-"
    return py + libc + ostype + bits


# ---- data files -------------------------------------------------------------------------------


def copy_data(dest: Path, *, debug: bool, minify: bool, commit: str | None) -> None:
    """Stage everything the app reads at runtime (and the license files) into ``dest``."""
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2("titledb.debug.json" if debug else "titledb.json", dest / "titledb.json")
    shutil.copy2("release.debug.json" if debug else "release.json", dest / "release.json")
    shutil.copy2("sony.pem", dest / "sony.pem")
    shutil.copytree(LOC_DIR, dest / LOC_DIR)
    shutil.copytree(IMAGE_DIR, dest / IMAGE_DIR, ignore=shutil.ignore_patterns("*.xcf"))
    rel = validate_json(dest / "release.json")
    if commit:
        rel["commitid"] = commit
    (dest / "release.json").write_text(
        json.dumps(rel, sort_keys=True, ensure_ascii=False, indent=4), encoding="utf8"
    )
    json_files = [
        dest / "release.json",
        dest / "titledb.json",
        *sorted((dest / LOC_DIR).glob("*.json")),
    ]
    if minify:
        minify_json(json_files, strip_loc_comments=True, locdir=dest / LOC_DIR)
    else:
        for f in json_files:
            validate_json(f)


def copy_source(dest: Path) -> None:
    """Ship the corresponding source inside release archives (GPL)."""
    src = dest / "src"
    src.mkdir()
    for name in [
        "build.py",
        "buildrequirements.txt",
        "requirements.txt",
        "pyproject.toml",
        "CHANGELOG",
        "LICENSE",
        "README.md",
        "release.json",
        "release.debug.json",
        "sony.pem",
        "titledb.json",
        "titledb.debug.json",
        ".gitignore",
        ".gitattributes",
    ]:
        if Path(name).exists():
            shutil.copy2(name, src / name)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "*.xcf")
    for d in ["ps3gud", "tools", "tests", LOC_DIR, IMAGE_DIR, ".github", ".git"]:
        if Path(d).exists():
            shutil.copytree(d, src / d, ignore=ignore)


# ---- build targets ------------------------------------------------------------------------------


# Qt libs/plugins/files pulled in indirectly (image/input plugins) that the widgets app never loads
PRUNE_GLOBS = [
    "PySide6/Qt/lib/*Qt6Pdf*",
    "PySide6/Qt/lib/*Qt6Qml*",
    "PySide6/Qt/lib/*Qt6Quick*",
    "PySide6/Qt/lib/*Qt6VirtualKeyboard*",
    "PySide6/Qt/lib/*Qt6EglF*",
    "PySide6/Qt/lib/*Qt6OpenGL*",
    "PySide6/Qt/plugins/imageformats/*qpdf*",
    "PySide6/Qt/plugins/platforminputcontexts/*virtualkeyboard*",
    "PySide6/Qt/plugins/egldeviceintegrations",
    "PySide6/Qt/plugins/platformthemes/*gtk3*",
    "libgtk-3*",
    "libgdk-3*",
    "libgdk_pixbuf*",
    "libglycin*",
    "libcloudproviders*",
    "libepoxy*",
    "PySide6/Qt/translations",
    "PySide6/Qt/qml",
]


def prune_bundle(internal: Path) -> None:
    for pattern in PRUNE_GLOBS:
        for path in internal.glob(pattern):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)


def pyinstaller_run(argv: list[str], logfile: Path) -> None:
    import PyInstaller.__main__

    handler = logging.FileHandler(logfile)
    handler.setFormatter(logging.Formatter("%(relativeCreated)d %(levelname)s: %(message)s"))
    log = logging.getLogger("PyInstaller")
    log.addHandler(handler)
    try:
        PyInstaller.__main__.run(argv)
    finally:
        log.removeHandler(handler)
        handler.close()


def build_compiled(builddir: Path, *, debug: bool, commit: str | None) -> None:
    import PyInstaller

    work = ROOT / "build" / ("pyi-debug" if debug else "pyi")
    fresh_dir(work)
    data = work / "data"
    copy_data(data, debug=debug, minify=not debug, commit=commit)
    pyi_dist, pyi_work, pyi_spec = work / "dist", work / "work", work / "spec"
    console = ["--console"] if debug else ["--windowed"]
    common = [
        "--noconfirm",
        "--clean",
        "--noupx",
        f"--distpath={pyi_dist}",
        f"--specpath={pyi_spec}",
    ]

    print("building main executable")
    add_data = [f"--add-data={data / x}{os.pathsep}{x}" for x in (LOC_DIR, IMAGE_DIR)]
    add_data += [
        f"--add-data={data / x}{os.pathsep}." for x in ("titledb.json", "release.json", "sony.pem")
    ]
    main_args = [
        f"--name={MAIN_NAME}",
        "--onedir",
        *console,
        *common,
        f"--workpath={pyi_work / 'main'}",
        f"--paths={ROOT}",
        "--collect-submodules=ps3gud",
        "--collect-submodules=keyring.backends",
        "--hidden-import=yaml",
        *add_data,
        *[f"--exclude-module=PySide6.{m}" for m in EXCLUDED_QT],
        *[f"--exclude-module={m}" for m in EXCLUDED_OTHER],
    ]
    icon = ROOT / IMAGE_DIR / "icon.ico"
    if platform.system() == "Windows" and icon.is_file():
        main_args.append(f"--icon={icon}")
    main_args.append(str(MAIN_ENTRY))
    log_path = work / "pyinstaller.log"
    pyinstaller_run(main_args, log_path)

    print("building updater helper")
    helper_args = [
        f"--name={HELPER_NAME}",
        "--onefile",
        *console,
        *common,
        f"--workpath={pyi_work / 'helper'}",
        "--exclude-module=PySide6",
        "--exclude-module=requests",
        "--exclude-module=keyring",
        *[f"--exclude-module={m}" for m in EXCLUDED_OTHER],
        str(HELPER_ENTRY),
    ]
    pyinstaller_run(helper_args, log_path)

    print(f"assembling '{builddir}'")
    shutil.copytree(pyi_dist / MAIN_NAME, builddir, dirs_exist_ok=True, symlinks=True)
    prune_bundle(builddir / "_internal")
    shutil.copy2(pyi_dist / (HELPER_NAME + SUFFIX), builddir / (HELPER_NAME + SUFFIX))
    for name in ("LICENSE", "CHANGELOG"):
        shutil.copy2(name, builddir / name)
    if not debug:
        copy_source(builddir)
    header = [
        "Building PS3GameUpdateDownloader",
        f"Build script arguments: {sys.argv[1:]}",
        f"Git Commit: {commit}",
        f"Date/Time: {NOW}",
        f"Python version: Python {sys.version.split()[0]} ({platform.python_implementation()})",
        f"Platform: {platform.system()} {platform.architecture()[0]}",
        f"PyInstaller version: {PyInstaller.__version__}",
        "PyInstaller Output:",
    ]
    (builddir / "build.log").write_text(
        "\n".join(header) + "\n" + log_path.read_text(), encoding="utf8"
    )


def build_source(builddir: Path, *, debug: bool, commit: str | None) -> None:
    (builddir / "ps3gud").parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        "ps3gud", builddir / "ps3gud", ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )
    copy_data(builddir, debug=debug, minify=not debug, commit=commit)
    shutil.copy2("requirements.txt", builddir / "requirements.txt")
    shutil.copy2("pyproject.toml", builddir / "pyproject.toml")
    for name in ("LICENSE", "CHANGELOG"):
        shutil.copy2(name, builddir / name)
    if not debug:
        copy_source(builddir)
    (builddir / "build.log").write_text(
        f"Source build\nGit Commit: {commit}\nDate/Time: {NOW}\nRun with: python -m ps3gud\n",
        encoding="utf8",
    )


def make_archive(builddir: Path, zipname: Path, docker_dir: Path | None) -> None:
    archive = Path(
        shutil.make_archive(str(zipname), ARCHIVE_FORMAT, builddir.parent, builddir.name)
    )
    digest = sha256_file(archive)
    sha_file = archive.with_name(archive.name + ".sha256")
    sha_file.write_text(digest)
    print(f"archive: {archive}\nchecksum: {digest}")
    if docker_dir is not None:
        docker_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(archive, docker_dir / archive.name)
        shutil.copy2(sha_file, docker_dir / sha_file.name)
        print(f'copied archive to "{docker_dir}"')


def main() -> int:
    parser = argparse.ArgumentParser(description="build script for PS3GameUpdateDownloader")
    parser.add_argument(
        "-s", "--source", action="store_true", help="source version (exclusive with --compiled)"
    )
    parser.add_argument(
        "-c", "--compiled", action="store_true", help="compiled version (exclusive with --source)"
    )
    parser.add_argument(
        "-r", "--release", action="store_true", help="release version (exclusive with --debug)"
    )
    parser.add_argument(
        "-d", "--debug", action="store_true", help="debug version (exclusive with --release)"
    )
    parser.add_argument("-z", "--zip", action="store_true", help="pack the build to a .zip file")
    parser.add_argument(
        "--docker", action="store_true", help='copy the zip to "./docker_output", requires --zip'
    )
    parser.add_argument("--githash", help="git commit hash (mostly for docker builds)")
    parser.add_argument(
        "--winever", help="wine version (accepted for compatibility, recorded in the log)"
    )
    args = parser.parse_args()

    if args.compiled == args.source or args.debug == args.release:
        parser.error("choose exactly one of -c/-s and exactly one of -r/-d")
    if args.docker and not args.zip:
        parser.error("--docker requires --zip")

    release = validate_json(ROOT / "release.json")
    commit = args.githash or git_commit()
    debug = args.debug
    mode = ("compile" if args.compiled else "source") + ("debug" if debug else "release")
    arch = arch_name(args.compiled, args.zip)
    print(
        "build script for PS3GameUpdateDownloader\n"
        f"mode: {mode}\narch: {arch}\ngit commit: {commit}\n"
        f"zip: {args.zip}\ndocker: {args.docker}"
    )

    builddir = fresh_dir(ROOT / "dist" / (APP_DIR + ("Debug" if debug else "")))
    if args.compiled:
        build_compiled(builddir, debug=debug, commit=commit)
    else:
        build_source(builddir, debug=debug, commit=commit)

    if args.zip:
        name = f"PS3GameUpdateDownloader-{release['version']}-" + (
            "source" if args.source else arch
        )
        name += "-debug" if debug else ""
        if args.source and debug:
            name = f"PS3GameUpdateDownloader-{release['version']}-source-debug"
        make_archive(
            builddir, ROOT / "dist" / name, ROOT / "docker_output" if args.docker else None
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
