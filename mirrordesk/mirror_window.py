"""Address only the SDL window owned by an active MirrorDesk video child."""
import ctypes as ct
from ctypes import wintypes as wt
import os
import threading
import time
from uuid import UUID


if os.name == "nt":
    class LogFont(ct.Structure):
        _fields_ = [(name, wt.LONG) for name in ("height", "width", "escapement", "orientation", "weight")] + [
            (name, wt.BYTE) for name in ("italic", "underline", "strikeout", "charset",
                                         "out_precision", "clip_precision", "quality", "pitch")
        ] + [("face", wt.WCHAR * 32)]

    imm = ct.WinDLL("imm32")
    imm.ImmGetContext.argtypes = [wt.HWND]
    imm.ImmGetContext.restype = wt.HANDLE
    imm.ImmReleaseContext.argtypes = [wt.HWND, wt.HANDLE]
    imm.ImmGetCompositionFontW.argtypes = [wt.HANDLE, ct.POINTER(LogFont)]
    imm.ImmGetCompositionStringW.argtypes = [wt.HANDLE, wt.DWORD, ct.c_void_p, wt.DWORD]
    imm.ImmSetCompositionFontW.argtypes = [wt.HANDLE, ct.POINTER(LogFont)]

    class MonitorInfo(ct.Structure):
        _fields_ = [("size", wt.DWORD), ("screen", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]

    user = ct.WinDLL("user32", use_last_error=True)
    gdi = ct.WinDLL("gdi32")
    user.GetDC.argtypes = [wt.HWND]
    user.GetDC.restype = wt.HDC
    user.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
    gdi.GetPixel.argtypes = [wt.HDC, ct.c_int, ct.c_int]
    gdi.GetPixel.restype = wt.DWORD
    dwm = ct.WinDLL("dwmapi")
    dwm.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD]
    user.GetAncestor.argtypes = [wt.HWND, wt.UINT]
    user.GetAncestor.restype = wt.HWND
    user.GetWindow.argtypes = [wt.HWND, wt.UINT]
    user.GetWindow.restype = wt.HWND
    user.SetParent.argtypes = [wt.HWND, wt.HWND]
    user.SetParent.restype = wt.HWND
    user.GetParent.argtypes = [wt.HWND]
    user.GetParent.restype = wt.HWND
    user.ScreenToClient.argtypes = [wt.HWND, ct.POINTER(wt.POINT)]
    user.GetAsyncKeyState.restype = ct.c_short
    user.WindowFromPoint.argtypes = [wt.POINT]
    user.WindowFromPoint.restype = wt.HWND
    user.GetClientRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
    user.SetWindowLongW.argtypes = [wt.HWND, ct.c_int, wt.LONG]
    user.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT]
    user.GetWindowRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
    user.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
    user.MonitorFromWindow.restype = wt.HANDLE
    user.MonitorFromRect.argtypes = [ct.POINTER(wt.RECT), wt.DWORD]
    user.MonitorFromRect.restype = wt.HANDLE
    user.IsZoomed.argtypes = [wt.HWND]
    user.MsgWaitForMultipleObjects.argtypes = [wt.DWORD, ct.c_void_p, wt.BOOL, wt.DWORD, wt.DWORD]
    user.GetMonitorInfoW.argtypes = [wt.HANDLE, ct.POINTER(MonitorInfo)]
    enum_callback = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    user.EnumWindows.argtypes = [enum_callback, wt.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
    user.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
    user.GetWindowLongW.argtypes = [wt.HWND, ct.c_int]
    user.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user.GetForegroundWindow.restype = wt.HWND
    user.RegisterHotKey.argtypes = [wt.HWND, ct.c_int, wt.UINT, wt.UINT]
    user.UnregisterHotKey.argtypes = [wt.HWND, ct.c_int]
    user.PeekMessageW.argtypes = [ct.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
    user.ShowWindow.argtypes = [wt.HWND, ct.c_int]
    for fn in (user.IsWindowVisible, user.IsIconic, user.SetForegroundWindow):
        fn.argtypes = [wt.HWND]


def set_taskbar_group(window, app_id):
    """Set PKEY_AppUserModel_ID on the Tk wrapper only. None releases it."""
    if os.name != "nt":
        return
    hwnd = user.GetAncestor(window.winfo_id(), 2)
    if not hwnd:
        raise ct.WinError()

    class PropVariant(ct.Structure):
        _fields_ = [("vt", wt.WORD), ("reserved", wt.WORD * 3),
                    ("text", wt.LPWSTR), ("padding", ct.c_void_p)]

    iid = UUID("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99").bytes_le  # IPropertyStore
    key = UUID("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3").bytes_le + (5).to_bytes(4, "little")
    store = ct.c_void_p()
    get_store = ct.OleDLL("shell32").SHGetPropertyStoreForWindow
    get_store.argtypes = [wt.HWND, ct.c_void_p, ct.POINTER(ct.c_void_p)]
    get_store(hwnd, iid, ct.byref(store))
    table = ct.cast(store, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
    release = ct.WINFUNCTYPE(wt.ULONG, ct.c_void_p)(table[2])
    try:
        set_value = ct.WINFUNCTYPE(ct.HRESULT, ct.c_void_p, ct.c_void_p, ct.POINTER(PropVariant))(table[6])
        value = PropVariant()
        if app_id is not None:
            value.vt, value.text = 31, app_id  # VT_LPWSTR, otherwise VT_EMPTY
        set_value(store, key, ct.byref(value))
    finally:
        release(store)


def enable_dpi():
    if os.name == "nt":
        # Set before creating the Tcl interpreter so Tk gets native font metrics.
        user.SetProcessDPIAware()


def bind_composition_font(editor, family, points):
    """Size uncommitted IME text independently of the Windows default bitmap font."""
    if os.name != "nt":
        return
    hwnd = editor.winfo_id()
    saved = None

    def change(active):
        nonlocal saved
        if not active and saved is None:
            return
        context = imm.ImmGetContext(hwnd)
        if not context:
            return
        try:
            if active:
                if saved is None:
                    previous = LogFont()
                    if imm.ImmGetCompositionFontW(context, ct.byref(previous)):
                        saved = previous
                font = LogFont(height=-editor.winfo_pixels(f"{points}p"), weight=400,
                               charset=1, face=family)
                imm.ImmSetCompositionFontW(context, ct.byref(font))
            else:
                imm.ImmSetCompositionFontW(context, ct.byref(saved))
                saved = None
        finally:
            imm.ImmReleaseContext(hwnd, context)

    editor.bind("<FocusIn>", lambda _: change(True), add=True)
    editor.bind("<FocusOut>", lambda _: change(False), add=True)
    editor.bind("<Destroy>", lambda _: change(False), add=True)


def prepare_sidebar(widget):
    """Keep mouse clicks on the floating controls from activating the Tk window."""
    if os.name == "nt":
        widget.update_idletasks()
        hwnd = user.GetAncestor(widget.winfo_id(), 2)  # GA_ROOT, the Tk wrapper
        if hwnd:
            style = user.GetWindowLongW(hwnd, -20)
            user.SetWindowLongW(hwnd, -20, style | 0x08000000)  # WS_EX_NOACTIVATE


def follow_foreground(hwnd, video, active):
    """SDL and Tk are separate processes. HWND_TOP alone can leave Tk behind a browser."""
    if not hwnd:
        return
    pinned = bool(user.GetWindowLongW(hwnd, -20) & 8)  # WS_EX_TOPMOST
    if pinned != bool(active):
        # Switch bands only on transitions and never take keyboard focus.
        user.SetWindowPos(hwnd, -1 if active else -2, 0, 0, 0, 0, 0x13)
    if not active and pinned and video:
        user.SetWindowPos(hwnd, video, 0, 0, 0, 0, 0x13)


def stack_sidebar(widget, process, keyboard=None):
    """Follow the video's Z order without pinning the bar above unrelated apps."""
    video = getattr(process, "_video_hwnd", None)
    if os.name != "nt" or not isinstance(video, int):
        return
    bar = user.GetAncestor(widget.winfo_id(), 2)
    if not bar or not user.IsWindowVisible(video) or user.IsIconic(video):
        return
    front = user.GetForegroundWindow()
    keys = (user.GetAncestor(keyboard.winfo_id(), 2)
            if keyboard and keyboard.winfo_exists() and keyboard.winfo_ismapped() else None)
    # The main window keeps the bar mapped, but never promotes it above the video.
    active = front == video or front == bar or (keys is not None and front == keys)
    if not user.IsWindowVisible(bar) or user.IsIconic(bar):
        user.ShowWindow(bar, 4)  # SW_SHOWNOACTIVATE
    follow_foreground(bar, video, active)
    if not active and user.GetWindow(bar, 3) != video:  # GW_HWNDPREV
        user.SetWindowPos(bar, video, 0, 0, 0, 0, 0x13)


def sidebar_bounds(process, keyboard=None, bar=None, main=None):
    hwnd = find_window(process)
    if not hwnd or user.IsIconic(hwnd) or embedded(hwnd):
        return None
    front = user.GetForegroundWindow()
    own_bar = user.GetAncestor(bar.winfo_id(), 2) if bar and bar.winfo_exists() else None
    owner = user.GetAncestor(main.winfo_id(), 2) if main else None
    if front not in (hwnd, own_bar, owner):
        pid = wt.DWORD()
        user.GetWindowThreadProcessId(front, ct.byref(pid))
        if pid.value == os.getpid() and not (keyboard and keyboard.winfo_exists() and keyboard.winfo_ismapped()
                                             and front == user.GetAncestor(keyboard.winfo_id(), 2)):
            return None
    return window_bounds(hwnd)


def composing(editor):
    if os.name != "nt":
        return False
    hwnd = editor.winfo_id()
    context = imm.ImmGetContext(hwnd)
    if not context:
        return False
    try:
        return imm.ImmGetCompositionStringW(context, 8, None, 0) > 0  # GCS_COMPSTR
    finally:
        imm.ImmReleaseContext(hwnd, context)


def dialog_area(owner, dialog, anchor=None):
    """Usable monitor bounds and actual non-client dimensions in Tk pixels."""
    fallback = (0, 0, owner.winfo_screenwidth(), owner.winfo_screenheight(), 16, 48)
    if os.name != "nt":
        return fallback
    monitor = user.MonitorFromWindow(anchor or user.GetAncestor(owner.winfo_id(), 2), 2)
    info = MonitorInfo()
    info.size = ct.sizeof(info)
    if not user.GetMonitorInfoW(monitor, ct.byref(info)):
        return fallback
    hwnd = user.GetAncestor(dialog.winfo_id(), 2)
    outer, inner = wt.RECT(), wt.RECT()
    fw, fh = fallback[-2:]
    if user.GetWindowRect(hwnd, ct.byref(outer)) and user.GetClientRect(hwnd, ct.byref(inner)):
        fw = max(0, outer.right - outer.left - inner.right)
        fh = max(0, outer.bottom - outer.top - inner.bottom)
    r = info.work
    return r.left, r.top, r.right, r.bottom, fw, fh


def window_bounds(hwnd):
    if not hwnd or user.IsIconic(hwnd):
        return None
    rect = wt.RECT()
    info = MonitorInfo()
    info.size = ct.sizeof(info)
    monitor = user.MonitorFromWindow(hwnd, 2)
    # DWMWA_EXTENDED_FRAME_BOUNDS excludes the invisible Windows resize border.
    if dwm.DwmGetWindowAttribute(hwnd, 9, ct.byref(rect), ct.sizeof(rect)) != 0:
        if not user.GetWindowRect(hwnd, ct.byref(rect)):
            return None
    if not user.GetMonitorInfoW(monitor, ct.byref(info)):
        return None
    work = info.screen if fullscreen_state(hwnd) else info.work
    return ((rect.left, rect.top, rect.right, rect.bottom),
            (work.left, work.top, work.right, work.bottom))


def normal_position(hwnd):
    if (not hwnd or user.IsZoomed(hwnd) or fullscreen_state(hwnd) is not False
            or embedded(hwnd) or not user.IsWindowVisible(hwnd)):
        return None
    rect = wt.RECT()
    if user.GetWindowRect(hwnd, ct.byref(rect)):
        return [rect.left, rect.top]
    return None


def restore_position(hwnd, position):
    if not (hwnd and isinstance(position, list) and len(position) == 2 and
            all(type(n) is int and abs(n) < 100000 for n in position)):
        return False
    rect = wt.RECT()
    if not user.GetWindowRect(hwnd, ct.byref(rect)):
        return False
    x, y = position
    width, height = rect.right-rect.left, rect.bottom-rect.top
    target = wt.RECT(x, y, x+width, y+height)
    monitor = user.MonitorFromRect(ct.byref(target), 2)
    info = MonitorInfo()
    info.size = ct.sizeof(info)
    if not user.GetMonitorInfoW(monitor, ct.byref(info)):
        return False
    # Preserve the invisible Windows resize margin for snapped windows.
    area = info.work
    if x+width < area.left+80 or x > area.right-80 or y < area.top-18 or y > area.bottom-60:
        x = max(area.left, min(x, area.right-width))
        y = max(area.top, min(y, area.bottom-height))
    return bool(user.SetWindowPos(hwnd, 0, x, y, 0, 0, 0x15))


def foreground(hwnd):
    return bool(hwnd and user.GetForegroundWindow() in (hwnd, user.GetAncestor(hwnd, 2)))


def minimize(hwnd):
    if hwnd and not user.IsIconic(hwnd):
        user.ShowWindow(hwnd, 6)  # SW_MINIMIZE


def bring_forward(hwnd):
    if hwnd:
        if user.IsIconic(hwnd):
            user.ShowWindow(hwnd, 9)  # SW_RESTORE
        user.SetForegroundWindow(hwnd)
        user.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x03)


def raise_restored_video(hwnd):
    """Raise a replacement SDL window without leaving it always on top."""
    pinned = user.GetWindowLongW(hwnd, -20) & 8
    bring_forward(hwnd)
    if not pinned and user.GetForegroundWindow() != hwnd:
        # Windows may deny foreground activation after the old process exits.
        if user.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x13):
            user.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x13)


