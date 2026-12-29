"""Small Windows integration layer. No resident process or third-party tray library."""
import ctypes as ct
from ctypes import wintypes as wt
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import re
import sys
import threading
import traceback
import tkinter as tk
from tkinter import messagebox, filedialog

VERSION = "0.4.0"
RELEASES = "https://github.com/shuipashui/MirrorDesk/releases/latest"
LOG = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "MirrorDesk" / "exceptions.log"


def record_exception(kind, error, tb):
    # No exception message, locals or absolute paths: they may contain user content.
    lines = [f"{datetime.now():%Y-%m-%d %H:%M:%S} {kind.__name__}"]
    for f in traceback.extract_tb(tb, limit=-16):
        lines.append(f"  {Path(f.filename).name}:{f.lineno} {f.name}")
    try:
        LOG.parent.mkdir(exist_ok=True, parents=True)
        if LOG.exists() and LOG.stat().st_size > 256*1024:
            LOG.replace(LOG.with_suffix(".previous"))
        with LOG.open("a", encoding="utf8") as stream:
            stream.write("\n".join(lines)+"\n")
    except OSError:
        pass


def install_logging():
    sys.excepthook = record_exception
    threading.excepthook = lambda args: record_exception(args.exc_type, args.exc_value, args.exc_traceback)
    try:
        import faulthandler
        LOG.parent.mkdir(exist_ok=True, parents=True)
        dump = LOG.with_name("crash.log")
        if dump.exists() and dump.stat().st_size > 512*1024:
            dump.replace(dump.with_suffix(".previous"))
        global crash_stream
        crash_stream = dump.open("ab")
        faulthandler.enable(crash_stream)
    except (OSError, RuntimeError):
        pass


def version_number(text):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text)
    if not m:
        raise ValueError("版本号格式异常")
    return tuple(map(int, m.groups()))


def latest():
    from urllib.request import Request, urlopen
    url = "https://api.github.com/repos/shuipashui/MirrorDesk/releases/latest"
    headers = {"User-Agent": "MirrorDesk/"+VERSION}
    try:
        with urlopen(Request(url, headers=headers), timeout=7) as r:
            tag = json.loads(r.read(524288))["tag_name"]
    except (OSError, ValueError, KeyError):
        # Public GitHub API access can be rate-limited on shared networks.
        with urlopen(Request(RELEASES, method="HEAD", headers=headers), timeout=7) as r:
            prefix = RELEASES.removesuffix("latest")+"tag/"
            if not r.url.startswith(prefix):
                raise ValueError("未找到正式发布版本")
            tag = r.url[len(prefix):]
    return tag, version_number(tag) > version_number(VERSION)


class Instance:
    """The second launch signals the original Tk event loop, then exits."""
    def __init__(self, name=r"Local\MirrorDesk.RaiseMain.v1"):
        self.handle = None
        self.primary = True
        if os.name != "nt":
            return
        kernel = self.kernel = ct.WinDLL("kernel32", use_last_error=True)
        kernel.CreateEventW.argtypes = (ct.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR)
        kernel.CreateEventW.restype = wt.HANDLE
        kernel.SetEvent.argtypes = kernel.CloseHandle.argtypes = (wt.HANDLE,)
        kernel.WaitForSingleObject.argtypes = (wt.HANDLE, wt.DWORD)
        self.handle = kernel.CreateEventW(None, False, False, name)
        if self.handle and ct.get_last_error() == 183:
            self.primary = False
            kernel.SetEvent(self.handle)
            self.close()

    def requested(self):
        return bool(self.handle and self.kernel.WaitForSingleObject(self.handle, 0) == 0)

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


class IconData(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("window", wt.HWND), ("uid", wt.UINT), ("flags", wt.UINT),
                ("message", wt.UINT), ("icon", wt.HICON), ("tip", wt.WCHAR*128),
                ("state", wt.DWORD), ("mask", wt.DWORD), ("info", wt.WCHAR*256),
                ("version", wt.UINT), ("title", wt.WCHAR*64), ("info_flags", wt.DWORD),
                ("guid", ct.c_byte*16), ("balloon", wt.HICON)]


