import { it, expect, vi, afterEach } from "vitest";
import { invitation, privateHost, localSDP } from "./shareLink";
import { createRemoteInput, remotePoint } from "./sharing";
import type { ScrcpyState } from "./components/Scrcpy/scrcpy-state";
const area = {
  x: 0,
  y: 0,
  w: 100,
  h: 200,
  width: 100,
  height: 200,
  rotation: 0,
};
function setup(a = area) {
  vi.stubGlobal("window", globalThis);
  const controller = {
    injectTouch: vi.fn(async (_p: { action: number }) => {}),
    injectKeyCode: vi.fn(async () => {}),
  };
  const state = {
    scrcpy: { controller },
    running: true,
  } as unknown as ScrcpyState;
  return { controller, state, input: createRemoteInput(state, a, vi.fn()) };
}
afterEach(() => {
  vi.unstubAllGlobals();
});
it("accepts only complete invitation fragments", () => {
  const h = "#watch=auto." + "a".repeat(22) + "." + "x".repeat(43);
  expect(invitation(h).lan).toBe(false);
  for (const bad of [
    h + ".test",
    h.slice(1),
    h.slice(0, -2),
    h.replace("auto", "lan"),
  ])
    expect(() => invitation(bad)).toThrow();
});
it("removes relays, mapped and public addresses in local pairing", () => {
  const c = (addr: string, mode = "host") =>
    "a=candidate:1 1 udp 12345 " + addr + " 1234 typ " + mode;
  expect(
    localSDP(
      [
        "c=IN IP4 203.0.113.5",
        c("192.168.1.6"),
        c("10.0.0.1", "relay"),
        c("8.8.8.8"),
        c("172.16.4.3", "srflx"),
        c("host.local"),
      ].join("\r\n"),
    ),
  ).toBe(
    ["c=IN IP4 0.0.0.0", c("192.168.1.6"), c("host.local"), ""].join("\r\n"),
  );
  for (const ip of [
    "172.32.0.1",
    "127.0.0.1",
    "1.2.3.4",
    "2001:db8::1",
    "bad.host",
  ])
    expect(privateHost(ip)).toBe(false);
});
it("rejects out of range coordinates and maps rotated corners within crop", () => {
  const crop = { ...area, x: 10, y: 40, w: 80, h: 120, rotation: 1 };
  expect(remotePoint(crop, 1, 0)).toEqual({ x: 10, y: 40 });
  expect(remotePoint(crop, 0, 1)).toEqual({ x: 89, y: 159 });
  for (const n of [-1, 1.1, Infinity, NaN])
    expect(remotePoint(crop, n, 0)).toBeUndefined();
});
it("requires a live control grant and releases touch when revoked", () => {
  const { input, controller } = setup();
  const down = {
    type: "finger",
    action: "down",
    lease: "first",
    u: 0.5,
    v: 0.7,
  };
  input.handle(down);
  input.grant("first");
  input.handle({ ...down, u: -1 });
  input.handle({ ...down, action: "move" });
  expect(controller.injectTouch).not.toHaveBeenCalled();
  input.handle(down);
  input.handle(down);
  input.grant();
  input.grant("second");
  input.handle(down);
  expect(controller.injectTouch.mock.calls.map(([p]) => p.action)).toEqual([
    0, 1,
  ]);
});
it("allows only approved navigation, with no navigation for crop", () => {
  for (const a of [area, { ...area, x: 10, w: 60 }]) {
    const { input, controller } = setup(a);
    input.grant("a");
    for (const key of ["电源", "粘贴", "输入", "背光"])
      input.handle({ type: "nav", key, lease: "a" });
    expect(controller.injectKeyCode).not.toHaveBeenCalled();
    input.handle({ type: "nav", key: "回桌面", lease: "a" });
    expect(controller.injectKeyCode).toHaveBeenCalledTimes(a === area ? 1 : 0);
  }
});
