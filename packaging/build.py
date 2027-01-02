"""Builds the installable app for the system it runs on:  python packaging/build.py

Windows: a setup file (needs Inno Setup) and a zip
Mac:     Hawaltlak.dmg
Linux:   .deb and .tar.gz
Each one has Python, Tesseract and the language files inside. A Windows app can
only be built on Windows, and a Mac app on a Mac. GitHub does all of them, see
.github/workflows/build.yml."""
from __future__ import annotations

import os
import platform
import re
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE, OUT = ROOT / "packaging", ROOT / "dist"
BUILD = Path(os.environ.get("HAWALTLAK_BUILD", ROOT / "build"))
VERSION = re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text("utf-8"), re.M)[1]
WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
CPU = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())


def run(*cmd):
    print(">", *cmd, flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT)


def tesseract() -> list[Path]:
    sys.path.insert(0, str(ROOT))
    from hawaltlak.reader.ocr import tesseract_path
    exe = Path(tesseract_path()).resolve()
    return [exe, *sorted(exe.parent.glob("*.dll"))] if WINDOWS else [exe]


def freeze() -> Path:
    runpy.run_path(str(ROOT / "tools" / "get_languages.py"), run_name="__main__")
    sep = ":" if not WINDOWS else ";"
    options = ["--noconfirm", "--clean", "--windowed", "--name", "Hawaltlak", "--distpath", BUILD / "app", "--workpath", BUILD / "work",
               "--specpath", BUILD, "--paths", ROOT, "--icon", HERE / ("icon.icns" if MAC else "icon.ico"),
               "--add-data", f"{ROOT / 'tessdata'}{sep}tessdata",
               "--add-data", f"{ROOT / 'hawaltlak' / 'web'}{sep}hawaltlak/web",
               "--add-data", f"{ROOT / 'hawaltlak' / 'fonts'}{sep}hawaltlak/fonts",
               "--exclude-module", "tkinter", "--exclude-module", "pytest"]
    for f in tesseract():
        options += ["--add-binary", f"{f}{sep}tesseract"]
    if MAC:
        options += ["--osx-bundle-identifier", "io.github.hawaltlak"]
    if sys.platform == "linux":
        options += ["--hidden-import", "webview.platforms.qt", "--hidden-import", "PySide6.QtWebEngineWidgets", "--hidden-import", "PySide6.QtWebChannel"]
    run(sys.executable, "-m", "PyInstaller", *options, HERE / "start.py")
    if sys.platform == "linux":
        slim(BUILD / "app" / "Hawaltlak" / "_internal")
    return BUILD / "app" / ("Hawaltlak.app" if MAC else "Hawaltlak")


def slim(inside: Path):
    """Remove the parts of Qt that a plain web window does not use."""
    qt = inside / "PySide6" / "Qt"
    shutil.rmtree(qt / "qml", ignore_errors=True)
    for f in (qt / "translations").glob("*.qm"):
        f.unlink()
    for f in (qt / "resources").glob("*.debug.*"):
        f.unlink()
    libs = {f.name: f for f in [*inside.glob("*.so*"), *(qt / "lib").glob("*.so*")]}
    start = [f for f in inside.rglob("*") if f.is_file() and not f.name.startswith(("libQt6", "libav", "libsw")) and
             (f.suffix == ".so" or ".so." in f.name or f.name in ("QtWebEngineProcess", "tesseract"))]
    needed, todo = set(), start
    while todo:  # follow which library needs which
        out = subprocess.run(["objdump", "-p", str(todo.pop())], capture_output=True, text=True).stdout
        for name in re.findall(r"NEEDED\s+(\S+)", out):
            if name in libs and name not in needed:
                needed.add(name)
                todo.append(libs[name])
    for name, f in libs.items():
        if name.startswith(("libQt6", "libav", "libsw")) and name not in needed:
            f.unlink()


def program(app: Path) -> Path:
    return app / "Contents/MacOS/Hawaltlak" if MAC else app / ("Hawaltlak.exe" if WINDOWS else "Hawaltlak")


