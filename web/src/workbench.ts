import { inject, ref, watch, type InjectionKey, type ShallowRef } from "vue";
import type { Session } from "./session";
import { createGroup } from "./group";

export function preference(key: string, fallback: string) {
  const value = ref(fallback);
  try {
    value.value = localStorage.getItem("md:" + key) ?? fallback;
  } catch {}
  watch(value, (v) => {
    try {
      localStorage.setItem("md:" + key, v);
    } catch {}
  });
  return value;
}
const circle = (content: string) =>
  `url("data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="28" height="28" viewBox="0 0 28 28">' + content + "</svg>")}") 14 14, crosshair`;
export const cursors = [
  ["箭头", "default", "mdi-cursor-default-outline"],
  ["十字", "crosshair", "mdi-crosshairs"],
  ["手型", "pointer", "mdi-hand-pointing-up"],
  [
    "圆点",
    circle(
      '<circle cx="14" cy="14" r="5" fill="#e7463b" stroke="white" stroke-width="2"/>',
    ),
    "mdi-circle-medium",
  ],
  [
    "光圈",
    circle(
      '<circle cx="14" cy="14" r="11" fill="#22c39e30" stroke="#065c4e" stroke-width="3"/><circle cx="14" cy="14" r="11" fill="none" stroke="#fff" stroke-width="1.5"/><circle cx="14" cy="14" r="2" fill="#e7463b"/>',
    ),
    "mdi-bullseye",
  ],
];
export function createWorkbench(sessions: ShallowRef<Session[]>) {
  return {
    sessions,
    group: createGroup(),
    metrics: preference("metrics", "no"),
    quality: preference("quality", "normal"),
    camera: preference("camera", "edit"),
    cursor: preference("cursor", "箭头"),
    columns: preference("columns", "auto"),
    mouseNav: preference("mouse-nav", "yes"),
    indicator: preference("touch-dot", "no"),
  };
}
export const workbenchKey: InjectionKey<ReturnType<typeof createWorkbench>> =
  Symbol("workbench");
export const useWorkbench = () => inject(workbenchKey)!;

// Select the arrangement that fills the most screen area without stretching a frame.
export function columnsFor(
  w: number,
  h: number,
  ratios: number[],
  choice: string,
) {
  const n = ratios.length;
  const limit = Math.max(1, Math.min(n, Math.floor(w / 286)));
  if (Number(choice) > 0) return Math.min(limit, Math.floor(Number(choice)));
  let best = 1,
    score = -1;
  for (let cols = 1; cols <= limit; cols++) {
    const rows = Math.ceil(n / cols);
    if (rows > 1 && h / rows < 295 && cols < limit) continue;
    const cw = Math.max(1, w / cols - 69),
      ch = Math.max(1, h / rows - 80);
    const area = ratios.reduce(
      (sum, r) => sum + Math.min(cw / r, ch) ** 2 * r,
      0,
    );
    if (area >= score) {
      score = area;
      best = cols;
    }
  }
  return best;
}
