import json
import tempfile
import shlex
import os
import queue
import uuid
import re
import signal
import shutil
import socket
import ipaddress
import posixpath
import subprocess
import threading
import time
from datetime import datetime
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk, simpledialog

from mirrordesk.session_options import SessionOptions
from mirrordesk.desktop import PRESETS, Desktop, Switch, FONT, BLUE, AUDIO_MODES
from mirrordesk import region_picker
from mirrordesk import shell_tools
from mirrordesk import file_ops
from mirrordesk import usb_handoff
from mirrordesk import desktop_share
from mirrordesk import mirror_window
from mirrordesk import app_projection
from mirrordesk import wireless_qr
from mirrordesk import shot_editor
from mirrordesk.device_watch import DeviceWatch, read_status, local_devices, wait_panel_gesture
from mirrordesk.projection_keys import ProjectionKeys, SHORTCUTS, shortcut_code, shortcut_sequence
from mirrordesk.paths import TOOLS_ROOT

APP_NAME = "MirrorDesk"
CONFIG_PATH = Path.home() / ".mirrordesk.json"
DISPLAY_QUERY = ("wm size; dumpsys display | grep -m1 'mCurrentOrientation=' || "
                 "dumpsys input | grep -m1 SurfaceOrientation")
PHONE_ACTIONS = {
    "通知栏": ("cmd", "statusbar", "expand-notifications"),
    "快捷设置": ("cmd", "statusbar", "expand-settings"),
    "收起面板": ("cmd", "statusbar", "collapse"),
    "手机设置": ("am", "start", "-a", "android.settings.SETTINGS"),
    "上一首": ("cmd", "media_session", "dispatch", "previous"),
    "播放/暂停": ("cmd", "media_session", "dispatch", "play-pause"),
    "播放": ("cmd", "media_session", "dispatch", "play"),
    "暂停": ("cmd", "media_session", "dispatch", "pause"),
    "下一首": ("cmd", "media_session", "dispatch", "next"),
}

# Filter on the phone. Do not send track titles, position or artwork to the log.
MEDIA_QUERY = (
    "dumpsys media_session | sed -n "
    "-e '/Media button session is /p' -e '/Sessions Stack/p' -e '/(userId=/p' "
    "-e '/^[[:space:]]*active=/p' -e '/^[[:space:]]*state=null/p' "
    r"-e 's/^[[:space:]]*state=PlaybackState *{state=\([^,}]*\).*/state=\1/p'"
)


def media_playing(output):
    """Resolve the Android media-key recipient, with an active-session fallback."""
    target = header = ""
    active = True
    states = []
    for line in map(str.strip, output.splitlines()):
        if line.startswith("Media button session is "):
            target = line.removeprefix("Media button session is ").strip()
        elif line.startswith("Sessions Stack"):
            header, active = "", True
        elif "(userId=" in line:
            header, active = line, True
        elif line.startswith("active="):
            active = line == "active=true"
        elif line.startswith("state="):
            # Older Android versions print 3, newer versions print PLAYING(3).
            match = re.search(r"\d+", line)
            if not active or not match:
                continue
            playing = int(match[0]) in (3, 4, 5, 6, 8, 9, 10, 11)
            if target and header.endswith(target):
                return playing
            states.append(playing)
    return any(states) if states else None


# ADB's serial alone does not tell us how a connection was discovered.  Keep
# the transport (USB/Wi-Fi) and the user-visible source separate so a device
# discovered through pairing or mDNS remains identifiable after refreshes.
CONNECTION_USB = "USB"
CONNECTION_TCPIP = "Wi-Fi TCP/IP"
CONNECTION_PAIRING = "Android 11+ 无线调试"
CONNECTION_MDNS = "mDNS"
CONNECTION_USB_TCPIP = "USB 切换 TCP/IP"


@dataclass
class Device:
    serial: str
    state: str
    model: str = ""
    transport: str = "USB"
    connection: str = "USB"

    @property
    def label(self):
        name = self.model or "Android device"
        return f"{name}  ·  {self.serial}"

    @property
    def host(self):
        return self.serial.rsplit(":", 1)[0] if self.transport == "Wi-Fi" else ""


@dataclass
class WirelessTestResult:
    address: str
    phone_ip: str
    port_open: bool
    adb_connected: bool
    adb_output: str = ""


@dataclass
class RecordingSettings:
    path: str
    format: str
    duration: int
    include_audio: bool


