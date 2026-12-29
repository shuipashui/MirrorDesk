"""Small line icons rendered at the window's native pixel density."""
import math
import tkinter as tk


def circle(x, y, radius):
    return tuple(v for i in range(33) for v in (
        x + radius * math.cos(math.pi * i / 16), y + radius * math.sin(math.pi * i / 16)))


SILHOUETTES = {
    "web": [(3, 4, 21, 4, 21, 20, 3, 20, 3, 4), (3, 9, 21, 9), (14, 9, 14, 20),
            (6, 13, 11, 13), (6, 16, 9, 16)],
    "plus": [(4, 12, 20, 12), (12, 4, 12, 20)],
    "grid": [(x, y, x+7, y, x+7, y+7, x, y+7, x, y) for x in (3, 14) for y in (3, 14)],
    "send": [(3, 11, 21, 3, 14, 21, 10, 14, 3, 11), (10, 14, 21, 3)],
    "photos": [(3, 4, 21, 4, 21, 20, 3, 20, 3, 4), circle(8, 9, 1.5), (3, 17, 9, 12, 12, 15, 16, 10, 21, 16)],
    "terminal": [(2, 4, 22, 4, 22, 20, 2, 20, 2, 4), (6, 9, 9, 12, 6, 15), (12, 15, 17, 15)],
    "pencil": [(3, 21, 4, 16, 17, 3, 21, 7, 8, 20, 3, 21), (14, 6, 18, 10)],
    "arrow": [(4, 20, 20, 4, 9, 4), (20, 4, 20, 15)],
    "box": [(3, 5, 21, 5, 21, 19, 3, 19, 3, 5)],
    "mosaic": [(x, y, x+6, y, x+6, y+6, x, y+6, x, y) for x in (4, 14) for y in (4, 14)],
    "undo": [(9, 4, 3, 10, 9, 16), (3, 10, 14, 10, 17, 11, 19, 13, 20, 16, 20, 20)],
    "redo": [(15, 4, 21, 10, 15, 16), (21, 10, 10, 10, 7, 11, 5, 13, 4, 16, 4, 20)],
    "tools": [(3, 7, 7, 7), circle(10, 7, 3), (13, 7, 21, 7),
              (3, 17, 11, 17), circle(14, 17, 3), (17, 17, 21, 17)],
    "share": [(3, 10, 3, 4, 21, 4, 21, 19, 14, 19), (3, 13, 6, 14, 9, 17, 10, 20), (3, 17, 5, 18, 6, 20), (3, 20, 3, 21)],
    "mini": [(20, 9, 20, 4, 3, 4, 3, 18, 9, 18), (11, 11, 22, 11, 22, 20, 11, 20, 11, 11)],
    "graph": [(3, 4, 3, 20, 21, 20), (6, 15, 11, 9, 15, 13, 21, 5)],
    "crop": [(6, 2, 6, 18, 22, 18), (2, 6, 18, 6, 18, 22)],
    "video_camera": [(3, 6, 14, 6, 15, 7, 15, 17, 14, 18, 3, 18, 2, 17, 2, 7, 3, 6),
                     (15, 10, 21, 7, 21, 17, 15, 14)],
    "app_window": [(9, 17, 4, 17, 3, 16, 3, 5, 4, 4, 18, 4, 19, 5, 19, 8),
                   (3, 8, 14, 8), (12, 11, 21, 11, 21, 21, 12, 21, 12, 11),
                   (15, 18, 18, 15), (15, 15, 18, 15, 18, 18)],
    "record": [circle(12, 12, 9), circle(12, 12, 4), circle(12, 12, 2.5), circle(12, 12, 1)],
    "stop": [circle(12, 12, 9)] + [(8.5, y, 15.5, y) for y in range(9, 16)],
    "phone": [(7, 2, 17, 2, 18, 3, 18, 21, 17, 22, 7, 22, 6, 21, 6, 3, 7, 2), (11, 19, 13, 19)],
    "folder": [(2, 6, 3, 5, 9, 5, 11, 7, 21, 7, 22, 8, 22, 19, 2, 19, 2, 6), (2, 10, 22, 10)],
    "keyboard": [(2, 5, 22, 5, 22, 19, 2, 19, 2, 5), (8, 16, 16, 16)] +
                [(x, y, x+.4, y) for y in (9, 12.5) for x in (6, 10, 14, 18)],
    "install": [(3, 7, 12, 2, 21, 7, 21, 17, 12, 22, 3, 17, 3, 7, 12, 12, 21, 7), (12, 12, 12, 22)],
    "info": [circle(12, 12, 9), (12, 8, 12, 8.2), (11, 11, 12, 11, 12, 16, 13, 16)],
    "home": [circle(12, 12, 8)],
    "back": [(15, 4, 7, 12, 15, 20)],
    "tasks": [(5, 5, 5, 19), (12, 5, 12, 19), (19, 5, 19, 19)],
    "camera": [(2, 8, 7, 8, 9, 5, 15, 5, 17, 8, 22, 8, 22, 20, 2, 20, 2, 8), circle(12, 13, 3.5)],
    "panel": [(3, 5, 21, 5, 21, 19, 3, 19, 3, 5), (2, 2, 22, 22)],
    "power": [(12, 2, 12, 11), circle(12, 12, 9)[52:] + circle(12, 12, 9)[2:46]],
    "full": [(4, 9, 4, 4, 9, 4), (15, 4, 20, 4, 20, 9), (4, 15, 4, 20, 9, 20), (15, 20, 20, 20, 20, 15)],
}
for name in ("louder", "quieter"):
    SILHOUETTES[name] = [(2, 9, 6, 9, 12, 4, 12, 20, 6, 15, 2, 15, 2, 9), (16, 12, 22, 12)]
