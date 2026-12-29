"""An offline HTML document with the live SDL window in an embedded element."""
import tkinter as tk
from tkinter import ttk, colorchooser
import re
import time
import threading
from collections import Counter

from mirrordesk import mirror_window as mw
from mirrordesk.symbols import icon
from mirrordesk.web_articles import ARTICLES, TEMPLATES


def dominant_color(samples):
    if not samples:
        return None
    # Group near-identical colors introduced by video compression.
    buckets = [tuple(v // 12 for v in rgb) for rgb in samples]
    winner = Counter(buckets).most_common(1)[0][0]
    group = [rgb for rgb, key in zip(samples, buckets) if key == winner]
    return "#%02x%02x%02x" % tuple(sorted(c)[len(group)//2] for c in zip(*group))


def mapped_point(area, video, x, y):
    left, top, right, bottom = area
    vx, vy, width, height = video
    clamp = lambda n: max(0., min(1., n))
    fx = clamp((x-left) / max(1, right-left-1))
    fy = clamp((y-top) / max(1, bottom-top-1))
    return vx + round(fx*(width-1)), vy + round(fy*(height-1))


class WebView:
    def __init__(self, app, process, hwnd, close):
        from tkinterweb import HtmlFrame
        self.app = app
        self.video = mw.EmbeddedVideo(process, hwnd)
        self.window = win = tk.Toplevel(app, bg="#eef2f7")
        win.withdraw()
        self.template = app.config_data.get("web_template")
        if self.template not in TEMPLATES:
            self.template = "设计指南"
        self.articles = TEMPLATES[self.template]
        win.title(self.template + "  ·  本地文档")
        win.iconphoto(False, *(icon(app, "web", size, "#ffffff", "#2459de") for size in (16, 32, 48)))
        win.protocol("WM_DELETE_WINDOW", close)
        p = app.px
        self.index = 0
        self.article_job = self.article_layout = None
        self.links = []
        self.trim = True
        self.toolbar_buttons = []
        self.background = "#ffffff"
        self.tab_color = "#e7ecf4"
        self.side = "right"
        self.side_buttons = {}
        split = app.config_data.get("web_split")
        self.split = split if isinstance(split, (float, int)) and .18 <= split <= .72 else None
        self.picker = self.drag_start = None
        self.scroll_lock = threading.Lock()
        self.scroll_pending = 0
        self.scroll_busy = self.closed = False
        self.scroll_size = None
        try:
            _, (x0, y0, x1, y1) = mw.window_bounds(hwnd)
            width, height = min(p(1070), x1-x0-p(24)), min(p(715), y1-y0-p(54))
            win.geometry(f"{width}x{height}+{x0+(x1-x0-width)//2}+{y0+p(32)}")
            win.minsize(min(width, p(600)), min(height, p(360)))
            header = tk.Frame(win)
            header.pack(fill="x")
            self.compact_header = False
            tabs = tk.Frame(header, bg="#e7ecf4", padx=p(10), pady=p(5))
            tabs.pack(fill="x")
            for i, (title, *_) in enumerate(self.articles):
                link = tk.Button(tabs, text=title, bg="#e7ecf4", fg="#344964", activebackground="#ffffff",
                                 cursor="hand2", bd=0, padx=p(18), pady=p(4), anchor="w",
                                 command=lambda n=i: self.select(n))
                link.pack(side="left", padx=p(2))
                self.links.append(link)
            for side, label in (("right", "靠右"), ("left", "靠左")):
                button = tk.Button(tabs, text=label, cursor="hand2", bd=0, padx=p(12), pady=p(4),
                                   command=lambda value=side: self.set_side(value))
                button.pack(side="right", padx=p(1))
                self.side_buttons[side] = button
            self.side_label = tk.Label(tabs, text="投屏位置", padx=p(9))
            self.side_label.pack(side="right")
            nav = tk.Frame(header, bg="white", padx=p(12), pady=p(7))
            nav.pack(fill="x")
            for label, delta in [("‹", -1), ("›", 1)]:
                tk.Button(nav, text=label, font=("Segoe UI", 13), cursor="hand2", bd=0,
                          bg="white", fg="#405471", padx=p(7), pady=0,
                          command=lambda d=delta: self.select((self.index+d) % len(self.articles))).pack(side="left")
            self.template_button = tk.Menubutton(nav, text=self.template+" ▾", relief="flat", cursor="hand2",
                                                  padx=p(6), pady=p(3))
            menu = tk.Menu(self.template_button, tearoff=False)
            for template in TEMPLATES:
                menu.add_command(label=template, command=lambda n=template: self.set_template(n))
            self.template_button.configure(menu=menu)
            self.template_button.pack(side="left")
            self.nav = nav
            self.tabs = tabs
            self.colors = []
            for shade in (None, "#000000", "#181a1e", "#edf2f7", "#f5f5f5", "#ffffff"):
                swatch = tk.Button(nav, text="" if shade else "＋", width=2, bg=shade or "#dbe6f6",
                                   relief="solid", bd=1, cursor="hand2",
                                   command=lambda c=shade: self.set_color(c))
                swatch.pack(side="right", padx=p(3))
                swatch.shade = shade
                self.colors.append(swatch)
            for label, fn in (("点选", self.pick_color), ("一键取色", self.auto_color)):
                tk.Button(nav, text=label, command=fn, cursor="hand2", bd=0,
                          padx=p(6), pady=p(3)).pack(side="right")
            self.address = tk.Label(nav, width=1, anchor="w", bg="#f0f4f9", fg="#41516a", padx=p(14), pady=p(4),
                                    font=("Microsoft YaHei UI", 9))
            self.address.pack(side="left", fill="x", expand=True, padx=p(8))
            self.address.bind("<Configure>", lambda _: self.update_address())
            ttk.Separator(win).pack(fill="x")
            self.build_toolbar()
            self.page = view = HtmlFrame(win, messages_enabled=False, javascript_enabled=False, selection_enabled=False,
                threading_enabled=False, images_enabled=False, objects_enabled=False, forms_enabled=False,
                vertical_scrollbar=False, horizontal_scrollbar=False, on_link_click=lambda _: None)
            view.pack(fill="both", expand=True)
            view.load_html(self.layout())
            self.pane = tk.Frame(view.html, bd=0, highlightthickness=0)
            self.slot = tk.Frame(self.pane, bg="white", bd=0, highlightthickness=0)
            self.divider = tk.Frame(self.pane, cursor="sb_h_double_arrow")
            self.line = tk.Frame(self.divider, cursor="sb_h_double_arrow")
            self.line.place(relx=.5, rely=.5, anchor="center", width=p(3), height=p(58))
            for widget in (self.divider, self.line):
                widget.bind("<ButtonPress-1>", self.begin_split)
                widget.bind("<B1-Motion>", self.move_split)
                widget.bind("<ButtonRelease-1>", self.end_split)
                widget.bind("<Double-Button-1>", self.reset_split)
            for widget in (view.html, self.pane):
                widget.bind("<MouseWheel>", self.margin_input)
                widget.bind("<ButtonPress-2>", self.margin_input)
                widget.bind("<ButtonPress-3>", self.margin_input)
            win.bind("<MouseWheel>", self.margin_input, add=True)
            self.resize(width, height)
            view.document.getElementById("preview").widget = self.pane
            color = app.config_data.get("web_background")
            self.set_color(color if isinstance(color, str) and re.fullmatch("#[0-9a-fA-F]{6}", color) else "#ffffff",
                           remember=False)
            self.select(0)
            if app.config_data.get("web_side") == "left":
                self.set_side("left", remember=False)
            win.update_idletasks()
            self.taskbar_group("MirrorDesk.WebView")
            win.state("zoomed")
            # Tkhtml maps replacement widgets on its first window layout event.
            win.update()
            view.html.bind("<Configure>", self.on_resize, add=True)
            self.resize(win.winfo_width(), win.winfo_height())
            win.update_idletasks()
            if self.slot.winfo_width() < 20 or not self.slot.winfo_ismapped():
                raise RuntimeError("网页预览区域尚未就绪")
            self.video.mount(self.slot)
            self.slot.bind("<Configure>", lambda _: self.video.fit(self.slot))
            win.bind("<Configure>", self.on_resize)
            win.lift()
            win.focus_force()
        except Exception:
            self.destroy()
            raise

    def screen_rect(self):
        return (self.slot.winfo_rootx(), self.slot.winfo_rooty(),
                self.slot.winfo_width(), self.slot.winfo_height())

    def apply_sample(self, points):
        color = dominant_color(self.video.pixels(points))
        if color:
            self.set_color(color)
            self.address.configure(text=f"已取色   {color.upper()}")
        else:
            self.address.configure(text="请让投屏画面保持可见后重试")

    def auto_color(self):
        x, y, w, h = self.screen_rect()
        self.apply_sample([(x + round(w*i), y + round(h*j))
                           for i in (.04, .96) for j in (.12, .25, .38, .5, .62, .75, .88)])

    def cancel_pick(self, event=None):
        if self.picker:
            self.picker.destroy()
            self.picker = None
            self.update_address()

    def pick_color(self):
        if self.picker:
            self.cancel_pick()
            return
        x, y, w, h = self.screen_rect()
        # A temporary input surface absorbs both halves of the click.
        overlay = self.picker = tk.Toplevel(self.window, cursor="crosshair", bg="black")
        overlay.withdraw()
        overlay.overrideredirect(True)
        overlay.transient(self.window)
        overlay.attributes("-alpha", .01)
        overlay.geometry(f"{w}x{h}+{x}+{y}")
        self.address.configure(text="点击画面取色，Esc 取消")

        def sample(event):
            self.cancel_pick()
            point = event.x_root, event.y_root
            if 0 <= event.x < w and 0 <= event.y < h:
                self.window.after(45, lambda: self.apply_sample([point]))

        overlay.bind("<ButtonRelease-1>", sample)
        overlay.bind("<Button-3>", self.cancel_pick)
        overlay.bind("<Escape>", self.cancel_pick)
        overlay.bind("<FocusOut>", self.cancel_pick)
        overlay.deiconify()
        overlay.lift()
        overlay.focus_force()

    def begin_split(self, event):
        self.drag_start = event.x_root, self.pane.winfo_width()
        self.line.configure(bg="#3778ed")
        return "break"

    def move_split(self, event):
        if self.drag_start:
            start, initial = self.drag_start
            delta = (event.x_root-start) * (1 if self.side == "left" else -1)
            self.split = min(.72, max(.18, (initial+delta)/max(1, self.page.html.winfo_width())))
            self.resize(self.window.winfo_width(), self.window.winfo_height())
        return "break"

    def end_split(self, event):
        if self.drag_start:
            self.drag_start = None
            self.line.configure(bg="#929eaf")
            self.app.config_data["web_split"] = self.split
            self.app.save_config()
        return "break"

    def reset_split(self, event):
        self.drag_start = self.split = None
        self.app.config_data.pop("web_split", None)
        self.app.save_config()
        self.resize(self.window.winfo_width(), self.window.winfo_height())
        return "break"

    def touch_area(self, event):
        html = self.page.html
        left, top = html.winfo_rootx(), html.winfo_rooty()
        right, bottom = left + html.winfo_width(), top + html.winfo_height()
        x, y, w, h = self.screen_rect()
        if not (left <= event.x_root < right and top <= event.y_root < bottom):
            return None
        if not self.slot.winfo_ismapped() or y+h <= top or y >= bottom:
            return None
        if event.x_root < x:
            right = x
        elif event.x_root >= x+w:
            left = x+w
        else:
            return None
        return (left, top, right, bottom)

    def margin_input(self, event):
        area = self.touch_area(event)
        if area:
            point = mapped_point(area, self.screen_rect(), event.x_root, event.y_root)
            if event.num in (2, 3):
                action = "middle" if event.num == 2 else "back"
                if self.video.pointer(action, *point):
                    self.video.pointer(action + "_up", *point)
            elif event.delta:
                self.scroll_phone(event.delta)
        return "break"

    def scroll_phone(self, delta):
        # A wheel posted to an unfocused SDL child may never reach the phone.
        proc = self.video.process
        serial = next((s for s, p in self.app.processes.items() if p is proc), None)
        if not serial:
            return
        with self.scroll_lock:
            if delta * self.scroll_pending < 0:
                self.scroll_pending = 0
            self.scroll_pending = max(-480, min(480, self.scroll_pending + delta))
            if self.scroll_busy:
                return
            self.scroll_busy = True
        threading.Thread(target=self.send_scroll, args=(serial, proc), daemon=True).start()

    def send_scroll(self, serial, proc):
        try:
            while not self.closed and proc.poll() is None and self.app.processes.get(serial) is proc:
                with self.scroll_lock:
                    delta, self.scroll_pending = self.scroll_pending, 0
                    if not delta:
                        self.scroll_busy = False
                        return
                if not self.scroll_size:
                    result = self.app.scroll_command(serial, "wm", "size")
                    sizes = re.findall(r"(\d+)x(\d+)", result)
                    if not sizes:
                        raise ValueError("无法读取屏幕尺寸")
                    self.scroll_size = tuple(map(int, sizes[-1]))
                w, h = sorted(self.scroll_size, reverse=self.video.ratio > 1)
                cx, cy = w//2, h//2
                crop = vars(proc).get("active_crop")
                if crop:
                    cw, ch, x, y = map(int, crop.split(":"))
                    if self.app.read_crop_rotation(serial) % 2:
                        cw, ch, x, y = ch, cw, y, x
                    cx, cy, h = x+cw//2, y+ch//2, ch
                distance = round(h * min(.28, .09 * max(1, abs(delta)/120)))
                offset = distance if delta > 0 else -distance
                if self.closed or proc.poll() is not None or self.app.processes.get(serial) is not proc:
                    break
                self.app.scroll_command(serial, "input", "swipe", cx, cy-offset, cx, cy+offset, 165)
        except (ValueError, RuntimeError) as exc:
            self.app.log(f"网页滚轮滑动失败 {exc}")
        with self.scroll_lock:
            self.scroll_busy = False
            self.scroll_pending = 0

    def set_side(self, side, remember=True):
        if side == self.side or side not in self.side_buttons:
            return
        # Move the article only. The live SDL window keeps its original parent.
        doc = self.page.document
        article = doc.getElementById("article")
        row = article.parentElement
        if side == "left":
            row.appendChild(article)
        else:
            row.insertBefore(article, doc.getElementById("sample"))
        self.bar.pack_configure(side=side)
        self.side = side
        self.update_arrow()
        self.resize(self.window.winfo_width(), self.window.winfo_height())
        self.style_side()
        if remember:
            self.app.config_data["web_side"] = side
            self.app.save_config()

    def style_side(self):
        for side, button in self.side_buttons.items():
            active = side == self.side
            button.configure(bg="#2459de" if active else self.background,
                             fg="white" if active else self.side_label.cget("fg"),
                             activebackground="#1744ba", activeforeground="white")

    def set_color(self, color, remember=True):
        if not color:
            color = colorchooser.askcolor(self.background, parent=self.window, title="网页底色")[1]
        if not color:
            return
        self.background = color
        r, g, b = bytes.fromhex(color[1:])
        dark = .299*r + .587*g + .114*b < 145
        ink, muted, accent = ("#f4f7fb", "#dae3ef", "#9cc6ff") if dark else ("#142438", "#243a52", "#134c97")
        self.page.add_css(f"body, table, #sample, #article {{background-color:{color}; color:{ink}}} "
                          f"p {{color:{muted}}} .tag {{color:{accent}}}")
        self.slot.configure(bg=color)
        self.pane.configure(bg=color)
        self.divider.configure(bg=color)
        self.line.configure(bg="#828b98" if dark else "#a0acbc")
        self.window.configure(bg=color)
        self.bar.configure(bg=color)
        self.tab_color = "#" + "".join(f"{round(.87*v + .13*(255 if dark else 0)):02x}" for v in (r, g, b))
        self.arrow.configure(bg=color, fg=ink, activebackground=self.tab_color, activeforeground=ink)
        self.tabs.configure(bg=self.tab_color)
        self.side_label.configure(bg=self.tab_color, fg=ink)
        self.style_side()
        self.nav.configure(bg=color)
        for item in self.nav.winfo_children():
            if item not in self.colors:
                item.configure(bg=color, fg=ink)
        for i, tab in enumerate(self.links):
            tab.configure(bg=color if i == self.index else self.tab_color, fg=ink,
                          activebackground=color, activeforeground=ink)
        style = ttk.Style(self.window)
        style.configure("WebBar.TButton", background=color, bordercolor=color,
                        lightcolor=color, darkcolor=color)
        style.map("WebBar.TButton", background=[("active", self.tab_color)])
        for btn in self.toolbar_buttons:
            btn.configure(style="WebBar.TButton", image=icon(self.app, btn.symbol, self.app.px(18), muted, color))
        self.sync_record_button()
        for btn in self.colors:
            if btn.shade:
                selected = btn.shade == color.lower()
                btn.configure(text="✓" if selected else "", fg=ink,
                              relief="sunken" if selected else "solid")
        if remember:
            self.app.config_data["web_background"] = color
            self.app.save_config()

    def layout(self):
        p = self.app.px
        return f"""<!doctype html><html><head><meta charset="utf-8"><style>
          body {{ margin:0; color:#172d4a; background:#ffffff; font-family:'Microsoft YaHei UI';
                  font-size:{p(15)}px; }}
          table {{ width:100%; border-collapse:collapse; }}
          td {{ vertical-align:top; padding:0; }}
          #article {{ padding:{p(26)}px {p(32)}px; }}
          #sample {{ width:1px; padding:0; background:white; text-align:right; }}
          .tag {{color:#2464cd; font-size:{p(13)}px; font-weight:bold;}}
          h1 {{font-size:1.62em; margin:.45em 0; }}
          h2 {{font-size:1.14em; margin:1.15em 0 .32em; }}
          p {{color:#496079; margin:0; line-height:1.65; }}
        </style></head><body><table><tr><td id="article"></td>
        <td id="sample"><span id="preview" allowscrolling="false"></span></td></tr></table></body></html>"""

    def build_toolbar(self):
        app, p = self.app, self.app.px
        self.bar = bar = tk.Frame(self.window, bg="white")
        bar.pack(side="right", fill="y")
        bar.grid_propagate(False)
        self.bar_columns = self.article_size = None
        self.folded = False
        self.arrow = tk.Button(bar, bd=0, highlightthickness=0, padx=0, pady=0, cursor="hand2",
                               font=("Segoe UI", 14, "bold"), command=self.toggle_toolbar)
        self.update_arrow()
        self.arrow.bind("<Button-3>", lambda e: self.app.projection_menu(
            next((s for s, proc in self.app.processes.items() if proc is self.video.process), None), e))
        bar.bind("<Configure>", lambda event: self.layout_toolbar(event.height))
        for i, (symbol, caption, _) in enumerate(app.sidebar.actions):
            if symbol == "full":
                continue
            if symbol == "share":
                caption = "打开或停止远程分享"
            if symbol == "panel":
                caption = "息屏 / 亮屏"
            if symbol == "power":
                caption = "电源键 · 长按调用手机电源功能"
            if symbol == "record":
                caption = "开始 / 停止录制"
                self.record_index = i
            self.add_button(bar, symbol, caption, lambda n=i: self.invoke(n))
            if symbol == "power":
                btn = self.toolbar_buttons[-1]
                btn.bind("<ButtonPress-1>", self.power_down)
                btn.bind("<ButtonRelease-1>", lambda e, n=i: self.power_up(e, n))
            if symbol == "mini":
                self.toolbar_buttons[-1].bind("<Button-3>", lambda _: app.mini_settings())
            if symbol == "camera":
                self.toolbar_buttons[-1].bind("<Button-3>", lambda _, n=i: self.invoke(n))
        self.add_button(bar, "phone", "完整画面 / 隐藏上下边缘", self.toggle_fit)
        if vars(self.video.process).get("active_crop"):
            self.add_button(bar, "full", "恢复完整界面", lambda: app.restore_full_view(self.video.process))
        self.layout_toolbar(self.app.px(500))
        self.sync_record_button()

    def update_arrow(self):
        self.arrow.configure(text="›" if self.folded == (self.side == "left") else "‹")

    def toggle_toolbar(self):
        self.folded = not self.folded
        self.update_arrow()
        self.bar_columns = None
        self.layout_toolbar(self.bar.winfo_height())

    def layout_toolbar(self, height):
        # Split into two columns before the bottom actions lose their hit area.
        p = self.app.px
        count = len(self.toolbar_buttons)
        if self.folded:
            if self.bar_columns != 0:
                self.bar_columns = 0
                for button in self.toolbar_buttons:
                    button.grid_remove()
                self.bar.configure(width=p(22))
                self.arrow.grid_remove()
                self.arrow.place(x=0, rely=.5, relwidth=1, height=p(52), anchor="w")
            return
        columns = 2 if height < p(28 * count + 36) else 1
        if columns == self.bar_columns:
            return
        self.bar_columns = columns
        self.bar.configure(width=p(44 if columns == 1 else 72), pady=p(4))
        self.arrow.place_forget()
        self.arrow.grid(row=0, column=0, columnspan=columns, sticky="ew")
        rows = (count + columns - 1) // columns
        for col in range(2):
            self.bar.columnconfigure(col, weight=int(col < columns))
        for i, button in enumerate(self.toolbar_buttons):
            self.bar.rowconfigure(i + 1, weight=int(i < rows), uniform="action" if i < rows else "")
            button.grid(row=1 + i % rows, column=i // rows, sticky="nsew")

    def power_down(self, event):
        self.power_started = time.monotonic()
        return "break"

    def power_up(self, event, index):
        start = getattr(self, "power_started", None)
        self.power_started = None
        if start and event.widget.winfo_containing(*event.widget.winfo_pointerxy()) == event.widget:
            self.invoke(index, long=time.monotonic() - start >= .65)
        return "break"

    def sync_record_button(self):
        serial = next((s for s, p in self.app.processes.items() if p is self.video.process), None)
        active = self.app.running(self.app.recordings, serial)
        self.toolbar_buttons[self.record_index].configure(
            image=icon(self.app, "stop" if active else "record", self.app.px(18), "#e34b5d", self.background))

    def add_button(self, bar, symbol, hint, command):
        p = self.app.px
        button = self.app.make_button(bar, "", command, tooltip=hint, style="Link.TButton")
        button.configure(image=icon(self.app, symbol, p(18), "#526988"), cursor="hand2", padding=p(4))
        button.symbol = symbol
        self.toolbar_buttons.append(button)

    def invoke(self, i, long=False):
        app = self.app
        process = self.video.process
        device = next((d for d in app.devices if app.processes.get(d.serial) is process), None)
        if device and device.state == "device" and process.poll() is None:
            if app.option_serial != device.serial:
                app.tree.selection_set(device.serial)
                app.update_selection()
            if long:
                app.power_key(long=True, expected=process)
            else:
                app.sidebar.actions[i][2]()

    def toggle_fit(self):
        self.trim = not self.trim
        self.video.trim = self.trim
        self.resize(self.window.winfo_width(), self.window.winfo_height())
        self.slot.update_idletasks()
        self.video.fit(self.slot)

    def set_template(self, name):
        self.template = name
        self.articles = TEMPLATES[name]
        self.template_button.configure(text=name+" ▾")
        self.window.title(name + "  ·  本地文档")
        for link, article in zip(self.links,self.articles):
            link.configure(text=article[0])
        self.app.config_data["web_template"] = name
        self.app.save_config()
        self.select(0)

    def select(self, index):
        self.index = index
        for i, btn in enumerate(self.links):
            btn.configure(bg=self.background if i == index else self.tab_color)
        self.update_address()
        self.queue_article()

    def queue_article(self):
        self.article_dirty = True
        if not self.closed and self.article_job is None:
            self.article_job = self.window.after_idle(self.fit_article)

    def fit_article(self):
        """Use actual Tkhtml line breaks and show only complete sections on one screen."""
        # Setting innerHTML runs a nested Tk update. Defer changes triggered
        # by that update until this measurement has finished.
        self.article_dirty = False
        try:
            self.render_article()
        finally:
            self.article_job = None
            if self.article_dirty:
                self.queue_article()

    def render_article(self):
        html, doc = self.page.html, self.page.document
        height = html.winfo_height()
        key = (self.template, self.index, html.winfo_width(), height,
               self.pane.winfo_reqwidth(), self.article_size, self.side)
        if self.closed or height < 2 or key == self.article_layout:
            return
        self.article_layout = key
        name, title, intro, sections = self.articles[self.index]
        weekly = self.template == "项目周报"
        notes = self.template == "阅读笔记"
        tag = f"WEEKLY　/　{name}" if weekly else f"随笔　·　{name}" if notes else f"DESIGN NOTES　/　0{self.index+1}"
        header = f'<div class="tag">{tag}</div><h1>{title}</h1>'
        parts = [f'<p id="s0">{intro}</p>']
        for i, (heading, paragraph) in enumerate(sections, 1):
            if weekly:
                part = (f'<div style="padding:.7em 0;border-bottom:1px solid #8295aa">'
                        f'<b>{heading}</b><p>{paragraph}</p></div>')
            else:
                prefix = "— " if notes else f"{i}. "
                part = f'<h2>{prefix}{heading}</h2><p>{paragraph}</p>'
            parts.append(f'<div id="s{i}">{part}</div>')
        article = doc.getElementById("article")
        article.innerHTML = header + "".join(parts)
        if self.closed:
            return
        limit = height - self.app.px(self.article_size[1])
        count = 0
        for i in range(len(parts)):
            rect = doc.getElementById(f"s{i}").getBoundingClientRect()
            if rect.y + rect.height > limit:
                break
            count += 1
        if count == 0:
            article.innerHTML = header + "<p>" + intro.split("。")[0] + "。</p>"
        elif count < len(parts):
            article.innerHTML = header + "".join(parts[:count])
        self.page.yview_moveto(0)

    def update_address(self):
        width = self.address.winfo_width()
        name = self.articles[self.index][0]
        text = "本地文档    /    " + self.template + "    /    " + name if width >= self.app.px(246) else (
            name if width >= self.app.px(100) else "")
        if self.address.cget("text") != text:
            self.address.configure(text=text)

    def resize(self, width, height):
        # Restoring the saved side can run while the withdrawn window is 1x1.
        # Keep the initial geometry until Tk reports the actual client size.
        if width <= 1 or height <= 1:
            return
        p = self.app.px
        ratio = self.video.ratio
        # The address is packed last and can shrink while all controls stay visible.
        # Do not measure the address or the two frames while changing their pack direction.
        # Both receive transient sizes when Tk folds the toolbar.
        controls_width = sum(widget.winfo_reqwidth() for group in (self.tabs,self.nav)
                             for widget in group.winfo_children() if widget is not self.address)
        compact = width >= controls_width + p(130)
        if compact != self.compact_header:
            self.compact_header = compact
            self.tabs.pack_configure(side="left" if compact else "top", fill="y" if compact else "x")
            self.nav.configure(pady=p(2 if compact else 7))
            self.nav.pack_configure(side="left" if compact else "top", expand=compact,
                                    fill="both" if compact else "x")
        available = self.page.html.winfo_width()
        if available <= 1:
            available = width - p(54)
        handle = p(12)
        viewport = self.page.html.winfo_height()
        pane_height = max(1, viewport - p(4)) if viewport > 1 else max(p(135), height-p(144))
        visible = .94 if self.trim and ratio < .8 else 1
        # Fit portrait video to the available height unless the user moved the divider.
        fit_width = pane_height * ratio / visible + handle + p(64)
        fraction = self.split or (.53 if ratio > 1 else max(.34, min(.72, fit_width/max(1, available))))
        # Clamp the displayed split only, so a large-screen preference survives
        # a narrow window or a move to a smaller laptop.
        article_min = min(p(320), round(available * .48))
        pane_width = min(max(p(144), round(available*fraction)), max(handle+2, available-article_min))
        # Use the outer frame for breakpoints. The inner width changes when
        # reflow shows a scrollbar and could otherwise toggle the font repeatedly.
        frame_width = max(available, self.page.winfo_width())
        article_width = max(frame_width * (1-fraction), min(p(320), frame_width*.48))
        if article_width < p(410) or pane_height < p(370):
            size = (14, 14, 16)
        elif article_width >= p(800) and pane_height >= p(570):
            size = (17, 34, 48)
        else:
            size = (15, 24, 28)
        if size != self.article_size:
            self.article_size = size
            font, vertical, horizontal = map(p, size)
            self.page.document.getElementById("article").setAttribute(
                "style", f"font-size:{font}px; padding:{vertical}px {horizontal}px")
        # Leave usable touch strips even when the phone fills its column.
        maxwidth = pane_width - handle - min(p(64), round(pane_width * .30))
        h = max(1, min(pane_height/visible, maxwidth / ratio))
        self.pane.configure(width=pane_width, height=pane_height)
        self.queue_article()
        left = self.side == "left"
        self.divider.place(relx=1 if left else 0, anchor="ne" if left else "nw",
                           y=0, width=handle, relheight=1)
        self.slot.place(relx=.5, rely=.5, anchor="center", x=(-1 if left else 1)*handle//2,
                        width=round(h*ratio), height=round(h*visible))

    def on_resize(self, event):
        if event.widget in (self.window, self.page.html) and event.width > 1:
            self.resize(self.window.winfo_width(), self.window.winfo_height())

    def taskbar_group(self, app_id):
        try:
            mw.set_taskbar_group(self.window, app_id)
        except OSError as exc:
            self.app.log(f"网页模式任务栏分组失败：{exc}")

    def destroy(self):
        self.closed = True
        if self.article_job:
            self.window.after_cancel(self.article_job)
        self.cancel_pick()
        self.video.detach()
        self.taskbar_group(None)
        self.window.destroy()


def mini_bounds(work, ratio, options, enlarged=False):
    left, top, right, bottom = work
    gap = 10
    width = min(options["width"] * (1.55 if enlarged else 1), right-left-2*gap,
                (bottom-top-2*gap-8)*ratio)
    w = max(1, int(width))
    h = max(1, round(w/ratio)) + 8
    anchor = options["corner"]
    x = options.get("x", right-w-gap)
    y = options.get("y", bottom-h-gap)
    if anchor != "自由":
        x = left+gap if "左" in anchor else right-w-gap
        y = top+gap if "上" in anchor else bottom-h-gap
    return max(left, min(x, right-w)), max(top, min(y, bottom-h)), w, h


def mini_options(app, serial):
    defaults = dict(width=280, corner="右下", opacity=100, pin=True, hover=False, passthrough=False)
    saved = app.config_data.get("mini_windows", {}).get(serial, {})
    for key, value in saved.items():
        if key in ("x", "y", "width", "opacity") and type(value) is int:
            defaults[key] = value
        if key in ("pin", "hover") and isinstance(value, bool):
            defaults[key] = value
        if key == "corner" and value in CORNERS:
            defaults[key] = value
    return defaults


CORNERS = ("自由", "左上", "右上", "左下", "右下")


class MiniView:
    def __init__(self, app, process, hwnd, close):
        self.app = app
        self.serial = next(s for s, proc in app.processes.items() if proc is process)
        self.video = mw.EmbeddedVideo(process, hwnd)
        self.video.trim = False
        self.close_view = close
        self.save_timer = None
        self.marked = False
        self.options = mini_options(app, self.serial)
        self.work = mw.window_bounds(hwnd)[1]
        self.drag = self.timer = None
        self.large = False
        win = self.window = tk.Toplevel(app, bg="#213554")
        win.withdraw()
        try:
            win.overrideredirect(True)
            win.title("MirrorDesk · 迷你悬浮窗")
            win.protocol("WM_DELETE_WINDOW", close)
            self.slot = tk.Frame(win, bg="black")
            self.slot.pack(fill="both", expand=True, pady=(8, 0))
            handle = tk.Frame(win, bg="#9cb6d9", cursor="fleur")
            handle.place(relx=.5, y=4, width=38, height=3, anchor="center")
            win.configure(cursor="fleur")
            win.bind("<Button-1>", self.press)
            win.bind("<B1-Motion>", self.move)
            win.bind("<ButtonRelease-1>", self.release)
            win.bind("<Button-3>", lambda _: app.mini_settings())
            win.bind("<Double-Button-1>", lambda _: close())
            win.bind("<MouseWheel>", lambda e: self.zoom(1 if e.delta > 0 else -1))
            win.bind("<Button-2>", lambda _: self.toggle_pass())
            self.layout()
            win.deiconify()
            win.update_idletasks()
            self.video.mount(self.slot)
            self.slot.bind("<Configure>", lambda _: self.video.fit(self.slot))
            if isinstance(process.pid, int):
                self.marked = bool(mw.user.SetPropW(mw.wt.HWND(hwnd), "MirrorDesk.Mini", mw.wt.HANDLE(1)))
            self.apply(self.options)
            win.focus_force()
            self.tick()
        except Exception:
            self.destroy()
            raise

    def toggle_pass(self):
        self.apply(dict(self.options, passthrough=not self.options["passthrough"]))
        self.app.status.configure(text="迷你窗穿透已开启 · 设备菜单可关闭" if self.options["passthrough"]
                                  else "迷你窗穿透已关闭")

    def zoom(self, delta):
        if not delta:
            self.close_view()
            return
        _, _, width, _ = mini_bounds(self.work, self.video.ratio, self.options)
        self.options["width"] = max(120,min(1600,width+delta*24))
        self.layout()
        if self.save_timer:
            self.window.after_cancel(self.save_timer)
        self.save_timer = self.window.after(360,self.save)

    def layout(self):
        x, y, w, h = mini_bounds(self.work, self.video.ratio, self.options, self.large)
        self.window.geometry(f"{w}x{h}+{x}+{y}")

    def apply(self, options):
        self.options = options.copy()
        self.large = False
        self.layout()
        win = self.window
        win.attributes("-topmost", options["pin"])
        win.attributes("-alpha", min(.999, options["opacity"]/100) if options["passthrough"] else options["opacity"]/100)
        win.update_idletasks()
        hwnd = mw.user.GetAncestor(win.winfo_id(), 2)
        style = mw.user.GetWindowLongW(hwnd, -20)
        # WS_EX_LAYERED + WS_EX_TRANSPARENT routes pointer input below the host.
        mw.user.SetWindowLongW(hwnd, -20, (style | 0x80020) if options["passthrough"] else style & ~0x20)

    def press(self, event):
        self.drag = (event.x_root-self.window.winfo_rootx(), event.y_root-self.window.winfo_rooty())

    def move(self, event):
        if self.drag:
            self.options.update(corner="自由", x=event.x_root-self.drag[0], y=event.y_root-self.drag[1])
            self.layout()

    def release(self, event):
        if not self.drag:
            return
        self.drag = None
        left, top, right, bottom = self.work
        x, y, w, h = mini_bounds(self.work, self.video.ratio, self.options, self.large)
        if min(x-left, right-x-w) <= 24 and min(y-top, bottom-y-h) <= 24:
            self.options["corner"] = ("左" if x-left <= 24 else "右") + ("上" if y-top <= 24 else "下")
        self.options.update(x=x, y=y)
        self.layout()
        self.save()

    def save(self):
        self.save_timer = None
        self.app.config_data.setdefault("mini_windows", {})[self.serial] = {
            k:v for k,v in self.options.items() if k != "passthrough"}
        self.app.save_config()

    def tick(self):
        w = self.window
        if self.options["hover"] and not self.drag and w.winfo_ismapped():
            x, y = w.winfo_pointerxy()
            inside = (0 <= x-w.winfo_rootx() < w.winfo_width() and 0 <= y-w.winfo_rooty() < w.winfo_height())
            if inside != self.large:
                self.large = inside
                self.layout()
        self.timer = w.after(100, self.tick)

    def destroy(self):
        if self.marked and mw.find_window(self.video.process)==self.video.hwnd:
            mw.user.RemovePropW(mw.wt.HWND(self.video.hwnd), "MirrorDesk.Mini")
        if self.save_timer:
            self.window.after_cancel(self.save_timer)
            self.save()
        if self.timer:
            self.window.after_cancel(self.timer)
        self.video.detach()
        self.window.destroy()
