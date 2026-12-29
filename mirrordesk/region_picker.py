"""Frame-relative selection for the live SDL overlay and the screenshot fallback."""
import ctypes as ct
import re
import tkinter as tk
from tkinter import ttk

from mirrordesk import mirror_window as mw


def bounds(value, rotation):
    w, h, x, y = map(int, value.split(":"))
    if rotation % 2:
        w, h, x, y = h, w, y, x
    return x, y, x+w, y+h


def dimensions(value, rotation):
    if not value:
        return "至少 64 × 64 像素"
    x, y, r, b = bounds(value, rotation)
    return f"{r-x} × {b-y} 像素"


def fit(width, height, ratio):
    w = min(width, round(height*ratio))
    h = min(height, round(width/ratio))
    return (width-w)//2, (height-h)//2, w, h


def texture(process):
    match = re.fullmatch(r"(\d+)x(\d+)", vars(process).get("video_size", ""))
    return tuple(map(int, match.groups())) if match else ()


def moved(box, dx, dy, width, height):
    x, y, r, b = box
    dx = max(-x, min(dx, width-r))
    dy = max(-y, min(dy, height-b))
    return x+dx, y+dy, r+dx, b+dy


class Selection:
    def __init__(self, canvas, changed, events=None):
        self.canvas = canvas
        self.events = events or canvas
        self.changed = changed
        self.box = self.drag = None
        self.radius = max(4, round(canvas.winfo_fpixels("1i")/20))
        self.events.bind("<ButtonPress-1>", self.start)
        self.events.bind("<Motion>", self.hover)
        self.events.bind("<B1-Motion>", self.motion)
        self.events.bind("<ButtonRelease-1>", self.release)

    def point(self, e):
        return (min(self.width, max(0, e.x)), min(self.height, max(0, e.y)))

    def hit(self, x, y):
        if self.box:
            a, b, r, d = self.box
            for i, j, opposite in ((a,b,(r,d)), (r,d,(a,b)), (r,b,(a,d)), (a,d,(r,b))):
                if max(abs(i-x), abs(j-y)) <= self.radius*2:
                    return opposite
            if a < x < r and b < y < d:
                return "move"

    def hover(self, e):
        hit = self.hit(e.x, e.y)
        self.events.configure(cursor="fleur" if hit == "move" else "sizing" if hit else "crosshair")

    def start(self, e):
        hit = self.hit(e.x, e.y)
        x, y = self.point(e)
        self.drag = (hit, x, y, self.box)
        if hit is None:
            self.select((x, y, x, y))

    def motion(self, e):
        if self.drag:
            hit, x, y, original = self.drag
            u, v = self.point(e)
            self.select(moved(original, u-x, v-y, self.width, self.height) if hit == "move"
                        else (*(hit or (x,y)), u, v))

    def release(self, e):
        self.motion(e)
        self.drag = None

    def resize(self, w, h):
        self.width, self.height = w, h
        self.drag = None

    def select(self, points, notify=True):
        x, y, r, b = points
        x, r = sorted((max(0,min(n,self.width)) for n in (x,r)))
        y, b = sorted((max(0,min(n,self.height)) for n in (y,b)))
        self.box = x, y, r, b
        c = self.canvas
        c.delete("selection")
        c.create_rectangle(*self.box, outline="#0e365f", width=4, tags="selection")
        c.create_rectangle(*self.box, outline="#39d4ff", width=2, tags="selection")
        k = self.radius
        for u, v in ((x,y),(r,y),(x,b),(r,b)):
            c.create_rectangle(u-k,v-k,u+k,v+k, fill="white", outline="#0776cd", width=2, tags="selection")
        if notify:
            self.changed(self.box)


def crop_button(parent, role, caption, command=None, *, live=False, disabled=False):
    """Shared selection controls for the floating strip and the full preview."""
    colors = {
        "apply": ("#2563eb", "#ffffff", "#1d4ed8", "#1742ad"),
        "detect": ("#d6eaff", "#103f88", "#badbff", "#a1ceff"),
        "reset": ("#e8eef6", "#364862", "#dae3ef", "#c8d6e8"),
        "cancel": ("#35465e", "#f3f6fb", "#485c78", "#29384d"),
    }
    bg, fg, hover, down = colors[role]
    inactive, muted = ("#314055", "#aabbd2") if live else ("#e7edf6", "#6c7e95")
    style = ttk.Style(parent)
    name = f"Crop{role}{'Live' if live else 'Preview'}.TButton"
    p = lambda n: round(n*parent.winfo_fpixels("1i")/96)
    style.configure(name, background=bg, foreground=fg, relief="flat", borderwidth=0,
                    padding=(p(12), p(7)), width=-1,
                    font=("Microsoft YaHei UI", 10, "bold" if role == "apply" else "normal"))
    states = [("disabled", inactive), ("pressed", down), ("active", hover), ("!disabled", bg)]
    style.map(name, foreground=[("disabled", muted), ("!disabled", fg)],
              background=states, lightcolor=states, darkcolor=states, bordercolor=states)
    return ttk.Button(parent, style=name, text=caption, command=command,
                      state="disabled" if disabled else "normal", cursor="hand2")


