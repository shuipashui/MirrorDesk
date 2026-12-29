import { ref, watch } from "vue";
import { AndroidKeyCode, ScrcpyPointerId } from "@yume-chan/scrcpy";
import type { ScrcpyState } from "./components/Scrcpy/scrcpy-state";

export const actions = [
  "点击",
  "滑动",
  "等待",
  "返回",
  "桌面",
  "最近任务",
] as const;
export type Action = (typeof actions)[number];
export type Step = {
  type: Action;
  x: number;
  y: number;
  toX: number;
  toY: number;
  ms: number;
};
export type Binding = { code: string; step: Step };
export type Script = { name: string; steps: Step[] };
export function step(type: Action = "点击"): Step {
  return {
    type,
    x: 50,
    y: type === "滑动" ? 75 : 50,
    toX: 50,
    toY: 25,
    ms: type === "等待" ? 500 : type === "滑动" ? 300 : 70,
  };
}
export function validStep(s: Step) {
  return (
    !!s &&
    actions.includes(s.type) &&
    [s.x, s.y, s.toX, s.toY].every(
      (n) => Number.isFinite(n) && n >= 0 && n <= 100,
    ) &&
    Number.isFinite(s.ms) &&
    s.ms >= 16 &&
    s.ms <= 60000
  );
}
export function pixel(v: number, size: number) {
  return Math.round((v * (size - 1)) / 100);
}
export function createAutomation(state: ScrcpyState, serial?: string) {
  const bindings = ref<Binding[]>([]),
    scripts = ref<Script[]>([]),
    enabled = ref(false);
  const running = ref(false),
    progress = ref(""),
    warning = ref("");
  const key = serial ? "md:automation:" + serial : "";
  try {
    const data = key && JSON.parse(localStorage.getItem(key) || "null");
    if (data) {
      bindings.value = data.bindings.filter(
        (b: Binding) => typeof b?.code === "string" && validStep(b.step),
      );
      scripts.value = data.scripts.filter(
        (s: Script) =>
          typeof s?.name === "string" &&
          Array.isArray(s.steps) &&
          s.steps.every(validStep),
      );
    }
  } catch {}
  watch(
    [bindings, scripts],
    () => {
      if (!key) return;
      try {
        localStorage.setItem(
          key,
          JSON.stringify({ bindings: bindings.value, scripts: scripts.value }),
        );
      } catch {
        warning.value = "浏览器无法保存配置，本次连接仍可用";
      }
    },
    { deep: true },
  );
  let task: AbortController;
  function stop() {
    task?.abort();
  }
  async function run(list: Step[], label = "脚本") {
    const { width, height, scrcpy } = state;
    const control = scrcpy?.controller;
    if (
      running.value ||
      !state.running ||
      !control ||
      !list.length ||
      !list.every(validStep)
    )
      return;
    const frame = () =>
      scrcpy === state.scrcpy &&
      state.running &&
      state.width === width &&
      state.height === height;
    task = new AbortController();
    const signal = task.signal;
    const check = () => {
      if (!frame() || document.hidden) stop();
      signal.throwIfAborted();
    };
    const wait = async (ms: number) => {
      check();
      await new Promise<void>((resolve) => {
        function finish() {
          clearTimeout(timer);
          signal.removeEventListener("abort", finish);
          resolve();
        }
        const timer = setTimeout(finish, ms);
        signal.addEventListener("abort", finish, { once: true });
      });
      check();
    };
    running.value = true;
    try {
      for (const [i, s] of list.entries()) {
        check();
        progress.value = label + " " + (i + 1) + "/" + list.length;
        if (s.type === "等待") {
          await wait(s.ms);
          continue;
        }
        if (s.type === "返回" || s.type === "桌面" || s.type === "最近任务") {
          const keyCode = {
            返回: AndroidKeyCode.AndroidBack,
            桌面: AndroidKeyCode.AndroidHome,
            最近任务: AndroidKeyCode.AndroidAppSwitch,
          }[s.type];
          for (const action of [0, 1] as const)
            await control.injectKeyCode({
              keyCode,
              action,
              repeat: 0,
              metaState: 0,
            });
          continue;
        }
        let x = s.x,
          y = s.y;
        const touch = (action: 0 | 1 | 2) =>
          control.injectTouch({
            action,
            pointerId: ScrcpyPointerId.Finger,
            videoWidth: width,
            videoHeight: height,
            pointerX: pixel(x, width),
            pointerY: pixel(y, height),
            pressure: action === 1 ? 0 : 1,
            buttons: action === 1 ? 0 : 1,
            actionButton: 1,
          });
        await touch(0);
        try {
          if (s.type === "点击") await wait(s.ms);
          else {
            const start = performance.now();
            let t = 0;
            while (t < 1) {
              await wait(Math.min(16, s.ms));
              t = Math.min(1, (performance.now() - start) / s.ms);
              x = s.x + (s.toX - s.x) * t;
              y = s.y + (s.toY - s.y) * t;
              await touch(2);
            }
          }
        } finally {
          await touch(1);
        }
      }
    } catch {
      if (!signal.aborted) warning.value = "操作中断，请检查投屏连接";
    } finally {
      running.value = false;
      progress.value = "";
    }
  }
  return { enabled, bindings, scripts, running, progress, warning, run, stop };
}