def windows(app: Path):
    """A zip to extract anywhere, and a setup file if Inno Setup is installed."""
    shutil.make_archive(str(OUT / f"Hawaltlak-{VERSION}-windows-portable"), "zip", app.parent, app.name)
    places = (Path(r"C:\Program Files (x86)"), Path(r"C:\Program Files"), Path.home() / r"AppData\Local\Programs")
    found = [shutil.which("ISCC"), *(f for p in places for f in sorted(p.glob("Inno Setup */ISCC.exe"), reverse=True))]
    iscc = next((f for f in found if f), None)
    if iscc:
        run(iscc, f"/DVersion={VERSION}", f"/DApp={app}", f"/O{OUT}", HERE / "windows.iss")
    else:
        print("\nInno Setup was not found, so there is only a zip and no setup file. Get it from https://jrsoftware.org/isdl.php")


def mac(app: Path):
    folder = BUILD / "dmg"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    shutil.copytree(app, folder / app.name, symlinks=True)
    (folder / "Applications").symlink_to("/Applications")
    run("hdiutil", "create", "-volname", "Hawaltlak", "-srcfolder", folder, "-ov", "-format", "UDZO", OUT / f"Hawaltlak-{VERSION}-mac-{CPU}.dmg")


DESKTOP = """[Desktop Entry]
Type=Application
Name=Hawaltlak
Name[ar]=حوّلتلك
Comment=Sorts InstaPay transfer screenshots, offline
Comment[ar]=بيرتب صور تحويلات إنستاباي
Exec=/opt/hawaltlak/Hawaltlak
Icon=hawaltlak
Categories=Office;Finance;
Terminal=false
"""


def linux(app: Path):
    shutil.make_archive(str(OUT / f"Hawaltlak-{VERSION}-linux-{CPU}"), "gztar", app.parent, app.name)
    root = BUILD / "deb"
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(app, root / "opt/hawaltlak", symlinks=True)
    for path, text in (("usr/share/applications/hawaltlak.desktop", DESKTOP), ("DEBIAN/control", f"""Package: hawaltlak
Version: {VERSION}
Architecture: {'amd64' if CPU == 'x64' else CPU}
Maintainer: Hawaltlak contributors <noreply@users.noreply.github.com>
Depends: libc6, libnss3, libegl1, libgl1, libxkbcommon0, libxcb-cursor0, libasound2 | libasound2t64
Section: utils
Priority: optional
Description: Sorts InstaPay transfer screenshots, offline
""")):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, "utf-8")
    icon = root / "usr/share/icons/hicolor/512x512/apps/hawaltlak.png"
    icon.parent.mkdir(parents=True)
    shutil.copyfile(HERE / "icon.png", icon)
    (root / "usr/bin").mkdir(parents=True)
    (root / "usr/bin/hawaltlak").symlink_to("/opt/hawaltlak/Hawaltlak")
    run("dpkg-deb", "--root-owner-group", "--build", root, OUT / f"Hawaltlak-{VERSION}-linux-{CPU}.deb")


if __name__ == "__main__":
    app = freeze()
    run(program(app), "--check")  # the finished app must read a picture before it is packed
    arabic = BUILD / "حوّلتلك"  # many people install it in a folder with an Arabic name
    shutil.rmtree(arabic, ignore_errors=True)
    shutil.copytree(app, arabic / app.name, symlinks=True)
    print("> the same check in a folder with an Arabic name", flush=True)
    subprocess.run([str(program(arabic / app.name)), "--check"], check=True)
    shutil.rmtree(arabic, ignore_errors=True)
    if not MAC:
        shutil.copyfile(ROOT / "THIRD-PARTY.md", app / "THIRD-PARTY.md")
        for f in ROOT.glob("LICENSE*"):
            shutil.copyfile(f, app / f.name)
    OUT.mkdir(exist_ok=True)
    for f in OUT.glob("Hawaltlak-*"):  # so old versions are never uploaded by mistake
        if f.is_file():
            f.unlink()
    (windows if WINDOWS else mac if MAC else linux)(app)
    print("\nReady in", OUT, *(f"\n  {f.name}  {f.stat().st_size / 1e6:.0f} MB" for f in sorted(OUT.iterdir()) if f.is_file()))
