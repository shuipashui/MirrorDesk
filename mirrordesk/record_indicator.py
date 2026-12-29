"""Click-through recording labels, one per video, outside the captured frames."""
import ctypes as ct
import tkinter as tk
from tkinter import font

from mirrordesk import mirror_window as mw


def client_area(process):
    hwnd = mw.find_window(process)
    if not hwnd:
        return
    u = mw.user
    root = u.GetAncestor(hwnd, 2)
    if not root or u.IsIconic(root) or not u.IsWindowVisible(hwnd):
        return
    # In web and mini views the SDL image can extend beyond its clipping slot.
    target = hwnd if root == hwnd else u.GetParent(hwnd)
    origin, rect = mw.wt.POINT(), mw.wt.RECT()
    if (target and u.GetClientRect(target, ct.byref(rect))
            and u.ClientToScreen(mw.wt.HWND(target), ct.byref(origin))):
        return root, origin.x, origin.y, rect.right, rect.bottom


class RecordIndicator:
    def __init__(self, app, serial):
        self.app, self.serial = app, serial
        self.win = win = tk.Toplevel(app)
        win.withdraw()
        win.overrideredirect(True)
        bg = "#152132"
        win.configure(bg=bg)
        win.attributes("-alpha", .93)
        self.font = font.Font(root=win, family="Segoe UI", size=10, weight="bold")
        self.dot = tk.Label(win, text="●", bg=bg, fg="#ff586b", font=self.font, bd=0, padx=0, pady=0)
        self.dot.pack(side="left", padx=(app.px(7),app.px(5)))
        self.label = tk.Label(win, font=self.font, bg=bg, fg="white", anchor="w", justify="left",
                              bd=0, padx=0, pady=0)
        self.label.pack(side="left", fill="both", expand=True, padx=(0,app.px(7)))
        self.last = self.timer = None
        self.text = ""
        self.saving = False
        self.timer = app.after_idle(self.tick)

    def close(self):
        if self.timer:
            self.app.after_cancel(self.timer)
        self.win.destroy()

    def tick(self):
        self.timer = None
        app = self.app
        if app.closing or self.serial not in app.recordings:
            self.close()
            app.indicators.pop(self.serial, None)
            return
        video = app.processes.get(self.serial)
        picker = app.region_overlay
        bounds = None
        if (video and isinstance(video.pid, int) and video not in app.stopping
                and not (picker and picker.process is video)):
            bounds = client_area(video)
        if bounds and bounds[3] >= app.px(90) and bounds[4] >= app.px(62):
            if self.place(*bounds):
                self.timer = app.after(25, self.tick)
                return
        elif self.win.winfo_ismapped():
            self.win.withdraw()
            self.last = None
        self.timer = app.after(120 if bounds else 350, self.tick)

    def place(self, root, left, top, width, height):
        p, win, u = self.app.px, self.win, mw.user
        state = root, left, top, width, self.text, self.saving
        if self.last != state:
            self.last = state
            lines = [self.text]
            if self.font.measure(self.text) + p(44) > width:
                lines = self.text.split(" · ")
            self.dot.configure(fg="#ffc865" if self.saving else "#ff586b")
            self.label.configure(text="\n".join(lines))
            w = min(width-p(8), max(map(self.font.measure, lines)) + self.dot.winfo_reqwidth() + p(21))
            h = self.font.metrics("linespace") * len(lines) + p(10)
            win.geometry(f"{w}x{h}+{left+min(p(10),(width-w)//2)}+{top+p(8)}")
            win.update_idletasks()
        if not win.winfo_ismapped():
            # Windows must paint the layered surface before enabling click-through.
            win.deiconify()
            return True
        handle = u.GetAncestor(win.winfo_id(), 2)
        # Tk can reset extended styles on first mapping or after a DPI change.
        flags = 0x08080020  # WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TRANSPARENT
        style = u.GetWindowLongW(handle, -20)
        if style & flags != flags:
            u.SetWindowLongW(handle, -20, style | flags)
        # Stay directly above this phone, below any unrelated foreground window.
        previous = u.GetWindow(root, 3)
        if previous != handle:
            pinned = bool(u.GetWindowLongW(root, -20) & 8)
            if pinned != bool(u.GetWindowLongW(handle, -20) & 8):
                u.SetWindowPos(handle, -1 if pinned else -2, 0, 0, 0, 0, 0x13)
            if previous and not pinned and u.GetWindowLongW(previous, -20) & 8:
                previous = None
            u.SetWindowPos(handle, previous, 0, 0, 0, 0, 0x13)
