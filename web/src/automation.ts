import { ref, watch, type Ref } from "vue";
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
export const navigation = [
  { type: "返回", code: AndroidKeyCode.AndroidBack },
  { type: "桌面", code: AndroidKeyCode.AndroidHome },
  { type: "最近任务", code: AndroidKeyCode.AndroidAppSwitch },
] as const;
export function titleOf(type: Action) {
  return type === "桌面" ? "回桌面" : type;
}
export function direction(s: Step) {
  const dx = s.toX - s.x,
    dy = s.toY - s.y;
  return Math.abs(dx) > Math.abs(dy)
    ? dx > 0
      ? "向右"
      : "向左"
    : dy > 0
      ? "向下"
      : "向上";
}

type Point = {
  pointerId: bigint;
  pointerX: number;
  pointerY: number;
  action: number;
  videoWidth: number;
  videoHeight: number;
};
function createRecorder(
  state: ScrcpyState,
  draft: Ref<Step[]>,
  warning: Ref<string>,
) {
  const recording = ref(false),
    last = ref("");
  let start: { packet: Point; time: number } | undefined,
    previousEnd: number | undefined;
  function finish() {
    recording.value = false;
    start = undefined;
    previousEnd = undefined;
  }
  function begin() {
    if (
      recording.value ||
      state.region ||
      !state.running ||
      !state.width ||
      !state.height ||
      !state.scrcpy?.controller
    ) {
      warning.value = "请等待投屏就绪并还原完整画面";
      return false;
    }
    warning.value = "";
    last.value = "";
    recording.value = true;
    return true;
  }
  function append(item: Step, from: number, end: number) {
    let gap = previousEnd == null ? 0 : Math.round(from - previousEnd);
    if (gap >= 300) {
      while (gap > 60000) {
        // Keep each wait editable within the duration limit.
        const duration = Math.min(60000, gap - 16);
        draft.value.push({ ...step("等待"), ms: duration });
        gap -= duration;
      }
      draft.value.push({ ...step("等待"), ms: gap });
    }
    draft.value.push(item);
    last.value =
      (item.type === "滑动" ? direction(item) : "") + titleOf(item.type);
    previousEnd = end;
  }
  function recordKey(code: AndroidKeyCode) {
    if (!recording.value || start) return;
    const key = navigation.find((k) => k.code === code);
    const now = performance.now();
    if (key) append(step(key.type), now, now);
  }
  function recordTouch(packet: Point) {
    if (!recording.value) return;
    const now = performance.now();
    if (packet.action === 0 && !start) {
      start = { packet, time: now };
      return;
    }
    if (
      packet.action !== 1 ||
      !start ||
      start.packet.pointerId !== packet.pointerId
    )
      return;
    const { packet: a, time } = start;
    start = undefined;
    const { videoWidth: w, videoHeight: h } = packet;
    if (w !== a.videoWidth || h !== a.videoHeight || w < 2 || h < 2) {
      finish();
      return;
    }
    const pct = (x: number, n: number) =>
      Math.max(0, Math.min(100, Math.round((1000 * x) / (n - 1)) / 10));
    const moved =
      Math.hypot(packet.pointerX - a.pointerX, packet.pointerY - a.pointerY) >=
      Math.max(4, Math.min(w, h) * 0.01);
    append(
      {
        ...step(moved ? "滑动" : "点击"),
        x: pct(a.pointerX, w),
        y: pct(a.pointerY, h),
        toX: pct(packet.pointerX, w),
        toY: pct(packet.pointerY, h),
        ms: Math.min(60000, Math.max(16, Math.round(now - time))),
      },
      time,
      now,
    );
  }
  return {
    recording,
    last,
    begin,
    finish,
    recordKey,
    recordTouch,
    cancelTouch: (id: bigint) => {
      if (start?.packet.pointerId === id) start = undefined;
    },
  };
}

export function createAutomation(state: ScrcpyState, serial?: string) {
  const bindings = ref<Binding[]>([]),
    scripts = ref<Script[]>([]),
    enabled = ref(false);
  const running = ref(false),
    progress = ref(""),
    warning = ref("");
  const draft = ref<Step[]>([]),
    scriptName = ref(""),
    scriptId = ref("");
  const recorder = createRecorder(state, draft, warning);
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
    recorder.finish();
    task?.abort();
  }
  async function run(list: Step[], label = "脚本") {
    const { width, height, scrcpy } = state;
    const control = scrcpy?.controller;
    if (
      running.value ||
      recorder.recording.value ||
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
  return {
    enabled,
    bindings,
    scripts,
    running,
    progress,
    warning,
    run,
    stop,
    recorder,
    draft,
    scriptName,
    scriptId,
  };
}
