"""Build a self-contained Windows x64 archive, without local user settings."""
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from importlib.metadata import distribution
from pathlib import Path

import zipfile


ROOT = Path(__file__).resolve().parent
TOOLS = Path("tools/scrcpy/scrcpy-win64-v4.1")
NAME = "MirrorDesk"


def trim_runtime(package):
    root = package / "_internal"
    for cache in root.rglob("*.pyc"):
        if "__pycache__" in cache.parts and cache.parent.parent.joinpath(cache.name.split(".")[0]+".py").is_file():
            cache.unlink()
    # A developer's environment may contain optional scientific dependencies.
    for pattern in ("numpy*", "cv2*", "*openblas*", "_avif*.pyd"):
        if any(root.rglob(pattern)):
            raise RuntimeError(f"Unexpected runtime dependency: {pattern}")


def copy_licenses(package):
    for name in ("Pillow", "zxing-cpp"):
        dist = distribution(name)
        for path in dist.files or ():
            if "license" in path.name.lower() or "notice" in path.name.lower():
                target = package / "_internal" / "licenses" / name / path.name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dist.locate_file(path), target)


def archive_package(package, output):
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(package.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(package.parent))


def portable_commands(package):
    # Keep batch content ASCII. %~dp0 resolves spaces and non-ASCII folders after moving the ZIP.
    release = ('@echo off\nsetlocal DisableDelayedExpansion\n'
               'start "" "%~dp0MirrorDesk.exe" --release-usb\n')
    terminal = ('@echo off\nsetlocal DisableDelayedExpansion\n'
                f'set "MD_TOOLS=%~dp0_internal\\{TOOLS}"\n'
                'if not exist "%MD_TOOLS%\\adb.exe" (echo Missing bundled adb.exe & pause & exit /b 1)\n'
                'pushd "%MD_TOOLS%" || exit /b 1\n'
                'set "PATH=%MD_TOOLS%;%PATH%"\n'
                'echo MirrorDesk ADB  -  Type exit to close.\n'
                '"%SystemRoot%\\System32\\cmd.exe" /D /K adb.exe version\n'
                'popd\n')
    for name, script in (("释放 USB.cmd", release), ("ADB 终端.cmd", terminal)):
        (package / name).write_text(script, encoding="ascii", newline="\r\n")


def build():
    if sys.platform != "win32" or platform.machine() != "AMD64" or sys.maxsize < 2**32:
        raise SystemExit("Build with 64-bit Python on Windows x64.")
    for name in ("adb.exe", "scrcpy.exe", "scrcpy-direct.exe", "scrcpy-server", "scrcpy-server-ime", "scrcpy-server-touch"):
        if not (ROOT / TOOLS / name).is_file():
            raise SystemExit(f"Missing {TOOLS / name}")
    subprocess.run([sys.executable, "-c", "import tkinter, tkinterweb, zxingcpp; from PIL import Image"], check=True)
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    env = os.environ.copy()
    # Conda puts Tcl/Tk and its dependencies outside the virtual environment.
    dlls = Path(sys.base_prefix) / "Library/bin"
    if dlls.is_dir():
        env["PATH"] = str(dlls) + os.pathsep + env["PATH"]
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        stage = Path(tmp)
        args = [
            sys.executable, "-m", "PyInstaller", "--name", NAME,
            "--onedir", "--windowed", "--noupx", "--log-level", "WARN",
            "--workpath", str(stage / "build"), "--specpath", tmp,
            "--distpath", str(stage / "release"),
            "--collect-all", "tkinterweb", "--collect-all", "tkinterweb_tkhtml",
            # The editor draws geometry, and Tk renders text. Only PNG, PPM,
            # BMP and JPEG codecs are needed for screenshots and QR imports.
            "--exclude-module", "numpy", "--exclude-module", "cv2",
            "--exclude-module", "PIL._avif", "--exclude-module", "PIL._webp",
            "--exclude-module", "PIL._imagingft", "--exclude-module", "PIL._imagingcms",
        ]
        subprocess.run([*args, str(ROOT / "app.py")], check=True, cwd=ROOT, env=env)
        package = stage / "release" / NAME
        # Preserve scrcpy's relative paths. Avoid duplicating its DLLs in the
        # Python library directory, where they can interfere with other imports.
        shutil.copytree(ROOT / TOOLS, package / "_internal" / TOOLS)
        shutil.copytree(ROOT / "tools/share", package / "_internal/tools/share")
        copy_licenses(package)
        for filename in ("LICENSE.txt", "LICENSE_PYTHON.txt"):
            license_file = Path(sys.base_prefix) / filename
            if license_file.is_file():
                shutil.copyfile(license_file, package / "_internal" / "LICENSE_PYTHON.txt")
                break
        shutil.copyfile(ROOT / "portable.txt", package / "使用说明.txt")
        portable_commands(package)
        trim_runtime(package)
        subprocess.run([str(package / (NAME + ".exe")), "--check-runtime"],
                       cwd=package, check=True, timeout=30)
        archive = stage / "MirrorDesk-win64.zip"
        archive_package(package, archive)
        target = output / archive.name
        archive.replace(target)
        size = sum(f.stat().st_size for f in package.rglob("*") if f.is_file())
        print(f"{target} ({target.stat().st_size/2**20:.2f} MiB, extracted {size/2**20:.2f} MiB)")


if __name__ == "__main__":
    build()
