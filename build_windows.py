"""Build a self-contained Windows x64 archive, without local user settings."""
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import zipfile


ROOT = Path(__file__).resolve().parent
TOOLS = Path("tools/scrcpy/scrcpy-win64-v4.1")
NAME = "MirrorDesk"


def trim_runtime(package):
    # Video decoding uses scrcpy's libavcodec. OpenCV only handles still frames
    # and QR codes, so its separate VideoCapture/VideoWriter backend is unused.
    root = package / "_internal"
    for dll in (root / "cv2").glob("opencv_videoio_ffmpeg*.dll"):
        dll.unlink()
    for cache in root.rglob("*.pyc"):
        if "__pycache__" in cache.parts and cache.parent.parent.joinpath(cache.name.split(".")[0]+".py").is_file():
            cache.unlink()


def archive_package(package, output):
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(package.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(package.parent))


def build():
    import cv2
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
        trim_runtime(package)
        archive = stage / "MirrorDesk-win64.zip"
        archive_package(package, archive)
        target = output / archive.name
        archive.replace(target)
        print(target)


if __name__ == "__main__":
    build()
