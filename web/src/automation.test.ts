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
