import { describe, it, expect, vi, beforeEach } from "vitest";
vi.mock("./components/Scrcpy/scrcpy-state", () => ({
  default: {
    width: 1920,
    height: 1080,
    rotation: 0,
    scrcpy: { controller: { injectTouch: vi.fn() } },
  },
}));
import state from "./components/Scrcpy/scrcpy-state";
import { begin, recordTouch, stop, replay, mode, count, reset } from "./studio";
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
