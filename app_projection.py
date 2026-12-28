"""Pick a launchable Android app and run it on a separate virtual display."""
import os
import re
import subprocess
import threading
import tkinter as tk
from tkinter import ttk

import mirror_window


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
            "--window-title", "MirrorDesk · " + label, "--new-display=900x1500/340",
            "--start-app=" + package, "--flex-display", "--no-vd-system-decorations",
            "--no-audio", "--no-power-on", "--no-clipboard-autosync", "--display-ime-policy=local",
            "--max-fps=60", "--video-bit-rate=6M", "--mouse=sdk",
            "--keyboard=uhid" if uhid else "--keyboard=sdk"]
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
    app.status.configure(text=f"正在打开独立窗口 · {label}")
    app.update_actions()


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
    ttk.Label(body, text="在电脑独立开窗。部分应用只支持一个窗口，可能从手机移到电脑。",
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
    bottom.pack(fill="x")
    note = ttk.Label(bottom, style="Sub.TLabel", wraplength=p(320))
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
        if sdk:
            note.configure(text=f"{len(matches)} 个应用 · 双击打开" if matches else "没有匹配的应用")

    def start(_event=None):
        selected = tree.selection()
        if selected:
            pkg = selected[0]
            try:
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
    open_btn = app.make_button(bottom, "打开窗口", start, style="Primary.TButton")
    open_btn.pack(side="right")
    query.trace_add("write", show)
    tree.bind("<Double-1>", lambda e: start() if tree.identify_row(e.y) else None)
    win.bind("<Return>", start)
    app.center_window(win, 548, 493)
    entry.focus_set()
    reload_apps()
