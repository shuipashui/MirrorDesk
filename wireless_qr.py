"""One-use Android wireless debugging QR pairing on the local network."""
import ipaddress
import os
import re
import secrets
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk


def credentials():
    return "studio-" + secrets.token_hex(5), secrets.token_hex(12)


def qr_pixels(service, password):
    import cv2
    payload = f"WIFI:T:ADB;S:{service};P:{password};;"
    # Some masks are hard for a detector to locate. Keep the same payload.
    detector = cv2.QRCodeDetector()
    for level in (0, 1, 2, 3):
        params = cv2.QRCodeEncoder_Params()
        params.correction_level = level
        image = cv2.QRCodeEncoder_create(params).encode(payload)
        bordered = cv2.copyMakeBorder(image, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
        preview = cv2.resize(bordered, None, fx=7, fy=7, interpolation=cv2.INTER_NEAREST)
        if detector.detectAndDecode(preview)[0] == payload:
            return bordered
    raise ValueError("二维码自检失败，请刷新")


def services(output, kind):
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 3 or fields[1].rstrip(".") != "_adb-tls-" + kind + "._tcp":
            continue
        address = fields[2]
        try:
            raw, port = address.rsplit(":", 1)
            ip = ipaddress.ip_address(raw.strip("[]"))
            if (ip.is_loopback or ip.is_multicast or ip.is_unspecified or not port.isdigit()
                    or not 0 < int(port) <= 65535):
                continue
        except ValueError:
            continue
        host = str(ip)
        yield fields[0], host, (f"[{host}]:{port}" if ip.version == 6 else f"{host}:{port}")


def pair(adb, address, password):
    # Never place the pairing secret in a command line, log, or configuration file.
    result = subprocess.run([adb, "pair", address], input=(password + "\n").encode(),
                            capture_output=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    text = result.stdout.decode("utf-8", "replace")
    if result.returncode or "successfully paired" not in text.lower():
        return None
    guid = re.search(r"guid=([^\]\s,]+)", text)
    return guid[1] if guid else ""


def mdns(adb):
    result = subprocess.run([adb, "mdns", "services"], capture_output=True, timeout=5,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise OSError("mDNS unavailable")
    return result.stdout.decode("utf-8", "replace")


def run_session(adb, service, password, cancel, notify, connect):
    deadline = time.monotonic() + 120
    paired = None
    while not cancel.is_set() and time.monotonic() < deadline:
        listing = mdns(adb)
        if cancel.is_set():
            return
        if time.monotonic() >= deadline:
            break
        if paired is None:
            entry = next((s for s in services(listing, "pairing") if s[0] == service), None)
            if entry:
                _, host, address = entry
                notify("已扫码，正在配对…")
                guid = pair(adb, address, password)
                if cancel.is_set():
                    return
                if guid is None:
                    notify("配对失败，请刷新二维码并重新扫描。", True)
                    return
                paired = address
                deadline = time.monotonic() + 18
                notify("配对成功，正在查找手机的调试端口…")
        if paired:
            matches = [s for s in services(listing, "connect") if s[1] == host]
            if guid:
                matches = [s for s in matches if s[0] == guid or s[0].startswith(guid + "-")
                           or s[0].startswith("adb-" + guid + "-")]
            if len(matches) == 1 and not cancel.is_set():
                endpoint = matches[0][2]
                ok, device, *_ = connect(endpoint)
                if ok:
                    notify("无线连接成功，可以开始投屏。", True, (paired, endpoint, device.serial))
                    return
        if cancel.wait(1.2):
            return
    if not cancel.is_set():
        notify("已配对。请点「输入地址」，填写手机无线调试页的地址和端口。" if paired
               else "二维码已过期。请检查同一 Wi-Fi 及 mDNS，刷新后再扫。", True)


def show(app, connect):
    body = app.dialog_body("扫码配对")
    if body is None:
        return
    win = body.master
    p = app.px
    ttk.Label(body, text="电脑和手机连接同一可信 Wi-Fi（Android 11 及以上）。\n手机打开「开发者选项 → 无线调试 → 使用二维码配对」。",
              style="Sub.TLabel").pack(anchor="w")
    code = ttk.Label(body, anchor="center")
    code.pack(fill="x", pady=p(10))
    status = ttk.Label(body, text="", wraplength=p(390), style="Sub.TLabel")
    status.pack(fill="x")
    row = ttk.Frame(body)
    row.pack(fill="x", pady=(p(12), 0))
    stop = threading.Event()

    def refresh():
        nonlocal stop
        stop.set()
        stop = cancel = threading.Event()
        service, password = credentials()
        try:
            pixels = qr_pixels(service, password)
            n = len(pixels)
            ppm = f"P5\n{n} {n}\n255\n".encode() + pixels.tobytes()
            img = tk.PhotoImage(master=win, data=ppm, format="PPM")
            code.image = img.zoom(max(1, p(245)//n))
            code.configure(image=code.image)
        except Exception:
            status.configure(text="二维码组件不可用，请安装项目依赖或改用配对码。")
            return
        status.configure(text="等待手机扫码 · 2 分钟有效，请勿分享二维码")
        app.center_window(win)

        def notify(message, finished=False, result=None):
            def update():
                if cancel.is_set() or not win.winfo_exists():
                    return
                status.configure(text=message)
                if finished:
                    code.configure(image="", text="已连接" if result else "请重新连接")
                    code.image = None
                if result:
                    app.remember_pairing(result[0], result[1])
                    app.preferred_serial = result[2]
                    app.refresh_devices()
                    app.status.configure(text=message)
            if not cancel.is_set() and not app.closing:
                app.after(0, update)

        def work():
            try:
                run_session(app.adb, service, password, cancel, notify, connect)
            except (OSError, subprocess.TimeoutExpired):
                notify("ADB 或 mDNS 无响应，请刷新重试或改用配对码。", True)
        threading.Thread(target=work, daemon=True).start()

    def switch(action):
        win.destroy()
        action()

    win.bind("<Destroy>", lambda e: stop.set() if e.widget is win else None, add=True)
    app.make_button(row, "刷新二维码", refresh, style="Soft.TButton").pack(side="left")
    app.make_button(row, "使用配对码", lambda: switch(app.open_pairing)).pack(side="left")
    app.make_button(row, "输入地址", lambda: switch(app.connect_wireless)).pack(side="left")
    app.make_button(row, "关闭", win.destroy).pack(side="right")
    refresh()
    app.center_window(win)
