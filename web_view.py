"""An offline HTML document with the live SDL window in an embedded element."""
import tkinter as tk
from tkinter import ttk, colorchooser
import re
import time

import mirror_window as mw
from symbols import icon


ARTICLES = [
    ("响应式布局", "让内容适应不同的屏幕",
     "一套界面需要同时适应宽屏、窄屏和不同的阅读距离。调整窗口宽度，观察右侧示例的显示效果。",
     [("先确定内容的顺序", "先排好标题、摘要和主要操作，再决定如何分栏。空间不够时，保留阅读顺序比压缩文字更重要。"),
      ("按内容选择断点", "拖动窗口边缘，找到段落变窄、按钮换行的位置。将这些位置作为布局切换的参考。"),
      ("预览与检查", "在预览区域滚动和点击，检查文字、间距以及控件的可达性。")]),
    ("交互设计", "让每次操作都有反馈",
     "用户点击一个控件后，需要知道操作是否生效、当前处理进度以及如何返回上一步。",
     [("区分不同状态", "在默认、悬停和选中状态之间保持清晰的差异。重要状态同时使用文字和颜色说明。"),
      ("缩短操作路径", "把常用功能放在距离内容最近的位置，让连续操作保持在同一视线范围内。"),
      ("测试真实操作", "交替使用鼠标、键盘和触摸操作，检查焦点是否按预期移动。")]),
    ("文字排版", "建立易读的文字层级",
     "一页内容通常包含多个阅读层级。合理安排字号、行长和段落间距，有助于快速找到关键信息。",
     [("控制行长", "正文区域随窗口变化时，要同时考虑每行字数。过长的行会增加换行时的定位难度。"),
      ("保留段间距", "让相邻段落之间的间距大于同一段落内的行距，帮助读者识别内容分组。"),
      ("检查对比度", "在不同亮度和缩放比例下阅读正文，检查小字号文字和浅色背景的搭配。")]),
]