class LiveRegion:
    """A dim input shield catches drags. A keyed overlay draws crisp, opaque handles."""
    def __init__(self, app, serial, process, hwnd, natural, rotation):
        self.app, self.serial, self.process, self.hwnd = app, serial, process, hwnd
        self.natural, self.rotation = natural, rotation
        self.region = app.last_regions.get(serial)
        self.geometry = self.timer = None
        self.windows = []
        def layer():
            win = tk.Toplevel(app)
            self.windows.append(win)
            win.withdraw()
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.bind("<Escape>", lambda _: self.close())
            win.bind("<Return>", lambda _: self.apply())
            win.bind("<Button-3>", lambda _: self.close())
            return win
        self.shield = layer()
        self.shield.configure(bg="black")
        self.shield.attributes("-alpha", .24)
        self.draw = layer()
        self.draw.attributes("-transparentcolor", "#010203")
        canvas = tk.Canvas(self.draw, bg="#010203", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        self.selector = Selection(canvas, self.changed, self.shield)
        self.bar = layer()
        p = app.px
        body = tk.Frame(self.bar, bg="#172438", padx=p(8), pady=p(8),
                        highlightbackground="#465870", highlightthickness=1)
        body.pack()
        self.hint = tk.Label(body, width=19, anchor="center", fg="#d0e7ff", bg="#172438",
                             font=("Microsoft YaHei UI", 10))
        self.hint.pack(side="left", padx=(0,p(6)))
        self.ok = crop_button(body, "apply", "应用选区", self.apply, live=True, disabled=True)
        self.ok.pack(side="right")
        crop_button(body, "cancel", "取消", self.close, live=True).pack(side="right", padx=p(6))
        crop_button(body, "detect", "识别视频", self.preview, live=True).pack(side="right")
        self.bar.update_idletasks()
        self.shield.bind("<Double-Button-1>", lambda _: self.apply())
        self.tick()
        if self.windows:
            self.shield.focus_force()

    def preview(self):
        self.close()
        self.app.preview_crop(self.serial)

    def apply(self):
        if not self.region or not self.windows:
            return
        if texture(self.process) != self.frame:
            return
        self.close()
        self.app.change_region(self.process, self.region)

    def close(self):
        if self.timer:
            self.app.after_cancel(self.timer)
            self.timer = None
        for win in self.windows:
            win.destroy()
        self.windows.clear()
        self.app.region_overlay = None

    def changed(self, box):
        w, h = self.actual
        coords = [round(n*scale) for n, scale in zip(box, (w/self.selector.width,h/self.selector.height)*2)]
        self.region = self.app.crop_bounds(coords, w, h, self.rotation)
        self.ok.configure(state="normal" if self.region else "disabled")
        self.hint.configure(text=dimensions(self.region,self.rotation))

    def tick(self):
        u, hwnd = mw.user, self.hwnd
        frame = texture(self.process)
        pt, rect = mw.wt.POINT(), mw.wt.RECT()
        if (self.app.closing or self.app.processes.get(self.serial) is not self.process or
                self.process.poll() is not None or self.process in self.app.stopping or
                not frame or u.IsIconic(hwnd) or not u.IsWindowVisible(hwnd) or
                not u.GetClientRect(mw.wt.HWND(hwnd),ct.byref(rect)) or
                not u.ClientToScreen(mw.wt.HWND(hwnd),ct.byref(pt)) or min(rect.right,rect.bottom)<10):
            self.close()
            return
        v, t = frame
        w, h = self.natural
        if v != t and w != h:
            self.rotation = int((v>t) != (w>h))
        self.actual = (h,w) if self.rotation%2 else (w,h)
        self.frame = frame
        dx, dy, width, height = fit(rect.right, rect.bottom, v/t)
        x, y = pt.x+dx, pt.y+dy
        geometry = x, y, width, height, frame
        if self.geometry != geometry:
            initial = self.geometry is None
            self.geometry = geometry
            for win in (self.shield, self.draw):
                win.geometry(f"{width}x{height}+{x}+{y}")
                if initial:
                    win.deiconify()
            if initial:
                self.draw.update_idletasks()
                target = u.GetAncestor(self.draw.winfo_id(),2)
                u.SetWindowLongW(target,-20,u.GetWindowLongW(target,-20)|0x80020)
            left, top, right, bottom = mw.window_bounds(hwnd)[1]
            bw, bh = self.bar.winfo_reqwidth(), self.bar.winfo_reqheight()
            bx = max(left,min(right-bw,x+(width-bw)//2))
            by = y+height+4 if y+height+bh+4<=bottom else max(top,y-bh-4)
            self.bar.geometry(f"+{bx}+{by}")
            if initial:
                self.bar.deiconify()
            self.selector.resize(width,height)
            if self.region:
                a, b = self.actual
                area = bounds(self.region, self.rotation)
                # Moving or resizing a window must not quantize the saved phone coordinates.
                self.selector.select([round(n*s) for n,s in zip(area, (width/a,height/b)*2)], notify=False)
                if area[2] <= a and area[3] <= b:
                    self.ok.configure(state="normal")
                    self.hint.configure(text=dimensions(self.region,self.rotation))
                else:
                    self.region = None
                    self.ok.configure(state="disabled")
                    self.hint.configure(text="请重新框选")
            else:
                self.selector.canvas.delete("selection")
                self.selector.box = None
                self.ok.configure(state="disabled")
                self.hint.configure(text="拖动框选 · Esc 取消")
        self.timer = self.app.after(120,self.tick)
