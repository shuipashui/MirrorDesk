"""Build a self-contained Windows x64 archive, without local user settings."""
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2


ROOT = Path(__file__).resolve().parent
TOOLS = Path("tools/scrcpy/scrcpy-win64-v4.1")
NAME = "MirrorDesk"


def build():
    if sys.platform != "win32" or platform.machine() != "AMD64" or sys.maxsize < 2**32:
        raise SystemExit("Build with 64-bit Python on Windows x64.")
    for name in ("adb.exe", "scrcpy.exe", "scrcpy-direct.exe", "scrcpy-server", "scrcpy-server-ime"):
        if not (ROOT / TOOLS / name).is_file():
            raise SystemExit(f"Missing {TOOLS / name}")
    subprocess.run([sys.executable, "-c", "import cv2, tkinter, tkinterweb"], check=True)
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
        ]
        subprocess.run([*args, str(ROOT / "app.py")], check=True, cwd=ROOT, env=env)
        package = stage / "release" / NAME
        # Preserve scrcpy's relative paths. Avoid duplicating its DLLs in the
        # Python library directory, where they can interfere with other imports.
        shutil.copytree(ROOT / TOOLS, package / "_internal" / TOOLS)
        for license_file in Path(cv2.__file__).parent.glob("LICENSE*.txt"):
            shutil.copy2(license_file, package / "_internal" / "cv2")
        for filename in ("LICENSE.txt", "LICENSE_PYTHON.txt"):
            license_file = Path(sys.base_prefix) / filename
            if license_file.is_file():
                shutil.copyfile(license_file, package / "_internal" / "LICENSE_PYTHON.txt")
                break
        shutil.copyfile(ROOT / "portable.txt", package / "使用说明.txt")
        archive = shutil.make_archive(str(stage / "MirrorDesk-win64"), "zip", package.parent, NAME)
        target = output / "MirrorDesk-win64.zip"
        Path(archive).replace(target)
        print(target)


if __name__ == "__main__":
    build()