def paste(process):
    hwnd = find_window(process)
    return bool(hwnd and _shortcut(hwnd, [0x12, 0x56]))  # scrcpy MOD+V


def find_window(process):
    if os.name != "nt" or process.poll() is not None:
        return None
    child = getattr(process, "_video_hwnd", None)
    if isinstance(child, int):
        pid = wt.DWORD()
        user.GetWindowThreadProcessId(child, ct.byref(pid))
        if pid.value == process.pid and (user.IsWindowVisible(child) or embedded(child)):
            return child
    matches = []

    @enum_callback
    def visit(hwnd, _):
        pid = wt.DWORD()
        user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        if pid.value == process.pid and user.IsWindowVisible(hwnd):
            title = ct.create_unicode_buffer(128)
            user.GetWindowTextW(hwnd, title, len(title))
            if title.value.startswith("MirrorDesk · "):
                matches.append(hwnd)
                return False
        return True

    user.EnumWindows(visit, 0)
    if matches:
        process._video_hwnd = matches[0]
        return matches[0]
    return None


def fullscreen_state(hwnd):
    if not hwnd or user.IsIconic(hwnd):
        return None
    # SDL removes the caption and sizing frame when entering fullscreen.
    style = user.GetWindowLongW(hwnd, -16)
    if not style or style & 0x40000000:
        return None
    return not bool(style & 0x00C40000)


