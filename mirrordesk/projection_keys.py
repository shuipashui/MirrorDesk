"""F4 and foreground projection shortcuts. No keyboard hooks."""
import ctypes as ct
import os
import queue
import threading
import time

from mirrordesk import mirror_window as mw
from mirrordesk.web_view import WebView, MiniView


DOUBLE_SECONDS = .32
F4_ID = 0x4D34
ACTION_ID = 0x5100
SHORTCUTS = {
    "mirror": ("开始投屏", "<Control-m>"), "screenshot": ("截图并编辑", "<Control-Shift-s>"),
    "record": ("开始 / 停止录制", "<Control-r>"), "fullscreen": ("全屏", "<F11>"),
    "web": ("切换网页模式", ""), "back": ("返回", ""), "home": ("主页", ""),
    "tasks": ("多任务", ""), "keyboard": ("键盘输入", ""), "panel": ("手机息屏 / 亮屏", ""),
    "louder": ("音量加", ""), "quieter": ("音量减", ""), "power": ("电源键", ""),
    "passthrough": ("迷你窗穿透", "<Control-Alt-p>"), "restore": ("恢复完整界面", ""),
    "edit": ("截图编辑", ""), "mini": ("迷你悬浮窗", "<F8>"), "crop": ("局部投屏", ""),
}
VK = {**{f"F{i}": 111+i for i in range(1, 25)},
      **{chr(i): i for i in (*range(65, 91), *range(48, 58))},
      "Left": 37, "Up": 38, "Right": 39, "Down": 40, "space": 32,
      "Home": 36, "End": 35, "Prior": 33, "Next": 34, "Insert": 45, "Delete": 46}
MODS = {"Control": 2, "Alt": 1, "Shift": 4}


def shortcut_code(seq):
    if not isinstance(seq, str) or not seq.startswith("<") or not seq.endswith(">"):
        return None
    *parts, key = seq[1:-1].split("-")
    if len(key) == 1:
        key = key.upper()
    if key not in VK or any(m not in MODS for m in parts) or len(set(parts)) != len(parts):
        return None
    return sum(MODS[m] for m in parts), VK[key]


def shortcut_sequence(mod, vk):
    key = next((k for k, v in VK.items() if v == vk), None)
    if not key or (not mod & 3 and not 112 <= vk <= 135):
        return ""
    if len(key) == 1 and not mod & 4:
        key = key.lower()
    return "<" + "".join(m+"-" for m, bit in MODS.items() if mod & bit) + key + ">"


class Presses:
    def __init__(self):
        self.first = None

    def feed(self, now, pressed):
        if pressed is None:
            if self.first and now >= self.first[1]:
                self.first = None
            return None
        if self.first and self.first[0] is pressed and now <= self.first[1]:
            self.first = None
            return pressed, True
        self.first = (pressed, now + DOUBLE_SECONDS)
        return pressed, False