class Tray:
    def __init__(self, app):
        self.app, self.visible = app, False
        u = self.user = ct.WinDLL("user32", use_last_error=True)
        self.notify = ct.WinDLL("shell32").Shell_NotifyIconW
        self.notify.argtypes = (wt.DWORD, ct.POINTER(IconData))
        u.CreateWindowExW.restype = wt.HWND
        u.CreateWindowExW.argtypes = (wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ct.c_int, ct.c_int,
                                      ct.c_int, ct.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, ct.c_void_p)
        u.SetWindowLongPtrW.restype = ct.c_void_p
        u.SetWindowLongPtrW.argtypes = (wt.HWND, ct.c_int, ct.c_void_p)
        proc = ct.WINFUNCTYPE(ct.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        u.CallWindowProcW.restype = ct.c_ssize_t
        u.CallWindowProcW.argtypes = (ct.c_void_p, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        u.DestroyWindow.argtypes = u.SetForegroundWindow.argtypes = (wt.HWND,)
        u.LoadIconW.argtypes = (wt.HINSTANCE, ct.c_void_p)
        u.LoadIconW.restype = wt.HICON
        self.created = u.RegisterWindowMessageW("TaskbarCreated")
        self.callback = proc(self.dispatch)
        hwnd = u.CreateWindowExW(0,"STATIC","MirrorDeskTray",0,0,0,0,0,None,None,None,None)
        if not hwnd:
            raise ct.WinError(ct.get_last_error())
        self.original = u.SetWindowLongPtrW(hwnd, -4, self.callback)
        if not self.original:
            u.DestroyWindow(hwnd)
            raise ct.WinError(ct.get_last_error())
        self.data = IconData(ct.sizeof(IconData), hwnd, 1, 7, 0x8021, u.LoadIconW(None, 32512), "MirrorDesk")

    def dispatch(self, hwnd, msg, w, l):
        if msg == 0x8021:
            if l == 0x202:
                self.app.events.put(("tray", "restore"))
            elif l == 0x205:
                self.user.SetForegroundWindow(hwnd)
                self.app.events.put(("tray", "menu"))
            return 0
        if msg == self.created and self.visible:
            self.visible = False
            if not self.show():
                self.app.events.put(("tray", "restore"))
        return self.user.CallWindowProcW(self.original, hwnd, msg, w, l)

    def show(self):
        if not self.visible:
            self.visible = bool(self.notify(0, ct.byref(self.data)))
        return self.visible

    def remove(self):
        if self.visible:
            self.notify(2, ct.byref(self.data))
            self.visible = False

    def close(self):
        self.remove()
        if self.data.window:
            self.user.SetWindowLongPtrW(self.data.window, -4, self.original)
            self.user.DestroyWindow(self.data.window)
            self.data.window = None


class DesktopShell:
    version = VERSION
    instance = None
    updating = False

    def report_callback_exception(self, kind, error, tb):
        record_exception(kind, error, tb)
        self.log("界面异常 · " + kind.__name__ + "，可从设置导出诊断信息")

    def minimize_event(self, event):
        if event.widget is self and self.minimize_tray.get() and not self.closing and os.name == "nt":
            self.after_idle(self.hide_in_tray)

    def hide_in_tray(self):
        if self.closing or self.state() != "iconic":
            return
        try:
            if not self.tray:
                self.tray = Tray(self)
            if self.tray.show():
                self.withdraw()
        except OSError as exc:
            self.log("无法创建托盘图标 " + str(exc))

    def restore_main(self):
        if self.tray:
            self.tray.remove()
        self.deiconify()
        self.lift()
        self.focus_force()

    def tray_menu(self):
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="打开 MirrorDesk", command=self.restore_main)
        menu.add_separator()
        for device in self.devices:
            if device.state != "device":
                continue
            serial = device.serial
            active = self.running(self.processes, serial)
            def toggle(key=serial, stop=active):
                if not stop:
                    self.start_serial(key)
                elif self.tree.exists(key) and self.running(self.processes, key):
                    self.tree.selection_set(key)
                    self.update_selection()
                    self.stop_mirror()
            menu.add_command(label=("停止 · " if active else "投屏 · ") + self.device_name(device), command=toggle)
        if self.retries:
            menu.add_command(label="取消自动重连", command=self.cancel_retries)
        menu.add_command(label="停止全部投屏", command=self.stop_all_sessions)
        menu.add_separator()
        def quit_app():
            self.restore_main()
            self.on_close()
        menu.add_command(label="退出 MirrorDesk", command=quit_app)
        try:
            menu.tk_popup(*self.winfo_pointerxy())
        finally:
            menu.grab_release()
            self.after_idle(menu.destroy)

    def check_version(self):
        if self.updating:
            return
        self.updating = True
        def done(tag, newer):
            self.updating = False
            parent = self.dialogs.get("设置", self)
            if not tag:
                notice = "未能查询 GitHub，可手动打开发布页。"
            elif newer:
                notice = f"发现新版本 {tag}，当前版本 {VERSION}。"
            else:
                messagebox.showinfo("检查更新", f"当前 {VERSION} · GitHub {tag}\n暂时没有更新。", parent=parent)
                return
            if messagebox.askyesno("检查更新", notice+"\n打开 GitHub 发布页？", parent=parent):
                import webbrowser
                webbrowser.open(RELEASES)
        def work():
            try:
                result = latest()
            except Exception as exc:
                self.log("检查更新失败 · " + type(exc).__name__)
                result = None, False
            if not self.closing:
                self.after(0, done, *result)
        threading.Thread(target=work, daemon=True).start()

    def export_diagnostics(self):
        name = filedialog.asksaveasfilename(parent=self.dialogs.get("设置", self),
            initialfile=datetime.now().strftime("MirrorDesk-%Y%m%d-%H%M%S.zip"),
            defaultextension=".zip", filetypes=[("诊断包", "*.zip")])
        if not name:
            return
        import zipfile
        try:
            data = dict(version=VERSION, system=platform.platform(), adb_ready=self.adb_ok,
                        devices=[dict(state=d.state, transport=d.transport, session=self.session_label(d.serial),
                                      mouse=self.device_mouse(d.serial)) for d in self.devices],
                        quality=self.preset.get(), keyboard=self.keyboard_mode.get(), retry_count=len(self.retries))
            with zipfile.ZipFile(name, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("overview.json", json.dumps(data, ensure_ascii=False, indent=2))
                if LOG.exists():
                    archive.writestr("exceptions.log", LOG.read_text(encoding="utf8", errors="replace")[-65536:])
                crash = LOG.with_name("crash.log")
                if crash.exists():
                    raw = crash.read_text(encoding="utf8", errors="replace")[-65536:]
                    archive.writestr("crash.log", re.sub(r'File "[^"\n]*[\\/]', 'File "', raw))
            messagebox.showinfo("导出诊断", "诊断包已保存到本机。", parent=self.dialogs.get("设置",self))
        except OSError as exc:
            messagebox.showerror("导出诊断", str(exc), parent=self.dialogs.get("设置",self))
