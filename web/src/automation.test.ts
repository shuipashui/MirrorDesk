import { AndroidKeyCode } from "@yume-chan/scrcpy";
import { it, vi, expect, beforeEach, afterEach } from "vitest";
import { createAutomation, step, validStep } from "./automation";
import type { ScrcpyState } from "./components/Scrcpy/scrcpy-state";
function setup() {
  const controller = {
    injectTouch: vi.fn(async (_p: { action: number }) => {}),
    injectKeyCode: vi.fn(async () => {}),
  };
  const state = {
    scrcpy: { controller },
    width: 101,
    height: 201,
    running: true,
  } as unknown as ScrcpyState;
  return { state, controller, auto: createAutomation(state) };
}
beforeEach(() => {
  vi.stubGlobal("document", { hidden: false });
  vi.useFakeTimers({ toFake: ["performance", "setTimeout", "clearTimeout"] });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
it("runs a swipe at normalized coordinates and then a navigation key", async () => {
  const { auto, controller } = setup();
  const task = auto.run([step("滑动"), step("等待"), step("返回")]);
  await vi.runAllTimersAsync();
  await task;
  expect(controller.injectTouch).toHaveBeenNthCalledWith(
    1,
    expect.objectContaining({ action: 0, pointerY: 150 }),
  );
  expect(controller.injectTouch).toHaveBeenLastCalledWith(
    expect.objectContaining({ action: 1, pointerY: 50 }),
  );
  expect(controller.injectKeyCode).toHaveBeenCalledTimes(2);
  expect(auto.running.value).toBe(false);
});
it("releases a held touch on cancellation and skips later steps", async () => {
  const { auto, controller } = setup();
  const task = auto.run([step(), step("桌面")]);
  await vi.advanceTimersByTimeAsync(10);
  auto.stop();
  await task;
  expect(controller.injectTouch.mock.calls.map(([p]) => p.action)).toEqual([
    0, 1,
  ]);
  expect(controller.injectKeyCode).not.toHaveBeenCalled();
});
it("does not continue on a different frame, even if still connected", async () => {
  const { auto, controller, state } = setup();
  const task = auto.run([step("等待"), step("返回")]);
  state.height = 99;
  await vi.runAllTimersAsync();
  await task;
  expect(controller.injectKeyCode).not.toHaveBeenCalled();
});
it("rejects invalid timings and offscreen coordinates", () => {
  expect(validStep({ ...step(), x: 101 })).toBe(false);
  expect(validStep({ ...step(), ms: NaN })).toBe(false);
  expect(validStep({ ...step(), ms: -3 })).toBe(false);
});

const point = (action: number, x: number, y: number) => ({
  action,
  pointerId: 1n,
  pointerX: x,
  pointerY: y,
  videoWidth: 101,
  videoHeight: 201,
});
it("records a drag, elapsed wait and navigation in the current session only", async () => {
  const { auto, controller } = setup();
  const second = setup();
  const rec = auto.recorder;
  expect(rec.begin()).toBe(true);
  vi.advanceTimersByTime(1250);
  rec.recordTouch(point(0, 50, 150));
  vi.advanceTimersByTime(320);
  rec.recordTouch(point(1, 40, 50));
  vi.advanceTimersByTime(1200);
  rec.recordKey(AndroidKeyCode.AndroidBack);
  vi.advanceTimersByTime(220);
  rec.recordKey(AndroidKeyCode.AndroidHome);
  rec.recordKey(AndroidKeyCode.AndroidAppSwitch);
  rec.finish();
  expect(auto.draft.value.map((s) => s.type)).toEqual([
    "滑动",
    "等待",
    "返回",
    "桌面",
    "最近任务",
  ]);
  expect(auto.draft.value[0]).toMatchObject({
    x: 50,
    y: 75,
    toX: 40,
    toY: 25,
    ms: 320,
  });
  expect(auto.draft.value[1].ms).toBe(1200);
  expect(second.auto.draft.value).toHaveLength(0);
  expect(controller.injectTouch).not.toHaveBeenCalled();
  expect(controller.injectKeyCode).not.toHaveBeenCalled();
});
it("ignores cancelled gestures and does not record idle time between takes", async () => {
  const { auto, controller } = setup();
  const rec = auto.recorder;
  rec.begin();
  rec.recordTouch(point(0, 10, 90));
  rec.cancelTouch(1n);
  rec.recordTouch(point(1, 20, 100));
  rec.recordTouch(point(0, 10, 90));
  vi.advanceTimersByTime(820);
  rec.recordTouch(point(1, 11, 91));
  await auto.run([step("桌面")]);
  expect(controller.injectKeyCode).not.toHaveBeenCalled();
  auto.stop();
  vi.advanceTimersByTime(3000);
  rec.recordKey(AndroidKeyCode.AndroidHome);
  rec.begin();
  rec.recordKey(AndroidKeyCode.AndroidBack);
  expect(auto.draft.value.map((s) => s.type)).toEqual(["点击", "返回"]);
  expect(auto.draft.value[0].ms).toBe(820);
});
it("keeps long recorded waits editable and timestamps them at touch down", () => {
  const { auto } = setup();
  const rec = auto.recorder;
  rec.begin();
  rec.recordKey(AndroidKeyCode.AndroidBack);
  vi.advanceTimersByTime(60005);
  rec.recordTouch(point(0, 5, 6));
  vi.advanceTimersByTime(420);
  rec.recordTouch(point(1, 6, 7));
  const waits = auto.draft.value.filter((s) => s.type === "等待");
  expect(waits.reduce((n, s) => n + s.ms, 0)).toBe(60005);
  expect(auto.draft.value.every(validStep)).toBe(true);
});