def embedded(hwnd):
    return bool(user.GetWindowLongW(hwnd, -16) & 0x40000000)


class EmbeddedVideo:
    """Host the original SDL window. Side gestures target only this child."""
    def __init__(self, process, hwnd):
        self.process, self.hwnd = process, hwnd
        self.style = user.GetWindowLongW(hwnd, -16)
        self.rect = wt.RECT()
        client = wt.RECT()
        if not user.GetWindowRect(hwnd, ct.byref(self.rect)) or not user.GetClientRect(hwnd, ct.byref(client)):
            raise ct.WinError(ct.get_last_error())
        self.ratio = max(1, client.right) / max(1, client.bottom)
        self.parent = None
        self.trim = True

    def mount(self, slot):
        if self.process.poll() is not None or find_window(self.process) != self.hwnd:
            raise RuntimeError("投屏已结束")
        self.parent = slot.winfo_id()
        self.process._video_hwnd = self.hwnd
        # Replace WS_POPUP and WS_OVERLAPPEDWINDOW with WS_CHILD.
        user.SetWindowLongW(self.hwnd, -16, (self.style & ~0x80CF0000) | 0x40000000)
        user.SetParent(self.hwnd, self.parent)
        if user.GetParent(self.hwnd) != self.parent or not self.fit(slot):
            self.detach()
            raise RuntimeError("无法嵌入投屏窗口")

    def fit(self, slot):
        if self.parent and find_window(self.process) == self.hwnd:
            w, h = slot.winfo_width(), slot.winfo_height()
            if self.trim:
                # The viewport clips the edges. SDL still receives unscaled native mouse coordinates.
                width = w + 4
                height = max(h+2, round(width/self.ratio))
                offset = round((height-h)*.60)
                return user.SetWindowPos(self.hwnd, 0, -2, -offset, width, height, 0x70)
            return user.SetWindowPos(self.hwnd, 0, 0, 0, w, h, 0x70)
        return False

    def attached(self):
        return (self.parent and find_window(self.process) == self.hwnd
                and user.GetParent(self.hwnd) == self.parent)

    def pixels(self, points):
        """Read only visible video pixels, excluding other windows and chrome."""
        if not self.attached():
            return []
        dc = user.GetDC(None)
        if not dc:
            return []
        colors = []
        try:
            for x, y in points:
                if user.WindowFromPoint(wt.POINT(x, y)) != self.hwnd:
                    continue
                rgb = gdi.GetPixel(dc, x, y)
                if rgb != 0xffffffff:
                    colors.append((rgb & 255, (rgb >> 8) & 255, (rgb >> 16) & 255))
        finally:
            user.ReleaseDC(None, dc)
        return colors

    def pointer(self, action, x, y, delta=0):
        """Translate screen points into the actual, possibly trimmed SDL client."""
        if not self.attached():
            return False
        pt = wt.POINT(x, y)
        if not user.ScreenToClient(self.hwnd, ct.byref(pt)):
            return False
        pos = (pt.x & 65535) | ((pt.y & 65535) << 16)
        # SDL uses the latest motion position for button and wheel events.
        user.PostMessageW(self.hwnd, 0x200, 0, pos)
        if action == "wheel":
            return user.PostMessageW(self.hwnd, 0x20A, (delta & 65535) << 16,
                                     (x & 65535) | ((y & 65535) << 16))
        message, flags = {"middle": (0x207, 16), "middle_up": (0x208, 0),
                          "back": (0x204, 2), "back_up": (0x205, 0)}[action]
        return user.PostMessageW(self.hwnd, message, flags, pos)

    def detach(self):
        if not self.parent:
            return
        if find_window(self.process) == self.hwnd:
            user.SetParent(self.hwnd, None)
            user.SetWindowLongW(self.hwnd, -16, self.style)
            r = self.rect
            user.SetWindowPos(self.hwnd, 0, r.left, r.top, r.right-r.left, r.bottom-r.top, 0x70)
        self.parent = None


