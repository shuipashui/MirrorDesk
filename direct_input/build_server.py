"""Rebuild the scrcpy 4.1 IME server or HID variants (--touch, --web <scrcpy-3.3.3>)."""
from pathlib import Path
import shutil
import sys
import tempfile
import subprocess

target = Path(__file__).resolve().parents[1] / "tools/scrcpy/scrcpy-win64-v4.1/scrcpy-server-ime"
web = "--web" in sys.argv[2:]
touch = web or "--touch" in sys.argv[2:]
if touch:
    target = target.with_name("scrcpy-server-touch")
if web:
    target = Path(__file__).resolve().parents[1] / "web/src/assets/scrcpy-server-touch-v3.3.3.jar"
work = Path(sys.argv[1]).resolve()
jdk = next(work.glob("jdk-21*/bin"))
tools = work / "sdk-tools/android-16"
platform = work / "sdk-platform/android-36"
android = platform / "android.jar"
upstream = Path(sys.argv[sys.argv.index("--web") + 1]).resolve() if web else work / "scrcpy-4.1"
source = upstream / "server/src/main"
with tempfile.TemporaryDirectory(dir=work) as tmp:
    build = Path(tmp)
    src, classes = build / "src", build / "classes"
    shutil.copytree(source / "java", src)
    classes.mkdir()
    package = src / "com/genymobile/scrcpy"
    controller = package / "control/Controller.java"
    initial = controller.read_text(encoding="utf-8")
    if touch:
        touch_source = Path(__file__).with_name("MirrorTouch.java").read_text(encoding="utf-8")
        if web:
            touch_source = touch_source.replace("scrcpy.display.", "scrcpy.device.").replace("scrcpy.model.", "scrcpy.device.")
        (package / "control/MirrorTouch.java").write_text(touch_source, encoding="utf-8")
        def patch(before, after):
            global initial
            if initial.count(before) != 1:
                raise ValueError("Unexpected scrcpy control source: " + before)
            initial = initial.replace(before, after)

        patch("private UhidManager uhidManager;", """private UhidManager uhidManager;
    // Modified by MirrorDesk. Only the dedicated physical-display server uses HID touch.
    private MirrorTouch mirrorTouch;""")
        if web:
            patch("switch (msg.getType()) {", "int type = msg.getType();\n        switch (type) {")
        patch("// on start, power on the device", """if (camera || displayId != 0) throw new IOException("HID touch requires display 0");
        mirrorTouch = new MirrorTouch(getUhidManager());
        // on start, power on the device""".replace("camera || ", "" if web else "camera || "))
        patch("Device.pressReleaseKeycode(KeyEvent.KEYCODE_POWER, displayId, Device.INJECT_MODE_ASYNC);",
              """SystemClock.sleep(300);
            if (!Device.isScreenOn(0)) {
                mirrorTouch.key(KeyEvent.KEYCODE_POWER, KeyEvent.ACTION_DOWN);
                mirrorTouch.key(KeyEvent.KEYCODE_POWER, KeyEvent.ACTION_UP);
            }""")
        patch("int type = msg.getType();", """int type = msg.getType();
        if (type == ControlMessage.TYPE_INJECT_TOUCH_EVENT || type == ControlMessage.TYPE_INJECT_SCROLL_EVENT) {
            Pair<Point, Integer> pair = getEventPointAndDisplayId(msg.getPosition());
            Point point = pair == null ? null : pair.first;
            if (type == ControlMessage.TYPE_INJECT_TOUCH_EVENT) {
                mirrorTouch.touch(msg.getAction(), msg.getPointerId(), point);
            } else {
                mirrorTouch.scroll(point, msg.getHScroll(), msg.getVScroll());
            }
            return true;
        }
        if (type == ControlMessage.TYPE_INJECT_KEYCODE && mirrorTouch.key(msg.getKeycode(), msg.getAction())) {
            return true;
        }
        if (type == ControlMessage.TYPE_BACK_OR_SCREEN_ON) {
            mirrorTouch.key(KeyEvent.KEYCODE_BACK, msg.getAction());
            return true;
        }""")
    old = "pressReleaseKeycode(KeyEvent.KEYCODE_PASTE, Device.INJECT_MODE_ASYNC);"
    if initial.count(old) != 1:
        raise ValueError("Expected scrcpy Controller.java")
    start = "private boolean setClipboard(String text, boolean paste, long sequence) {"
    assert initial.count(start) == 1
    initial = initial.replace(start, """// MirrorDesk: some editors read the clipboard on a later UI tick.
    private long nextClipboardWrite;

    private boolean setClipboard(String text, boolean paste, long sequence) {
        long remaining = nextClipboardWrite - SystemClock.uptimeMillis();
        if (remaining > 0) {
            SystemClock.sleep(remaining);
        }""")
    paste = "mirrorTouch.paste();" if touch else "pressReleaseKeycode(KeyEvent.KEYCODE_PASTE, Device.INJECT_MODE_WAIT_FOR_FINISH);"
    controller.write_text(initial.replace(old,
        "// MirrorDesk: finish this paste before the next commit overwrites the clipboard.\n"
        f"            {paste}\n"
        "            nextClipboardWrite = SystemClock.uptimeMillis() + 90;"),
        encoding="utf-8")
    (package / "BuildConfig.java").write_text('''package com.genymobile.scrcpy;
public final class BuildConfig {
    public static final boolean DEBUG = false;
    public static final String VERSION_NAME = "4.1";
}
'''.replace('4.1', '3.3.3' if web else '4.1'))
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
