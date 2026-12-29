"""Pick a launchable Android app and run it on a separate virtual display."""
import os
import re
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from mirrordesk import mirror_window


WECHAT = "com.tencent.mm"
PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")


def parse_apps(output):
    apps = {}
    # scrcpy wraps package names onto another line for labels >= 30 chars.
    lines = re.sub(r"\r?\n[ \t]{30,}(?=\S)", " ", output)
    for line in lines.splitlines():
        match = re.fullmatch(r"\s*([*-])\s+(.+?)\s+(\S+)\s*", line)
        if match and PACKAGE.fullmatch(match[3]):
            apps[match[3]] = (match[2].strip(), match[1] == "*")
    return apps


def fetch_apps(adb, scrcpy, serial):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    version = subprocess.check_output([adb, "-s", serial, "shell", "getprop", "ro.build.version.sdk"],
                                      timeout=6, creationflags=flags, stderr=subprocess.DEVNULL)
    sdk = int(version.strip())
    if sdk < 29:
        raise ValueError("应用投屏需要 Android 10 或更高版本。")
    output = subprocess.check_output([scrcpy, "--serial", serial, "--list-apps", "--no-power-on"],
                                     stderr=subprocess.STDOUT, timeout=25, creationflags=flags,
                                     env={**os.environ, "ADB": adb})
    apps = parse_apps(output.decode("utf-8", errors="replace"))
    if not apps:
        raise ValueError("未找到可启动的应用，请刷新或检查投屏工具版本。")
    return sdk, apps


def command(app, serial, package, label, sdk):
    if not PACKAGE.fullmatch(package) or sdk < 29:
        raise ValueError("不支持的应用或设备")
    mode = app.keyboard_mode.get()
    # On older Android releases hardware input may go to the primary display.
    uhid = mode == "phone" and sdk >= 35
    direct = (uhid or mode == "pc") and app.direct_client().is_file()
    args = [str(app.direct_client()) if direct else app.scrcpy, "--serial", serial,
            "--window-title", "MirrorDesk · " + label, "--new-display", "--render-fit=letterbox",
            "--start-app=" + package, "--no-vd-system-decorations",
            "--no-audio", "--no-power-on", "--no-clipboard-autosync", "--display-ime-policy=local",
            "--max-size=1600", "--max-fps=60", "--video-bit-rate=7M", "--mouse=sdk",
            "--keyboard=uhid" if uhid else "--keyboard=sdk"]
    args.append("--no-mouse-hover")
    if mode == "pc":
        args.append("--prefer-text")
    return args


def launch(app, serial, package, label, sdk):
    device = app.selected_device_silent()
    if not device or device.state != "device" or device.serial != serial:
        raise ValueError("手机已断开或已切换，请重新打开应用投屏。")
    key = (serial, package)
    previous = app.app_windows.get(key)
    if previous and previous.poll() is None:
        hwnd = mirror_window.find_window(previous)
        if hwnd:
            mirror_window.bring_forward(hwnd)
        return
    args = command(app, serial, package, label, sdk)
    proc = app.launch_scrcpy(args, serial, "应用投屏")
    app.app_windows[key] = proc
    app.sync_audio_video(serial)
    app.status.configure(text=f"正在打开独立窗口 · {label}")
    app.update_actions()


def wechat_state(text):
    """Only report display and protection metadata, never window titles or content."""
    focus = re.search(r"(?m)^\s*mCurrentFocus\s*=\s*Window\{([^ }]+)", text)
    candidates = []
    for block in re.split(r"(?m)^\s*Window #\d+ Window\{", text)[1:]:
        title = block.split("\n", 1)[0]
        if not re.search(r"\scom\.tencent\.mm(?:/|\s|\})", title):
            continue
        display = re.search(r"\bmDisplayId=(\d+)", block)
        if not display:
            continue
        focused = bool(focus and title.startswith(focus[1] + " "))
        visible = bool(re.search(r"\b(?:isVisible|isOnScreen|isReadyForDisplay)(?:\(\))?=true", block))
        if not focused and (focus or not visible):
            continue
        secure = bool(re.search(r"\b(?:isSecure|mSecure)(?:\(\))?=true|\b(?:FLAG_)?SECURE\b", block))
        flags = re.findall(r"\bfl=0x([0-9a-fA-F]+)\b", block)
        secure |= any(int(value, 16) & 0x2000 != 0 for value in flags)
        candidates.append((focused, int(display[1]), secure))
    if not candidates:
        return "未确认微信前台窗口，请在手机主屏打开微信后重试"
    focused, display, secure = max(candidates)
    where = f"副屏 {display}" if display else "主屏"
    prefix = f"微信{'前台' if focused else '可见'}窗口位于{where}，"
    if secure:
        return prefix + "窗口标记为受保护，系统可能限制投屏"
    return prefix + "未检测到明确保护标记，仍可能有系统级投屏限制"