class WebView:
    def __init__(self, app, process, hwnd, close):
        from tkinterweb import HtmlFrame
        self.app = app
        self.video = mw.EmbeddedVideo(process, hwnd)
        self.window = win = tk.Toplevel(app, bg="#eef2f7")
        win.withdraw()
        win.title("设计指南  ·  交互示例")
        win.protocol("WM_DELETE_WINDOW", close)
        p = app.px
        self.index = 0
        self.links = []
        self.trim = True
        self.toolbar_buttons = []
        self.background = "#ffffff"
        self.tab_color = "#e7ecf4"
        try:
            _, (x0, y0, x1, y1) = mw.window_bounds(hwnd)
            width, height = min(p(1070), x1-x0-p(24)), min(p(715), y1-y0-p(54))
            win.geometry(f"{width}x{height}+{x0+(x1-x0-width)//2}+{y0+p(32)}")
            win.minsize(min(width, p(740)), min(height, p(440)))
            tabs = tk.Frame(win, bg="#e7ecf4", padx=p(10), pady=p(5))
            tabs.pack(fill="x")
            for i, (title, *_) in enumerate(ARTICLES):
                link = tk.Button(tabs, text=title, bg="#e7ecf4", fg="#344964", activebackground="#ffffff",
                                 cursor="hand2", bd=0, padx=p(18), pady=p(4), anchor="w",
                                 command=lambda n=i: self.select(n))
                link.pack(side="left", padx=p(2))
                self.links.append(link)
            nav = tk.Frame(win, bg="white", padx=p(12), pady=p(7))
            nav.pack(fill="x")
            for label, delta in [("‹", -1), ("›", 1)]:
                tk.Button(nav, text=label, font=("Segoe UI", 13), cursor="hand2", bd=0,
                          bg="white", fg="#405471", padx=p(7), pady=0,
                          command=lambda d=delta: self.select((self.index+d) % len(ARTICLES))).pack(side="left")
            self.nav = nav
            self.tabs = tabs
            self.colors = []
            for shade in (None, "#181a1e", "#edf2f7", "#f5f5f5", "#ffffff"):
                swatch = tk.Button(nav, text="" if shade else "＋", width=2, bg=shade or "#dbe6f6",
                                   relief="solid", bd=1, cursor="hand2",
                                   command=lambda c=shade: self.set_color(c))
                swatch.pack(side="right", padx=p(3))
                self.colors.append(swatch)
            tk.Label(nav, text="底色", bg="white").pack(side="right", padx=p(4))
            self.address = tk.Label(nav, anchor="w", bg="#f0f4f9", fg="#41516a", padx=p(14), pady=p(4),
                                    font=("Microsoft YaHei UI", 9))
            self.address.pack(side="left", fill="x", expand=True, padx=p(8))
            ttk.Separator(win).pack(fill="x")
            self.build_toolbar()
            self.page = view = HtmlFrame(win, messages_enabled=False, javascript_enabled=False,
                threading_enabled=False, images_enabled=False, objects_enabled=False, forms_enabled=False,
                vertical_scrollbar="auto", horizontal_scrollbar=False, on_link_click=lambda _: None)
            view.pack(fill="both", expand=True)
            view.load_html(self.layout())
            self.slot = tk.Frame(view.html, bg="white", bd=0, highlightthickness=0)
            self.resize(width, height)
            view.document.getElementById("preview").widget = self.slot
            color = app.config_data.get("web_background")
            self.set_color(color if isinstance(color, str) and re.fullmatch("#[0-9a-fA-F]{6}", color) else "#ffffff",
                           remember=False)
            self.select(0)
            win.deiconify()
            # Tkhtml maps replacement widgets on its first window layout event.
            win.update()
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
        self.window.configure(bg=color)
        self.bar.configure(bg=color)
        self.tab_color = "#" + "".join(f"{round(.87*v + .13*(255 if dark else 0)):02x}" for v in (r, g, b))
        self.tabs.configure(bg=self.tab_color)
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
            btn.configure(relief="sunken" if btn.cget("bg") == color else "solid")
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
          #sample {{ width:1px; padding:{p(20)}px 0 0; background:white; text-align:right; }}
          .tag {{color:#2464cd; font-size:{p(13)}px; font-weight:bold;}}
          h1 {{font-size:{p(26)}px; margin:{p(12)}px 0; }}
          h2 {{font-size:{p(17)}px; margin:{p(23)}px 0 {p(6)}px; }}
          p {{color:#496079; margin:0; line-height:1.75; }}
        </style></head><body><table><tr><td id="article"></td>
        <td id="sample"><span id="preview" allowscrolling="false"></span></td></tr></table></body></html>"""

    def build_toolbar(self):
        app, p = self.app, self.app.px
        self.bar = bar = tk.Frame(self.window, bg="white", padx=p(7), pady=p(12))
        bar.pack(side="right", fill="y")
        for i, (symbol, caption, _) in enumerate(app.sidebar.actions):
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
            if symbol == "camera":
                self.toolbar_buttons[-1].bind("<Button-3>", lambda _, n=i: self.invoke(n, edit=True))
        self.add_button(bar, "phone", "完整画面 / 隐藏上下边缘", self.toggle_fit)
        self.sync_record_button()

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
        button.pack(fill="both", expand=True)
        button.symbol = symbol
        self.toolbar_buttons.append(button)

    def invoke(self, i, edit=False, long=False):
        app = self.app
        process = self.video.process
        device = next((d for d in app.devices if app.processes.get(d.serial) is process), None)
        if device and device.state == "device" and process.poll() is None:
            if app.option_serial != device.serial:
                app.tree.selection_set(device.serial)
                app.update_selection()
            if long:
                app.power_key(long=True, expected=process)
            elif edit:
                app.capture_screenshot(edit=True)
            else:
                app.sidebar.actions[i][2]()

    def toggle_fit(self):
        self.trim = not self.trim
        self.video.trim = self.trim
        self.resize(self.window.winfo_width(), self.window.winfo_height())
        self.slot.update_idletasks()
        self.video.fit(self.slot)

    def select(self, index):
        self.index = index
        name, title, intro, sections = ARTICLES[index]
        for i, btn in enumerate(self.links):
            btn.configure(bg=self.background if i == index else self.tab_color)
        self.address.configure(text="本地文档    /    设计指南    /    " + name)
        text = f'<div class="tag">DESIGN NOTES　 /　0{index+1}</div><h1>{title}</h1><p>{intro}</p>'
        for i, (heading, paragraph) in enumerate(sections, 1):
            text += f'<h2>{i}. {heading}</h2><p>{paragraph}</p>'
        self.page.document.getElementById("article").innerHTML = text
        self.page.yview_moveto(0)

    def resize(self, width, height):
        p = self.app.px
        ratio = self.video.ratio
        maxwidth = width * (.53 if ratio > 1 else .39)
        visible = .94 if self.trim and ratio < .8 else 1
        h = max(p(135), min((height-p(144))/visible, maxwidth / ratio))
        self.slot.configure(width=round(h*ratio), height=round(h*visible))

    def on_resize(self, event):
        if event.widget is self.window and event.width > 1:
            self.resize(event.width, event.height)

    def destroy(self):
        self.video.detach()
        self.window.destroy()