class CommandRunner:
    def __init__(self, log):
        self.log = log

    def run(self, command, timeout=12):
        try:
            result = subprocess.run(command, capture_output=True, text=False,
                                    timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            output = "\n".join(value for value in (decode_output(result.stdout), decode_output(result.stderr)) if value).strip("\r\n")
            if output:
                self.log(output)
            return result.returncode, output
        except FileNotFoundError:
            self.log(f"找不到工具: {command[0]}")
            return 127, ""
        except OSError as exc:
            self.log(f"无法启动工具 {command[0]}：{exc}")
            return 126, str(exc)
        except subprocess.TimeoutExpired:
            self.log(f"命令超时: {command[0]}")
            return 124, ""


class ToolTip:
    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.window = None
        widget.bind("<Enter>", self.show, add=True)
        widget.bind("<Leave>", self.hide, add=True)

    def show(self, _event=None):
        if self.window or not self.text:
            return
        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.window = tk.Toplevel(self.widget)
        self.window.wm_overrideredirect(True)
        label = tk.Label(self.window, text=self.text, justify="left", bg="#17212b", fg="#ffffff",
                         padx=8, pady=5, font=("Segoe UI", 9), wraplength=280)
        label.pack()
        tip = self.window
        tip.update_idletasks()
        if self.window is not tip or not tip.winfo_exists():
            return
        screen_width = self.widget.winfo_screenwidth()
        screen_height = self.widget.winfo_screenheight()
        x = min(x, max(0, screen_width - self.window.winfo_reqwidth() - 8))
        y = min(y, max(0, screen_height - self.window.winfo_reqheight() - 8))
        self.window.wm_geometry(f"+{x}+{y}")

    def hide(self, _event=None):
        if self.window:
            self.window.destroy()
            self.window = None


def decode_output(value):
    if not value:
        return ""
    try:
        decoded = value.decode("utf-8")
        if "\ufffd" not in decoded:
            return decoded
    except UnicodeDecodeError:
        pass
    return value.decode("mbcs", errors="replace")


def auto_profile(width, height, wireless):
    # Long edge is an encoder limit. Preserve extra source pixels for downscaling.
    edge = max(width, height)
    limit = 1440 if edge < 1500 else 1600 if edge < 1900 else 1920
    if wireless:
        limit = min(limit, 1600)
    rate = 6 if wireless else (8 if limit <= 1600 else 10)
    return ["--max-size", str(limit), "--max-fps", "60", "--video-bit-rate", f"{rate}M"]


def wake_state(text):
    match = re.search(r"mWakefulness=(Awake|Asleep|Dozing|Dreaming)\b", text)
    return match[1] if match else None


# Android can stay Awake while scrcpy blanks the physical display.
# Keep the rest of the SurfaceFlinger dump (including layer names) on the phone.
PANEL_QUERY = ("dumpsys SurfaceFlinger | grep -ioE "
               "'(^|[[:space:],])powerMode[[:space:]]*[:=][[:space:]]*[[:alnum:]_]+'")


def panel_state(text):
    modes = re.findall(r"\bpowerMode\s*[:=]\s*(\w+)", text, re.I)
    if len(modes) != 1:  # Do not guess which display belongs to the phone.
        return None
    return {"OFF": True, "ON": False}.get(modes[0].upper())


class MirrorDesk(shell_tools.DesktopShell, SessionOptions, Desktop, tk.Tk):
    def __init__(self, resume_serials=()):
        mirror_window.enable_dpi()
        super().__init__()
        self.resume_serials = tuple(dict.fromkeys(resume_serials))
        self.density = max(1, round(self.winfo_fpixels("1i") / 96, 2))
        self.title(APP_NAME)
        width = min(self.px(960), self.winfo_screenwidth()-self.px(28))
        height = min(self.px(598), self.winfo_screenheight()-self.px(88))
        self.geometry(f"{width}x{height}")
        self.minsize(min(width, self.px(800)), min(height, self.px(540)))
        self.closing = False
        self.switch_children = None
        self.devices = []
        self.events = queue.Queue()
        self.media_serial = self.media_timer = None
        self.media_version = 0
        self.media_busy = False
        self.media_action = None
        self.media_grace = 0
        self.device_watch = DeviceWatch(self.events)
        self.processes = {}
        self.crops = {}
        self.app_windows = {}
        self.audio_processes = {}
        self.audio_pending = {}
        self.audio_enabled = {}
        self.fullscreen_enabled = {}
        self.panel_off = {}
        self.panel_requests = {}
        self.option_serial = None
        self.fullscreen_requests = {}
        self.recordings = {}
        self.record_wait = {}
        self.stopping = set()
        self.recording_paths = {}
        self.recording_names = {}
        self.pending_saves = 0
        self.recording_errors = {}
        self.screenshot_jobs = set()
        self.last_capture = None
        self.action_buttons = {}
        self.clipboard_sync = tk.BooleanVar(value=False)
        self.last_local_clipboard = ""
        self.last_device_clipboard = ""
        self.clipboard_pull_in_progress = False
        self.shortcut_bindings = []
        self.connection_sources = {}
        self.refresh_pending = False
        self.preferred_serial = None
        self.refresh_in_progress = False
        self.config_data = self.load_config()
        self.tray = None
        self.init_sessions()
        self.position_save = None
        if not isinstance(self.config_data.get("video_positions"), dict):
            self.config_data["video_positions"] = {}
        self.f4_enabled = tk.BooleanVar(value=self.config_data.get("f4_enabled") is not False)
        self.f4_note = tk.StringVar(value="投屏时全局生效。按一次最小化，再按一次恢复到最前。")
        self.projection_keys = ProjectionKeys(self)
        self.preferred_serial = self.config_data.get("last_device_serial")
        for item in self.config_data.get("recent_wireless", []):
            if isinstance(item, dict) and item.get("address"):
                self.connection_sources[item["address"]] = item.get("source", CONNECTION_TCPIP)
        self.wireless_test_in_progress = False
        self.network_probe_in_progress = False
        bundled = TOOLS_ROOT / "scrcpy" / "scrcpy-win64-v4.1"
        self.adb = self.resolve_tool(self.config_data.get("adb"), bundled / "adb.exe", "adb")
        self.scrcpy = self.resolve_tool(self.config_data.get("scrcpy"), bundled / "scrcpy.exe", "scrcpy")
        # Discover devices while Tk lays out the window. Only the main thread consumes results.
        self.refresh_devices(initial=True)
        self.build_style()
        self.build_ui()
        self.bind("<Map>", self.media_visibility, add=True)
        self.bind("<Unmap>", self.media_visibility, add=True)
        self.bind("<Unmap>", self.minimize_event, add=True)
        self.bind("<FocusIn>", self.media_visibility, add=True)
        self.configure_shortcuts(silent=True)
        self.after(0, self.consume_events)
        self.after(1500, self.usb_watch_tick)
        self.after(700, self.sync_fullscreen)
        self.after(1800, self.clipboard_sync_tick)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def load_config(self):
        try:
            config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if not isinstance(config, dict):
                return {}
            for key in ("recent_wireless", "paired_wireless"):
                if not isinstance(config.get(key), list):
                    config[key] = []
            config.pop("double_tap", None)
            config.pop("software_renderer", None)
            return config
        except (OSError, ValueError):
            return {}

    @staticmethod
    def resolve_tool(configured, bundled_path, command_name):
        configured_path = Path(configured) if configured else None
        if configured_path and configured_path.is_file():
            return str(configured_path)
        if bundled_path.is_file():
            return str(bundled_path)
        return shutil.which(command_name) or command_name

    def save_config(self):
        try:
            CONFIG_PATH.write_text(json.dumps(self.config_data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            self.log(f"无法保存设置：{exc}")

    def remember_connection(self, device, source=None):
        self.config_data["last_device_serial"] = device.serial
        self.config_data["last_device_model"] = device.model
        if device.transport == "Wi-Fi":
            recent = [item for item in self.config_data.get("recent_wireless", [])
                      if isinstance(item, dict) and item.get("address") != device.serial]
            recent.insert(0, {"address": device.serial, "model": device.model,
                              "source": source or device.connection,
                              "last_success": datetime.now().isoformat(timespec="seconds")})
            self.config_data["recent_wireless"] = recent[:8]
            self.config_data["last_wireless_address"] = device.serial
        try:
            self.save_config()
        except OSError as exc:
            self.log(f"保存最近连接失败: {exc}")

    def remember_pairing(self, pairing_address, connect_address):
        """Persist successful Android 11+ pairing endpoints, never the pairing code."""
        try:
            _host, _port, pairing_address = self.parse_adb_address(pairing_address)
            _host, _port, connect_address = self.parse_adb_address(connect_address)
        except ValueError:
            return
        paired = [item for item in self.config_data.get("paired_wireless", [])
                  if isinstance(item, dict) and item.get("connect_address") != connect_address]
        paired.insert(0, {"pairing_address": pairing_address,
                          "connect_address": connect_address,
                          "last_paired": datetime.now().isoformat(timespec="seconds")})
        self.config_data["paired_wireless"] = paired[:8]
        try:
            self.save_config()
        except OSError as exc:
            self.log(f"保存无线配对记录失败: {exc}")

    def make_button(self, parent, text, command, tooltip="", action_key=None, style=None):
        button = ttk.Button(parent, text=text, command=command, style=style) if style else ttk.Button(parent, text=text, command=command)
        if tooltip:
            ToolTip(button, tooltip)
        if action_key:
            buttons = self.action_buttons.setdefault(action_key, [])
            buttons[:] = [b for b in buttons if b.winfo_exists()]
            buttons.append(button)
            if action_key in self.busy:
                button.state(["disabled"])
        return button

    def dialog_limits(self, window, anchor=None):
        window.update_idletasks()
        x, y, right, bottom, fw, fh = mirror_window.dialog_area(self, window, anchor)
        gap = self.px(10)
        return x+gap, y+gap, max(1, right-x-fw-gap*2), max(1, bottom-y-fh-gap*2)

    def center_window(self, window, width=None, height=None):
        """Keep the whole decorated window inside the owner's monitor work area."""
        x, y, maxw, maxh = self.dialog_limits(window)
        width = min(self.px(width) if width else window.winfo_reqwidth(), maxw)
        height = min(self.px(height) if height else window.winfo_reqheight(), maxh)
        left = self.winfo_rootx() + (self.winfo_width()-width)//2
        top = self.winfo_rooty() + (self.winfo_height()-height)//2
        left = max(x, min(left, x+maxw-width))
        top = max(y, min(top, y+maxh-height))
        window.geometry(f"{width}x{height}+{left}+{top}")

    def open_utilities_panel(self):
        body = self.dialog_body("工具箱")
        if body is None:
            return
        self.utilities_window = body.master
        p = self.px

        self.utility_buttons = []
        self.utility_device = ttk.Label(body, style="Sub.TLabel", anchor="w", width=1)
        self.utility_device.pack(fill="x", pady=(0, p(12)))

        def section(title, items):
            ttk.Label(body, text=title, style="Section.TLabel").pack(anchor="w")
            row = ttk.Frame(body)
            row.pack(fill="x", pady=(p(5), p(10)))
            for i, (caption, command, *key) in enumerate(items):
                row.columnconfigure(i % 4, weight=1, uniform="tools")
                button = self.make_button(row, caption, command, action_key=key[0] if key else None,
                                          style="Tool.TButton")
                self.utility_buttons.append((button, key[0] if key else None))
                if caption == "截图编辑":
                    button.bind("<Button-3>", lambda _: self.capture_screenshot())
                button.configure(width=12, cursor="hand2", padding=(p(7), p(5)))
                button.grid(row=i//4, column=i%4, sticky="ew", padx=(0 if i%4 == 0 else p(7), 0),
                            pady=(p(6) if i >= 4 else 0, 0))

        section("手机控制", [
            ("返回", lambda: self.send_keyevent(4)), ("主页", lambda: self.send_keyevent(3)),
            ("多任务", lambda: self.send_keyevent(187)), ("键盘输入", self.open_keyboard),
            ("息屏", lambda: self.set_device_screen(False)), ("亮屏", lambda: self.set_device_screen(True)),
            ("音量减", lambda: self.send_keyevent(25)), ("音量加", lambda: self.send_keyevent(24)),
            *[(name, lambda n=name: self.phone_action(n)) for name in ("通知栏", "快捷设置", "收起面板", "手机设置")]])
        section("媒体播放", [(name, lambda n=name: self.phone_action(n))
                            for name in ("上一首", "播放", "暂停", "下一首")])
        section("文件与应用", [
            ("发送文件", self.send_files, "file_transfer"), ("手机文件", self.open_file_browser, "file_browser"),
            ("安装 APK", self.install_apk, "apk_install"), ("卸载应用", self.open_uninstall_dialog, "apk_uninstall")])
        section("截图与设备", [
            ("截图编辑", self.capture_screenshot, "screenshot"), ("批量截图", self.batch_screenshot, "screenshot"),
            ("设备信息", self.load_device_info, "device_info"), ("ADB Shell", self.open_shell)])
        ttk.Separator(body).pack(fill="x", pady=p(4))
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(p(8), 0))
        Switch(row, "双向同步剪贴板", self.clipboard_sync, self.on_clipboard_toggle).pack(side="left")
        self.make_button(row, "关闭", body.master.destroy).pack(side="right")
        self.utility_target = None
        self.utility_feedback = ttk.Label(row, text="部分手机不支持剪贴板同步", width=1, style="Sub.TLabel")
        self.utility_feedback.pack(side="left", fill="x", expand=True, padx=p(10))
        self.update_actions()
        self.center_window(body.master)

    def set_action_busy(self, action_key, busy, text=None):
        if busy:
            self.busy.add(action_key)
        else:
            self.busy.discard(action_key)
        live = [b for b in self.action_buttons.get(action_key, []) if b.winfo_exists()]
        self.action_buttons[action_key] = live
        for button in live:
            button.configure(state="disabled" if busy else "normal")
        if action_key in ("screenshot", "file_browser", "apk_install", "device_info", "file_transfer", "apk_uninstall"):
            self.update_actions()
        if text:
            self.status.configure(text=text)

    def log(self, message):
        self.events.put(("log", f"[{datetime.now().strftime('%H:%M:%S')}] {message}"))

    def log_separator(self, title):
        self.log("=" * 12 + " " + title + " " + "=" * 12)

    def clear_log(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        self.log("日志已清空")

    def consume_events(self):
        if self.closing:
            return
        if self.instance and self.instance.requested():
            self.restore_main()
        while not self.events.empty():
            kind, value = self.events.get()
            if kind == "initial_devices":
                found, code = value
                self.show_devices(found, code)
                if not code and self.usb_watch.get():
                    self.device_watch.start()
            if kind == "devices_changed" and value is self.device_watch and self.usb_watch.get():
                if self.refresh_in_progress:
                    self.refresh_pending = True
                else:
                    self.refresh_devices(silent=True)
            if kind == "tray":
                if value == "restore":
                    self.restore_main()
                else:
                    self.tray_menu()
            if kind == "retry_result":
                callback, index, connected = value
                callback(index, connected)
            if kind == "panel":
                self.panel_confirmed(*value)
            if kind == "media":
                self.media_result(*value)
            if kind == "log":
                self.log_box.configure(state="normal")
                self.log_box.insert("end", value + "\n")
                if int(self.log_box.index("end-1c").split(".")[0]) > 1500:
                    self.log_box.delete("1.0", "251.0")
                self.log_box.see("end")
                self.log_box.configure(state="disabled")
        delay = 100 if self.processes or self.recordings else 300
        if self.adb_ok is None or (self.adb_ok and not self.devices and self.usb_watch.get()):
            delay = 40 if self.adb_ok is None else 100
        self.after(delay, self.consume_events)

    def selected_device(self):
        selection = self.tree.selection()
        if not selection:
            self.status.configure(text="请先从左侧设备列表选择一台设备")
            return None
        return next((d for d in self.devices if d.serial == selection[0]), None)

    def set_network_hint(self, text, level="info"):
        colors = {
            "ok": ("#e7f6ec", "#176b35"),
            "info": ("#eff5ff", "#355787"),
            "warning": ("#fff7e6", "#8a5a00"),
            "error": ("#fdecec", "#a12622"),
        }
        background, foreground = colors.get(level, colors["info"])
        self.network_hint.configure(text=text, bg=background, fg=foreground)

    def update_network_hint(self, found):
        ready = [d for d in found if d.state == "device"]
        if not self.adb_ok:
            self.set_network_hint("检测失败，请检查工具路径。", "error")
        elif any(d.transport == "Wi-Fi" for d in ready):
            self.set_network_hint("已连接无线设备。选择 Wi-Fi 行投屏即可拔线。", "ok")
        elif ready:
            self.set_network_hint("USB 已连接，投屏期间请保持数据线连接。", "ok")
        elif any(d.state == "unauthorized" for d in found):
            self.set_network_hint("请在手机上允许 USB 调试。", "warning")
        elif found:
            self.set_network_hint("设备离线，请重新连接。", "warning")
        else:
            self.set_network_hint("没有数据线？手机和电脑连接同一 Wi-Fi 后，可尝试无线配对。")

    def session_label(self, serial):
        states = []
        mirror = self.processes.get(serial)
        recording = self.recordings.get(serial)
        if mirror and mirror.poll() is None:
            states.append("投屏中")
        if recording and recording.poll() is None:
            states.append("录制中")
        return " / ".join(states) or "空闲"

    def update_device_row(self, serial):
        device = next((item for item in self.devices if item.serial == serial), None)
        if device and self.tree.exists(serial):
            self.tree.item(serial, values=self.device_values(device))
        self.update_actions()

    def selected_device_silent(self):
        selection = self.tree.selection()
        return next((d for d in self.devices if d.serial == selection[0]), None) if selection else None

    def refresh_devices(self, silent=False, *, initial=False):
        if self.closing:
            return
        if self.refresh_in_progress:
            if not silent:
                self.refresh_pending = True
            return
        self.refresh_in_progress = True
        if not silent and not initial:
            self.set_action_busy("refresh", True, "正在刷新设备…")
        def work():
            runner = CommandRunner((lambda _: None) if silent else self.log)
            output = local_devices() if Path(self.adb).is_file() else None
            if output is None:
                code, output = runner.run([self.adb, "devices", "-l"], timeout=12)
            else:
                code = 0
            if code and code not in (126, 127) and not self.closing and not silent:
                self.log("ADB 首次连接失败，正在重试…")
                time.sleep(.4)
                code, output = runner.run([self.adb, "devices", "-l"], timeout=10)
            found = self.parse_adb_devices(output, self.connection_sources) if not code else []
            if initial:
                self.events.put(("initial_devices", (found, code)))
            elif not self.closing:
                self.after(0, lambda: self.show_devices(found, code, silent))
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def parse_adb_devices(output, sources=None):
        sources = sources or {}
        found = []
        for line in output.splitlines():
            parts = line.split()
            if len(parts) < 2 or parts[0] == "List" or parts[1] not in ("device", "unauthorized", "offline"):
                continue
            serial = parts[0]
            model = next((x.split(":", 1)[1].replace("_", " ") for x in parts[2:] if x.startswith("model:")), "")
            transport = "Wi-Fi" if ":" in serial or "._adb-tls-connect._tcp" in serial else "USB"
            source = sources.get(serial, "USB" if transport == "USB" else "Wi-Fi TCP/IP")
            found.append(Device(serial, parts[1], model, transport, source))
        return found

    def show_devices(self, found, code, silent=False):
        self.refresh_in_progress = False
        self.set_action_busy("refresh", False)
        pending = self.refresh_pending
        if pending:
            self.refresh_pending = False
            self.after_idle(self.refresh_devices)
        ok = code == 0
        if silent and ok == self.adb_ok and found == self.devices and not self.preferred_serial:
            return
        self.adb_ok = ok
        current = self.selected_device_silent()
        self.devices = found
        for item in self.tree.get_children():
            self.tree.delete(item)
        for device in found:
            self.tree.insert("", "end", iid=device.serial, values=self.device_values(device))
        ready = [d for d in found if d.state == "device"]
        preferred = next((d for d in ready if d.serial == self.preferred_serial), None)
        same = next((d for d in ready if current and d.serial == current.serial), None)
        chosen = preferred or same or next(iter(ready or found), None)
        if chosen:
            self.tree.selection_set(chosen.serial)
            self.tree.focus(chosen.serial)
            self.tree.see(chosen.serial)
            self.no_devices.place_forget()
        else:
            self.no_devices.configure(text="暂未发现设备" if ok else "ADB 不可用")
            self.no_devices.place(relx=.5, rely=.52, anchor="center")
        if preferred or (not silent and not pending):
            self.preferred_serial = None
        self.list_title.configure(text=f"我的设备  {len(found)}" if found else "我的设备")
        self.tool_status.configure(text="●  ADB 就绪" if ok else "●  ADB 不可用",
                                   fg="#187866" if ok else "#b93247")
        self.status.configure(text=(f"已连接 {len(ready)} 台设备" if ready else "等待设备连接") if ok
                              else "请查看运行日志")
        self.update_network_hint(found)
        self.update_selection()
        if ok:
            self.connections_changed(ready)
        if ok and self.resume_serials:
            # Explicit one-shot restart: never substitute another connected phone.
            requested, self.resume_serials = self.resume_serials, ()
            for serial in requested:
                if any(d.serial == serial for d in ready):
                    self.tree.selection_set(serial)
                    self.tree.focus(serial)
                    self.update_selection()
                    self.start_mirror()

    def usb_watch_changed(self):
        if self.usb_watch.get():
            self.refresh_devices()
            self.device_watch.start()
        else:
            if self.retries:
                self.cancel_retries()
            self.device_watch.close()
            self.device_watch = DeviceWatch(self.events)
        self.status.configure(text="自动检测已开启" if self.usb_watch.get() else "自动检测已关闭，请手动刷新")

    def usb_watch_tick(self):
        if self.closing:
            return
        if self.usb_watch.get():
            if not self.device_watch.worker and self.adb_ok:
                self.device_watch.start()
            elif not self.device_watch.connected.is_set() and not self.refresh_in_progress:
                self.refresh_devices(silent=True)
        self.after(5000, self.usb_watch_tick)

    def open_qr_pairing(self):
        wireless_qr.show(self, lambda endpoint: self.connect_adb_endpoint(endpoint, CONNECTION_PAIRING))

    def open_pairing(self):
        dialog = self.new_dialog("pair")
        if dialog is None:
            return
        dialog.title("Android 无线配对")
        dialog.resizable(False, False)
        dialog.transient(self)
        body = ttk.Frame(dialog, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Android 11+ 无线调试", style="Section.TLabel").pack(anchor="w")
        ttk.Label(body, text="步骤 1：手机与电脑连接同一个 Wi-Fi。\n步骤 2：手机打开 开发者选项 → 无线调试 → 使用配对码配对。\n步骤 3：填写配对端口和 6 位配对码；两个端口通常不同。\n步骤 4：返回无线调试页，填写调试地址并连接。", style="Sub.TLabel", wraplength=self.px(430)).pack(anchor="w", pady=(4, 14))
        form = ttk.Frame(body, style="Card.TFrame")
        form.pack(fill="x")
        ttk.Label(form, text="配对地址（IP:端口）").grid(row=0, column=0, sticky="w", padx=8, pady=8)
        pair_address = ttk.Entry(form, width=28); pair_address.grid(row=0, column=1, padx=8, pady=8)
        ttk.Label(form, text="6 位配对码").grid(row=1, column=0, sticky="w", padx=8, pady=8)
        pair_code = ttk.Entry(form, width=12); pair_code.grid(row=1, column=1, sticky="w", padx=8, pady=8)
        self.make_button(form, "从图片填写", lambda: self.scan_qr_image(result, pair_address, pair_code),
                         style="Link.TButton").grid(row=1, column=1, sticky="e")
        connect_address = ttk.Entry(form, width=28)
        ttk.Label(form, text="调试地址（IP:端口）").grid(row=2, column=0, sticky="w", padx=8, pady=8)
        connect_address.grid(row=2, column=1, padx=8, pady=8)
        result = ttk.Label(body, text="", style="Sub.TLabel", wraplength=self.px(430))
        result.pack(anchor="w", pady=(12, 4))
        def do_pair():
            code = pair_code.get().strip()
            address = pair_address.get().strip()
            if ":" not in address:
                result.configure(text="请填写完整的配对地址和端口"); return
            if not re.fullmatch(r"[0-9]{6}", code):
                result.configure(text="配对码必须是 6 位数字"); return
            try:
                _host, _port, canonical_pair = self.parse_adb_address(address)
            except ValueError as exc:
                result.configure(text="配对地址错误：" + str(exc)); return
            pair_button.configure(state="disabled")
            result.configure(text="正在发送配对请求…")
            def work():
                try:
                    ok = wireless_qr.pair(self.adb, canonical_pair, code) is not None
                except (OSError, subprocess.TimeoutExpired):
                    ok = False
                def done():
                    if not dialog.winfo_exists():
                        return
                    pair_button.configure(state="normal")
                    if ok:
                        pair_code.delete(0, "end")
                        connect_address.focus_set()
                    result.configure(text="配对成功，请再连接调试地址。" if ok else "配对失败，请检查地址、配对码和 Wi-Fi。")
                self.after(0, done)
            threading.Thread(target=work, daemon=True).start()
        def do_connect():
            address = connect_address.get().strip()
            if ":" not in address:
                result.configure(text="请填写无线调试页上的 IP 地址和端口")
                return
            if address:
                try:
                    _host, _port, canonical = self.parse_adb_address(address)
                except ValueError as exc:
                    result.configure(text="地址格式错误：" + str(exc)); return
                pair_connect_button.configure(state="disabled")
                result.configure(text=f"正在验证 {canonical} 的 TCP/ADB 连接…")
                def complete(success, device, output, _port_open, reason):
                    if not dialog.winfo_exists():
                        return
                    pair_connect_button.configure(state="normal")
                    if success:
                        self.remember_pairing(pair_address.get().strip(), canonical)
                        self.preferred_serial = device.serial
                        result.configure(text=f"已连接 {device.serial}（ADB/device），可以拔掉 USB。")
                        self.set_network_hint(f"无线已确认：{device.serial}（ADB/device）。现在可以拔掉 USB。", "ok")
                        self.refresh_devices()
                    else:
                        result.configure(text="连接失败：" + (reason or output or "请检查调试地址。"))
                threading.Thread(target=lambda: self._connect_endpoint_callback(
                    canonical, CONNECTION_PAIRING, complete), daemon=True).start()
        buttons = ttk.Frame(body, style="Card.TFrame"); buttons.pack(fill="x", pady=(8, 0))
        pair_button = ttk.Button(buttons, text="使用配对码", command=do_pair)
        pair_button.pack(side="left")
        pair_connect_button = ttk.Button(buttons, text="连接调试地址", style="Primary.TButton", command=do_connect)
        pair_connect_button.pack(side="left", padx=8)
        ttk.Button(buttons, text="生成二维码", command=lambda: (dialog.destroy(), self.open_qr_pairing())).pack(side="left")
        ttk.Button(buttons, text="关闭", command=dialog.destroy).pack(side="right")

    def scan_qr_image(self, result_label, address_entry, code_entry):
        path = filedialog.askopenfilename(title="选择无线调试二维码截图", filetypes=[("图片", "*.png;*.jpg;*.jpeg;*.bmp"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            from PIL import Image
            from mirrordesk import wireless_qr
            with Image.open(path, formats=("PNG", "JPEG", "BMP")) as image:
                data = wireless_qr.read_qr(image)
            if data:
                parsed_address, parsed_code = self.parse_pairing_qr(data)
                if parsed_address:
                    address_entry.delete(0, "end")
                    address_entry.insert(0, parsed_address)
                if parsed_code:
                    code_entry.delete(0, "end")
                    code_entry.insert(0, parsed_code)
                result_label.configure(text="已识别二维码，地址/配对码已自动填充，请核对后点击配对。" if parsed_address or parsed_code else "已读取二维码，但格式未包含可用的 ADB 地址或配对码。")
                self.log("已读取二维码图片")
            else:
                result_label.configure(text="未识别到二维码。请换一张清晰的图片或改用 6 位配对码。")
        except ImportError:
            result_label.configure(text="当前未安装二维码识别组件。请使用 6 位配对码，或重新安装项目依赖。")
        except Exception as exc:
            result_label.configure(text="二维码读取失败: " + str(exc))

    @staticmethod
    def parse_pairing_qr(data):
        address = ""
        code = ""
        address_match = re.search(r"(?:adb|address|host)[:=][/\\/]*([0-9]{1,3}(?:\.[0-9]{1,3}){3}:[0-9]{2,5})", data, re.I)
        if address_match:
            address = address_match.group(1)
        code_match = re.search(r"(?:code|pairing[-_ ]?code|password|pin)[:=]([0-9]{6})", data, re.I)
        if code_match:
            code = code_match.group(1)
        if not address:
            plain_address = re.search(r"([0-9]{1,3}(?:\.[0-9]{1,3}){3}:[0-9]{2,5})", data)
            address = plain_address.group(1) if plain_address else ""
        if not code:
            plain_code = re.search(r"(?<![0-9])[0-9]{6}(?![0-9])", data)
            code = plain_code.group(0) if plain_code else ""
        return address, code

    def scan_mdns(self):
        if "mdns" in self.busy:
            return
        self.status.configure(text="正在扫描局域网 mDNS…")
        self.set_action_busy("mdns", True)
        threading.Thread(target=self._scan_mdns, daemon=True).start()

    def _scan_mdns(self):
        found = self.discover_mdns_addresses()
        self.after(0, lambda: self.show_mdns_results(sorted(found)))

    def discover_mdns_addresses(self):
        # ADB resolves service records and retains the correct port per device.
        code, output = CommandRunner(self.log).run([self.adb, "mdns", "services"], timeout=6)
        addresses = set()
        if code == 0:
            for line in output.splitlines():
                parts = line.split()
                if len(parts) >= 3 and parts[1].rstrip(".") == "_adb-tls-connect._tcp":
                    try:
                        addresses.add(self.parse_adb_address(parts[2])[2])
                    except ValueError:
                        continue
        return addresses

    def show_mdns_results(self, addresses):
        if not addresses:
            self.set_action_busy("mdns", False)
            self.status.configure(text="未发现 mDNS 设备")
            self.log("mDNS 未发现 _adb-tls-connect 设备；Android 11 请先完成无线调试配对。")
            return
        self.status.configure(text=f"发现 {len(addresses)} 个 mDNS 地址，正在验证…")
        self.log("mDNS 地址: " + ", ".join(addresses))
        threading.Thread(target=self._connect_mdns_addresses, args=(addresses,), daemon=True).start()

    def _connect_mdns_addresses(self, addresses):
        successful = []
        for address in addresses:
            result = self.connect_adb_endpoint(address, CONNECTION_MDNS)
            if result[0]:
                successful.append(result[1].serial)
            else:
                self.log(f"mDNS 地址 {address} 未确认成功: {result[4] or result[2] or 'ADB 未进入 device 状态'}")
        def finish():
            self.set_action_busy("mdns", False)
            if successful:
                self.preferred_serial = successful[0]
                self.set_network_hint(f"mDNS 无线已确认：{successful[0]}（ADB/device）。现在可以拔掉 USB。", "ok")
            self.refresh_devices()
        self.after(0, finish)

    @staticmethod
    def parse_adb_address(address, default_port=5555):
        """Return (host, port, canonical address) for an ADB endpoint."""
        raw = str(address or "").strip()
        if not raw:
            raise ValueError("地址不能为空")
        if raw.startswith("["):
            match = re.fullmatch(r"\[([^\]]+)\](?::([0-9]+))?", raw)
            if not match:
                raise ValueError("IPv6 地址请使用 [地址]:端口 格式")
            host = str(ipaddress.IPv6Address(match[1]))
            port_text = match[2] or str(default_port)
        else:
            host, sep, port_text = raw.partition(":")
            if not sep:
                port_text = str(default_port)
            if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", host):
                raise ValueError("IP/主机名格式错误")
            if re.fullmatch(r"[\d.]+", host):
                try:
                    ipaddress.IPv4Address(host)
                except ValueError:
                    raise ValueError("IPv4 地址格式错误") from None
        if not re.fullmatch(r"[0-9]{1,5}", port_text):
            raise ValueError("端口必须是数字")
        port = int(port_text)
        if not 1 <= port <= 65535:
            raise ValueError("端口范围必须是 1-65535")
        return host, port, f"[{host}]:{port}" if ":" in host else f"{host}:{port}"

    split_address = parse_adb_address

    def wait_for_adb_device(self, address, timeout=4.0):
        """Wait until ADB reports an endpoint and return its parsed Device."""
        deadline = time.monotonic() + timeout
        runner = CommandRunner(self.log)
        device = None
        while time.monotonic() < deadline:
            _code, listed = runner.run([self.adb, "devices", "-l"], timeout=5)
            device = next((item for item in self.parse_adb_devices(listed, self.connection_sources)
                           if item.serial == address), None)
            if device and device.state == "device":
                return device
            time.sleep(0.35)
        return device

    def retry_connect(self, serial, valid):
        address = serial
        if "._adb-tls-connect._tcp" in serial:
            # Only follow this exact service. Never select another phone by model or IP prefix.
            code, text = CommandRunner(lambda _: None).run([self.adb, "mdns", "services"], timeout=4)
            address = next((cols[2] for cols in map(str.split, text.splitlines()) if len(cols)>=3
                            and (cols[0]+"."+cols[1]).rstrip(".") == serial.rstrip(".")), None)
            if code or not address:
                return False
        try:
            host, port, address = self.parse_adb_address(address)
            if not valid() or not self.tcp_port_open(host, port, timeout=1.2) or not valid():
                return False
            with subprocess.Popen([self.adb, "connect", address], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as client:
                deadline = time.monotonic()+6
                while client.poll() is None:
                    if not valid() or time.monotonic() >= deadline:
                        client.kill()
                        return False
                    time.sleep(.1)
                if client.returncode or not valid():
                    return False
            device = self.wait_for_adb_device(address, timeout=2)
            return bool(device and device.state == "device")
        except (ValueError, OSError):
            return False

    def connect_adb_endpoint(self, address, source=CONNECTION_TCPIP, check_port=True):
        """Connect and verify one endpoint in a worker thread.

        Returns ``(success, Device|None, output, port_open, reason)``.  Keeping
        this protocol in one place makes manual TCP/IP, pairing and mDNS use
        identical success criteria: the endpoint must appear as ``device`` in
        ``adb devices``.
        """
        try:
            host, port, canonical = self.parse_adb_address(address)
        except ValueError as exc:
            return False, None, "", False, str(exc)
        port_open = self.tcp_port_open(host, port, timeout=1.2) if check_port else True
        if not port_open:
            return False, None, "", False, f"{canonical} 不可达"
        code, output = CommandRunner(self.log).run([self.adb, "connect", canonical], timeout=10)
        device = self.wait_for_adb_device(canonical, timeout=4.0)
        if device and device.state == "device":
            self.connection_sources[canonical] = source
            device.connection = source
            self.remember_connection(device, source)
            return True, device, output, True, ""
        if device:
            return False, device, output, True, f"ADB 状态为 {device.state}，需要 device 授权"
        if code != 0 or not output:
            return False, None, output, True, output or f"ADB connect 返回码 {code}"
        return False, None, output, True, "ADB 返回成功，但设备未出现在 device 列表"

    def connect_wireless(self, initial_address=None):
        recent = self.config_data.get("last_wireless_address")
        initial_address = initial_address or recent or ""
        dialog = self.new_dialog("connect")
        if dialog is None:
            return
        dialog.title("无线连接"); dialog.resizable(False, False); dialog.transient(self)
        body = ttk.Frame(dialog, padding=18); body.pack(fill="both", expand=True)
        ttk.Label(body, text="手动连接 Wi-Fi 设备", style="Section.TLabel").pack(anchor="w")
        ttk.Label(body, text="填写手机的 IP 地址和 ADB 调试端口。\n请以手机“无线调试”页面显示的地址和端口为准。", style="Sub.TLabel").pack(anchor="w", pady=(4, 12))
        form = ttk.Frame(body, style="Card.TFrame"); form.pack(fill="x")
        ttk.Label(form, text="手机 IP:端口").grid(row=0, column=0, padx=8, pady=10, sticky="w")
        entry = ttk.Entry(form, width=28); entry.insert(0, initial_address); entry.grid(row=0, column=1, padx=8, pady=10)
        result = ttk.Label(body, text="", style="Sub.TLabel", wraplength=self.px(380)); result.pack(anchor="w", pady=(10, 4))
        buttons = ttk.Frame(body, style="Card.TFrame"); buttons.pack(fill="x", pady=(8, 0))
        connect_button = ttk.Button(buttons, text="连接", style="Primary.TButton"); connect_button.pack(side="left")
        ttk.Button(buttons, text="取消", command=dialog.destroy).pack(side="right")

        def complete(success, device, output, _port_open, reason):
            if not dialog.winfo_exists(): return
            connect_button.configure(state="normal")
            if success:
                result.configure(text=f"连接成功：{device.serial}（ADB/device）。")
                self.preferred_serial = device.serial
                self.config_data["last_wireless_address"] = device.serial
                self.set_network_hint(f"无线已确认：{device.serial}（ADB/device）。现在可以拔掉 USB。", "ok")
                self.refresh_devices()
            else:
                detail = reason or output or "请检查 IP、端口、配对状态和防火墙。"
                result.configure(text="连接失败：" + detail)
                self.set_network_hint("无线失败：网络不可达或 ADB 未授权；拔 USB 前请保持 USB 投屏。", "error")

        def go():
            raw = entry.get().strip()
            try:
                _host, _port, canonical = self.parse_adb_address(raw)
            except ValueError as exc:
                result.configure(text="地址格式错误：" + str(exc)); return
            connect_button.configure(state="disabled")
            result.configure(text=f"正在测试 {canonical} 的 TCP/ADB 连接…")
            threading.Thread(target=lambda: self._connect_endpoint_callback(
                canonical, CONNECTION_TCPIP, complete), daemon=True).start()

        connect_button.configure(command=go)

    def _connect_endpoint_callback(self, address, source, callback):
        result = self.connect_adb_endpoint(address, source)
        self.after(0, lambda: callback(*result))

    def reconnect_recent_wireless(self):
        if self.network_probe_in_progress:
            return
        self.network_probe_in_progress = True
        self.set_action_busy("wireless_reconnect", True, "正在分析网络并重连无线设备…")
        threading.Thread(target=self._reconnect_recent_wireless, daemon=True).start()

    def _reconnect_recent_wireless(self):
        candidates = [(address, CONNECTION_MDNS) for address in self.discover_mdns_addresses()]
        for item in self.config_data.get("recent_wireless", []):
            if isinstance(item, dict) and item.get("address"):
                candidates.append((item["address"], item.get("source", CONNECTION_TCPIP)))
        for item in self.config_data.get("paired_wireless", []):
            if isinstance(item, dict) and item.get("connect_address"):
                candidates.append((item["connect_address"], CONNECTION_PAIRING))
        seen = set()
        candidates = [(address, source) for address, source in candidates
                      if address not in seen and not seen.add(address)]
        if not candidates:
            self.after(0, lambda: self.finish_reconnect(None, "没有已记录的无线设备；普通路由器请先完成 Android 11+ 配对后使用 mDNS。"))
            return
        failures = []
        for address, source in candidates:
            result = self.connect_adb_endpoint(address, source)
            if result[0]:
                self.after(0, lambda result=result: self.finish_reconnect(result[1], ""))
                return
            failures.append(f"{address}: {result[4] or result[2] or '未进入 device'}")
        self.after(0, lambda: self.finish_reconnect(None, "；".join(failures[:3])))

    def finish_reconnect(self, device, detail):
        self.network_probe_in_progress = False
        self.set_action_busy("wireless_reconnect", False)
        if device:
            self.preferred_serial = device.serial
            self.set_network_hint(f"无线已重连：{device.serial}（ADB/device）。现在可以拔掉 USB。", "ok")
            self.status.configure(text="无线重连成功：" + device.serial)
            self.refresh_devices()
            return
        self.set_network_hint("未能重连。请确认两台设备处于同一 Wi-Fi，并检查无线调试端口。", "warning")
        self.status.configure(text="无线重连失败：" + (detail or "没有可达的 ADB 设备"))
        self.log("无线重连失败：" + (detail or "没有可达的 ADB 设备"))

    def test_wireless_connection(self, initial_address=None):
        selected = self.selected_device_silent()
        if not initial_address:
            if selected and selected.transport == "Wi-Fi":
                initial_address = selected.serial
            else:
                initial_address = self.config_data.get("last_wireless_address", "")
        dialog = self.new_dialog("wireless_test")
        if dialog is None:
            return
        dialog.title("测试无线连接"); dialog.resizable(False, False); dialog.transient(self)
        body = ttk.Frame(dialog, padding=18); body.pack(fill="both", expand=True)
        ttk.Label(body, text="测试无线连接", style="Section.TLabel").pack(anchor="w")
        ttk.Label(body, text="按输入的端口测试并尝试连接手机，省略端口时使用 5555。", style="Sub.TLabel", wraplength=self.px(430)).pack(anchor="w", pady=(4, 12))
        form = ttk.Frame(body, style="Card.TFrame"); form.pack(fill="x")
        ttk.Label(form, text="手机 IP（可带端口）").grid(row=0, column=0, padx=8, pady=10, sticky="w")
        entry = ttk.Entry(form, width=28); entry.insert(0, initial_address); entry.grid(row=0, column=1, padx=8, pady=10)
        phone_value = ttk.Label(form, text="—", width=28); phone_value.grid(row=1, column=1, padx=8, pady=5, sticky="w")
        tcp_value = ttk.Label(form, text="—", width=28); tcp_value.grid(row=2, column=1, padx=8, pady=5, sticky="w")
        adb_value = ttk.Label(form, text="—", width=28); adb_value.grid(row=3, column=1, padx=8, pady=5, sticky="w")
        ttk.Label(form, text="手机 IP").grid(row=1, column=0, padx=8, pady=5, sticky="w")
        ttk.Label(form, text="调试端口").grid(row=2, column=0, padx=8, pady=5, sticky="w")
        ttk.Label(form, text="ADB 连接").grid(row=3, column=0, padx=8, pady=5, sticky="w")
        result_label = ttk.Label(body, text="", style="Sub.TLabel", wraplength=self.px(430)); result_label.pack(anchor="w", pady=(12, 4))
        buttons = ttk.Frame(body, style="Card.TFrame"); buttons.pack(fill="x", pady=(8, 0))
        test_button = ttk.Button(buttons, text="开始测试", style="Primary.TButton"); test_button.pack(side="left")
        ttk.Button(buttons, text="关闭", command=dialog.destroy).pack(side="right")

        def complete(result):
            if not dialog.winfo_exists(): return
            test_button.configure(state="normal")
            phone_value.configure(text=result.phone_ip or "未知")
            tcp_value.configure(text="可达" if result.port_open else "不可达")
            adb_value.configure(text="已连接（device）" if result.adb_connected else "未连接")
            if result.adb_connected:
                result_label.configure(text=f"测试通过：{result.address}")
                self.set_network_hint(f"无线已确认：{result.address}（ADB/device）。现在可以拔掉 USB。", "ok")
                self.refresh_devices()
            elif not result.port_open:
                result_label.configure(text=f"网络不可达：{result.address} 的调试端口不可达。")
                self.set_network_hint(f"无线失败：{result.address} 的调试端口不可达。", "error")
            else:
                result_label.configure(text="TCP 可达，但 ADB 未连接成功：" + (result.adb_output or "请确认无线调试已配对/授权。"))
                self.set_network_hint("无线失败：TCP 可达但 ADB 未授权；拔 USB 前请保持 USB 投屏。", "error")

        def go():
            raw = entry.get().strip()
            try:
                host, _port, _canonical = self.parse_adb_address(raw)
            except ValueError as exc:
                result_label.configure(text="地址格式错误：" + str(exc)); return
            address = _canonical
            test_button.configure(state="disabled")
            result_label.configure(text=f"正在检查 {address}…")
            threading.Thread(target=lambda: self._run_wireless_test(address, complete), daemon=True).start()

        test_button.configure(command=go)

    def _run_wireless_test(self, address, callback):
        host, _, canonical = self.parse_adb_address(address)
        success, _, output, port_open, reason = self.connect_adb_endpoint(canonical)
        result = WirelessTestResult(canonical, host, port_open, success, reason or output)
        self.after(0, lambda: callback(result))

    def switch_usb_to_wireless(self):
        device = self.selected_device()
        if not device:
            return
        if device.state != "device":
            self.status.configure(text="无法切换无线：请先在手机上允许 USB 调试。当前状态：" + device.state)
            return
        if device.transport == "Wi-Fi":
            self.status.configure(text="当前设备已经是无线 ADB 连接")
            return

        if "wireless_switch" in self.busy:
            return
        if not messagebox.askokcancel(APP_NAME, "此操作将让手机在局域网开放 ADB 端口 5555。请只在可信 Wi-Fi 下使用，并保持 USB 连接直到无线连接成功。"):
            return
        self.set_action_busy("wireless_switch", True, "正在读取手机 Wi-Fi 地址…")
        threading.Thread(target=self._switch_usb_to_wireless, args=(device,), daemon=True).start()

    @staticmethod
    def wifi_addresses(output):
        addresses = []
        for line in output.splitlines():
            match = re.search(r"\b(?:wlan|wifi|swlan|eth)\d+\b.*?\b(?:src|inet)\s+([\d.]+)", line)
            if not match:
                continue
            try:
                ip = ipaddress.IPv4Address(match[1])
            except ValueError:
                continue
            if ip.is_private and not (ip.is_link_local or ip.is_loopback or ip.is_unspecified):
                addresses.append(str(ip))
        return list(dict.fromkeys(addresses))

    def _switch_usb_to_wireless(self, device):
        runner = CommandRunner(self.log)
        prefix = [self.adb, "-s", device.serial]
        _, routes = runner.run(prefix + ["shell", "ip", "route"])
        _, interfaces = runner.run(prefix + ["shell", "ip", "-o", "-4", "addr", "show"])
        addresses = self.wifi_addresses(routes + "\n" + interfaces)
        reason = "请让手机和电脑连接同一 Wi-Fi 后重试。"
        if addresses:
            code, _ = runner.run(prefix + ["tcpip", "5555"])
            reason = "手机拒绝切换，请检查 USB 调试授权。"
            if not code:
                time.sleep(1.5)
                for ip in addresses:
                    success, connected, _, _, reason = self.connect_adb_endpoint(ip + ":5555", CONNECTION_USB_TCPIP)
                    if success:
                        self.after(0, lambda serial=connected.serial: self.finish_wireless_switch(serial))
                        return
        def failed():
            self.set_action_busy("wireless_switch", False, "USB 转无线未成功")
            self.set_network_hint(reason + " 请保持 USB 连接。", "warning")
        self.after(0, failed)

    @staticmethod
    def tcp_port_open(host, port, timeout=0.7):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            return False

    @staticmethod
    def parse_windows_network_adapters(text):
        """Return useful IPv4 adapters while keeping virtual/VPN adapters visible."""
        adapters = []
        current = None
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not raw_line[:1].isspace() and line.endswith((":","：")) and not line.startswith(("IPv4", "IPv6", "Connection-specific", "Subnet", "Default Gateway", "Media")):
                if current:
                    adapters.append(current)
                current = {"name": line[:-1], "ipv4": [], "gateways": []}
                continue
            if not current:
                continue
            if "IPv4" in line or "IP Address" in line:
                current["ipv4"].extend(MirrorDesk.extract_ipv4(line))
            elif "Default Gateway" in line or "默认网关" in line:
                current["gateways"].extend(MirrorDesk.extract_ipv4(line))
        if current:
            adapters.append(current)
        for adapter in adapters:
            adapter["ipv4"] = list(dict.fromkeys(adapter["ipv4"]))
            adapter["gateways"] = list(dict.fromkeys(adapter["gateways"]))
            name = adapter["name"].lower()
            adapter["vpn_like"] = any(token in name for token in ("vpn", "tap", "tun", "wintun", "wireguard", "tailscale", "zerotier"))
        return [adapter for adapter in adapters if adapter["ipv4"] or adapter["gateways"]]

    def collect_network_report(self):
        try:
            result = subprocess.run(["ipconfig", "/all"], capture_output=True, text=True,
                                    encoding="mbcs", errors="replace", timeout=8,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            raw = result.stdout
        except (OSError, subprocess.TimeoutExpired):
            raw = ""
        adapters = self.parse_windows_network_adapters(raw)
        local_ips = [ip for adapter in adapters for ip in adapter["ipv4"]]
        gateways = [ip for adapter in adapters for ip in adapter["gateways"]]
        vpn_adapters = [adapter["name"] for adapter in adapters if adapter["vpn_like"]]
        return {"adapters": adapters, "local_ips": list(dict.fromkeys(local_ips)),
                "gateways": list(dict.fromkeys(gateways)), "vpn_adapters": vpn_adapters}

    def open_network_diagnostics(self):
        if self.network_probe_in_progress and "network" not in self.dialogs:
            return
        dialog = self.new_dialog("network")
        if dialog is None:
            return
        self.network_probe_in_progress = True
        self.set_action_busy("network_probe", True, "正在检测本机网络环境…")
        dialog.title("无线网络诊断")
        dialog.transient(self)
        self.center_window(dialog, 660, 440)
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="无线网络诊断", style="Section.TLabel").pack(anchor="w")
        hint = ttk.Label(body, text="正在读取网卡、网关和 VPN 线索…", style="Sub.TLabel", wraplength=self.px(610), justify="left")
        hint.pack(anchor="w", pady=(5, 10))
        output = tk.Text(body, bg="#101820", fg="#d7e8f5", font=("Consolas", 9), state="disabled", wrap="word")
        output.pack(fill="both", expand=True)
        ttk.Button(body, text="关闭", command=dialog.destroy).pack(anchor="e", pady=(8, 0))
        def work():
            report = self.collect_network_report()
            def done():
                self.network_probe_in_progress = False
                self.set_action_busy("network_probe", False)
                if not dialog.winfo_exists():
                    return
                mode = "已读取网络信息" if report["local_ips"] else "未找到可用的局域网地址"
                hint.configure(text=mode + "。" + ("发现 VPN/虚拟网卡，连接异常时可临时关闭后重试。" if report["vpn_adapters"] else ""))
                lines = ["网络模式: " + mode,
                         "本机 IPv4: " + (", ".join(report["local_ips"]) or "未发现"),
                         "网关: " + (", ".join(report["gateways"]) or "未发现"),
                         "VPN/虚拟网卡: " + (", ".join(report["vpn_adapters"]) or "未发现"), "", "适配器:"]
                for adapter in report["adapters"]:
                    lines.append(f"- {adapter['name']}: IP={','.join(adapter['ipv4']) or '-'} 网关={','.join(adapter['gateways']) or '-'}")
                output.configure(state="normal"); output.insert("1.0", "\n".join(lines)); output.configure(state="disabled")
                self.log("网络诊断：" + mode + "；网关=" + (", ".join(report["gateways"]) or "未发现"))
            self.after(0, done)
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def extract_ipv4(text):
        found = []
        pattern = r"(?<![\d.])(?:10(?:\.\d{1,3}){3}|172\.(?:1[6-9]|2\d|3[0-1])(?:\.\d{1,3}){2}|192\.168(?:\.\d{1,3}){2})(?![\d.])"
        for ip in re.findall(pattern, text):
            if ip not in found and not ip.endswith(".0"):
                found.append(ip)
        return found

    def finish_wireless_switch(self, serial, source=CONNECTION_USB_TCPIP):
        self.set_action_busy("wireless_switch", False)
        self.connection_sources[serial] = source
        device = next((item for item in self.devices if item.serial == serial), None)
        if device:
            device.connection = source
            self.remember_connection(device, source)
        else:
            self.config_data["last_wireless_address"] = serial
            self.save_config()
        self.log("无线连接成功（已在 ADB/device 列表确认）: " + serial)
        self.preferred_serial = serial
        self.refresh_devices()
        self.status.configure(text="无线连接成功，可以拔掉 USB")
        self.set_network_hint(f"无线已就绪：{serial}（ADB/device）。现在可以拔掉 USB。", "ok")

    def device_mouse(self, serial):
        modes = self.config_data.get("device_mouse")
        value = modes.get(serial) if isinstance(modes, dict) else None
        return value if value in ("sdk", "uhid", "touch") else "default"

    def set_device_mouse(self, serial, mode):
        if not isinstance(self.config_data.get("device_mouse"), dict):
            self.config_data["device_mouse"] = {}
        modes = self.config_data["device_mouse"]
        if mode == "default":
            modes.pop(serial, None)
        else:
            modes[serial] = mode
        self.save_config()
        tip = {"uhid": " · 左 Alt 释放鼠标", "touch": " · 光标可自由进出"}.get(mode, "")
        self.status.configure(text="此设备的鼠标设置将在下次投屏时生效" + tip)

    def build_command(self, device, recording=None):
        command = [self.scrcpy, "--serial", device.serial]
        if not recording:
            if device.serial in self.crops:
                command += ["--crop", self.crops[device.serial]]
            mode = self.keyboard_mode.get()
            keyboard = "uhid" if mode == "phone" else "sdk"
            mouse = self.device_mouse(device.serial)
            if mouse == "touch":
                # Send absolute frame coordinates. Only the dedicated Android
                # server converts these into HID contacts instead of SDK taps.
                mouse = "sdk"
            if mouse == "default":
                mouse = "uhid" if self.control_mode.get().startswith("HID") else "sdk"
            if mode in ("pc", "phone") and self.direct_client().is_file():
                command[0] = str(self.direct_client())
            if mode == "pc":
                command.append("--prefer-text")
            command += ["--window-title", f"MirrorDesk · {self.device_name(device)}",
                        "--push-target=/sdcard/Download/",
                        f"--keyboard={keyboard}", f"--mouse={mouse}"]
        if self.preset.get().startswith("自动"):
            command += auto_profile(self.winfo_screenwidth(), self.winfo_screenheight(), device.transport == "Wi-Fi")
        elif self.preset.get().startswith("流畅"):
            command += ["--max-size", "1280", "--max-fps", "30", "--video-bit-rate", "4M"]
        elif self.preset.get().startswith("低延迟"):
            command += ["--max-size", "1280", "--max-fps", "60", "--video-bit-rate", "5M"]
        elif self.preset.get().startswith("均衡"):
            command += ["--max-size", "1920", "--max-fps", "60", "--video-bit-rate", "8M"]
        else:
            command += ["--max-fps", "60"]
        # The independently switchable player owns audio, never the video window.
        if not recording or not recording.include_audio:
            command.append("--no-audio")
        if not recording:
            if mouse == "sdk":
                command.append("--no-mouse-hover")
        if not recording and self.screen_off.get(): command.append("--turn-screen-off")
        if not recording and self.fullscreen.get(): command.append("--fullscreen")
        if recording:
            # Record without playback/control so the container can finish
            # independently and audio timestamp issues cannot corrupt video.
            command += ["--record", recording.path, "--record-format", recording.format,
                        "--no-playback", "--no-window", "--no-control"]
            if recording.duration:
                command += ["--time-limit", str(recording.duration)]
        return command

    def sync_options(self, device):
        serial = device.serial if device else None
        if serial == self.option_serial:
            return
        if self.option_serial is not None:
            self.audio_enabled[self.option_serial] = self.audio.get()
            self.fullscreen_enabled[self.option_serial] = self.fullscreen.get()
            self.panel_off[self.option_serial] = self.screen_off.get()
        elif serial is not None:
            self.audio_enabled.setdefault(serial, self.audio.get())
            self.fullscreen_enabled.setdefault(serial, self.fullscreen.get())
            self.panel_off.setdefault(serial, self.screen_off.get())
        self.option_serial = serial
        quality = self.config_data["quality"].get(serial)
        self.preset.set(quality if quality in PRESETS else PRESETS[-1])
        self.projection_keys.sync()
        self.audio.set(self.audio_enabled.get(serial, False))
        self.fullscreen.set(self.fullscreen_enabled.get(serial, False))
        self.screen_off.set(self.panel_off.get(serial, False))

    def wake_selected(self):
        device = self.selected_device_silent()
        if device and device.state == "device":
            self.wake_phone(device.serial, self.processes.get(device.serial))

    def wake_phone(self, serial, process):
        # WAKEUP is idempotent, unlike POWER. Leave keyguard and authentication to Android.
        device = next((d for d in self.devices if d.serial == serial and d.state == "device"), None)
        if not device or self.processes.get(serial) is not process:
            return
        if self.panel_requests.get(serial, (None, False))[1]:
            self.panel_requests.pop(serial)
        epoch = getattr(process, "_power_epoch", 0)
        def done(code, output):
            if self.closing or self.processes.get(serial) is not process:
                return
            if epoch != getattr(process, "_power_epoch", 0) or serial in self.panel_requests:
                return
            if process and (self.panel_off.get(serial) or getattr(process, "_panel_unverified", False) is True):
                self.request_panel(serial, process, False)
                return
            if self.option_serial == serial:
                self.status.configure(text="唤醒失败，请检查连接" if code else "已发送唤醒请求，若锁屏画面受保护请在手机上解锁")
        self.run_device_command(device, ["shell", "input", "keyevent", "KEYCODE_WAKEUP"], callback=done, timeout=4)

    def watch_power(self, serial, process):
        # No periodic phone queries. Physical gestures use their own event stream.
        previous = None
        clicked = busy = False
        first = time.monotonic() + 1.5
        last_click = 0
        listener = listener_epoch = None
        def active():
            return not self.closing and self.processes.get(serial) is process and process.poll() is None
        def gesture_received(stop, epoch, detected):
            if (stop.is_set() or not active() or not self.panel_off.get(serial)
                    or epoch != getattr(process, "_power_epoch", 0)):
                return
            if detected:
                self.log("检测到实体屏双击或唤醒手势，正在亮屏")
                self.wake_phone(serial, process)
            else:
                self.log("无法监听实体屏手势，仍可右键“手机息屏”唤醒")
        def listen(stop, epoch):
            try:
                detected = wait_panel_gesture(serial, stop)
            except (OSError, EOFError):
                detected = False
            if not stop.is_set() and not self.closing:
                self.after(0, gesture_received, stop, epoch, detected)
        def receive(state, epoch):
            nonlocal busy, previous
            busy = False
            if not active() or not state or serial in self.panel_requests or epoch != getattr(process, "_power_epoch", 0):
                return
            if state in ("Asleep", "Dozing", "Dreaming"):
                self.wake_phone(serial, process)
            previous = state
        def probe(epoch):
            query = "dumpsys power | grep -m 1 'mWakefulness='"
            try:
                if any(os.environ.get(k) for k in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS", "ANDROID_ADB_SERVER_PORT")):
                    _, text = CommandRunner(lambda _: None).run([self.adb, "-s", serial, "shell", query], timeout=3)
                else:
                    text = read_status(serial, query)
            except (OSError, EOFError):
                text = ""
            if not self.closing:
                self.after(0, receive, wake_state(text), epoch)
        def tick():
            nonlocal clicked, busy, first, last_click
            nonlocal listener, listener_epoch
            running = active()
            epoch = getattr(process, "_power_epoch", 0)
            pending = self.panel_requests.get(serial)
            blank = running and self.panel_off.get(serial) and (not pending or pending[1])
            if listener and (not blank or epoch != listener_epoch):
                listener.set()
                listener = None
            if not running:
                return
            if blank and listener is None:
                self.log("开始监听实体屏双击和唤醒手势")
                listener, listener_epoch = threading.Event(), epoch
                threading.Thread(target=listen, args=(listener, epoch), daemon=True).start()
            down = mirror_window.video_click(process)
            now = time.monotonic()
            click = down and not clicked and (previous != "Awake" or now - last_click > 5)
            clicked = down
            startup = first and now >= first
            if startup:
                first = None
            if not busy and (click or (startup and not blank)):
                if click:
                    last_click = now
                busy = True
                threading.Thread(target=probe, args=(epoch,), daemon=True).start()
            self.after(32, tick)
        tick()

    def screen_changed(self):
        device = self.selected_device_silent()
        off = self.screen_off.get()
        if device:
            self.panel_off[device.serial] = off
        if not device or not self.running(self.processes, device.serial):
            self.status.configure(text="开始投屏时将关闭手机屏幕" if off else "开始投屏时保持手机亮屏")
            return
        serial = device.serial
        process = self.processes[serial]
        self.request_panel(serial, process, off)

    def request_panel(self, serial, process, off):
        token = object()
        action = "息屏" if off else "亮屏"
        process._power_epoch = object()
        self.panel_requests[serial] = (token, off)
        self.status.configure(text="正在关闭手机屏幕…" if off else "正在点亮手机屏幕…")

        def apply(attempts=40):
            if self.panel_requests.get(serial) != (token, off) or self.processes.get(serial) is not process:
                return
            if not mirror_window.set_screen_off(process, off):
                if attempts and process.poll() is None:
                    self.after(150, lambda: apply(attempts-1))
                    return
                self.panel_requests.pop(serial, None)
                self.panel_off[serial] = not off
                if self.option_serial == serial:
                    self.screen_off.set(not off)
                    self.status.configure(text="投屏窗口未就绪，请稍后重试")
                return
            self.log(f"手机{action}指令已发送，等待 scrcpy 确认")
            self.after(900, check)

        def check():
            if not current():
                return
            def query():
                code, output = CommandRunner(lambda _: None).run(
                    [self.adb, "-s", serial, "shell", PANEL_QUERY], timeout=3)
                if not self.closing:
                    self.after(0, checked, panel_state(output) if code == 0 else None)
            threading.Thread(target=query, daemon=True).start()

        def current():
            return (not self.closing and self.processes.get(serial) is process
                    and self.panel_requests.get(serial) == (token, off))

        def checked(actual):
            if not current():
                return
            if actual == off:
                self.log(f"手机{action}已通过 SurfaceFlinger 确认")
                self.panel_confirmed(serial, process, off)
                return
            self.panel_requests.pop(serial)
            process._panel_unverified = actual is None
            if actual is None:
                # A missing log line does not undo a successful physical blank.
                # Keep the restore control and gesture listener available.
                self.panel_off[serial] = off
                message = f"{action}指令已发送，屏幕状态待确认，可右键“手机息屏”亮屏"
            else:
                self.panel_off[serial] = actual
                message = f"手机{action}未生效，系统报告仍为{'息屏' if actual else '亮屏'}"
            self.log(message)
            if self.option_serial == serial:
                self.screen_off.set(self.panel_off[serial])
                self.status.configure(text=message)
        apply()

    def panel_confirmed(self, serial, process, off):
        if self.processes.get(serial) is not process:
            return
        pending = self.panel_requests.get(serial)
        if pending and pending[1] != off:
            return
        self.panel_requests.pop(serial, None)
        process._panel_unverified = False
        if not off or not self.panel_off.get(serial):
            process._power_epoch = object()
        self.panel_off[serial] = off
        if self.option_serial == serial:
            self.screen_off.set(off)
            self.status.configure(text="手机已息屏，投屏继续" if off else "手机已亮屏")

    def audio_video(self, serial):
        if self.running(self.processes, serial):
            return self.processes[serial]
        return next((p for (key, _), p in self.app_windows.items()
                     if key == serial and p.poll() is None and p not in self.stopping), None)

    def sync_audio_video(self, serial):
        if self.closing or not self.audio_video(serial):
            self.stop_audio(serial)
        elif self.audio_enabled.get(serial) and not self.running(self.audio_processes, serial):
            self.queue_audio(serial)

    def choose_audio(self, event=None):
        idx = self.audio_choice.current()
        if idx < 0:
            return
        mode = list(AUDIO_MODES)[idx]
        self.config_data["audio_mode"] = mode
        self.save_config()
        serial = self.option_serial
        self.log("已选择声音模式 · " + AUDIO_MODES[mode])
        if self.audio.get() and self.audio_video(serial):
            self.stop_audio(serial)
            self.status.configure(text="正在切换声音模式…")
            token = self.audio_pending[serial] = object()
            def restart():
                if (not self.closing and self.audio_pending.get(serial) is token
                        and self.audio_enabled.get(serial) and self.audio_video(serial)):
                    self.queue_audio(serial)
            self.after(500, restart)
        else:
            self.status.configure(text="已保存声音模式 · " + AUDIO_MODES[mode] + "，开启转发声音后生效")

    def audio_changed(self):
        device = self.selected_device_silent()
        enabled = self.audio.get()
        if device:
            self.audio_enabled[device.serial] = enabled
        if not device or not self.audio_video(device.serial):
            self.status.configure(text="开始投屏后声音将由电脑播放" if enabled else "投屏声音保留在手机上")
        elif enabled:
            self.queue_audio(device.serial)
        else:
            self.stop_audio(device.serial)
            self.status.configure(text="已关闭声音转发")

    def queue_audio(self, serial):
        # Both scrcpy instances initialize ADB tunnels. Starting them together
        # may cross the video/audio handshakes. Wait for the first video frame.
        video = self.audio_video(serial)
        if not video:
            return
        request = object()
        self.audio_pending[serial] = request
        self.audio_enabled[serial] = True
        self.status.configure(text="等待投屏画面就绪，随后开启声音…")

        def ready(remaining=70):
            if self.audio_pending.get(serial) is not request:
                return
            if self.audio_video(serial) is not video or video.poll() is not None:
                self.audio_pending.pop(serial, None)
                return
            if os.name == "nt" and not mirror_window.find_window(video):
                if remaining:
                    self.after(180, lambda: ready(remaining - 1))
                else:
                    self.audio_pending.pop(serial, None)
                    self.audio_failed(serial, "投屏窗口未就绪，请在画面出现后重新开启声音")
                return
            self.audio_pending.pop(serial, None)
            self.start_audio(serial)
        ready()

    def start_audio(self, serial, codec="opus"):
        if self.running(self.audio_processes, serial) or not self.audio_video(serial):
            return
        mode = self.config_data.get("audio_mode")
        if mode in ("raw", "winmm"):
            codec = "raw"
        elif mode == "aac" and codec == "opus":
            codec = "aac"
        source = "playback" if mode == "playback" else "output"
        command = [self.scrcpy, "--serial", serial, "--no-window", "--no-video",
                   "--no-control", "--require-audio", f"--audio-source={source}",
                   "--audio-buffer=100", f"--audio-codec={codec}"]
        if mode == "winmm":
            command += ["--audio-output-buffer=40"]
        try:
            self.audio_processes[serial] = self.launch_scrcpy(command, serial, "声音")
        except OSError as exc:
            self.log(f"启动声音失败：{exc}")
            self.audio_failed(serial, "无法启动声音转发，请检查工具路径")
            return
        self.audio_enabled[serial] = True
        self.log(f"正在开启声音转发 · {source} / {codec}")
        self.status.configure(text=f"正在开启声音转发 · {codec.upper()}…")
        player = self.audio_processes[serial]
        def check():
            if self.audio_processes.get(serial) is player and player.poll() is None:
                self.log(f"声音转发进程运行中 · {codec}")
                if self.option_serial == serial:
                    self.status.configure(text="声音进程运行中 · 无声请在声音模式中选择 Windows 兼容")
        self.after(3500, check)

    def stop_audio(self, serial):
        self.audio_pending.pop(serial, None)
        player = self.audio_processes.pop(serial, None)
        if player is not None and player.poll() is None:
            try:
                player.terminate()
            except OSError as exc:
                self.log(f"关闭声音转发失败：{exc}")

    def audio_failed(self, serial, message):
        self.audio_enabled[serial] = False
        if self.option_serial == serial:
            self.audio.set(False)
            self.status.configure(text=message)
        self.log(message)

    def audio_exited(self, serial, player, code):
        if self.audio_processes.get(serial) is not player:
            return
        del self.audio_processes[serial]
        if self.closing or not self.audio_video(serial) or not self.audio_enabled.get(serial):
            return
        if code and "--audio-codec=opus" in player.args:
            self.start_audio(serial, "aac")
            return
        if code and "--audio-codec=aac" in player.args:
            self.start_audio(serial, "raw")
            return
        self.audio_failed(serial, "声音转发失败 · 需 Android 11+，请解锁后重试或切换声音模式")

    def fullscreen_changed(self):
        device = self.selected_device_silent()
        target = self.fullscreen.get()
        if device:
            self.fullscreen_enabled[device.serial] = target
            self.log("请求进入全屏" if target else "请求退出全屏")
        if not device or not self.running(self.processes, device.serial):
            self.status.configure(text="下次投屏将全屏显示，按 Esc 退出" if target else "下次投屏将以窗口显示")
            return
        serial = device.serial
        process = self.processes[serial]
        request = object()
        if self.projection_keys.page and self.projection_keys.page.video.process is process:
            self.projection_keys.leave()
        self.fullscreen_requests[serial] = request
        self.status.configure(text="正在切换投屏窗口…")

        def apply(remaining=15, sent=False):
            if self.fullscreen_requests.get(serial) is not request:
                return
            if self.processes.get(serial) is not process or process.poll() is not None:
                self.fullscreen_requests.pop(serial, None)
                return
            if not sent:
                sent = mirror_window.set_fullscreen(process, target)
            state = mirror_window.fullscreen_state(mirror_window.find_window(process))
            if state != target and remaining:
                self.after(180, lambda: apply(remaining - 1, sent))
                return
            self.fullscreen_requests.pop(serial, None)
            self.fullscreen_enabled[serial] = state if state is not None else not target
            if self.option_serial == serial:
                self.fullscreen.set(self.fullscreen_enabled[serial])
                message = "已全屏投屏，按 Esc 或 F11 退出" if target else "已恢复窗口投屏"
                self.status.configure(text=message if state == target else "请点击手机画面并按 F11 切换全屏")
        apply()

    def sync_fullscreen(self):
        if self.closing:
            return
        for key, video in self.processes.items():
            self.remember_video(key, video)
        serial = self.option_serial
        if serial not in self.fullscreen_requests and self.running(self.processes, serial):
            state = mirror_window.fullscreen_state(mirror_window.find_window(self.processes[serial]))
            if state is not None and self.fullscreen.get() != state:
                self.log("投屏窗口进入全屏" if state else "投屏窗口退出全屏")
                self.fullscreen_enabled[serial] = state
                self.fullscreen.set(state)
        self.after(700, self.sync_fullscreen)

    def save_positions(self, immediate=False):
        if self.position_save:
            self.after_cancel(self.position_save)
        self.position_save = None
        if immediate:
            self.save_config()
        else:
            self.position_save = self.after(900, lambda: self.save_positions(True))

    def remember_video(self, serial, process, retry=0):
        if (os.name != "nt" or not isinstance(process.pid, int) or self.processes.get(serial) is not process
                or process.poll() is not None):
            return
        hwnd = mirror_window.find_window(process)
        pos = mirror_window.normal_position(hwnd)
        if pos is None:
            if retry and not self.closing:
                self.after(125, lambda: self.remember_video(serial, process, retry-1))
            return
        saved = self.config_data["video_positions"]
        if getattr(process, "_position_ready", False) is not True:
            process._position_ready = True
            if mirror_window.restore_position(hwnd, saved.get(serial)):
                return
        if saved.get(serial) != pos:
            saved[serial] = pos
            self.save_positions()

    def start_mirror(self):
        device = self.selected_device()
        if not device: return
        if device.state != "device":
            self.status.configure(text="无法投屏：设备尚未完成 ADB 授权。当前状态：" + device.state)
            return
        if device.serial in self.processes and self.processes[device.serial].poll() is None: return
        command = self.build_command(device)
        self.log("启动: " + " ".join(command))
        try:
            self.processes[device.serial] = self.launch_scrcpy(command, device.serial)
        except OSError as exc:
            self.status.configure(text="无法启动投屏，请检查工具路径")
            self.log(f"启动失败：{exc}")
            return
        mirror_window.watch_escape(self.processes[device.serial], self.log)
        if not self.fullscreen.get():
            self.remember_video(device.serial, self.processes[device.serial], retry=32)
        self.projection_keys.sync()
        video = self.processes[device.serial]
        video.quality = self.preset.get()
        video.active_crop = self.crops.get(device.serial)
        if video.active_crop and os.name == "nt" and isinstance(video.pid, int):
            self.watch_crop_edge(video)
        if isinstance(video.pid, int):
            self.watch_power(device.serial, video)
        self.status.configure(text=f"正在投屏 · {device.model or device.serial}")
        if self.audio.get() and not self.running(self.audio_processes, device.serial):
            self.queue_audio(device.serial)
        self.remember_connection(device)
        self.update_device_row(device.serial)

    @staticmethod
    def input_check_result(code, output):
        if "INJECT_EVENTS" in output:
            return "系统拒绝模拟输入。请在「此设备的鼠标」选择 HID 触控后重新投屏；已使用 HID 触控时可忽略此提示。"
        if code or output.strip():
            return "无法确认输入权限，请查看运行日志"
        return "系统未拒绝测试按键，请在投屏窗口验证点击"

    def diagnose_control(self):
        device = self.selected_device()
        if not device:
            return
        self.log_separator("控制诊断")
        self.set_action_busy("diagnostic", True, "正在执行控制诊断…")
        def work():
            runner = CommandRunner(self.log)
            checks = [
                ("Android SDK", [self.adb, "-s", device.serial, "shell", "getprop", "ro.build.version.sdk"]),
                ("厂商", [self.adb, "-s", device.serial, "shell", "getprop", "ro.product.manufacturer"]),
                ("USB 调试", [self.adb, "-s", device.serial, "shell", "settings", "get", "global", "adb_enabled"]),
                ("开发者选项", [self.adb, "-s", device.serial, "shell", "settings", "get", "global", "development_settings_enabled"]),
            ]
            for name, command in checks:
                code, output = runner.run(command)
                self.log(f"{name}: {output or ('命令失败，返回码=' + str(code))}")
            # KEYCODE_UNKNOWN exercises Android's injection permission without a navigation action.
            code, output = runner.run([self.adb, "-s", device.serial, "shell", "input", "keyevent", "0"])
            result = f"{device.model or device.serial} · {self.input_check_result(code, output)}"
            self.log(result)
            self.after(0, lambda: self.set_action_busy("diagnostic", False, result))
        threading.Thread(target=work, daemon=True).start()

    def watch_crop_edge(self, process):
        # Sample only this session's visible client. Do not install a mouse hook.
        user = mirror_window.user
        last = None
        held = False
        def check():
            nonlocal last, held
            if self.closing or process.poll() is not None or process in self.stopping:
                return
            hwnd = mirror_window.find_window(process)
            if not hwnd or not mirror_window.foreground(hwnd):
                held, last = False, None
                self.after(180, check)
                return
            down = bool(user.GetAsyncKeyState(1) & 0x8000)
            if down and not held:
                pt, rect = mirror_window.wt.POINT(), mirror_window.wt.RECT()
                now = time.monotonic()
                prev, last = last, None
                if (user.GetCursorPos(mirror_window.ct.byref(pt)) and user.WindowFromPoint(pt) == hwnd
                        and user.ScreenToClient(hwnd, mirror_window.ct.byref(pt))
                        and user.GetClientRect(hwnd, mirror_window.ct.byref(rect))):
                    x, y = pt.x, pt.y
                    if 0 <= min(x, y, rect.right-x, rect.bottom-y) <= self.px(12):
                        if (prev and now-prev[0] <= user.GetDoubleClickTime()/1000
                                and max(abs(x-prev[1]), abs(y-prev[2])) <= self.px(6)):
                            self.restore_full_view(process)
                            if process in self.stopping:
                                return
                        last = now, x, y
            held = down
            self.after(16, check)
        check()

    def restore_full_view(self, process):
        if vars(process).get("active_crop"):
            self.change_region(process, None)

    def change_region(self, process, region):
        serial = next((key for key, value in self.processes.items() if value is process), None)
        if not serial or process in self.stopping or process.poll() is not None:
            return
        previous = vars(process).get("active_crop")
        if previous and previous != region and desktop_share.active(process):
            scope = "新选区" if region else "完整手机画面"
            if not messagebox.askokcancel("更改远程分享范围",
                    f"访客将看到{scope}，原来的控制权限会收回。继续切换吗？", parent=self):
                return
            if self.processes.get(serial) is not process or process in self.stopping or process.poll() is not None:
                return
        page = self.projection_keys.page
        if self.region_overlay and self.region_overlay.process is process:
            self.region_overlay.close()
        process.restore_view = ("mini" if hasattr(page, "options") else "web") if page and page.video.process is process else "normal"
        if process.restore_view != "normal":
            self.projection_keys.leave(restore=False)
        desktop_share.pause(process, region)
        if region:
            self.last_regions[serial] = region
            self.crops[serial] = region
        else:
            self.crops.pop(serial, None)
        self.stopping.add(process)
        self.status.configure(text="正在切换局部投屏…" if region else "正在恢复完整界面…")
        mirror_window.close_video(process)

    def stop_mirror(self):
        device = self.selected_device()
        if device and device.serial in self.processes:
            desktop_share.stop(self.processes[device.serial])
            vars(self.processes[device.serial]).pop("restore_view", None)
            self.remember_video(device.serial, self.processes[device.serial])
            self.stopping.add(self.processes[device.serial])
            mirror_window.close_video(self.processes[device.serial])
            self.log("已停止投屏: " + device.serial)
            self.status.configure(text="正在停止投屏会话…")
            self.after(0, lambda: self.update_device_row(device.serial))

    def stop_all_sessions(self):
        stopped = 0
        self.record_wait.clear()
        for video in self.processes.values():
            vars(video).pop("restore_view", None)
        for key in list(self.audio_processes):
            self.stop_audio(key)
        for process in list(self.app_windows.values()):
            if process.poll() is None:
                self.stopping.add(process)
                mirror_window.close_video(process)
                stopped += 1
        for serial, process in list(self.processes.items()):
            desktop_share.stop(process)
            self.stop_audio(serial)
            if process.poll() is None:
                self.remember_video(serial, process)
                self.stopping.add(process)
                mirror_window.close_video(process)
                stopped += 1
        for serial, process in list(self.recordings.items()):
            if process.poll() is None:
                self.request_recording_stop(process)
                stopped += 1
        if stopped:
            self.log(f"正在停止全部会话（{stopped} 个）")
            self.status.configure(text=f"正在停止全部会话（{stopped} 个）")
        else:
            self.status.configure(text="当前没有运行中的会话")
        for device in self.devices:
            self.update_device_row(device.serial)

    def disconnect_wireless(self):
        device = self.selected_device()
        if not device:
            return
        if device.transport != "Wi-Fi":
            self.status.configure(text="当前选中的是 USB 设备，没有 Wi-Fi ADB 连接可断开")
            return
        self.disconnecting.add(device.serial)
        self.retries.pop(device.serial, None)
        self.retry_notice()
        def work():
            code, output = CommandRunner(self.log).run([self.adb, "disconnect", device.serial])
            def done():
                if code:
                    self.disconnecting.discard(device.serial)
                    self.set_network_hint("断开失败：" + (output or "ADB 命令失败"), "error")
                else:
                    self.refresh_devices()
            self.after(0, done)
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def capture_name(device, extension):
        model = re.sub(r"[^\w-]+", "_", device.model or "").strip("_")[:64] or "Android"
        return f"{model}_{datetime.now():%Y%m%d_%H%M%S}.{extension}"

    def capture_screenshot(self):
        device = self.selected_device()
        if not device or device.state != "device":
            self.status.configure(text="截图需要已连接并授权的设备")
            return
        if device.serial in self.screenshot_jobs or "screenshot" in self.busy:
            self.status.configure(text="截图正在处理中，请检查保存窗口")
            return
        self.screenshot_jobs.add(device.serial)
        self.set_action_busy("screenshot", True, "正在截图…")
        name = self.capture_name(device, "png")
        command = [self.adb, "-s", device.serial, "exec-out", "screencap", "-p"]
        owner = self.winfo_id()
        result_queue = queue.SimpleQueue()

        def work():
            try:
                for attempt in range(2):
                    try:
                        result = subprocess.run(command, capture_output=True, timeout=10,
                                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                        data = result.stdout
                        if not result.returncode and data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB\x60\x82"):
                            break
                        if attempt:
                            raise ValueError("没有收到完整的 PNG，请检查手机连接")
                    except subprocess.TimeoutExpired:
                        if attempt:
                            raise
                    self.log("截图未就绪，稍后重试一次")
                    time.sleep(.3)
            except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
                result_queue.put((None, False, str(exc)))
                return
            copied = False
            try:
                bitmap = shot_editor.dib(shot_editor.decode(data))
                for attempt in range(5):
                    if shot_editor.put_clipboard(owner, bitmap):
                        copied = True
                        break
                    if attempt < 4:
                        time.sleep(.045)
            except Exception:
                pass  # The original PNG can still be saved.
            result_queue.put((data, copied, None))

        def complete():
            try:
                data, copied, error = result_queue.get_nowait()
            except queue.Empty:
                self.after(16, complete)
                return
            if error:
                self.finish_capture(device.serial, "截图失败：" + error)
                messagebox.showerror("截图失败", error)
                return
            self.offer_screenshot(device.serial, name, data, copied)

        threading.Thread(target=work, daemon=True).start()
        self.after(0, complete)

    def offer_screenshot(self, serial, name, data, copied):
        self.last_capture_serial = serial
        self.last_capture = (name, data)
        self.edit_shot_button.configure(text="编辑截图" if copied else "未复制 · 编辑截图")
        if not self.edit_shot_button.winfo_manager():
            self.edit_shot_button.pack(side="right", before=self.status, padx=self.px(7))
        if not copied:
            self.log("未能复制图片，仍可在编辑器中保存或重新复制")
        self.finish_capture(serial, "已复制截图，正在编辑" if copied else "正在编辑新截图")
        self.edit_last_screenshot()

    def edit_last_screenshot(self):
        if not self.last_capture:
            self.status.configure(text="请先截取手机画面")
            return
        name, data = self.last_capture
        win = self.new_dialog(("edit", id(data)))
        if win is not None:
            try:
                shot_editor.Editor(self, win, name, data)
            except Exception as exc:
                win.destroy()
                messagebox.showerror("编辑截图", f"无法打开编辑器，请检查图像组件。\n{exc}")

    def finish_capture(self, serial, text):
        if serial is not None:
            self.screenshot_jobs.discard(serial)
            self.set_action_busy("screenshot", bool(self.screenshot_jobs))
        self.status.configure(text=text)
        self.log(text)

    @staticmethod
    def save_media(target, data):
        # Avoid truncating a previous file on a failed copy or full disk.
        source = data if isinstance(data, Path) else None
        if source:
            if source.resolve() == target.resolve():
                return
            try:
                os.replace(source, target)
                return
            except OSError:
                pass  # Cross-volume save
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temp = Path(stream.name)
        try:
            if source:
                shutil.copyfile(source, temp)
            else:
                temp.write_bytes(data)
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
        if source:
            try:
                source.unlink()
            except OSError:
                pass  # Destination is already complete.

    def prompt_media_path(self, name, *, video=False):
        kind = "录制" if video else "截图"
        ext = Path(name).suffix
        key = "recording_directory" if video else "screenshot_directory"
        folder = Path(self.config_data.get(key) or Path.home() / ("Videos" if video else "Pictures"))
        # A separate tool owner prevents the native dialog from raising the dashboard.
        owner = tk.Toplevel(self)
        owner.withdraw()
        owner.attributes("-alpha", 0)
        if os.name == "nt":
            owner.attributes("-toolwindow", True)
        x, y = self.winfo_pointerxy()
        owner.geometry(f"1x1{x:+d}{y:+d}")
        owner.attributes("-topmost", True)
        owner.deiconify()
        owner.lift()
        owner.update_idletasks()
        try:
            while True:
                path = filedialog.asksaveasfilename(parent=owner, title="保存" + kind, initialfile=name,
                        initialdir=str(folder if folder.is_dir() else Path.home()), defaultextension=ext,
                        filetypes=[(ext[1:].upper(), "*" + ext)], confirmoverwrite=True)
                if not path:
                    return None
                target = Path(path)
                if target.suffix.lower() == ext:
                    return target
                messagebox.showwarning("文件格式", f"请使用 {ext} 扩展名", parent=owner)
        finally:
            owner.destroy()

    def save_recording(self, name, data):
        self.pending_saves += 1
        try:
            target = self.prompt_media_path(name, video=True)
            if not target:
                messagebox.showinfo("已保留录制", f"录制仍保留在：\n{data}")
                self.finish_capture(None, f"已保留录制：{data}")
                return
        except (tk.TclError, OSError) as exc:
            self.finish_capture(None, f"保存窗口无法打开：{exc}。录制保留在 {data}")
            return
        finally:
            self.pending_saves -= 1
        self.write_media(None, target, data)

    def write_media(self, serial, target, data, copied=False):
        video = isinstance(data, Path)
        kind = "录制" if video else "截图"
        key = "recording_directory" if video else "screenshot_directory"
        self.pending_saves += 1

        def finish(text):
            self.pending_saves -= 1
            self.finish_capture(serial, ("已复制到剪贴板 · " if copied else "") + text)

        def work():
            try:
                self.save_media(target, data)
            except OSError as exc:
                msg = f"{kind}保存失败：{exc}" + (f"\n原文件保留在 {data}" if video else "")
                self.after(0, lambda: (finish(msg), messagebox.showerror("保存失败", msg)))
                return
            def done():
                self.config_data[key] = str(target.parent)
                self.save_config()
                finish(f"{kind}已保存：{target}")
            self.after(0, done)
        threading.Thread(target=work, daemon=True).start()

    def record_format(self):
        return "mkv" if self.config_data.get("recording_format") == "mkv" else "mp4"

    def record_screen(self):
        device = self.selected_device()
        if not device or device.state != "device":
            self.status.configure(text="录制需要已连接并授权的设备")
            return
        if device.serial in self.recordings:
            self.status.configure(text="正在保存上一段录制，请稍候")
            return
        serial = device.serial
        if serial in self.record_wait:
            self.record_wait.pop(serial)
            self.status.configure(text="已取消等待录制")
            self.update_actions()
            return
        video = self.audio_video(serial)
        if video and isinstance(video.pid, int) and not mirror_window.find_window(video):
            token = self.record_wait[serial] = object()
            self.status.configure(text="等待投屏窗口就绪后开始录制，再点一次取消")
            self.update_actions()
            def wait(left=80):
                if self.closing or self.record_wait.get(serial) is not token:
                    return
                if self.selected_device_silent() != device or video.poll() is not None or not left:
                    self.record_wait.pop(serial)
                    self.status.configure(text="已取消录制，设备已切换或投屏窗口未就绪")
                    self.update_actions()
                elif mirror_window.find_window(video):
                    self.record_wait.pop(serial)
                    self.record_screen()
                else:
                    self.after(150, wait, left-1)
            self.after(150, wait)
            return
        self.status.configure(text="正在准备录制…")
        ext = self.record_format()
        name = self.capture_name(device, ext)
        folder = Path.home() / "Videos" / APP_NAME / "待保存"
        path = folder / f"{Path(name).stem}_{uuid.uuid4().hex[:10]}.{ext}"
        limit = self.config_data.get("recording_limit", 0)
        settings = RecordingSettings(str(path), ext, limit if type(limit) is int and 0 <= limit <= 86400 else 0,
                                     bool(self.config_data.get("recording_audio", False)))
        serial = device.serial
        try:
            folder.mkdir(parents=True, exist_ok=True)
            self.recording_paths[serial] = settings.path
            self.recording_names[serial] = name
            self.recording_errors[serial] = []
            self.recordings[serial] = self.launch_scrcpy(self.build_command(device, settings), serial, "录制")
        except OSError as exc:
            self.recording_paths.pop(serial, None)
            self.recording_names.pop(serial, None)
            self.recording_errors.pop(serial, None)
            self.status.configure(text=f"录制启动失败：{exc}")
            return
        rec = self.recordings[serial]
        rec.record_started = time.monotonic()
        rec.record_limit = settings.duration
        self.update_record_clock()
        self.status.configure(text="正在录制，再次点击录制按钮停止并另存")
        self.update_device_row(serial)

    def open_recording_settings(self, device=None):
        body = self.dialog_body("录制设置")
        if body is None:
            return
        fmt = tk.StringVar(value=self.record_format().upper())
        duration = tk.StringVar(value=str(self.config_data.get("recording_limit", 0)))
        audio = tk.BooleanVar(value=bool(self.config_data.get("recording_audio", False)))
        ttk.Label(body, text="视频格式").pack(anchor="w")
        ttk.Combobox(body, values=("MP4", "MKV"), textvariable=fmt, state="readonly").pack(fill="x", pady=(4, 12))
        ttk.Label(body, text="自动停止（秒），填 0 为手动停止").pack(anchor="w")
        ttk.Entry(body, textvariable=duration).pack(fill="x", pady=(4, 10))
        Switch(body, "录制设备声音", audio).pack(anchor="w")
        indicator = tk.BooleanVar(value=self.config_data.get("record_indicator", True))
        Switch(body, "在投屏左上角显示录制时长和大小", indicator).pack(anchor="w", pady=self.px(6))
        ttk.Label(body, text="录制结束后再选择保存位置。", style="Sub.TLabel").pack(anchor="w", pady=10)
        def apply():
            try:
                seconds = int(duration.get())
                if not 0 <= seconds <= 86400:
                    raise ValueError
            except ValueError:
                messagebox.showwarning("录制时长", "请输入 0 到 86400 的整数", parent=body.master)
                return
            self.config_data.update(recording_limit=seconds, recording_format=fmt.get().lower(),
                                    recording_audio=audio.get(), record_indicator=indicator.get())
            self.update_record_clock()
            self.save_config()
            body.master.destroy()
        self.make_button(body, "保存设置", apply, style="Primary.TButton").pack(fill="x")
        self.position_device(body.master, device.serial if device else self.option_serial)

    def stop_recording(self):
        device = self.selected_device()
        if device and device.serial in self.recordings:
            self.request_recording_stop(self.recordings[device.serial])
            self.status.configure(text="正在结束录制并校验文件…")

    def request_recording_stop(self, process):
        if process in self.stopping or process.poll() is not None:
            return
        self.stopping.add(process)
        self.update_record_clock()
        self.update_actions()
        def work():
            try:
                if os.name == "nt":
                    # Run in a separate console-free process, including when launched by BAT.
                    import multiprocessing
                    helper = multiprocessing.get_context("spawn").Process(
                        target=signal_recording, args=(process.pid,))
                    helper.start()
                    helper.join(4)
                    if helper.exitcode != 0:
                        raise OSError("无法通知录制进程")
                else:
                    process.send_signal(signal.SIGINT)
                process.wait(timeout=8)
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                if process.poll() is None:
                    self.log(f"录制停止失败，保留原文件：{exc}")
                    def retry():
                        self.stopping.discard(process)
                        self.update_actions()
                        self.status.configure(text="未能停止录制，请再次点击停止")
                    self.after(0, retry)
        threading.Thread(target=work, daemon=True).start()

    def launch_scrcpy(self, command, serial, kind="投屏"):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        startup = None
        if kind == "录制" and os.name == "nt":
            flags = subprocess.CREATE_NEW_CONSOLE
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
        env = os.environ.copy()
        env["ADB"] = self.adb
        env.pop("MIRRORDESK_CHANNEL", None)
        if kind == "投屏" and command[0] == str(self.direct_client()) and "--no-control" not in command:
            env["MIRRORDESK_CHANNEL"] = desktop_share.channel()
        if kind == "声音" and self.config_data.get("audio_mode") == "winmm":
            env["SDL_AUDIO_DRIVER"] = "winmm"
        touch = kind == "投屏" and self.device_mouse(serial) == "touch"
        if touch:
            server = self.direct_client().with_name("scrcpy-server-touch")
            if not server.is_file():
                raise FileNotFoundError("缺少 HID 触控组件，请完整解压便携包")
            env["SCRCPY_SERVER_PATH"] = str(server)
        elif command[0] == str(self.direct_client()) and "--prefer-text" in command:
            # Use the synchronous paste handler only with our desktop IME client.
            env["SCRCPY_SERVER_PATH"] = str(self.direct_client().with_name("scrcpy-server-ime"))
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, text=False, creationflags=flags,
                                   startupinfo=startup, env=env)
        process.hid_touch = touch
        process.share_channel = env.get("MIRRORDESK_CHANNEL")
        process.share_serial = serial
        threading.Thread(target=self.read_process_output, args=(process, serial, kind), daemon=True).start()
        return process

    def fit_embedded(self, process, frame):
        page = self.projection_keys.page
        if page and page.video.process is process and vars(process).get("video_size") == frame:
            w, h = map(int, frame.split("x"))
            if w and h:
                page.video.ratio = w/h
                if hasattr(page, "zoom"):
                    page.layout()
                else:
                    page.resize(page.window.winfo_width(),page.window.winfo_height())

    def mini_input(self, process, delta):
        page = self.projection_keys.page
        if page and page.video.process is process and hasattr(page, "zoom"):
            page.zoom(delta)

    def read_process_output(self, process, serial, kind="投屏"):
        for raw_line in iter(process.stdout.readline, b""):
            line = decode_output(raw_line).strip()
            if line:
                if kind == "投屏":
                    mini = re.fullmatch(r"MirrorDesk Mini: (-1|0|1)", line)
                    if mini:
                        if not self.closing:
                            self.after(0, self.mini_input, process, int(mini[1]))
                        continue
                    texture = re.search(r"Texture:\s*(\d+x\d+)", line)
                    if texture:
                        process.video_size = texture[1]
                        if not self.closing:
                            self.after(0, self.fit_embedded, process, texture[1])
                    fps = re.search(r"(\d+)\s+fps\b(?:\s*\(\+(\d+) frames skipped\))?", line, re.I)
                    if fps:
                        process.live_fps = (time.monotonic(), fps[1], fps[2] or "0")
                        continue
                self.log(f"scrcpy[{serial}][{kind}]: {line}")
                if kind == "投屏":
                    power = re.search(r"Device display turned (off|on)\b", line, re.I)
                    if power:
                        self.events.put(("panel", (serial, process, power[1].lower() == "off")))
                if kind == "录制":
                    self.recording_errors.setdefault(serial, []).append(line)
        process.stdout.close()
        code = process.wait()
        desktop_share.process_exited(process)
        if code not in (0, None):
            self.log(f"scrcpy[{serial}][{kind}] 已退出，返回码={code}")
        verified = None
        if kind == "录制":
            try:
                verified = self.verify_recording(serial, code)
            except OSError as exc:
                self.log(f"无法检查录制文件：{exc}")
        def finish():
            if kind == "应用投屏":
                key = next((k for k, proc in self.app_windows.items() if proc is process), None)
                if key is not None:
                    self.app_windows.pop(key)
                    self.sync_audio_video(serial)
                    ok = not code or process in self.stopping
                    self.status.configure(text="应用窗口已关闭" if ok else "应用投屏失败，请检查手机是否支持副屏或查看运行日志")
                    self.update_actions()
                self.stopping.discard(process)
                return
            if kind == "声音":
                self.audio_exited(serial, process, code)
                return
            sessions = self.recordings if kind == "录制" else self.processes
            if sessions.get(serial) is process:
                sessions.pop(serial, None)
                if kind == "投屏":
                    self.projection_keys.sync()
                    self.sync_audio_video(serial)
                    self.fullscreen_requests.pop(serial, None)
                    self.fullscreen_enabled.pop(serial, None)
                    if self.option_serial == serial:
                        self.fullscreen.set(False)
                    self.panel_requests.pop(serial, None)
                    self.panel_off.pop(serial, None)
                    if self.option_serial == serial:
                        self.screen_off.set(False)
                    success = not code or process in self.stopping
                    self.status.configure(text="投屏已结束" if success else "投屏异常退出，请查看运行日志")
                    restore = vars(process).pop("restore_view", None)
                    # Only roll back a live region switch that failed before its
                    # first frame. Never expand a standalone crop to full screen.
                    rollback = vars(process).pop("crop_rollback", None)
                    failed_switch = (rollback and not success and code != 2 and
                                     not vars(process).get("video_size") and
                                     self.crops.get(serial) == vars(process).get("active_crop"))
                    if failed_switch:
                        previous, restore = rollback
                        if previous:
                            self.crops[serial] = previous
                        else:
                            self.crops.pop(serial, None)
                        self.log("局部投屏启动失败，已还原切换前的选区")
                    if restore and not self.closing:
                        flags = vars(process).get("view_flags")
                        if flags:
                            self.panel_off[serial], self.fullscreen_enabled[serial] = flags
                            if self.option_serial == serial:
                                self.screen_off.set(flags[0])
                                self.fullscreen.set(flags[1])
                        self.start_serial(serial)
                        new_video = self.processes.get(serial)
                        desktop_share.resume(process, new_video)
                        if new_video:
                            if failed_switch:
                                self.status.configure(text="局部投屏失败，正在恢复原画面，请重新框选")
                            elif self.crops.get(serial) and not vars(process).get("reconfigure"):
                                new_video.crop_rollback = (vars(process).get("active_crop"), restore)
                            def reopen(attempt=0):
                                if (self.closing or self.processes.get(serial) is not new_video
                                        or self.option_serial != serial or new_video.poll() is not None
                                        or new_video in self.stopping or self.projection_keys.page):
                                    return
                                hwnd = mirror_window.find_window(new_video)
                                if hwnd:
                                    if restore == "mini":
                                        self.projection_keys.toggle_mini(new_video)
                                    elif restore == "web":
                                        self.projection_keys.apply(new_video, True)
                                    else:
                                        mirror_window.raise_restored_video(hwnd)
                                elif attempt < 50:
                                    self.after(100, reopen, attempt+1)
                            self.after(300, reopen)
            self.stopping.discard(process)
            self.update_device_row(serial)
            if kind == "录制":
                self.update_record_clock()
                name = self.recording_names.pop(serial, None)
                self.recording_paths.pop(serial, None)
                self.recording_errors.pop(serial, None)
                if verified and name:
                    self.save_recording(name, verified)
                elif not self.closing:
                    self.status.configure(text="录制未生成有效视频，请降低画质或关闭独立应用窗口后重试")
        if not self.closing:
            self.after(0, finish)

    def verify_recording(self, serial, exit_code):
        path = self.recording_paths.get(serial, "")
        if not path:
            return
        output = Path(path)
        if not output.is_file():
            details = self.recording_failure_details(serial, exit_code)
            self.log(f"录制失败：未生成文件 {path}。{details}")
            self.after(0, lambda: self.status.configure(text="录制失败：未生成文件"))
            return
        size = output.stat().st_size
        if size <= 0:
            self.log(f"录制失败：文件为空 {path}。{self.recording_failure_details(serial, exit_code)}")
            self.after(0, lambda: self.status.configure(text="录制失败：文件为空"))
            return
        valid, detail = self.check_recording_container(output)
        if not valid:
            self.log(f"录制失败：文件结构检查未通过 {path}（{size} bytes）。{detail}")
            self.after(0, lambda: self.status.configure(text="录制失败：视频文件无效"))
            return
        self.log(f"录制文件已完成并通过本地检查: {path} ({size} bytes)。{detail}")
        return output

    @staticmethod
    def check_recording_container(path):
        """Perform a lightweight container check without external codecs/tools."""
        try:
            size = path.stat().st_size
            with path.open("rb") as stream:
                head = stream.read(min(size, 1024 * 1024))
                tail = b""
                if size > len(head):
                    stream.seek(max(0, size - 1024 * 1024))
                    tail = stream.read(1024 * 1024)
            suffix = path.suffix.lower()
            if suffix == ".mp4":
                if len(head) < 12 or b"ftyp" not in head[:256]:
                    return False, "MP4 缺少 ftyp 头"
                combined = head + tail
                if b"mdat" not in combined:
                    return False, "MP4 缺少媒体数据区 mdat"
                if b"moov" not in combined:
                    return False, "MP4 缺少索引区 moov，文件可能未正常结束"
                return True, "MP4 头、媒体数据和索引区正常"
            if suffix == ".mkv":
                if not head.startswith(b"\x1a\x45\xdf\xa3"):
                    return False, "MKV 缺少 EBML 文件头"
                if b"\x18\x53\x80\x67" not in head:
                    return False, "MKV 缺少 Segment 区域"
                return True, "MKV EBML 头和 Segment 正常"
            return False, "不支持的录制文件格式：" + (suffix or "无扩展名")
        except OSError as exc:
            return False, "读取录制文件失败：" + str(exc)

    def recording_failure_details(self, serial, exit_code):
        lines = self.recording_errors.get(serial, [])[-3:]
        detail = " | ".join(lines)
        if detail:
            return "scrcpy: " + detail
        return f"scrcpy 返回码={exit_code}" if exit_code not in (0, None) else "请检查保存目录权限、磁盘空间和设备连接。"

    def run_device_command(self, device, command, action_key=None, status="正在执行设备命令…", callback=None, timeout=30):
        if not device or device.state != "device":
            self.status.configure(text="当前设备不可用，请选择已连接并授权的手机")
            return
        if action_key:
            self.set_action_busy(action_key, True, status)
        def work():
            code, output = CommandRunner(self.log).run([self.adb, "-s", device.serial] + command, timeout=timeout)
            def done():
                if action_key:
                    self.set_action_busy(action_key, False)
                if callback:
                    callback(code, output)
                else:
                    self.status.configure(text="命令完成" if code == 0 else f"命令失败：{output or 'ADB 返回码 ' + str(code)}")
            self.after(0, done)
        threading.Thread(target=work, daemon=True).start()

    def load_device_info(self):
        device = self.selected_device_silent()
        if not device:
            return
        if device.state != "device":
            self.status.configure(text="设备未授权，无法读取设备信息")
            return
        self.set_action_busy("device_info", True, "正在读取设备信息…")
        def work():
            runner = CommandRunner(self.log)
            queries = {
                "型号": ["shell", "getprop", "ro.product.model"],
                "Android": ["shell", "getprop", "ro.build.version.release"],
                "分辨率": ["shell", "wm", "size"],
                "电量": ["shell", "dumpsys", "battery"],
            }
            info = {}
            for name, command in queries.items():
                code, output = runner.run([self.adb, "-s", device.serial] + command)
                info[name] = output.strip() if code == 0 and output.strip() else "不可用"
            battery = re.search(r"level:\s*(\d+)", info["电量"])
            battery_text = (battery.group(1) + "%") if battery else info["电量"].replace("\n", " ")[:70]
            resolution = info["分辨率"].splitlines()[-1].replace("Physical size:", "").strip()
            details = f"序列号：{device.serial}\n状态：{device.state}    连接：{device.connection}\n型号：{info['型号']}\nAndroid：{info['Android']}    分辨率：{resolution}\n电量：{battery_text}\n会话：{self.session_label(device.serial)}"
            self.log("设备信息：" + details.replace("\n", " | "))
            self.after(0, lambda: self.show_device_info(device.serial, details))
        threading.Thread(target=work, daemon=True).start()

    def show_device_info(self, serial, details):
        selected = self.selected_device_silent()
        if not selected or selected.serial != serial:
            self.set_action_busy("device_info", False)
            return
        messagebox.showinfo("设备信息", details, parent=self.utilities_window if getattr(self, "utilities_window", None)
                            and self.utilities_window.winfo_exists() else self)
        self.status.configure(text="设备信息已更新")
        self.set_action_busy("device_info", False)

    def media_visibility(self, event):
        if event.widget is self:
            self.schedule_media(100)

    def schedule_media(self, delay=0):
        self.media_version += 1
        if self.media_timer is not None:
            self.after_cancel(self.media_timer)
            self.media_timer = None
        if self.media_buttons and self.media_serial and not self.closing and self.winfo_viewable():
            self.media_timer = self.after(delay, self.query_media)

    def query_media(self):
        self.media_timer = None
        if self.media_busy or self.closing or not self.media_serial or not self.winfo_viewable():
            return
        self.media_busy = True
        version = self.media_version
        serial, adb = self.media_serial, self.adb
        local = self.device_watch.connected.is_set()

        def work():
            output = None
            if local:
                try:
                    output = read_status(serial, MEDIA_QUERY)
                except (OSError, EOFError):
                    pass
            if output is None:
                code, output = CommandRunner(lambda _: None).run(
                    [adb, "-s", serial, "shell", MEDIA_QUERY], timeout=3)
                if code:
                    output = ""
            self.events.put(("media", (version, media_playing(output))))

        threading.Thread(target=work, daemon=True).start()

    def media_result(self, version, playing):
        self.media_busy = False
        if version == self.media_version:
            if time.monotonic() < self.media_grace and playing is not self.media_playing:
                # Some players publish their old state briefly after handling a key.
                self.schedule_media(300)
                return
            self.media_grace = 0
            self.set_media_icon(playing)
            self.schedule_media(3000 if playing is not None and self.focus_displayof() is not None else 9000)
        elif self.media_timer is None:
            # Selection or playback changed during the query. Discard the old answer.
            self.schedule_media()

    def phone_action(self, name):
        device = self.selected_device_silent()
        if not device or device.state != "device":
            self.status.configure(text="请先选择已连接的手机")
            return

        request = self.latest_phone_action = object()
        media = PHONE_ACTIONS[name][:2] == ("cmd", "media_session")
        previous = self.media_playing
        if media:
            self.media_action = request
            if name in ("播放", "暂停", "播放/暂停"):
                self.set_media_icon(not previous if name == "播放/暂停" else name == "播放")
                self.media_grace = time.monotonic() + .75
            # Invalidate any read already in flight, even if the command is slow.
            self.schedule_media(1200)

        def report(text):
            if request is not self.latest_phone_action or self.selected_device_silent() != device:
                return
            self.status.configure(text=text)
            if "工具箱" in self.dialogs:
                self.utility_feedback.configure(text=text)

        def complete(code, output):
            failed = code or any(reason in output.lower() for reason in
                                 ("exception", "denied", "unknown command", "error:", "not found"))
            if media and self.media_action is request and device.serial == self.media_serial:
                self.media_action = None
                if failed:
                    self.media_grace = 0
                    self.set_media_icon(previous)
                self.schedule_media(80)
            if failed:
                report(f"手机未能执行“{name}”，请查看日志")
            else:
                report(f"已发送“{name}”指令")

        report(f"正在执行“{name}”…")
        self.run_device_command(device, ["shell", *PHONE_ACTIONS[name]], callback=complete)

    def power_key(self, long=False, expected=None):
        device = self.selected_device_silent()
        if not device or device.state != "device":
            return
        serial = device.serial
        video = self.processes.get(serial)
        if not video or video.poll() is not None or (expected is not None and video is not expected):
            return
        if self.panel_off.get(serial):
            if not long:
                self.wake_phone(serial, video)
                return
            self.request_panel(serial, video, False)
        if getattr(video, "hid_touch", False) is True:
            if not mirror_window.hid_power(video, long):
                self.status.configure(text="无法发送电源键，请检查投屏窗口")
            return
        args = ["shell", "input", "keyevent"]
        if long:
            args.append("--longpress")
        self.run_device_command(device, args + ["KEYCODE_POWER"], timeout=5)

    def scroll_command(self, serial, *args):
        code, text = CommandRunner(lambda _: None).run(
            [self.adb, "-s", serial, "shell", *map(str, args)], timeout=3)
        if code:
            raise RuntimeError(text or f"ADB 返回码 {code}")
        return text

    def send_keyevent(self, keycode):
        device = self.selected_device()
        if device and device.state == "device" and self.running(self.processes, device.serial):
            video = self.processes[device.serial]
            if keycode == 187:
                now = time.monotonic()
                if now - vars(video).get("_last_recents", -1) < .4:
                    return
                video._last_recents = now
            if mirror_window.phone_key(self.processes[device.serial], keycode):
                return
        labels = {3: "主页", 4: "返回", 187: "多任务"}
        self.run_device_command(device, ["shell", "input", "keyevent", str(keycode)], status=f"正在发送{labels.get(keycode, '按键')}…")

    def set_device_screen(self, turn_on):
        device = self.selected_device()
        if device and self.running(self.processes, device.serial):
            self.screen_off.set(not turn_on)
            self.screen_changed()
            return
        command = ["shell", "input", "keyevent", "KEYCODE_WAKEUP" if turn_on else "KEYCODE_SLEEP"]
        self.run_device_command(device, command, status="正在亮屏…" if turn_on else "正在息屏…")

    def toggle_video_fullscreen(self):
        device = self.selected_device_silent()
        if not device or not self.running(self.processes, device.serial):
            self.status.configure(text="请先开始投屏，再切换全屏")
            return
        if device.serial in self.fullscreen_requests:
            return
        now = time.monotonic()
        if now - self.__dict__.get("_fullscreen_time", -1) < .35:
            return
        self._fullscreen_time = now
        self.fullscreen.set(not self.fullscreen.get())
        self.fullscreen_changed()

    def open_keyboard(self):
        device = self.selected_device()
        if not device or device.state != "device":
            self.status.configure(text="请先连接手机并允许 USB 调试")
            return
        existing = getattr(self, "keyboard_window", None)
        if existing and existing.winfo_exists():
            if self.keyboard_serial != device.serial:
                existing.lift()
                self.status.configure(text="请先关闭另一台设备的键盘输入窗口")
                return
            self.position_keyboard(force=True)
            return
        # A normal, unowned top-level stays available when the dashboard is minimized.
        dialog = self.keyboard_window = tk.Toplevel(self, bg="white")
        dialog.withdraw()
        self.keyboard_serial = device.serial
        self.keyboard_anchor = None
        self.keyboard_hidden = False
        self.keyboard_last = None
        self.keyboard_pinned = False
        dialog.title("键盘输入 · " + (device.model or device.serial))
        if os.name == "nt":
            dialog.attributes("-toolwindow", True)
        dialog.attributes("-alpha", .85)
        def close_keyboard(_event=None):
            self.remember_keyboard()
            dialog.destroy()
        dialog.protocol("WM_DELETE_WINDOW", close_keyboard)
        dialog.bind("<Escape>", close_keyboard)
        p = self.px
        dialog.minsize(p(296), p(108))
        body = ttk.Frame(dialog, padding=(p(10), p(8)))
        body.pack(fill="both", expand=True)
        input_points = 12
        editor = self.keyboard_editor = tk.Text(body, width=24, height=2, font=(FONT, input_points),
                    wrap="char", bd=0, padx=p(8), pady=p(6), highlightthickness=p(1),
                    bg="#f5f6f7", fg="#202d3c", insertbackground="#405575",
                    selectbackground="#d2e0fb", selectforeground="#1a324c",
                    highlightbackground="#e6e9ed", highlightcolor="#c3cdd9", relief="flat")
        row = ttk.Frame(body)
        row.pack(side="bottom", fill="x", pady=(p(7), 0))
        editor.pack(fill="both", expand=True)
        hint = ttk.Label(row, text="会覆盖剪贴板", foreground="#647285", font=(FONT, 9), width=1)

        def send(event=None):
            current = self.selected_device_silent()
            if not current or current.serial != device.serial or current.state != "device":
                hint.configure(text="请选回原设备")
                return "break"
            process = self.processes.get(device.serial)
            if not process or process.poll() is not None:
                self.start_mirror()
                hint.configure(text="点选手机输入框")
                return "break"
            value = editor.get("1.0", "end-1c")
            if not value:
                hint.configure(text="请先输入文字")
            elif len(value.encode("utf-8")) > 60000:
                hint.configure(text="请分段输入")
            elif not mirror_window.find_window(process):
                hint.configure(text="等待投屏")
            else:
                try:
                    self.clipboard_clear()
                    self.clipboard_append(value)
                    self.last_local_clipboard = value
                    if mirror_window.paste(process):
                        editor.delete("1.0", "end")
                        hint.configure(text="已请求粘贴")
                    else:
                        hint.configure(text="投屏已结束")
                except tk.TclError:
                    hint.configure(text="剪贴板忙")
            return "break"

        def clear():
            editor.delete("1.0", "end")
            hint.configure(text="会覆盖剪贴板")
            editor.focus_set()

        def content_changed(_event=None):
            if not editor.edit_modified():
                return
            editor.edit_modified(False)
            filled = editor.compare("end-1c", ">", "1.0")
            self.keyboard_clear.configure(state="normal" if filled else "disabled")
            if filled:
                hint.configure(text="会覆盖剪贴板")

        self.keyboard_submit = self.make_button(row, "输入  Ctrl+Enter", send, style="Paste.TButton")
        self.keyboard_clear = self.make_button(row, "清空", clear, style="Clear.TButton")
        self.keyboard_clear.state(["disabled"])
        row.columnconfigure(0, weight=1)
        hint.grid(row=0, column=0, sticky="ew")
        self.keyboard_clear.grid(row=0, column=1, padx=p(7), sticky="ns")
        self.keyboard_submit.grid(row=0, column=2, sticky="ns")
        mirror_window.bind_composition_font(editor, FONT, input_points)
        # Dispatch in order so a following Backspace cannot overtake Ctrl+A.
        pending = []
        keycodes = {"BackSpace": "67", "Delete": "112", "space": "62",
                    "Left": "21", "Right": "22", "Up": "19", "Down": "20"}

        def dispatch():
            if not pending or not dialog.winfo_exists():
                return
            process, command = pending[0]
            current = self.selected_device_silent()
            if (self.closing or self.processes.get(device.serial) is not process or process.poll() is not None
                    or not current or current.serial != device.serial or current.state != "device"
                    or not editor.winfo_viewable() or editor.focus_get() is not editor):
                pending.clear()
                return

            def done(code, output):
                if not dialog.winfo_exists():
                    return
                pending.pop(0)
                if code or any(x in output.lower() for x in ("exception", "error", "denied", "unknown", "usage:")):
                    pending.clear()
                    hint.configure(text="按键失败，查看日志")
                elif pending:
                    dispatch()
            self.run_device_command(device, command, callback=done, timeout=3)

        def remote_edit(event):
            if event.state & (1 | 8 | 0x20000) or editor.compare("end-1c", "!=", "1.0"):
                return
            if event.state & 4:
                if event.keysym.lower() != "a":
                    return
                command = ["shell", "cmd", "input", "keycombination", "113", "29"]
            elif event.keysym in keycodes:
                command = ["shell", "input", "keyevent", keycodes[event.keysym]]
            else:
                return
            current = self.selected_device_silent()
            if not current or current.serial != device.serial or current.state != "device":
                return
            process = self.processes.get(device.serial)
            if not process or process.poll() is not None or mirror_window.composing(editor):
                return
            if len(pending) < 8:
                pending.append((process, command))
                if len(pending) == 1:
                    dispatch()
            return "break"

        editor.bind("<KeyPress>", remote_edit)
        editor.bind("<Control-Return>", send)
        editor.bind("<Control-KP_Enter>", send)
        editor.bind("<<Modified>>", content_changed)
        self.position_keyboard(force=True)

        def follow():
            if not dialog.winfo_exists() or self.closing:
                return
            active = self.running(self.processes, device.serial)
            label = "输入  Ctrl+Enter" if active else "开始投屏"
            if self.keyboard_submit.cget("text") != label:
                self.keyboard_submit.configure(text=label)
            self.position_keyboard()
            dialog.follow_timer = dialog.after(200 if active else 500, follow)
        def stop_follow(event):
            if event.widget is dialog and getattr(dialog, "follow_timer", None):
                dialog.after_cancel(dialog.follow_timer)
        dialog.bind("<Destroy>", stop_follow, add=True)
        follow()

    def remember_keyboard(self):
        win = getattr(self, "keyboard_window", None)
        if os.name != "nt" or not win or not win.winfo_exists() or win.state() != "normal":
            return
        pos = mirror_window.normal_position(mirror_window.user.GetAncestor(win.winfo_id(), 2))
        if pos and self.keyboard_last and pos != self.keyboard_last:
            self.config_data["keyboard_position"] = pos
            self.keyboard_pinned = True
            self.save_positions()
        self.keyboard_last = pos

    def position_keyboard(self, force=False):
        win = self.keyboard_window
        self.remember_keyboard()
        process = self.processes.get(self.keyboard_serial)
        hwnd = mirror_window.find_window(process) if process and isinstance(process.pid, int) else None
        owner = mirror_window.user.GetAncestor(hwnd, 2) if hwnd else None
        minimized = owner and mirror_window.user.IsIconic(owner)
        if minimized:
            if force:
                mirror_window.bring_forward(owner)
                minimized = False
            elif win.state() == "normal":
                self.keyboard_hidden = True
                win.withdraw()
                return
        if self.keyboard_hidden and not minimized:
            self.keyboard_hidden = False
            force = True
        if not force and win.state() != "normal":
            return
        bounds = mirror_window.window_bounds(hwnd) if hwnd and not self.keyboard_pinned else None
        moving = bounds and (force or self.keyboard_anchor != bounds)
        if moving:
            (left, top, right, bottom), (x0, y0, x1, y1) = bounds
            width = max(self.px(296), min(right-left-self.px(12), self.px(420)))
            height = max(self.px(108), win.winfo_reqheight())
            x = min(max(x0, (left+right-width)//2), x1-width)
            y = min(max(y0+self.px(32), top+self.px(42)), y1-height-self.px(40))
            win.geometry(f"{width}x{height}+{x}+{y}")
        elif force and not bounds and not self.keyboard_pinned:
            self.center_window(win, 360, 112)
        self.keyboard_anchor = bounds
        if force:
            if owner and not mirror_window.foreground(hwnd):
                mirror_window.bring_forward(owner)
            win.deiconify()
        if os.name == "nt" and (moving or force):
            win.update_idletasks()
            top = mirror_window.user.GetAncestor(win.winfo_id(), 2)
            if force:
                self.keyboard_pinned = mirror_window.restore_position(top, self.config_data.get("keyboard_position"))
            self.keyboard_last = mirror_window.normal_position(top)
        if force:
            win.lift()
            self.keyboard_editor.focus_force()
        if os.name == "nt":
            top = mirror_window.user.GetAncestor(win.winfo_id(), 2)
            front = mirror_window.user.GetForegroundWindow()
            active = bool(owner and front in (owner, top))
            mirror_window.follow_foreground(top, owner, active)

    def send_files(self, paths=None):
        device = self.selected_device()
        if not device or device.state != "device":
            self.status.configure(text="请先选择已连接的手机，再传输文件")
            return False
        if paths is None:
            parent = getattr(self, "utilities_window", None)
            paths = filedialog.askopenfilenames(title=f"发送到 {device.model or device.serial} 的 Download 文件夹",
                                               parent=parent if parent and parent.winfo_exists() else self)
        if not paths:
            return False
        if "file_transfer" in self.busy:
            self.status.configure(text="正在传输文件，请稍候")
            return False
        if device != self.selected_device_silent():
            self.status.configure(text="设备已切换，请重新选择文件")
            return False
        paths = [os.path.normpath(path) for path in paths]
        if not all(Path(path).is_file() for path in paths):
            self.status.configure(text="请选择本机文件，暂不支持文件夹或不存在的文件")
            return False
        self.set_action_busy("file_transfer", True, f"正在发送 {len(paths)} 个文件到手机…")
        mode = file_ops.policy(self.config_data)
        def work():
            runner = CommandRunner(self.log)
            success, skipped, failures = 0, 0, []
            for path in paths:
                code, output = self.push_file(runner, device.serial, Path(path), mode=mode)
                if not code and output == file_ops.SKIPPED:
                    skipped += 1
                elif code == 0:
                    success += 1
                else:
                    failures.append(f"{Path(path).name}: {output or 'ADB 返回码 ' + str(code)}")
            def done():
                self.set_action_busy("file_transfer", False)
                if failures:
                    self.status.configure(text=f"已发送 {success}/{len(paths)} 个文件，失败原因见日志")
                    self.log("文件传输失败：" + " | ".join(failures))
                else:
                    self.status.configure(text=f"已发送 {success} 个文件到 Download · 跳过 {skipped}")
            self.after(0, done)
        threading.Thread(target=work, daemon=True).start()
        return True

    def open_performance(self):
        d = self.selected_device()
        if not d:
            return
        body = self.dialog_body("性能监测 · " + d.serial)
        if body is None:
            return
        win = body.master
        p = self.px
        header = tk.Frame(body, bg="#173563", padx=p(18), pady=p(14))
        header.pack(fill="x")
        connection = tk.Label(header, text=f"{d.model or d.serial}   /   {d.transport}",
                              bg="#173563", fg="#c3d8fc", anchor="w", font=("Microsoft YaHei UI", 10))
        connection.pack(fill="x")
        metrics = []
        for i, label in enumerate(("实时帧率  FPS", "跳过帧数", "画面分辨率")):
            card = tk.Frame(header, bg="#173563")
            card.pack(side="left", fill="x", expand=True, pady=(p(12), 0))
            tk.Label(card, text=label, bg="#173563", fg="#bcd1ee").pack(anchor="w")
            metric = tk.Label(card, text="—", bg="#173563", fg="#73edd0" if i == 0 else "white",
                              font=("Segoe UI", 19, "bold"))
            metric.pack(anchor="w")
            metrics.append(metric)
        chart = tk.Canvas(body, height=p(82), bg="#173563", highlightthickness=0)
        chart.pack(fill="x")
        history = []
        def plot():
            chart.delete("all")
            width = max(1, chart.winfo_width()-2*p(18))
            ceiling = max([60] + [v for _, v in history])
            chart.create_text(p(18), p(9), text="帧率趋势  ·  近 30 秒", fill="#c3d8fc", anchor="w")
            chart.create_text(p(18)+width, p(9), text=f"{ceiling} FPS", fill="#c3d8fc", anchor="e")
            top, bottom = p(23), max(p(24), chart.winfo_height()-p(10))
            for y in (top, (top+bottom)//2, bottom):
                chart.create_line(p(18), y, p(18)+width, y, fill="#31507b")
            points = [(p(18)+width*(1-(history[-1][0]-t)/30), bottom-(bottom-top)*v/ceiling) for t,v in history]
            if len(points)>1:
                chart.create_line(*points, fill="#73edd0", width=p(2), joinstyle="round")
            if points:
                x,y = points[-1]
                chart.create_oval(x-3,y-3,x+3,y+3,fill="#73edd0",outline="")
        chart.bind("<Configure>", lambda _: plot())
        extra = tk.BooleanVar(value=False)
        line = ttk.Frame(body)
        line.pack(fill="x", pady=p(14))
        Switch(line, "详细监测", extra, lambda: None).pack(side="left")
        ttk.Label(line, text="每 5 秒更新", style="Sub.TLabel").pack(side="right")
        details = tk.Label(body, bg="#f1f6fc", fg="#324f76", anchor="center", pady=p(14),
                           font=("Microsoft YaHei UI", 10))
        details.pack(fill="x")
        note = ttk.Label(body, style="Sub.TLabel", text="等待投屏窗口就绪")
        note.pack(anchor="w", pady=(p(12), 0))
        results = queue.SimpleQueue()
        active = None
        due = 0
        pending = False

        def sample(proc):
            code, raw = CommandRunner(lambda _: None).run(
                [self.adb, "-s", d.serial, "shell", "dumpsys battery; cat /proc/meminfo"], timeout=4)
            def value(key, scale, unit):
                m = re.search(r"(?m)^\s*" + key + r":\s*(-?\d+)", raw)
                return f"{int(m[1])/scale:g}{unit}" if m else "—"
            results.put((proc, "读取失败" if code else "    ·    ".join((
                "电量 " + value("level", 1, "%"), "电池 " + value("temperature", 10, " ℃"),
                "可用 " + value("MemAvailable", 1024, " MB")))))

        def release():
            nonlocal active
            if active is not None and active.poll() is None:
                hwnd = mirror_window.find_window(active)
                if hwnd:
                    mirror_window._shortcut(hwnd, [0x12, ord("I")])
            active = None

        def update():
            nonlocal active, due, pending
            if self.closing or not win.winfo_exists():
                return
            proc = self.processes.get(d.serial)
            if proc is not None and proc.poll() is not None:
                proc = None
            if proc is not active:
                release()
                history.clear()
                plot()
                details.configure(text="等待监测")
                due = 0
                if proc is not None:
                    hwnd = mirror_window.find_window(proc)
                    if hwnd and mirror_window._shortcut(hwnd, [0x12, ord("I")]):
                        active = proc
            now = time.monotonic()
            if active is not None:
                stamp, fps, skipped = vars(active).get("live_fps", (0, "—", "—"))
                size = vars(active).get("video_size", "等待画面")
                if stamp and now-stamp < 3 and (not history or history[-1][0] != stamp):
                    history.append((stamp, int(fps)))
                    history[:] = [(t, v) for t,v in history if stamp-t <= 30]
                    plot()
                values = (fps, skipped, size.replace("x", " × ")) if now-stamp < 3 else ("—", "—", size)
                note.configure(text="实时更新中   ·   静止画面帧率较低属正常现象")
            else:
                values = ("—", "—", "—")
                note.configure(text="等待投屏窗口就绪")
            for metric, value in zip(metrics, values):
                metric.configure(text=value)
            while not results.empty():
                source, text = results.get()
                pending = False
                if active is source and extra.get():
                    details.configure(text=text)
            if not extra.get():
                details.configure(text="开启后显示电量、电池温度和可用内存")
                due = 0
            elif active is not None and not pending and now >= due:
                if not due:
                    details.configure(text="正在读取…")
                pending, due = True, now+5
                threading.Thread(target=sample, args=(active,), daemon=True).start()
            self.after(500, update)

        win.bind("<Destroy>", lambda e: release() if e.widget == win else None, add=True)
        _, _, _, maxh = self.dialog_limits(win)
        overflow = win.winfo_reqheight() - maxh
        if overflow > p(40):
            header.configure(pady=p(5))
            line.pack_configure(pady=p(5))
            details.configure(pady=p(5))
            win.update_idletasks()
            overflow = win.winfo_reqheight() - maxh
        if overflow > 0:
            chart.configure(height=max(1, chart.winfo_reqheight()-overflow))
        self.position_device(win, d.serial, 560)
        plot()
        update()

    @staticmethod
    def crop_rotation(info, screenshot=None):
        """Match the captured frame even if the device turned during the ADB query."""
        sizes = re.findall(r"(?:Physical|Override) size:\s*(\d+)x(\d+)", info)
        rotation = re.search(r"(?:mCurrentOrientation\s*=|SurfaceOrientation:)\s*([0-3])\b", info)
        if screenshot and sizes:
            w, h = screenshot
            nw, nh = map(int, sizes[-1])
            if w != h and nw != nh:
                return int((w > h) != (nw > nh))
        if rotation:
            return int(rotation[1])
        raise ValueError("无法确定手机屏幕方向")

    def read_crop_rotation(self, serial, screenshot=None):
        _, info = CommandRunner(lambda _: None).run(
            [self.adb, "-s", serial, "shell", DISPLAY_QUERY], timeout=5)
        return self.crop_rotation(info, screenshot)

    @staticmethod
    def crop_bounds(box, width, height, rotation):
        x, y, r, b = box
        x, r = sorted((max(0, min(width, n)) for n in (x, r)))
        y, b = sorted((max(0, min(height, n)) for n in (y, b)))
        # scrcpy 4.1 VideoFilter.addCrop transposes the axes for odd
        # rotations. It does not reflect either coordinate.
        if rotation % 2:
            x, y, r, b = y, x, b, r
        w, h = (r-x)//2*2, (b-y)//2*2
        if min(w, h) < 64:
            return None
        return f"{w}:{h}:{x//2*2}:{y//2*2}"

    def toggle_mini(self):
        proc = self.processes.get(self.option_serial)
        if not proc or proc.poll() is not None:
            self.status.configure(text="请先启动投屏，再切换迷你窗")
            return
        self.projection_keys.toggle_mini(proc)

    def mini_settings(self):
        from mirrordesk.web_view import MiniView, mini_options, CORNERS
        page = self.projection_keys.page
        serial = self.option_serial
        if not serial:
            messagebox.showinfo("迷你悬浮窗", "请先在主页面选择已连接的手机。",
                                parent=self.dialogs.get("设置", self))
            return
        body = self.dialog_body("迷你悬浮窗 · " + serial)
        if body is None:
            return
        win = body.master
        current = page if isinstance(page, MiniView) and page.serial == serial else None
        options = current.options.copy() if current else mini_options(self, serial)
        row = ttk.Frame(body)
        row.pack(fill="x")
        ttk.Label(row, text="画面宽度（像素）").pack(side="left")
        width = ttk.Spinbox(row, from_=120, to=1600, increment=20, width=7)
        width.set(options["width"])
        width.pack(side="left", padx=8)
        corner = ttk.Combobox(row, values=CORNERS, state="readonly", width=7)
        corner.set(options["corner"])
        corner.pack(side="right")
        ttk.Label(row, text="贴靠  ").pack(side="right")
        opacity = tk.IntVar(value=options["opacity"])
        tk.Scale(body, from_=20, to=100, variable=opacity, orient="horizontal", label="不透明度 %", bg="white",
                 highlightthickness=0, bd=0, troughcolor="#e3edff", activebackground=BLUE).pack(fill="x", pady=12)
        flags = {}
        for key, label in (("pin","窗口置顶"), ("hover","鼠标移入放大"), ("passthrough","鼠标穿透（仅本次）")):
            flags[key] = tk.BooleanVar(value=options[key])
            Switch(body, label, flags[key]).pack(anchor="w")
        hint = ttk.Label(body, text="滚轮缩放，双击还原。顶部短条中键开启穿透，设备菜单可关闭。",
                         style="Sub.TLabel", wraplength=self.px(380))
        hint.pack(anchor="w", pady=12)
        def apply():
            try:
                size = int(width.get())
                if not 120 <= size <= 1600:
                    raise ValueError()
            except ValueError:
                hint.configure(text="请输入 120 至 1600 之间的整数宽度")
                return
            options.update(width=size, corner=corner.get(), opacity=opacity.get(),
                           **{k:v.get() for k,v in flags.items()})
            self.config_data.setdefault("mini_windows", {})[serial] = {
                k:v for k,v in options.items() if k != "passthrough"}
            self.save_config()
            active = self.projection_keys.page
            if isinstance(active, MiniView) and active.serial == serial:
                active.apply(options)
            elif self.running(self.processes, serial):
                self.projection_keys.toggle_mini(self.processes[serial], options)
            else:
                self.status.configure(text="已保存，请先投屏再打开迷你窗")
            win.destroy()
        self.make_button(body, "应用设置" if current else "保存并进入迷你窗", apply, style="Primary.TButton").pack(fill="x")
        self.position_device(win, serial)

    def position_device(self, win, serial, width=None, height=None, *, activate=True, owner=None):
        """Place device tools by their video, or by the editor for nested tools."""
        win.device_placement = (serial, width, height, owner)
        if owner is None and win.transient():
            win.transient("")
        proc = self.processes.get(serial)
        hwnd = None
        if os.name == "nt":
            if owner and owner.winfo_exists():
                hwnd = mirror_window.user.GetAncestor(owner.winfo_id(), 2)
            elif proc:
                hwnd = mirror_window.find_window(proc)
        bounds = mirror_window.window_bounds(hwnd) if hwnd else None
        if not bounds:
            self.center_window(win, width, height)
        else:
            left, top, right, bottom = bounds[0]
            x, y, maxw, maxh = self.dialog_limits(win, hwnd)
            width = min(self.px(width) if width else win.winfo_reqwidth(), maxw)
            height = min(self.px(height) if height else win.winfo_reqheight(), maxh)
            gap = self.px(12)
            if right + gap + width <= x + maxw:
                dx = right + gap
            elif left - gap - width >= x:
                dx = left - gap - width
            else:
                dx = (left + right - width)//2
            dx = max(x, min(dx, x+maxw-width))
            dy = max(y, min((top+bottom-height)//2, y+maxh-height))
            win.geometry(f"{width}x{height}+{dx}+{dy}")
        if activate:
            win.deiconify()
            win.attributes("-topmost", True)
            win.lift()
            win.focus_force()
            # Keep the callback on the root. The dialog may close before it fires.
            self.after(250, lambda: win.winfo_exists() and win.attributes("-topmost", False))
        return hwnd if bounds else None

    region_overlay = None

    def quick_crop(self):
        serial = self.option_serial
        process = self.processes.get(serial)
        if process and vars(process).get("active_crop"):
            self.restore_full_view(process)
        elif process and serial in self.last_regions:
            self.change_region(process, self.last_regions[serial])
        else:
            self.open_crop()

    def open_crop(self):
        d = self.selected_device()
        if not d:
            return
        if self.region_overlay:
            self.region_overlay.close()
        proc = self.processes.get(d.serial)
        page = self.projection_keys.page
        if (os.name != "nt" or not proc or not region_picker.texture(proc) or
                vars(proc).get("active_crop") or (page and page.video.process is proc)):
            return self.preview_crop(d.serial)
        hwnd = mirror_window.find_window(proc)
        if not hwnd:
            return self.preview_crop(d.serial)
        mirror_window.bring_forward(hwnd)
        request = self.region_request = object()
        def show(natural, rotation):
            if (request is not self.region_request or self.closing or self.option_serial != d.serial or
                    self.processes.get(d.serial) is not proc or proc.poll() is not None or proc in self.stopping):
                return
            if not natural or hwnd != mirror_window.find_window(proc):
                return self.preview_crop(d.serial)
            self.region_request = None
            overlay = region_picker.LiveRegion(self, d.serial, proc, hwnd, natural, rotation)
            if overlay.windows:
                self.region_overlay = overlay
        def work():
            _, info = CommandRunner(lambda _: None).run([self.adb, "-s", d.serial, "shell", DISPLAY_QUERY], timeout=5)
            sizes = re.findall(r"(?:Physical|Override) size:\s*(\d+)x(\d+)", info)
            size = tuple(map(int, sizes[-1])) if sizes else None
            try:
                rotation = self.crop_rotation(info, region_picker.texture(proc))
            except ValueError:
                rotation = 0
            if not self.closing:
                self.after(0, show, size, rotation)
        threading.Thread(target=work, daemon=True).start()

    def preview_crop(self, serial):
        d = self.selected_device_silent()
        if not d or d.serial != serial:
            return
        title = "局部投屏 · " + d.serial
        existing = self.dialogs.get(title)
        if existing is not None and existing.winfo_exists():
            self.position_device(existing, d.serial, activate=True)
            return
        body = self.dialog_body(title)
        if body is None:
            return
        win = body.master
        # The launcher can be minimized while the separate SDL window is active.
        win.withdraw()
        win.transient("")
        hint = ttk.Label(body, text="正在读取手机画面…", style="Sub.TLabel")
        hint.pack(anchor="w")
        canvas = tk.Canvas(body, width=self.px(350), height=self.px(160), highlightthickness=0, cursor="crosshair")
        canvas.pack(pady=10)
        row = ttk.Frame(body)
        row.pack(side="bottom", fill="x", before=canvas)
        def save(value):
            if value:
                self.last_regions[d.serial] = value
            if self.running(self.processes, d.serial) and self.option_serial == d.serial:
                win.destroy()
                self.change_region(self.processes[d.serial], value)
                return
            if value:
                self.crops[d.serial] = value
            else:
                self.crops.pop(d.serial, None)
            self.status.configure(text=("已设置裁剪" if value else "已恢复完整画面") + "，下次启动投屏生效")
            win.destroy()
        reset = region_picker.crop_button(row, "reset", "恢复完整画面", lambda: save(None))
        reset.pack(side="left")
        detect = region_picker.crop_button(row, "detect", "识别视频区域", disabled=True)
        detect.pack(side="left", padx=self.px(7))
        apply = region_picker.crop_button(row, "apply", "应用选区", disabled=True)
        apply.pack(side="right")
        anchor = self.position_device(win, d.serial, activate=True)

        def show(data, width, height, scale, rotation, preview):
            if not win.winfo_exists():
                return
            canvas.image = tk.PhotoImage(data=data, format="PPM")
            canvas.configure(width=canvas.image.width(), height=canvas.image.height())
            canvas.create_image(0, 0, image=canvas.image, anchor="nw")
            hint.configure(text=f"{width} × {height} · 拖动框选，拖四角缩放")
            def changed(points):
                coords = [round(n*k) for n,k in zip(points,(width/preview.width,height/preview.height)*2)]
                value = self.crop_bounds(coords, width, height, rotation)
                apply.configure(state="normal" if value else "disabled", command=lambda: save(value))
                hint.configure(text="选区 " + region_picker.dimensions(value,rotation))
            selector = region_picker.Selection(canvas, changed)
            selector.resize(*preview.size)
            select = selector.select
            previous = self.last_regions.get(d.serial)
            if previous:
                select([round(n*scale) for n in region_picker.bounds(previous,rotation)])
            def suggest():
                detect.configure(state="disabled")
                hint.configure(text="正在对比视频画面…")
                def done(rect):
                    if not win.winfo_exists():
                        return
                    detect.configure(state="normal")
                    if rect:
                        select(rect)
                    else:
                        hint.configure(text="未发现明显播放区域，请手动框选")
                def compare():
                    rect = None
                    try:
                        shot = subprocess.run([self.adb, "-s", d.serial, "exec-out", "screencap", "-p"],
                            capture_output=True, timeout=12, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                        other = shot_editor.decode(shot.stdout)
                        if other.size == (width, height):
                            rect = shot_editor.video_region(preview, other.resize(preview.size))
                    except Exception as exc:
                        self.log(f"视频识别失败 {exc}")
                    if not self.closing:
                        self.after(0, done, rect)
                threading.Thread(target=compare, daemon=True).start()
            detect.configure(state="normal", command=suggest)
            self.position_device(win, d.serial, activate=False)

        _, _, available_w, available_h = self.dialog_limits(win, anchor)
        maxw = max(1, min(int(available_w*.72), available_w-self.px(42)))
        maxh = max(1, available_h - (win.winfo_reqheight()-canvas.winfo_reqheight()) - self.px(4))
        def work():
            try:
                adb = [self.adb, "-s", d.serial]
                shot = subprocess.run(adb+["exec-out", "screencap", "-p"], capture_output=True, timeout=12,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                image = shot_editor.decode(shot.stdout)
                w, h = image.size
                rotation = self.read_crop_rotation(d.serial, (w, h))
                scale = min(maxw/w, maxh/h, 1)
                small = image.resize((max(1, round(w*scale)), max(1, round(h*scale))))
                data = shot_editor.encode(small, "PPM")
                if not self.closing:
                    self.after(0, show, data, w, h, scale, rotation, small)
            except Exception as exc:
                self.log(f"裁剪预览失败 {exc}")
                if not self.closing:
                    self.after(0, lambda: win.winfo_exists() and hint.configure(text="无法读取画面，请重新连接后再试"))
        threading.Thread(target=work, daemon=True).start()

    def push_file(self, runner, serial, path, pictures=False, folder=None, mode=None):
        target = folder or ("/sdcard/Pictures" if pictures else "/sdcard/Download")
        return file_ops.upload(runner, [self.adb, "-s", serial], path, target,
                               mode or file_ops.policy(self.config_data), pictures)

    @staticmethod
    def phone_entries(output, query=""):
        # Android ls -p marks directories with a slash. Keep spaces in file names intact.
        query = query.strip().casefold()
        items = [(line.rstrip("/"), line.endswith("/")) for line in output.splitlines()
                 if line and line not in (".", "..", "./", "../") and query in line.casefold()]
        return sorted(items, key=lambda item: (not item[1], item[0].casefold()))

    def open_file_browser(self, images=False):
        device = self.selected_device()
        if not device or device.state != "device":
            self.status.configure(text="请先选择已连接并授权的手机")
            return
        dialog = self.new_dialog(("images" if images else "files", device.serial))
        if dialog is None:
            return
        dialog.title(("图片互传 · " if images else "手机文件 · ") + (device.model or device.serial))
        dialog.transient(self)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        p = self.px
        dialog.minsize(p(600), p(345))
        body = ttk.Frame(dialog, padding=p(14))
        body.pack(fill="both", expand=True)
        path = tk.StringVar(value="/sdcard/Pictures" if images else "/sdcard/Download")
        query = tk.StringVar()
        folder, output, displayed = "", "", []
        busy = False
        controls = ttk.Frame(body)
        controls.pack(fill="x")
        parent = self.make_button(controls, "上一级", lambda: refresh(posixpath.dirname(folder)))
        parent.pack(side="left")
        entry = ttk.Entry(controls, textvariable=path)
        entry.pack(side="left", fill="x", expand=True, padx=p(6))
        entry.bind("<Return>", lambda _: refresh())
        reload_btn = self.make_button(controls, "打开 / 刷新", lambda: refresh())
        reload_btn.pack(side="right")
        nav = ttk.Frame(body)
        nav.pack(fill="x", pady=p(8))
        home = self.make_button(nav, "内部存储", lambda: refresh("/sdcard"), style="Link.TButton")
        downloads = self.make_button(nav, "下载目录", lambda: refresh("/sdcard/Download"), style="Link.TButton")
        home.pack(side="left")
        downloads.pack(side="left")
        extensions = (".jpeg", ".jpg", ".png", ".webp", ".gif", ".bmp", ".heic", ".heif", ".avif")
        if images:
            for label, target in (("相册", "/sdcard/DCIM"), ("图片", "/sdcard/Pictures")):
                self.make_button(nav, label, lambda dest=target: refresh(dest), style="Link.TButton").pack(side="left")
        search = ttk.Entry(nav, textvariable=query, width=18)
        search.pack(side="right")
        ttk.Label(nav, text="筛选", style="Sub.TLabel").pack(side="right", padx=p(6))

        actions = ttk.Frame(body)
        actions.pack(side="bottom", fill="x", pady=(p(10), 0))
        result = ttk.Label(actions, text="", style="Sub.TLabel", width=1)
        result.pack(side="left", fill="x", expand=True)
        choose = self.make_button(actions, "下载选中文件", lambda: open_item(), style="Primary.TButton")
        choose.pack(side="right")
        adb = [self.adb, "-s", device.serial]
        mode = ttk.Combobox(actions, width=10, values=file_ops.POLICIES, state="readonly")
        mode.set(file_ops.policy(self.config_data))
        mode.pack(side="right", padx=p(6))
        ttk.Label(actions, text="同名").pack(side="right")
        def save_mode(_):
            self.config_data["file_conflict"] = mode.get()
            self.save_config()
        mode.bind("<<ComboboxSelected>>", save_mode)

        def job(items, operation, reload=False):
            if busy or "file_transfer" in self.busy or not folder:
                result.configure(text="请等待当前任务完成")
                return
            set_busy(True)
            self.set_action_busy("file_transfer", True)
            rule = mode.get()
            def report(text):
                if dialog.winfo_exists():
                    result.configure(text=text)
            def work():
                runner = CommandRunner(self.log)
                ok = skipped = failed = 0
                for index, name in enumerate(items, 1):
                    self.after(0, report, f"处理中 {index}/{len(items)}")
                    try:
                        code, message = operation(runner, name, rule)
                        if code:
                            failed += 1
                            self.log(f"文件操作失败 · {name} · {message or code}")
                        elif message == file_ops.SKIPPED:
                            skipped += 1
                        else:
                            ok += 1
                    except Exception as exc:
                        self.log(f"文件操作失败 · {exc}")
                        failed += 1
                def done():
                    self.set_action_busy("file_transfer", False)
                    if dialog.winfo_exists():
                        set_busy(False)
                        summary = f"完成 {ok} · 跳过 {skipped} · 失败 {failed}"
                        if reload:
                            refresh(folder, summary)
                        else:
                            report(summary)
                self.after(0, done)
            threading.Thread(target=work, daemon=True).start()

        def upload():
            if not folder or busy:
                return
            opts = {"filetypes": [("图片", " ".join("*"+ext for ext in extensions))]} if images else {}
            files = filedialog.askopenfilenames(parent=dialog, title=f"上传到 {folder}", **opts)
            if files and (not images or all(f.lower().endswith(extensions) for f in files)):
                job(files, lambda r, f, rule: self.push_file(r, device.serial, Path(f), images, folder, rule), True)

        def edit_name(create):
            item = selection()
            if busy or not folder or (not create and len(listing.selection()) != 1):
                return
            name = simpledialog.askstring("新建文件夹" if create else "重命名", "名称", parent=dialog,
                                          initialvalue="" if create else item[0])
            if name is None:
                return
            if not file_ops.valid_name(name):
                result.configure(text="名称无效")
                return
            target = shlex.quote(posixpath.join(folder, name))
            if create:
                command = f"mkdir {target}"
            else:
                old = shlex.quote(posixpath.join(folder, item[0]))
                command = (f"test ! -e {target} && test ! -L {target} && mv -n {old} {target} && "
                           f"test ! -e {old} && test ! -L {old}")
            job([name], lambda r, *_: r.run(adb + ["shell", command]), True)

        self.make_button(actions, "上传到此处", upload).pack(side="right", padx=p(6))
        more = tk.Menu(dialog, tearoff=False)
        more.add_command(label="新建文件夹", command=lambda: edit_name(True))
        more.add_command(label="重命名    F2", command=lambda: edit_name(False))
        def copy_paths():
            values = [posixpath.join(folder, displayed[int(i)][0]) for i in listing.selection()]
            if values:
                self.clipboard_clear()
                self.clipboard_append("\n".join(values))
                result.configure(text="已复制路径")
        more.add_command(label="复制选中路径", command=copy_paths)
        tools = self.make_button(nav, "更多 ▾", lambda: more.tk_popup(tools.winfo_rootx(), tools.winfo_rooty()+tools.winfo_height()))
        tools.pack(side="left")
        listing = ttk.Treeview(body, columns=("name", "type"), show="headings", selectmode="extended")
        listing.heading("name", text="名称", anchor="w")
        listing.heading("type", text="类型")
        listing.column("name", width=p(320), minwidth=p(180))
        listing.column("type", width=p(90), stretch=False, anchor="center")
        listing.tag_configure("folder", foreground=BLUE)
        scroll = ttk.Scrollbar(body, command=listing.yview)
        listing.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        listing.pack(fill="both", expand=True)

        def selection(_event=None):
            current = listing.selection()
            item = displayed[int(current[0])] if current and int(current[0]) < len(displayed) else None
            if len(current)>1:
                choose.configure(text=f"下载选中 ({len(current)})", state="disabled" if busy else "normal")
                return item
            choose.configure(text="打开文件夹" if item and item[1] else ("保存图片到电脑" if images else "下载选中文件"),
                             state="normal" if item and not busy else "disabled")
            return item

        def set_busy(value):
            nonlocal busy
            busy = value
            mode.configure(state="disabled" if busy else "readonly")
            for control in (home, downloads, reload_btn, entry, search, tools):
                control.configure(state="disabled" if busy else "normal")
            parent.configure(state="disabled" if busy or folder in ("", "/", "/sdcard") else "normal")
            selection()

        def render(*_):
            nonlocal displayed
            if busy or not dialog.winfo_exists():
                return
            displayed = self.phone_entries(output, query.get())
            if images:
                displayed = [(n, d) for n, d in displayed if d or n.lower().endswith(extensions)]
            listing.delete(*listing.get_children())
            for n, (name, directory) in enumerate(displayed):
                listing.insert("", "end", iid=str(n), values=(name, "文件夹" if directory else "文件"),
                               tags=("folder",) if directory else ())
            selection()
            result.configure(text=f"{len(displayed)} 项" if displayed else
                             ("没有匹配的文件" if query.get() else "此目录为空"))

        def refresh(target=None, summary=""):
            if busy:
                return
            target = posixpath.normpath(target or path.get() or "/sdcard/Download")
            if not target.startswith("/") or "\x00" in target:
                result.configure(text="请输入以 / 开头的目录路径")
                return
            set_busy(True)
            result.configure(text="正在读取目录…")
            def work():
                directory = shlex.quote(target)
                code, data = CommandRunner(lambda _: None).run(
                    [self.adb, "-s", device.serial, "shell",
                     f"test -d {directory} && ls -1p -- {directory}"], timeout=20)
                def done():
                    nonlocal folder, output
                    if not dialog.winfo_exists():
                        return
                    if code:
                        path.set(folder or target)
                        set_busy(False)
                        result.configure(text="目录无法打开，请检查手机连接和访问权限")
                        return
                    folder, output = target, data
                    path.set(folder)
                    query.set("")
                    set_busy(False)
                    render()
                    if summary:
                        result.configure(text=summary)
                if not self.closing:
                    self.after(0, done)
            threading.Thread(target=work, daemon=True).start()

        def open_item():
            item = selection()
            if not item or busy:
                return
            if len(listing.selection()) == 1 and item[1]:
                refresh(posixpath.join(folder, item[0]))
                return
            names = [displayed[int(i)][0] for i in listing.selection() if not displayed[int(i)][1]]
            if not names or len(names) != len(listing.selection()):
                result.configure(text="请选择文件，文件夹请双击打开")
                return
            local = filedialog.askdirectory(parent=dialog, title=f"将 {len(names)} 个文件下载到…")
            if local:
                job(names, lambda r, n, rule: file_ops.download(r, adb, posixpath.join(folder, n),
                                                                 Path(local)/file_ops.local_name(n), rule))

        def context(e):
            row = listing.identify_row(e.y)
            if row and row not in listing.selection():
                listing.selection_set(row)
            more.tk_popup(e.x_root, e.y_root)
        listing.bind("<Button-3>", context)
        listing.bind("<F2>", lambda _: edit_name(False))
        listing.bind("<Control-a>", lambda _: listing.selection_set(listing.get_children()))
        listing.bind("<Control-c>", lambda _: copy_paths())
        dialog.bind("<F5>", lambda _: refresh(folder))
        query.trace_add("write", render)
        listing.bind("<<TreeviewSelect>>", selection)
        listing.bind("<Double-1>", lambda e: open_item() if listing.identify_row(e.y) else None)
        listing.bind("<Return>", lambda _: open_item())
        listing.bind("<BackSpace>", lambda _: parent.invoke())
        dialog.bind("<Control-f>", lambda _: search.focus_set())
        self.position_device(dialog, device.serial, 755, 520)
        refresh()

    def install_apk(self):
        device = self.selected_device()
        if not device or device.state != "device":
            self.status.configure(text="请选择已连接并授权的手机后再安装 APK")
            return
        path = filedialog.askopenfilename(title="选择 APK", filetypes=[("Android APK", "*.apk"), ("所有文件", "*.*")])
        if not path:
            return
        self.run_device_command(device, ["install", "-r", path], "apk_install", "正在安装 APK…",
                                lambda code, output: self.status.configure(text="APK 安装成功" if code == 0 else "APK 安装失败：" + (output or "请检查签名或存储空间")))

    def open_uninstall_dialog(self):
        device = self.selected_device()
        if not device or device.state != "device":
            self.status.configure(text="请选择已连接并授权的手机后再卸载应用")
            return
        dialog = self.new_dialog(("uninstall", device.serial))
        if dialog is None:
            return
        dialog.title("卸载应用 · " + (device.model or device.serial))
        dialog.transient(self)
        self.position_device(dialog, device.serial, 660, 510)
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        header = ttk.Frame(body)
        header.pack(fill="x")
        ttk.Label(header, text="第三方应用", style="Section.TLabel").pack(side="left")
        refresh = ttk.Button(header, text="刷新")
        refresh.pack(side="right")
        query = tk.StringVar(master=dialog)
        search = ttk.Entry(header, textvariable=query)
        search.pack(side="right", padx=8, expand=True, fill="x")
        footer = ttk.Frame(body)
        footer.pack(side="bottom", fill="x")
        button = ttk.Button(footer, text="卸载所选应用", state="disabled")
        button.pack(side="right")
        result = ttk.Label(footer, style="Sub.TLabel", wraplength=self.px(420))
        result.pack(side="left")
        table = ttk.Treeview(body, columns=("app", "id"), show="headings", selectmode="browse")
        table.heading("app", text="应用名称")
        table.heading("id", text="包名")
        table.column("app", width=self.px(180))
        table.column("id", width=self.px(350))
        scroll = ttk.Scrollbar(body, command=table.yview)
        scroll.pack(side="right", fill="y", pady=12)
        table.configure(yscrollcommand=scroll.set)
        table.pack(fill="both", expand=True, pady=12)
        packages = {}
        user = None
        busy = False

        def selected(*_):
            button.configure(state="normal" if not busy and table.selection() else "disabled")

        def show(*_):
            table.delete(*table.get_children())
            key = query.get().strip().casefold()
            for pkg, label in sorted(packages.items(), key=lambda item: item[1].casefold()):
                if key in (label + " " + pkg).casefold():
                    table.insert("", "end", iid=pkg, values=(label, pkg))
            selected()
            if not busy:
                result.configure(text=f"{len(table.get_children())} 个应用 · 可搜索名称或包名")

        def loading(value):
            nonlocal busy
            busy = value
            refresh.configure(state="disabled" if busy else "normal")
            selected()

        def reload_list():
            if busy:
                return
            loading(True)
            packages.clear()
            show()
            result.configure(text="正在读取当前用户的第三方应用…")
            def work():
                runner = CommandRunner(lambda _: None)
                args = [self.adb, "-s", device.serial, "shell"]
                code, uid = runner.run(args + ["am", "get-current-user"])
                found = {}
                if not code and re.fullmatch("[0-9]+", uid):
                    code, listing = runner.run(args + ["pm", "list", "packages", "-3", "--user", uid])
                    if not code:
                        found = {pkg: "—" for line in listing.splitlines()
                                 if line.startswith("package:") and app_projection.PACKAGE.fullmatch(pkg := line[8:].strip())}
                    if found:
                        try:
                            _, labels = app_projection.fetch_apps(self.adb, self.scrcpy, device.serial)
                            for pkg in found.keys() & labels.keys():
                                found[pkg] = labels[pkg][0]
                        except (OSError, ValueError, subprocess.SubprocessError):
                            pass
                else:
                    code = 1
                def done():
                    nonlocal user
                    if dialog.winfo_exists():
                        user = uid
                        packages.update(found)
                        loading(False)
                        show()
                        if code:
                            result.configure(text="读取失败，请检查手机连接后刷新")
                if not self.closing:
                    self.after(0, done)
            threading.Thread(target=work, daemon=True).start()

        def uninstall():
            if busy or not table.selection():
                return
            pkg = table.selection()[0]
            if pkg not in packages or self.selected_device_silent() != device:
                result.configure(text="设备已切换，请重新选择原设备")
                return
            if not messagebox.askyesno("确认卸载",
                    f"{device.model}（{device.serial}） · 用户 {user}\n{packages[pkg]}\n{pkg}\n\n卸载将删除该用户的应用及本地数据，继续吗？",
                    parent=dialog, default="no"):
                return
            loading(True)
            result.configure(text="正在卸载，请查看手机是否需要确认…")
            def done(code, output):
                if not dialog.winfo_exists():
                    return
                loading(False)
                if code == 0 and "Success" in output.splitlines():
                    packages.pop(pkg, None)
                    show()
                    result.configure(text=f"已卸载 {pkg}")
                else:
                    result.configure(text="未确认卸载成功，请刷新核对。" + output[:150])
                self.status.configure(text=result.cget("text"))
            self.run_device_command(device, ["shell", "pm", "uninstall", "--user", user, pkg],
                                    "apk_uninstall", "正在卸载应用…", done, timeout=60)
        button.configure(command=uninstall)
        refresh.configure(command=reload_list)
        query.trace_add("write", show)
        table.bind("<<TreeviewSelect>>", selected)
        search.focus_set()
        reload_list()

    def open_shell(self):
        device = self.selected_device()
        if not device or device.state != "device":
            self.status.configure(text="请选择已连接并授权的手机后再打开 ADB Shell")
            return
        dialog = self.new_dialog(("shell", device.serial))
        if dialog is None:
            return
        dialog.title("ADB Shell · " + device.serial)
        self.position_device(dialog, device.serial, 790, 530)
        body = ttk.Frame(dialog, padding=12)
        body.pack(fill="both", expand=True)
        tools = ttk.Frame(body)
        tools.pack(fill="x", pady=(0, 8))
        status = ttk.Label(tools, text="单条命令 · ↑ ↓ 浏览本次历史", style="Sub.TLabel")
        status.pack(side="left")
        controls = ttk.Frame(body)
        controls.pack(side="bottom", fill="x", pady=(10, 0))
        run_button = ttk.Button(controls, text="执行")
        run_button.pack(side="right")
        stop_button = ttk.Button(controls, text="停止", state="disabled")
        stop_button.pack(side="right", padx=6)
        history = []
        presets = ["getprop ro.product.model", "getprop ro.build.version.release",
                   "wm size", "dumpsys battery", "df -h /data", "pm list packages -3"]
        command = ttk.Combobox(controls, values=presets)
        command.pack(side="left", expand=True, fill="x")
        output = tk.Text(body, bg="#101820", fg="#d7e8f5", font=("Consolas", 10),
                         padx=10, pady=8, state="disabled", wrap="char")
        scroll = ttk.Scrollbar(body, command=output.yview)
        scroll.pack(side="right", fill="y")
        output.configure(yscrollcommand=scroll.set)
        output.pack(fill="both", expand=True)
        cursor, proc = 0, None
        def append(text, clear=False):
            output.configure(state="normal")
            if clear:
                output.delete("1.0", "end")
            output.insert("end", text)
            if output.compare("1.0 + 500000 chars", "<", "end-1c"):
                output.delete("1.0", "end-400000chars")
            if int(output.index("end-1c").split(".")[0]) > 5000:
                output.delete("1.0", "end-4000lines")
            output.see("end")
            output.configure(state="disabled")

        def copy():
            text = output.get("sel.first", "sel.last") if output.tag_ranges("sel") else output.get("1.0", "end-1c")
            if text:
                dialog.clipboard_clear()
                dialog.clipboard_append(text)
                status.configure(text="已复制")

        def browse(delta):
            nonlocal cursor
            cursor = min(len(history), max(0, cursor + delta))
            command.set(history[cursor] if cursor < len(history) else "")
            command.icursor("end")
            return "break"

        def stop():
            if proc and proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass

        def run(event=None):
            nonlocal proc, cursor
            value = command.get().strip()
            if proc or not value:
                return "break"
            if self.selected_device_silent() != device:
                status.configure(text="请重新选择此设备")
                return "break"
            try:
                proc = subprocess.Popen([self.adb, "-s", device.serial, "shell", value],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError as exc:
                status.configure(text=f"启动失败 {exc}")
                return "break"
            if value in history:
                history.remove(value)
            history.append(value)
            del history[:-50]
            cursor = len(history)
            command.configure(values=list(reversed(history)) + presets)
            command.set("")
            append("$ " + value + "\n")
            status.configure(text="执行中 · 停止只断开本次 ADB 命令")
            run_button.configure(state="disabled")
            stop_button.configure(state="normal")
            child = proc
            chunks = queue.Queue(maxsize=64)
            closed = threading.Event()

            def emit(item):
                while not closed.is_set():
                    try:
                        chunks.put(item, timeout=.2)
                        return
                    except queue.Full:
                        pass

            def read():
                import codecs
                decoder = codecs.getincrementaldecoder("utf8")("replace")
                try:
                    with child.stdout:
                        for raw in iter(lambda: child.stdout.read1(4096), b""):
                            emit(decoder.decode(raw))
                        emit(decoder.decode(b"", final=True))
                except OSError as exc:
                    emit(str(exc))
                finally:
                    emit(child.wait())

            def drain():
                nonlocal proc
                if not dialog.winfo_exists():
                    closed.set()
                    return
                lines = []
                for _ in range(16):
                    try:
                        chunk = chunks.get_nowait()
                    except queue.Empty:
                        break
                    if isinstance(chunk, int):
                        append("".join(lines).replace("\r", "") + f"\n[退出码 {chunk}]\n\n")
                        proc = None
                        status.configure(text=f"退出码 {chunk} · ↑ ↓ 浏览历史")
                        run_button.configure(state="normal")
                        stop_button.configure(state="disabled")
                        return
                    lines.append(chunk)
                if lines:
                    append("".join(lines).replace("\r", ""))
                self.after(45, drain)
            threading.Thread(target=read, daemon=True).start()
            drain()
            return "break"

        ttk.Button(tools, text="清空输出", command=lambda: append("", True)).pack(side="right")
        ttk.Button(tools, text="复制", command=copy).pack(side="right", padx=6)
        command.bind("<Up>", lambda _: browse(-1))
        command.bind("<Down>", lambda _: browse(1))
        command.bind("<Return>", run)
        dialog.bind("<Destroy>", lambda e: stop() if e.widget is dialog else None, add=True)
        run_button.configure(command=run)
        stop_button.configure(command=stop)
        command.focus_set()

    def on_clipboard_toggle(self):
        self.status.configure(text="已开启双向剪贴板同步" if self.clipboard_sync.get() else "已关闭双向剪贴板同步")

    def clipboard_sync_tick(self):
        if self.closing:
            return
        if self.clipboard_sync.get():
            if os.name == "nt" and mirror_window.user.IsClipboardFormatAvailable(8):
                self.after(1800, self.clipboard_sync_tick)
                return
            device = self.selected_device_silent()
            if device and device.state == "device":
                try:
                    local = self.clipboard_get()
                except tk.TclError:
                    local = ""
                if local and local != self.last_local_clipboard:
                    self.last_local_clipboard = local
                    self.run_device_command(device, ["shell", "cmd", "clipboard", "set", shlex.quote(local)], status="已同步电脑剪贴板到手机")
                if not self.clipboard_pull_in_progress:
                    self.clipboard_pull_in_progress = True
                    threading.Thread(target=self.pull_device_clipboard, args=(device,), daemon=True).start()
        self.after(1800, self.clipboard_sync_tick)

    def on_close(self):
        """Close child windows and active scrcpy sessions before destroying Tk."""
        if self.closing:
            return
        if self.screenshot_jobs or self.pending_saves:
            self.status.configure(text="请先完成截图或视频保存")
            self.bell()
            return
        if "file_transfer" in self.busy:
            self.status.configure(text="文件正在发送，请等待完成后再关闭")
            self.bell()
            return
        if self.recordings:
            self.status.configure(text="录制仍在进行，请先停止录制并等待保存完成。")
            self.bell()
            return
        self.closing = True
        self.retries.clear()
        if self.region_overlay:
            self.region_overlay.close()
        if self.tray:
            self.tray.close()
        for process in self.processes.values():
            desktop_share.stop(process)
        if getattr(self, "camera_session", None):
            self.camera_session.cancel()
        self.remember_keyboard()
        for serial, process in self.processes.items():
            self.remember_video(serial, process)
        if self.position_save:
            self.save_positions(True)
        self.device_watch.close()
        self.projection_keys.close()
        self.sidebar.close()
        for serial in list(self.audio_processes):
            self.stop_audio(serial)
        for process in (*self.processes.values(), *self.app_windows.values()):
            try:
                if process.poll() is None:
                    mirror_window.close_video(process)
            except (OSError, AttributeError, ValueError):
                pass
        for child in self.winfo_children():
            if isinstance(child, tk.Toplevel):
                try:
                    child.destroy()
                except tk.TclError:
                    pass
        for timer in self.tk.call("after", "info"):
            self.after_cancel(timer)
        self.destroy()

    def pull_device_clipboard(self, device):
        try:
            code, output = CommandRunner(lambda _: None).run([self.adb, "-s", device.serial, "shell", "cmd", "clipboard", "get"], timeout=5)
            text = output.strip()
            if code == 0 and text and text != self.last_device_clipboard and text != self.last_local_clipboard:
                self.last_device_clipboard = text
                self.after(0, lambda: self.set_local_clipboard(text))
        finally:
            self.clipboard_pull_in_progress = False

    def set_local_clipboard(self, text):
        if os.name == "nt" and mirror_window.user.IsClipboardFormatAvailable(8):
            return
        self.clipboard_clear(); self.clipboard_append(text); self.update()
        self.last_local_clipboard = text
        self.status.configure(text="已同步手机剪贴板到电脑")

    def run_shortcut(self, action, process=None):
        if process is not None:
            serial = next((s for s, p in self.processes.items() if p is process), None)
            if not serial or not self.tree.exists(serial):
                return
            if self.option_serial != serial:
                self.tree.selection_set(serial)
                self.update_selection()
        else:
            process = self.processes.get(self.option_serial)
        if action == "passthrough":
            from mirrordesk.web_view import MiniView
            page = self.projection_keys.page
            if isinstance(page, MiniView) and page.video.process is process:
                page.toggle_pass()
        elif action == "restore" and process:
            self.restore_full_view(process)
        elif action == "crop":
            self.open_crop()
        elif action == "mini" and process:
            self.projection_keys.toggle_mini(process)
        elif action == "web":
            if process:
                self.projection_keys.apply(process, True)
            else:
                self.status.configure(text="请先开始投屏")
        elif action in ("edit", "screenshot"):
            self.capture_screenshot()
        elif action == "mirror":
            self.start_mirror()
        elif action == "record":
            self.toggle_recording()
        elif action == "fullscreen":
            self.toggle_video_fullscreen()
        elif process and process.poll() is None:
            for symbol, _, callback in self.sidebar.actions:
                if symbol == action:
                    callback()
                    break

    def configure_shortcuts(self, silent=False):
        saved = self.config_data.get("shortcuts")
        saved = saved if isinstance(saved, dict) else {}
        configured = {}
        for sequence, handler in self.shortcut_bindings:
            self.unbind(sequence, handler)
        self.shortcut_bindings = []
        bindings = []
        used = set()
        for action, (_, default) in SHORTCUTS.items():
            seq = saved.get(action, default)
            if not isinstance(seq, str):
                seq = default
            configured[action] = seq
            if not seq or not seq.startswith("<"):
                continue
            code = shortcut_code(seq)
            if code:
                if code in used or code == (0, 0x73):
                    continue
                used.add(code)
                seq = shortcut_sequence(*code) or seq
                # Keep scrcpy's native F11 handler and leave start-mirroring in the main UI.
                if action != "mirror" and code != (0, 0x7A):
                    bindings.append((action, *code))
            try:
                handler = self.bind(seq, lambda _, a=action: self.run_shortcut(a), add=True)
                self.shortcut_bindings.append((seq, handler))
            except tk.TclError:
                self.log(f"已跳过无效快捷键 {seq}")
        self.config_data["shortcuts"] = configured
        self.projection_keys.bindings = tuple(bindings)
        if not silent:
            self.status.configure(text="快捷键配置已保存")

    def open_shortcut_settings(self):
        dialog = self.new_dialog("shortcuts")
        if dialog is None:
            return
        dialog.title("快捷键配置")
        dialog.resizable(False, False)
        dialog.transient(self)
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        current = self.config_data["shortcuts"]
        values = dict(current)
        fields = {}
        help_text = "点击输入框后按组合键或功能键，退格清除。F4 保留给投屏切换。"
        hint = ttk.Label(body, text=help_text, style="Sub.TLabel")
        hint.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 10))

        def show(key, seq):
            values[key] = seq
            text = (seq or "").strip("<>").replace("Control", "Ctrl").replace("-", "+")
            fields[key].set(text[:-1] + text[-1:].upper() if text else "未设置")

        def capture(event, key):
            if event.keysym == "Tab":
                return
            if event.keysym in ("BackSpace", "Escape"):
                show(key, "")
                hint.configure(text=help_text)
                return "break"
            if event.keycode in (16, 17, 18):
                return "break"
            mod = (2 if event.state & 4 else 0) | (1 if event.state & 0x20008 else 0) | (event.state & 1)*4
            seq = shortcut_sequence(mod, event.keycode)
            if not seq or seq in ("<F4>", "<Alt-F4>") or (seq == "<F11>" and key != "fullscreen"):
                hint.configure(text="请选择其他组合键。单键仅支持功能键，F11 用于全屏。")
            else:
                show(key, seq)
                hint.configure(text=help_text)
            return "break"

        rows = (len(SHORTCUTS) + 1) // 2
        for i, (key, (label, default)) in enumerate(SHORTCUTS.items()):
            row, col = 1 + i % rows, 2 * (i // rows)
            ttk.Label(body, text=label).grid(row=row, column=col, sticky="w", padx=(0, 8), pady=4)
            fields[key] = tk.StringVar()
            show(key, current.get(key, default))
            entry = ttk.Entry(body, textvariable=fields[key], width=18, state="readonly", cursor="hand2")
            entry.grid(row=row, column=col+1, padx=(0, 16), pady=4)
            entry.bind("<Button-1>", lambda e: e.widget.focus_set())
            entry.bind("<KeyPress>", lambda e, k=key: capture(e, k))

        def reset():
            for key, (_, default) in SHORTCUTS.items():
                show(key, default)
            hint.configure(text=help_text)

        def save():
            seen = {}
            for key, value in values.items():
                if not value:
                    continue
                code = shortcut_code(value) or value
                if code in seen:
                    hint.configure(text=f"“{seen[code]}”与“{SHORTCUTS[key][0]}”使用了相同快捷键")
                    return
                seen[code] = SHORTCUTS[key][0]
            self.config_data["shortcuts"] = values
            self.save_config()
            self.configure_shortcuts()
            dialog.destroy()

        ttk.Button(body, text="恢复默认", command=reset).grid(row=rows+1, column=0, pady=(12, 0), sticky="w")
        ttk.Button(body, text="保存", style="Primary.TButton", command=save).grid(row=rows+1, column=3, pady=(12, 0), sticky="e")

    def batch_screenshot(self):
        device = self.selected_device()
        if not device or device.state != "device":
            self.status.configure(text="请选择已连接并授权的手机后再批量截图")
            return
        dialog = self.new_dialog(("batch", device.serial))
        if dialog is None:
            return
        dialog.title("批量截图"); dialog.resizable(False, False); dialog.transient(self)
        body = ttk.Frame(dialog, padding=16); body.pack(fill="both", expand=True)
        count = tk.StringVar(value="5"); interval = tk.StringVar(value="2")
        ttk.Label(body, text="截图数量").grid(row=0, column=0, sticky="w", pady=5); ttk.Entry(body, textvariable=count, width=12).grid(row=0, column=1, pady=5)
        ttk.Label(body, text="间隔（秒）").grid(row=1, column=0, sticky="w", pady=5); ttk.Entry(body, textvariable=interval, width=12).grid(row=1, column=1, pady=5)
        result = ttk.Label(body, text="", style="Sub.TLabel"); result.grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 2))
        def start():
            try:
                total, pause = int(count.get()), float(interval.get())
                if not 1 <= total <= 200 or not 0 <= pause <= 3600: raise ValueError
            except ValueError:
                result.configure(text="数量为 1-200，间隔为 0-3600 秒"); return
            directory = filedialog.askdirectory(title="选择批量截图保存目录")
            if not directory: return
            dialog.destroy(); self.set_action_busy("screenshot", True, "正在批量截图…")
            def work():
                saved = 0
                safe_model = re.sub(r"[^A-Za-z0-9_-]+", "_", device.model or "android").strip("_") or "android"
                for index in range(total):
                    filename = Path(directory) / f"{safe_model}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{index + 1:03d}.png"
                    try:
                        result_run = subprocess.run([self.adb, "-s", device.serial, "exec-out", "screencap", "-p"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                        if result_run.returncode == 0 and result_run.stdout.startswith(b"\x89PNG"):
                            filename.write_bytes(result_run.stdout); saved += 1
                        else:
                            self.log(f"批量截图失败[{index + 1}]：{decode_output(result_run.stderr) or '未返回 PNG'}")
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        self.log(f"批量截图失败[{index + 1}]：{exc}")
                    if index < total - 1: time.sleep(pause)
                self.after(0, lambda: (self.set_action_busy("screenshot", False), self.status.configure(text=f"批量截图完成：{saved}/{total} 张")))
            threading.Thread(target=work, daemon=True).start()
        ttk.Button(body, text="开始", style="Primary.TButton", command=start).grid(row=3, column=0, pady=(8, 0), sticky="w")

    def choose_tools(self):
        for name in ("adb", "scrcpy"):
            path = filedialog.askopenfilename(title=f"选择 {name}.exe（取消可保留当前路径）",
                                              filetypes=[(name, name + ".exe")])
            if path:
                setattr(self, name, path)
                self.config_data[name] = path
        self.save_config()
        self.refresh_devices()


def signal_recording(pid):
    """Ask scrcpy to finalize its file without interrupting the parent terminal."""
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.FreeConsole()
    if not kernel.AttachConsole(pid):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel.SetConsoleCtrlHandler(None, True) or not kernel.GenerateConsoleCtrlEvent(0, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        time.sleep(0.2)
    finally:
        kernel.FreeConsole()


def main():
    import multiprocessing
    import sys
    multiprocessing.freeze_support()
    if sys.argv[1:] == ["--check-runtime"]:
        # Exercise lazy imports inside the portable build without starting ADB.
        from tkinterweb import HtmlFrame
        from mirrordesk import phone_camera
        desktop_share.check_assets()
        code = wireless_qr.qr_pixels(*wireless_qr.credentials()).convert("RGB")
        sample = shot_editor.decode(shot_editor.encode(code))
        shot_editor.apply_edit(sample, ("画笔", [(0, 0), (2, 2)], "#ff0000", 1))
        shot_editor.dib(sample)
        shot_editor.encode(sample, "PPM")
        decoder = phone_camera.Decoder()
        decoder.close()
        raise SystemExit(0)
    serials = sys.argv[2:] if sys.argv[1:2] == ["--resume"] else ()
    release_only = sys.argv[1:] == ["--release-usb"]
    instance = shell_tools.Instance()
    if not instance.primary:
        if release_only:
            messagebox.showinfo("释放 USB", "桌面版仍在运行。请在主窗口点「切换到网页版」，以免自动检测重新占用 USB。")
        raise SystemExit(0)
    shell_tools.install_logging()
    try:
        if release_only:
            raise SystemExit(0 if usb_handoff.run() else 1)
        app = MirrorDesk(serials)
        app.instance = instance
        app.mainloop()
        if app.switch_children is not None:
            usb_handoff.run(app.switch_children)
    finally:
        instance.close()