def set_fullscreen(process, enabled):
    hwnd = find_window(process)
    if not hwnd:
        return False
    if user.IsIconic(hwnd):
        user.ShowWindow(hwnd, 9)  # SW_RESTORE
    user.SetForegroundWindow(hwnd)
    if fullscreen_state(hwnd) == enabled:
        return True
    # Use scrcpy's own F11 binding, not global input or manual resizing.
    return _shortcut(hwnd, [0x7A])


def _shortcut(hwnd, keys, hold=0):
    """Deliver a complete shortcut to this video window only, including releases."""
    ok = True
    for release, sequence in ((False, keys), (True, reversed(keys))):
        if release and hold:
            time.sleep(hold)
        for key in sequence:
            data = 1 | (user.MapVirtualKeyW(key, 0) << 16)
            if key in (35, 36, 37, 38, 39, 40, 46):
                data |= 1 << 24  # Dedicated navigation keys, not the numeric keypad
            if release:
                data |= 0xC0000000
            if not user.PostMessageW(hwnd, 0x101 if release else 0x100, key, data):
                ok = False
    return ok


def hid_power(process, long=False):
    """Use scrcpy MOD+P on the same channel as the navigation controls."""
    hwnd = find_window(process)
    if not hwnd:
        return False
    if not long:
        return _shortcut(hwnd, [0x12, ord("P")])
    threading.Thread(target=_shortcut, args=(hwnd, [0x12, ord("P")], 0.85), daemon=True).start()
    return True


