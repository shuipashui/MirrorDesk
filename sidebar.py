"""Floating controls for the selected scrcpy video session."""
import time
import tkinter as tk
from tkinter import font

import mirror_window
from symbols import icon


BASE = "#f5f9ff"
HOVER = "#dbeaff"
TEXT = "#14395f"
IDLE_ALPHA = .32
IDLE = "#303847"
ICON_SIZE = 21
BAR_WIDTH = 32


def placement(rect, work, width, height, gap):
    left, top, right, bottom = rect
    x0, y0, x1, y1 = work
    if right + gap + width <= x1:
        x = right + gap
    elif left - gap - width >= x0:
        x = left - gap - width
    else:
        x = right - gap - width
    y = (top + bottom - height) // 2
    return max(x0, min(x, x1-width)), max(y0, min(y, y1-height))


class Sidebar:
    def __init__(self, app):
        self.app = app
        self.window = self.timer = self.target = None
        self.buttons = []
        self.pressed = None
        self.hover_until = 0
        self.actions = [
            ("back", "返回", lambda: app.send_keyevent(4)),
            ("home", "主页", lambda: app.send_keyevent(3)),
            ("tasks", "多任务", lambda: app.send_keyevent(187)),
            ("keyboard", "键盘输入", app.open_keyboard),
            ("louder", "音量加", lambda: app.send_keyevent(24)),
            ("quieter", "音量减", lambda: app.send_keyevent(25)),
            ("camera", "截图", app.capture_screenshot),
            ("record", "开始录制", app.toggle_recording),
            ("power", "电源键", app.power_key),
            ("panel", "手机息屏", lambda: app.set_device_screen(app.screen_off.get())),
            ("crop", "局部投屏", app.open_crop),
            ("mini", "迷你窗", app.toggle_mini),
            ("full", "恢复完整界面", lambda: app.restore_full_view(self.target)),
        ]

    def toggle(self):
        if self.app.sidebar_enabled.get():
            self.app.status.configure(text="点击投屏画面显示侧栏，移入鼠标可查看功能名称")
            self.app.update_actions()
            if self.app.running(self.app.processes, self.app.option_serial):
                self.app.bring_back_video()
        else:
            self.close()
            self.app.status.configure(text="投屏侧栏已关闭")

    def sync(self, projecting):
        if not projecting or not self.app.sidebar_enabled.get() or self.app.closing:
            self.close()
        elif self.timer is None:
            self.timer = self.app.after(0, self.tick)

    def close(self):
        if self.timer:
            self.app.after_cancel(self.timer)
            self.timer = None
        if self.window:
            self.window.destroy()
            self.window = None
        self.pressed = None
        self.hover_until = 0
        self.buttons.clear()
        self.target = None

    def invoke(self, i, secondary=False):
        device = self.app.selected_device_silent()
        if (device and device.state == "device" and self.target is not None
                and self.app.processes.get(device.serial) is self.target and self.target.poll() is None):
            if secondary and self.actions[i][0] == "mini":
                self.app.mini_settings()
            else:
                self.actions[i][2]()

    def press(self, i, event):
        self.pressed = (i, self.target, time.monotonic(), event.num)
        if self.actions[i][0] == "power":
            press = self.pressed
            def hold():
                if self.pressed is press and self.target is press[1]:
                    self.pressed = None
                    if event.widget.winfo_containing(*event.widget.winfo_pointerxy()) == event.widget:
                        self.app.power_key(long=True, expected=self.target)
            self.app.after(650, hold)

    def release(self, i, event):
        press, self.pressed = self.pressed, None
        if not press or press[:2] != (i, self.target) or press[3] != event.num:
            return
        if not (0 <= event.x < event.widget.winfo_width() and 0 <= event.y < event.widget.winfo_height()):
            return
        self.hover_until = time.monotonic() + .25
        if self.actions[i][0] == "power" and time.monotonic() - press[2] >= .65:
            self.app.power_key(long=True, expected=self.target)
        else:
            self.invoke(i, secondary=event.num == 3)

    def create(self):
        win = self.window = tk.Toplevel(self.app, bg=BASE)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-alpha", IDLE_ALPHA)
        mirror_window.prepare_sidebar(win)
        self.last = None
        self.label_font = font.Font(root=win, family="Microsoft YaHei UI", size=10)
        labels = [label for _, label, _ in self.actions[:-1]] + ["截图编辑", "停止录制", "手机亮屏"]
        # Tk also inserts padx between the image and text in compound labels.
        self.extra_width = max(self.label_font.measure(label) for label in labels) + self.app.px(7)
        for i, (symbol, _, _) in enumerate(self.actions):
            btn = tk.Label(win, bg=BASE, fg=TEXT, bd=0, padx=0, pady=0, cursor="hand2",
                           font=self.label_font)
            ink = "#ce3245" if symbol == "record" else TEXT
            btn.icons = [icon(self.app, symbol, self.app.px(ICON_SIZE), ink, color) for color in (BASE, HOVER)]
            if symbol == "record":
                btn.idle_icons = btn.icons
                btn.stop_icons = [icon(self.app, "stop", self.app.px(ICON_SIZE), ink, color) for color in (BASE, HOVER)]
            btn.dim = icon(self.app, symbol, self.app.px(ICON_SIZE), "#ffacb4" if symbol == "record" else "#ffffff", IDLE)
            if symbol in ("camera", "mini"):
                btn.bind("<ButtonPress-3>", lambda e, n=i: self.press(n, e))
                btn.bind("<ButtonRelease-3>", lambda e, n=i: self.release(n, e))
            btn.configure(image=btn.icons[0])
            btn.bind("<Enter>", lambda e: e.widget.configure(bg=HOVER, image=e.widget.icons[1]))
            btn.bind("<Leave>", lambda e: e.widget.configure(bg=BASE, image=e.widget.icons[0])
                     if self.last and self.last[3] else e.widget.configure(bg=IDLE, image=e.widget.dim))
            btn.bind("<ButtonPress-1>", lambda e, n=i: self.press(n, e))
            btn.bind("<ButtonRelease-1>", lambda e, n=i: self.release(n, e))
            self.buttons.append(btn)

    def tick(self):
        try:
            self.follow_video()
        except (tk.TclError, OSError) as exc:
            # A wrapper can be recreated during minimize/restore. Don't lose the timer.
            self.app.log(f"侧栏正在重新连接：{exc}")
            self.close()
            if not self.app.closing and self.app.sidebar_enabled.get():
                self.timer = self.app.after(250, self.tick)

    def follow_video(self):
        app = self.app
        self.timer = None
        if app.closing or not app.sidebar_enabled.get():
            self.close()
            return
        d = app.selected_device_silent()
        process = app.processes.get(d.serial) if d and d.state == "device" else None
        if not process or process.poll() is not None:
            self.close()
            return
        keyboard = getattr(app, "keyboard_window", None) if getattr(app, "keyboard_serial", None) == d.serial else None
        bounds = mirror_window.sidebar_bounds(process, keyboard, self.window, app)
        # A Tk focus transition during a click must not withdraw the button
        # before it receives the matching release.
        if not bounds and self.window and process is self.target and self.pressed:
            if time.monotonic() - self.pressed[2] < 1.2:
                self.timer = app.after(60, self.tick)
                return
        if not bounds:
            self.pressed = None
            self.target = None
            if self.window and self.window.winfo_ismapped():
                self.window.withdraw()
                self.last = None
        else:
            if not self.window:
                self.create()
            self.target = process
            self.position(*bounds)
            mirror_window.stack_sidebar(self.window, process, keyboard)
        self.timer = app.after(85 if bounds else 200, self.tick)

    def position(self, rect, work):
        win, p = self.window, self.app.px
        cropped = bool(self.target and vars(self.target).get("active_crop"))
        count = len(self.actions) if cropped else len(self.actions)-1
        row = min(p(39), (work[3]-work[1])//count)
        height, width = row * count, p(BAR_WIDTH)
        x, y = placement(rect, work, width, height, 1)
        mx, my = win.winfo_pointerxy()
        inside = (win.winfo_ismapped() and win.winfo_rootx() <= mx < win.winfo_rootx()+win.winfo_width()
                  and win.winfo_rooty() <= my < win.winfo_rooty()+win.winfo_height())
        if inside:
            self.hover_until = time.monotonic() + .18
        inside = inside or self.pressed is not None or time.monotonic() < self.hover_until
        expanded = self.label_font.measure("恢复完整界面") + p(7) if cropped else self.extra_width
        extra = expanded if inside else 0
        flip = x + width + extra > work[2] or (x < rect[0] and x-extra >= work[0])
        if flip:
            x -= extra
        x = max(work[0], min(x, work[2]-width-extra))
        recording = self.app.running(self.app.recordings, self.app.option_serial)
        state = x, y, row, inside, flip, self.app.screen_off.get(), recording, cropped
        if self.last == state and win.winfo_ismapped():
            return
        self.last = state
        win.attributes("-alpha", 1.0 if inside else IDLE_ALPHA)
        win.configure(bg=BASE if inside else IDLE)
        win.geometry(f"{width+extra}x{height}+{x}+{y}")
        for i, (symbol, caption, _) in enumerate(self.actions):
            if i >= count:
                self.buttons[i].place_forget()
                continue
            if symbol == "panel" and self.app.screen_off.get():
                caption = "手机亮屏"
            btn = self.buttons[i]
            if symbol == "record":
                caption = "停止录制" if recording else "开始录制"
                btn.icons = btn.stop_icons if recording else btn.idle_icons
                btn.configure(image=btn.icons[int(btn.cget("bg") == HOVER)])
            if symbol == "camera":
                caption = "截图编辑"
            hover = inside and i*row <= my-y < (i+1)*row and x <= mx < x+width+extra
            dim = icon(self.app, "stop", p(ICON_SIZE), "#ffacb4", IDLE) if symbol == "record" and recording else btn.dim
            btn.configure(image=btn.icons[int(hover)] if inside else dim,
                          bg=(HOVER if hover else BASE) if inside else IDLE, text=caption if inside else "",
                          compound="right" if flip else "left",
                          anchor=("e" if flip else "w") if inside else "center",
                          padx=(width-p(ICON_SIZE))//2 if inside else 0)
            btn.place(x=0, y=i*row, width=width+extra, height=row)
        if not win.winfo_ismapped():
            win.deiconify()
        mirror_window.prepare_sidebar(win)