class ProjectionKeys:
    def __init__(self, app):
        self.app = app
        self.page = None
        self.pending = None
        self.targets = ()
        self.single = True
        self.page_hwnd = None
        self.stop = threading.Event()
        self.events = queue.SimpleQueue()
        self.worker = None
        self.timer = None
        self.bindings = ()

    def configure(self):
        self.single = self.app.f4_enabled.get()
        self.app.config_data["f4_enabled"] = self.single
        self.app.save_config()
        self.app.status.configure(text="已开启 F4 切换投屏" if self.single else "已关闭 F4 单击切换")

    def sync(self):
        if os.name != "nt" or self.app.closing:
            return
        self.single = self.app.f4_enabled.get()
        active = [p for p in self.app.processes.values() if isinstance(p.pid, int) and p.poll() is None]
        selected = self.app.processes.get(self.app.option_serial)
        if selected in active:
            active.remove(selected)
            active.insert(0, selected)
        if self.page:
            proc = self.page.video.process
            if proc not in active:
                self.leave(restore=False)
            else:
                active.remove(proc)
                active.insert(0, proc)
        self.targets = tuple(active)
        if active and self.worker is None:
            self.worker = threading.Thread(target=self.listen, daemon=True)
            self.worker.start()
            self.dispatch()

    def listen(self):
        user, msg = mw.user, mw.wt.MSG()
        registered = False
        retry_at = 0
        presses = Presses()
        bound = {}
        active = ()
        try:
            while not self.stop.is_set():
                targets = self.targets
                focused = None
                if targets:
                    foreground = user.GetForegroundWindow()
                    owner = mw.wt.DWORD()
                    user.GetWindowThreadProcessId(foreground, ct.byref(owner))
                    focused = next((p for p in targets if p.pid == owner.value), None)
                    wanted = self.single or focused is not None or (foreground and foreground == self.page_hwnd)
                else:
                    wanted = False
                if targets and foreground and foreground == self.page_hwnd:
                    focused = targets[0]
                mini = self.page
                if not focused and isinstance(mini, MiniView) and mini.options["passthrough"]:
                    focused = mini.video.process
                    desired = tuple(b for b in self.bindings if b[0] in ("mini", "passthrough"))
                else:
                    desired = self.bindings if focused else ()
                if desired != active:
                    for ident in bound:
                        user.UnregisterHotKey(None, ident)
                    bound.clear()
                    active = desired
                    for i, (action, mod, vk) in enumerate(active, ACTION_ID):
                        if user.RegisterHotKey(None, i, mod | 0x4000, vk):
                            bound[i] = action
                        else:
                            self.events.put(("busy", action))
                if wanted and not registered and time.monotonic() >= retry_at:
                    registered = bool(user.RegisterHotKey(None, F4_ID, 0x4000, 0x73))
                    if not registered:
                        if not retry_at:
                            self.events.put(None)
                        retry_at = time.monotonic() + 2
                    elif retry_at:
                        retry_at = 0
                        self.events.put("ready")
                elif not wanted and registered:
                    user.UnregisterHotKey(None, F4_ID)
                    registered = False
                    presses = Presses()
                while user.PeekMessageW(ct.byref(msg), None, 0x0312, 0x0312, 1):
                    if msg.wParam in bound:
                        if focused and foreground == user.GetForegroundWindow():
                            self.events.put(("action", focused, bound[msg.wParam]))
                        continue
                    if registered and msg.wParam == F4_ID:
                        target = focused or targets[0]
                        # The first key may already have minimized the previously focused window.
                        if not focused and presses.first and presses.first[0] in targets and time.monotonic() <= presses.first[1]:
                            target = presses.first[0]
                        result = presses.feed(time.monotonic(), target)
                        if result:
                            self.events.put(result)
                result = presses.feed(time.monotonic(), None)
                if result:
                    self.events.put(result)
                if registered:
                    # Sleep until a hotkey arrives or a pending single press becomes due.
                    timeout = 175
                    if presses.first:
                        timeout = min(timeout, max(1, int((presses.first[1]-time.monotonic())*1000)))
                    user.MsgWaitForMultipleObjects(0, None, False, timeout, 0x88)
                else:
                    self.stop.wait(.2)
        finally:
            for ident in bound:
                user.UnregisterHotKey(None, ident)
            if registered:
                user.UnregisterHotKey(None, F4_ID)

    def dispatch(self):
        self.timer = None
        while not self.events.empty():
            event = self.events.get()
            if event is None:
                notice = "F4 暂时不可用，请检查其他软件的快捷键"
                self.app.status.configure(text=notice)
                self.app.f4_note.set(notice)
                self.app.log(notice)
            elif event == "ready":
                self.app.f4_note.set("投屏时全局生效。按一次最小化，再按一次恢复到最前。")
                self.app.status.configure(text="F4 快捷键已恢复")
            elif event[0] == "busy":
                self.app.log(f"{SHORTCUTS[event[1]][0]}快捷键被占用，请在设置中更换")
            elif event[0] == "action":
                _, process, action = event
                if process in self.targets and process.poll() is None:
                    self.app.run_shortcut(action, process)
            else:
                self.apply(*event)
        if not self.stop.is_set():
            self.timer = self.app.after(15 if self.targets else 150, self.dispatch)

    def apply(self, process, double):
        if process not in self.targets or process.poll() is not None or self.pending:
            return
        if self.page and process is self.page.video.process:
            if double:
                self.leave()
            elif self.single:
                win = self.page.window
                if win.state() in ("iconic", "withdrawn"):
                    win.deiconify()
                    win.lift()
                    win.focus_force()
                else:
                    if isinstance(self.page, MiniView):
                        win.withdraw()
                    else:
                        win.iconify()
            return
        hwnd = mw.find_window(process)
        if not hwnd:
            return
        if double:
            if self.page:
                self.leave()
            mw.bring_forward(hwnd)
            self.pending = process
            if mw.fullscreen_state(hwnd):
                mw.set_fullscreen(process, False)
            self.enter(process)
        elif self.single:
            if mw.user.IsIconic(hwnd):
                mw.bring_forward(hwnd)
            else:
                mw.minimize(hwnd)

    def toggle_mini(self, process, options=None):
        if self.pending or process not in self.targets or process.poll() is not None:
            return
        if self.page:
            leaving = isinstance(self.page, MiniView) and self.page.video.process is process
            self.leave()
            if leaving:
                return
        hwnd = mw.find_window(process)
        if not hwnd:
            self.app.status.configure(text="请等待投屏窗口就绪")
            return
        mw.bring_forward(hwnd)
        self.pending = process
        if mw.fullscreen_state(hwnd):
            mw.set_fullscreen(process, False)
        self.enter(process, mini=True, options=options)

    def enter(self, process, attempts=12, mini=False, options=None):
        if self.pending is not process or self.app.closing:
            return
        hwnd = mw.find_window(process)
        if hwnd and mw.fullscreen_state(hwnd) and attempts:
            self.app.after(70, lambda: self.enter(process, attempts-1, mini, options))
            return
        try:
            if not hwnd or mw.fullscreen_state(hwnd) is not False:
                self.app.status.configure(text="请在投屏窗口就绪后重试")
                return
            self.page = (MiniView if mini else WebView)(self.app, process, hwnd, self.leave)
            if mini and options:
                self.page.apply(options)
            self.page_hwnd = mw.user.GetAncestor(self.page.window.winfo_id(), 2)
        except Exception as exc:
            if self.page:
                self.leave()
            self.app.status.configure(text="无法打开投屏视图，详情见运行日志")
            self.app.log(f"投屏视图启动失败 {exc}")
        finally:
            self.pending = None

    def leave(self, restore=True):
        page, self.page = self.page, None
        self.page_hwnd = None
        if page:
            process = page.video.process
            page.destroy()
            if restore and process.poll() is None:
                mw.bring_forward(mw.find_window(process))

    def close(self):
        self.stop.set()
        self.targets = ()
        self.pending = None
        if self.timer:
            self.app.after_cancel(self.timer)
            self.timer = None
        self.leave(restore=False)
        if self.worker:
            self.worker.join(timeout=.3)