def phone_key(process, keycode):
    """Use the active scrcpy control channel for navigation and volume."""
    key = {3: ord("H"), 4: ord("B"), 187: ord("S"), 24: 0x26, 25: 0x28}.get(keycode)
    if not key:
        return False
    hwnd = find_window(process)
    return bool(hwnd and _shortcut(hwnd, [0x12, key]))


def set_screen_off(process, off):
    """Use scrcpy's display-power controls, not the Android sleep key."""
    hwnd = find_window(process)
    if not hwnd:
        return False
    # Left Alt+O blanks only the panel. Left Alt+Shift+O restores it.
    return _shortcut(hwnd, [0x12, 0x4F] if off else [0x12, 0x10, 0x4F])


def video_click(process):
    """Check only a pressed left button inside our foreground video client."""
    if os.name != "nt" or not user.GetAsyncKeyState(1) & 0x8000:
        return False
    hwnd = find_window(process)
    if not foreground(hwnd):
        return False
    pt, rect = wt.POINT(), wt.RECT()
    return bool(user.GetCursorPos(ct.byref(pt)) and user.WindowFromPoint(pt) == hwnd
                and user.ScreenToClient(hwnd, ct.byref(pt)) and user.GetClientRect(hwnd, ct.byref(rect))
                and 0 <= pt.x < rect.right and 0 <= pt.y < rect.bottom)


