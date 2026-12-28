"""Rebuild the optional scrcpy 4.1 server with ordered clipboard pastes."""
from pathlib import Path
import shutil
import sys
import tempfile
import subprocess

target = Path(__file__).resolve().parents[1] / "tools/scrcpy/scrcpy-win64-v4.1/scrcpy-server-ime"
work = Path(sys.argv[1]).resolve()
jdk = next(work.glob("jdk-21*/bin"))
tools = work / "sdk-tools/android-16"
platform = work / "sdk-platform/android-36"
android = platform / "android.jar"
source = work / "scrcpy-4.1/server/src/main"
with tempfile.TemporaryDirectory(dir=work) as tmp:
    build = Path(tmp)
    src, classes = build / "src", build / "classes"
    shutil.copytree(source / "java", src)
    classes.mkdir()
    package = src / "com/genymobile/scrcpy"
    controller = package / "control/Controller.java"
    initial = controller.read_text(encoding="utf-8")
    old = "pressReleaseKeycode(KeyEvent.KEYCODE_PASTE, Device.INJECT_MODE_ASYNC);"
    if initial.count(old) != 1:
        raise ValueError("Expected scrcpy 4.1 Controller.java")
    start = "private boolean setClipboard(String text, boolean paste, long sequence) {"
    assert initial.count(start) == 1
    initial = initial.replace(start, """// MirrorDesk: some editors read the clipboard on a later UI tick.
    private long nextClipboardWrite;

    private boolean setClipboard(String text, boolean paste, long sequence) {
        long remaining = nextClipboardWrite - SystemClock.uptimeMillis();
        if (remaining > 0) {
            SystemClock.sleep(remaining);
        }""")
    controller.write_text(initial.replace(old,
        "// MirrorDesk: finish this paste before the next commit overwrites the clipboard.\n"
        "            pressReleaseKeycode(KeyEvent.KEYCODE_PASTE, Device.INJECT_MODE_WAIT_FOR_FINISH);\n"
        "            nextClipboardWrite = SystemClock.uptimeMillis() + 90;"),
        encoding="utf-8")
    (package / "BuildConfig.java").write_text('''package com.genymobile.scrcpy;
public final class BuildConfig {
    public static final boolean DEBUG = false;
    public static final String VERSION_NAME = "4.1";
}
''')
    for name in ("android/content/IOnPrimaryClipChangedListener.aidl", "android/view/IDisplayWindowListener.aidl"):
        extra = ["-p", platform / "framework.aidl"] if "view/" in name else []
        subprocess.run([tools / "aidl.exe", "-o", src, "-I", source / "aidl", *extra, source / "aidl" / name],
                       cwd=source / "aidl", check=True)
    inputs = [str(p.relative_to(src)).replace("\\", "/") for p in src.rglob("*.java")]
    (src / "files.txt").write_text("\n".join(inputs))
    subprocess.run([jdk / "javac.exe", "-encoding", "UTF-8", "-bootclasspath", android,
                    "-cp", tools / "core-lambda-stubs.jar", "-d", classes,
                    "-source", "8", "-target", "8", "@files.txt"], cwd=src, check=True)
    subprocess.run([jdk / "jar.exe", "cf", build / "classes.jar", "-C", classes, "."], check=True)
    subprocess.run([jdk / "java.exe", "-cp", tools / "lib/d8.jar", "com.android.tools.r8.D8",
                    "--lib", android, "--min-api", "21", "--output", build / "server.zip",
                    build / "classes.jar"], check=True)
    shutil.copy2(build / "server.zip", target)
    print("Built", target.name, target.stat().st_size)