def check_wechat(app, serial, video=None, dialog=None):
    def current():
        if app.closing:
            return False
        if dialog is not None:
            return dialog.winfo_exists() and app.option_serial == serial
        return video is not None and app.processes.get(serial) is video and video.poll() is None
    if not current():
        return
    def work():
        try:
            info = subprocess.check_output([app.adb, "-s", serial, "shell", "dumpsys", "window", "windows"],
                    timeout=6, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            result = wechat_state(info.decode("utf-8", "replace"))
        except (OSError, subprocess.SubprocessError):
            result = "无法读取窗口状态，请检查手机连接"
        def report():
            if current():
                app.log("微信窗口检查 · " + result)
                if app.option_serial == serial:
                    app.status.configure(text=result)
                if dialog is not None:
                    messagebox.showinfo("微信窗口检测", result, parent=dialog)
        if not app.closing:
            app.after(0, report)
    threading.Thread(target=work, daemon=True).start()


def open_primary(app, serial, package, attempts=50, *, restart=False):
    """Only a confirmed WeChat restart may stop a running app."""
    if restart and package != WECHAT:
        raise ValueError("重启操作仅用于微信")
    device = app.selected_device_silent()
    if not device or device.state != "device" or device.serial != serial or not PACKAGE.fullmatch(package):
        raise ValueError("设备或应用无效，请刷新后再试。")
    previous = app.app_windows.get((serial, package))
    if previous and previous.poll() is None:
        if not attempts:
            app.status.configure(text="请关闭该应用的独立窗口后再试")
            return
        if previous not in app.stopping:
            app.stopping.add(previous)
            mirror_window.close_video(previous)
        def retry():
            if not app.closing and app.selected_device_silent() == device:
                open_primary(app, serial, package, attempts-1, restart=restart)
        app.after(100, retry)
        return
    if not app.running(app.processes, serial):
        app.start_mirror()
    if not app.running(app.processes, serial):
        return
    app.bring_back_video()
    video = app.processes.get(serial)
    def active():
        return (not app.closing and app.option_serial == serial and
                app.processes.get(serial) is video)

    def finish(code, output):
        if not active():
            return
        failed = code or re.search(r"(?i)error:|exception|status:\s*(?:timeout|canceled)", output)
        app.status.configure(text="主屏启动失败，请查看运行日志" if failed else "已向手机主屏发送启动请求")
        if package == WECHAT and video:
            app.after(1800, check_wechat, app, serial, video)

    intent = ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER"]
    base = ["shell", "am", "start", "--display", "0", "--user", "current", "-W"]
    def resolved(code, output):
        if not active():
            return
        component = next((line.strip() for line in output.splitlines() if re.fullmatch(
            re.escape(package) + r"/[A-Za-z0-9_.]+", line.strip())), None)
        if not component and package == WECHAT:
            component = "com.tencent.mm/.ui.LauncherUI"
        if not component:
            finish(1, "")
            return
        app.run_device_command(device, base + intent + ["-n", component], callback=finish, timeout=12)

    def done(code, output):
        if not active():
            return
        if "unable to resolve intent" in output.lower() or "error type 3" in output.lower():
            app.log("默认入口无法解析，正在查询当前用户的应用启动组件")
            app.run_device_command(device, ["shell", "cmd", "package", "resolve-activity",
                "--brief", "--user", "current"] + intent + ["-p", package], callback=resolved, timeout=6)
        else:
            finish(code, output)
    # A trailing package restricts the launcher intent. Never stop an app on retry.
    app.run_device_command(device, base + (["-S"] if restart else []) +
                           intent + ["-f", "0x10200000", package], callback=done, timeout=12)


def picker(app):
    device = app.selected_device_silent()
    if not device or device.state != "device":
        app.status.configure(text="请先连接并选择手机")
        return
    serial = device.serial
    win = app.new_dialog(("应用投屏", serial))
    if not win:
        return
    win.title("应用投屏")
    win.transient(app)
    win.bind("<Escape>", lambda _: win.destroy())
    p = app.px
    body = ttk.Frame(win, padding=p(18))
    body.pack(fill="both", expand=True)
    top = ttk.Frame(body)
    top.pack(fill="x")
    ttk.Label(top, text="应用投屏", style="Title.TLabel").pack(side="left")
    ttk.Label(top, text=device.model or "Android", style="Sub.TLabel").pack(side="right")
    app.make_button(top, "检测微信", lambda: check_wechat(app, serial, dialog=win)).pack(side="right", padx=p(10))
    ttk.Label(body, text="微信黑屏时，先在手机上打开微信，再点「检测微信」。检测不会重启应用。",
              style="Sub.TLabel").pack(anchor="w", pady=(p(4), p(12)))
    search = ttk.Frame(body)
    search.pack(fill="x")
    ttk.Label(search, text="搜索").pack(side="left", padx=(0, p(8)))
    query = tk.StringVar(master=win)
    entry = ttk.Entry(search, textvariable=query)
    entry.pack(side="left", fill="x", expand=True)
    area = ttk.Frame(body)
    area.pack(fill="both", expand=True, pady=p(10))
    tree = ttk.Treeview(area, columns=("name", "package"), show="headings", selectmode="browse", height=9)
    tree.heading("name", text="应用名称")
    tree.heading("package", text="包名")
    tree.column("name", width=p(172), anchor="w")
    tree.column("package", width=p(270), anchor="w")
    scroll = ttk.Scrollbar(area, command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    tree.pack(fill="both", expand=True)
    bottom = ttk.Frame(body)
    bottom.pack(side="bottom", fill="x", before=area)
    note = ttk.Label(bottom, style="Sub.TLabel", wraplength=p(232))
    note.pack(side="left", fill="x", expand=True)
    items = {}
    sdk = None

    def show(*_):
        tree.delete(*tree.get_children())
        key = query.get().strip().casefold()
        matches = [pkg for pkg, (label, _) in items.items() if key in (label + " " + pkg).casefold()]
        matches.sort(key=lambda pkg: ((serial, pkg) not in app.app_windows,
                                      items[pkg][1], items[pkg][0].casefold()))
        for pkg in matches:
            label = items[pkg][0]
            if (serial, pkg) in app.app_windows:
                label += "  · 已打开"
            tree.insert("", "end", iid=pkg, values=(label, pkg))
        if matches:
            tree.selection_set(matches[0])
            tree.focus(matches[0])
        open_btn.configure(state="normal" if matches else "disabled")
        primary_btn.configure(state="normal" if matches else "disabled")
        if sdk:
            note.configure(text=f"{len(matches)} 个应用 · 双击打开" if matches else "没有匹配的应用")

    def selected(*_):
        if tree.selection() == (WECHAT,):
            restart_btn.pack(side="right", padx=p(2))
        else:
            restart_btn.pack_forget()

    def start(_event=None, primary=False, independent=False, restart=False):
        selected = tree.selection()
        if selected:
            pkg = selected[0]
            try:
                if restart and (pkg != WECHAT or not messagebox.askyesno("重启微信",
                        "将停止手机上的微信，再在主屏打开。通话会中断，未保存内容可能丢失。继续吗？",
                        parent=win, default="no")):
                    return
                if primary or (pkg == WECHAT and not independent):
                    open_primary(app, serial, pkg, restart=restart)
                else:
                    launch(app, serial, pkg, items[pkg][0], sdk)
            except (ValueError, OSError) as exc:
                note.configure(text=str(exc))
                return
            win.destroy()

    def loaded(result, error):
        nonlocal sdk, items
        if not win.winfo_exists():
            return
        refresh.configure(state="normal")
        if error:
            note.configure(text=error)
            return
        sdk, items = result
        show()

    def reload_apps():
        nonlocal sdk, items
        sdk, items = None, {}
        show()
        note.configure(text="正在读取可启动的应用…")
        refresh.configure(state="disabled")
        adb, scrcpy = app.adb, app.scrcpy

        def work():
            result, error = None, None
            try:
                result = fetch_apps(adb, scrcpy, serial)
            except ValueError as exc:
                error = str(exc)
            except (OSError, subprocess.SubprocessError):
                error = "无法读取应用，请检查手机连接后刷新。"
            if not app.closing:
                app.after(0, loaded, result, error)
        threading.Thread(target=work, daemon=True).start()

    refresh = app.make_button(search, "刷新", reload_apps)
    refresh.pack(side="right", padx=(p(7), 0))
    open_btn = app.make_button(bottom, "独立窗口", lambda: start(independent=True), style="Primary.TButton")
    open_btn.pack(side="right")
    primary_btn = app.make_button(bottom, "主屏打开", lambda: start(primary=True))
    primary_btn.pack(side="right", padx=p(5))
    restart_btn = app.make_button(bottom, "重启微信", lambda: start(restart=True))
    tree.bind("<<TreeviewSelect>>", selected)
    query.trace_add("write", show)
    tree.bind("<Double-1>", lambda e: start() if tree.identify_row(e.y) else None)
    win.bind("<Return>", start)
    app.position_device(win, serial, 610, 493)
    entry.focus_set()
    reload_apps()
