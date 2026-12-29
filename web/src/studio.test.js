import { describe, it, expect, vi, beforeEach } from "vitest";
import { createStudio } from "./studio";
const state = {
  width: 1920,
  height: 1080,
  rotation: 0,
  scrcpy: { controller: { injectTouch: vi.fn() } },
};
const { begin, recordTouch, stop, replay, mode, count, reset } =
  createStudio(state);
const touch = (action) => recordTouch({ action, pointerId: 1n });
describe("touch replay", () => {
  beforeEach(() => {
    vi.stubGlobal("confirm", () => true);
    vi.stubGlobal("document", { hidden: false });
    state.width = 1920;
    state.scrcpy.controller.injectTouch.mockReset();
    reset();
    begin();
  });
  it("drops hover and incomplete strokes", async () => {
    [7, 0, 2, 1, 0, 2].forEach(touch);
    stop();
    expect(count.value).toBe(3);
    await replay();
    expect(
      state.scrcpy.controller.injectTouch.mock.calls.map(([p]) => p.action),
    ).toEqual([0, 2, 1]);
    expect(mode.value).toBe("");
  });
  it("refuses replay after rotation", async () => {
    touch(0);
    touch(1);
    stop();
    state.width = 1080;
    await replay();
    expect(state.scrcpy.controller.injectTouch).not.toHaveBeenCalled();
  });
  it("releases a held touch on cancellation", async () => {
    touch(0);
    touch(2);
    touch(1);
    stop();
    state.scrcpy.controller.injectTouch.mockImplementationOnce(stop);
    await replay();
    expect(
      state.scrcpy.controller.injectTouch.mock.calls.map(([p]) => p.action),
    ).toEqual([0, 1]);
  });
});

it("keeps two active phones' gestures and clips independent", async () => {
  const a = createStudio(state);
  const b = createStudio({
    ...state,
    scrcpy: { controller: { injectTouch: vi.fn() } },
  });
  a.begin();
  b.begin();
  a.recordTouch({ action: 0, pointerId: 1n });
  a.recordTouch({ action: 1, pointerId: 1n });
  a.stop();
  b.reset();
  expect(a.count.value).toBe(2);
  expect(b.count.value).toBe(0);
  expect(b.shots).not.toBe(a.shots);
  expect(b.selected).not.toBe(a.selected);
});