def watch_escape(process, log):
    """Keep the shortcut on a dedicated message queue, separate from Tk."""
    if os.name == "nt" and isinstance(process.pid, int):
        threading.Thread(target=_escape_loop, args=(process, log), daemon=True).start()


def _escape_loop(process, log):
    hwnd = None
    registered = False
    warned = False
    msg = wt.MSG()
    hotkey, wm_hotkey, mod_norepeat, vk_escape = 1, 0x0312, 0x4000, 0x1B
    try:
        while process.poll() is None:
            foreground = user.GetForegroundWindow()
            if not hwnd or foreground != hwnd:
                pid = wt.DWORD()
                if foreground:
                    user.GetWindowThreadProcessId(foreground, ct.byref(pid))
                hwnd = find_window(process) if pid.value == process.pid else None
            active = bool(hwnd and foreground == hwnd and fullscreen_state(hwnd))
            if registered and not active:
                user.UnregisterHotKey(None, hotkey)
                registered = False
            if active and not registered:
                registered = bool(user.RegisterHotKey(None, hotkey, mod_norepeat, vk_escape))
                if not registered and not warned:
                    log("Esc 快捷键被占用，请使用 F11 退出全屏")
                    warned = True
            while user.PeekMessageW(ct.byref(msg), None, wm_hotkey, wm_hotkey, 1):
                if (registered and msg.wParam == hotkey and user.GetForegroundWindow() == hwnd
                        and fullscreen_state(hwnd) and process.poll() is None):
                    _shortcut(hwnd, [0x7A])
                    user.UnregisterHotKey(None, hotkey)
                    registered = False
            if registered:
                user.MsgWaitForMultipleObjects(0, None, False, 65, 0x88)
            else:
                time.sleep(.10)
    finally:
        if registered:
            user.UnregisterHotKey(None, hotkey)


def close_video(process):
    """Give scrcpy a chance to restore the physical display before exiting."""
    hwnd = find_window(process)
    if not hwnd or not user.PostMessageW(hwnd, 0x10, 0, 0):
        process.terminate()
        return

    def finish():
        for _ in range(30):
            time.sleep(0.1)
            if process.poll() is not None:
                return
        process.terminate()
    threading.Thread(target=finish, daemon=True).start()
