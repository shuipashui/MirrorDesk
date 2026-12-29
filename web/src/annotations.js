export const tools = {
  框选: "mdi-crop",
  画笔: "mdi-pencil-outline",
  箭头: "mdi-arrow-top-right",
  矩形: "mdi-rectangle-outline",
  文字: "mdi-format-text",
  序号: "mdi-numeric-1-circle-outline",
  马赛克: "mdi-checkerboard",
  遮盖: "mdi-square",
};
export function drawMark(g, m) {
  const [x, y, w, h] = m.rect;
  const [a, b] = m.path[0],
    [u, v] = m.path.at(-1);
  const size = m.width;
  g.save();
  g.lineJoin = g.lineCap = "round";
  g.lineWidth = size;
  g.fillStyle = g.strokeStyle = m.color;
  switch (m.type) {
    case "矩形":
      g.strokeRect(x, y, w, h);
      break;
    case "遮盖":
      g.fillRect(x, y, w, h);
      break;
    case "画笔":
      g.beginPath();
      for (const pt of m.path) g.lineTo(...pt);
      g.stroke();
      break;
    case "箭头": {
      const d = Math.hypot(u - a, v - b),
        tip = Math.min(d * 0.5, size * 4);
      g.translate(u, v);
      g.rotate(Math.atan2(v - b, u - a));
      g.beginPath();
      g.moveTo(-d, 0);
      g.lineTo(-tip / 2, 0);
      g.stroke();
      g.beginPath();
      g.moveTo(0, 0);
      g.lineTo(-tip, -tip * 0.55);
      g.lineTo(-tip, tip * 0.55);
      g.fill();
      break;
    }
    case "马赛克": {
      if (!w || !h) break;
      const c = document.createElement("canvas");
      c.width = Math.max(1, Math.round(w / (size * 3)));
      c.height = Math.max(1, Math.round(h / (size * 3)));
      c.getContext("2d").drawImage(
        g.canvas,
        x,
        y,
        w,
        h,
        0,
        0,
        c.width,
        c.height,
      );
      g.imageSmoothingEnabled = false;
      g.drawImage(c, x, y, w, h);
      break;
    }
    case "序号":
      g.beginPath();
      g.arc(a, b, size * 3.9, 0, Math.PI * 2);
      g.fill();
      g.strokeStyle = "white";
      g.lineWidth = size * 0.4;
      g.stroke();
      g.font = "bold " + size * 4.5 + "px sans-serif";
      g.textAlign = "center";
      g.textBaseline = "middle";
      g.fillStyle = "#fff";
      g.shadowColor = "#000";
      g.shadowBlur = size;
      g.fillText(m.label, a, b);
      break;
    case "文字":
      g.font = "bold " + size * 5 + "px sans-serif";
      g.textBaseline = "top";
      g.strokeStyle = "#0008";
      g.lineWidth = size * 0.55;
      g.strokeText(m.label, a, b);
      g.fillText(m.label, a, b);
      break;
  }
  g.restore();
}