SILHOUETTES["louder"].append((19, 9, 19, 15))


def media_coverage(name, x, y):
    """Signed edge distances in a 24-unit square, positive inside the glyph."""
    dy = abs(y - 12)
    if name in ("play", "pause"):
        disc = 11.7 - math.hypot(x - 12, dy)
        if name == "play":
            cutout = min(x - 8.7, (18 - x - 1.6 * dy) / 1.89)
        else:
            cutout = min(4.65 - dy, 1.45 - abs(abs(x - 12) - 2.9))
        return min(disc, -cutout)
    if name == "previous":
        x = 24 - x
    triangle = min(x - 5.8, (16.4 - x - 1.5 * dy) / 1.8)
    stop = min(7 - dy, 1.25 - abs(x - 17.4))
    return max(triangle, stop)


def icon(root, name, size, ink="#2459de", paper="#ffffff"):
    cache = root.__dict__.setdefault("_icons", {})
    key = name, size, ink, paper
    if key in cache:
        return cache[key]
    scale = size / 24
    radius = max(.8, .94 * scale)
    if name in ("previous", "play", "pause", "next"):
        alpha = [[max(0., min(1., .5 + scale * media_coverage(name, (i+.5)/scale, (j+.5)/scale)))
                  for i in range(size)] for j in range(size)]
        paths = ()
    else:
        alpha = [[0.] * size for _ in range(size)]
        paths = SILHOUETTES[name]
    # Distance to each line segment gives smooth strokes with round caps and joins.
    for path in paths:
        points = [(x * scale, y * scale) for x, y in zip(path[::2], path[1::2])]
        for (x, y), (u, v) in zip(points, points[1:]):
            dx, dy = u - x, v - y
            length = dx * dx + dy * dy
            margin = math.ceil(radius + 1)
            for j in range(max(0, int(min(y, v))-margin), min(size, int(max(y, v))+margin+1)):
                for i in range(max(0, int(min(x, u))-margin), min(size, int(max(x, u))+margin+1)):
                    a, b = i+.5-x, j+.5-y
                    t = min(1., max(0., (a*dx + b*dy) / length))
                    coverage = radius + .5 - math.hypot(a-t*dx, b-t*dy)
                    alpha[j][i] = max(alpha[j][i], min(1., coverage))
    colors = list(zip(bytes.fromhex(paper[1:]), bytes.fromhex(ink[1:])))
    pixels = bytes(round(bg + (fg-bg)*a) for row in alpha for a in row for bg, fg in colors)
    cache[key] = tk.PhotoImage(master=root, data=f"P6\n{size} {size}\n255\n".encode() + pixels, format="PPM")
    return cache[key]
