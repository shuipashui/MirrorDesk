import { expect, it, vi } from "vitest";
import { AndroidKeyCode } from "@yume-chan/scrcpy";
import { createGroup } from "./group";
import { columnsFor } from "./workbench";
import type { Session } from "./session";

function device(width = 101, height = 201) {
  const controller = {
    injectTouch: vi.fn(async () => {}),
    injectScroll: vi.fn(async () => {}),
    injectKeyCode: vi.fn(async () => {}),
  };
  const session = {
    state: { width, height, running: true, scrcpy: { controller } },
    studio: { mode: { value: "" } },
  } as unknown as Session;
  return { session, controller };
}
const point = {
  videoWidth: 101,
  videoHeight: 201,
  pointerX: 25,
  pointerY: 150,
  buttons: 1,
};
const tap = (action: 0 | 1 | 2) => ({
  ...point,
  pointerId: 1n,
  pressure: 1,
  action,
  actionButton: 1,
});
it("uses the leader only and releases all live fingers on stop", () => {
  const g = createGroup(),
    a = device(),
    b = device(201, 401),
    c = device();
  g.touch(a.session, tap(0));
  expect(b.controller.injectTouch).not.toHaveBeenCalled();
  expect(g.start([a.session, b.session, c.session])).toBe("");
  g.touch(c.session, tap(0));
  g.touch(a.session, tap(0));
  g.touch(a.session, tap(2));
  g.stop();
  g.touch(a.session, tap(1));
  expect(a.controller.injectTouch).not.toHaveBeenCalled();
  for (const f of [b, c]) {
    expect(f.controller.injectTouch).toHaveBeenCalledTimes(3);
    expect(f.controller.injectTouch).toHaveBeenLastCalledWith(
      expect.objectContaining({ action: 1, pressure: 0, buttons: 0 }),
    );
  }
  expect(b.controller.injectTouch).toHaveBeenCalledWith(
    expect.objectContaining({
      pointerX: 50,
      pointerY: 300,
      videoWidth: 201,
      videoHeight: 401,
    }),
  );
});
it("applies per-device scroll coordinates and keeps power local", async () => {
  const g = createGroup(),
    a = device(),
    b = device(301, 501);
  g.start([a.session, b.session]);
  g.scroll(a.session, { ...point, scrollX: 0, scrollY: 1 });
  expect(b.controller.injectScroll).toHaveBeenCalledWith(
    expect.objectContaining({ pointerX: 75, pointerY: 375 }),
  );
  g.key(a.session, AndroidKeyCode.Power);
  g.key(a.session, AndroidKeyCode.AndroidHome);
  await vi.waitFor(() =>
    expect(a.controller.injectKeyCode).toHaveBeenCalledTimes(4),
  );
  expect(b.controller.injectKeyCode).toHaveBeenCalledTimes(2);
  expect(b.controller.injectKeyCode).toHaveBeenCalledWith(
    expect.objectContaining({ keyCode: AndroidKeyCode.AndroidHome, action: 1 }),
  );
});
it("rejects invalid groups, cropped frames and disconnected devices", () => {
  const g = createGroup(),
    a = device(),
    b = device();
  expect(g.start([a.session, a.session])).toBeTruthy();
  b.session.state.region = [0, 0, 20, 20];
  expect(g.start([a.session, b.session])).toBeTruthy();
  b.session.state.region = undefined;
  g.start([a.session, b.session]);
  b.session.state.running = false;
  g.touch(a.session, tap(0));
  expect(g.active.value).toHaveLength(0);
  expect(b.controller.injectTouch).not.toHaveBeenCalled();
});
it("chooses columns by frame proportions and clamps narrow layouts", () => {
  expect(columnsFor(1440, 820, [0.5, 0.5, 0.5], "auto")).toBe(3);
  expect(columnsFor(900, 900, [2, 2], "auto")).toBe(1);
  expect(columnsFor(390, 720, [0.5, 0.5], "2")).toBe(1);
  expect(columnsFor(1320, 800, [0.5, 0.5, 0.5, 0.5], "2")).toBe(2);
});
