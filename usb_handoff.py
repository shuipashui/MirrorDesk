"""Release the local ADB server without depending on the current directory or PATH."""
import os
from pathlib import Path
import socket
import subprocess
import time
from tkinter import messagebox
import webbrowser

WEB_URL = "https://shuipashui.github.io/MirrorDesk/"
WARNING = ("停止本机 ADB 会断开所有手机的 USB 和无线调试连接，"
           "也会影响其他投屏软件和开发工具。请先保存工作。")


def bundled_adb():
    return Path(__file__).resolve().parent / "tools" / "scrcpy" / "scrcpy-win64-v4.1" / "adb.exe"


def listening():
    endpoint = ("127.0.0.1", 5037)
    # Windows may spend seconds rejecting a TCP connection to a free port.
    # A short-lived bind (without listening) also works on an offline machine.
    try:
        with socket.socket() as probe:
            probe.bind(endpoint)
        return False
    except OSError:
        try:
            with socket.create_connection(endpoint, timeout=2.5):
                return True
        except ConnectionRefusedError:
            return False


def release_server():
    # A portable copy must never use a custom remote server from the user's environment.
    adb = bundled_adb()
    if not adb.is_file():
        raise FileNotFoundError("缺少随附的 adb.exe，请完整解压便携包。")
    if not listening():
        return
    env = os.environ.copy()
    for key in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS", "ANDROID_ADB_SERVER_PORT"):
        env.pop(key, None)
    result = subprocess.run([str(adb), "-H", "127.0.0.1", "-P", "5037", "kill-server"],
                            cwd=adb.parent, env=env, capture_output=True, timeout=7,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode and listening():
        raise RuntimeError("无法停止本机 ADB，请检查其他投屏或调试软件。")
    # Watch for an IDE or phone manager immediately starting another ADB instance.
    time.sleep(.45)
    if listening():
        time.sleep(.65)
        if listening():
            raise RuntimeError("ADB 仍在运行。请退出自动连接手机的软件，再双击「释放 USB.cmd」。")


def confirm_switch(app):
    if app.recordings or app.record_wait or app.pending_saves or app.screenshot_jobs or "file_transfer" in app.busy:
        messagebox.showinfo("切换到网页版", "请先完成录制、文件传输和保存，或取消等待录制。", parent=app)
        return
    if not messagebox.askokcancel("切换到网页版",
            "将退出桌面版，结束投屏和分享，再用默认浏览器打开网页版。\n\n" + WARNING,
            parent=app, default="cancel"):
        return
    children = (*app.processes.values(), *app.app_windows.values(), *app.audio_processes.values())
    app.on_close()
    if app.closing:
        app.switch_children = children


def run(children=None):
    # None is the standalone utility. An empty tuple still means open the web app.
    if children is None and not messagebox.askokcancel("释放 USB 给网页版", WARNING+"\n\n确认停止本机 ADB？",
                                                      default="cancel"):
        return True
    try:
        end = time.monotonic()+4
        for proc in children or ():
            if proc.poll() is None:
                proc.wait(timeout=max(.1, end-time.monotonic()))
        release_server()
    except subprocess.TimeoutExpired:
        messagebox.showerror("释放 USB", "投屏或 ADB 未及时退出，请稍后重试「释放 USB.cmd」。")
        return False
    except (OSError, RuntimeError) as exc:
        messagebox.showerror("释放 USB", str(exc))
        return False
    if children is None:
        messagebox.showinfo("释放 USB", "本机 ADB 已停止。请回到网页版点「重试连接」，暂时不要重开桌面版。")
    else:
        try:
            if webbrowser.open(WEB_URL, new=2):
                return True
        except (OSError, webbrowser.Error):
            pass
        messagebox.showinfo("切换到网页版", "本机 ADB 已停止，请用 Chrome 或 Edge 打开\n"+WEB_URL)
    return True
