import { shallowRef, ref } from "vue";
import { AndroidKeyCode } from "@yume-chan/scrcpy";
import type { Session } from "./session";
type Controller = NonNullable<Session["state"]["scrcpy"]["controller"]>;
type Touch = Parameters<Controller["injectTouch"]>[0];
type Scroll = Parameters<Controller["injectScroll"]>[0];

export function remap<T extends Touch | Scroll>(
  packet: T,
  width: number,
  height: number,
) {
  const scale = (v: number, n: number, m: number) =>
    Math.max(
      0,
      Math.min(m - 1, Math.round((v * (m - 1)) / Math.max(1, n - 1))),
    );
  return {
    ...packet,
    videoWidth: width,
    videoHeight: height,
    pointerX: scale(packet.pointerX, packet.videoWidth, width),
    pointerY: scale(packet.pointerY, packet.videoHeight, height),
  };
}
export async function sendKey(s: Session, keyCode: AndroidKeyCode) {
  const controller = s.state.scrcpy?.controller;
  if (!controller) return;
  for (const action of [0, 1] as const)
    await controller.injectKeyCode({
      action,
      keyCode,
      metaState: 0,
      repeat: 0,
    });
}
export function createGroup() {
  const active = shallowRef<Session[]>([]);
  const message = ref("");
  const held = new Map<Session, Map<bigint, Touch>>();
  function stop(reason = "") {
    if (!active.value.length) return;
    active.value = [];
    message.value = reason;
    for (const [s, pointers] of held) {
      for (const packet of pointers.values()) {
        void s.state.scrcpy?.controller
          ?.injectTouch({ ...packet, action: 1, pressure: 0, buttons: 0 })
          .catch(() => {});
      }
    }
    held.clear();
  }
  function start(members: Session[]) {
    if (members.length < 2 || new Set(members).size !== members.length)
      return "请选择一台主控和至少一台跟随手机";
    if (
      members.some(
        ({ state }) =>
          !state.running ||
          !state.width ||
          !state.height ||
          !state.scrcpy?.controller,
      )
    )
      return "请等待所选手机投屏就绪";
    if (members.some((s) => s.automation?.recorder?.recording.value))
      return "请先完成操作录制";
    if (members.some((s) => s.sharing && s.sharing.phase.value !== "idle"))
      return "请先停止所选手机的远程分享";
    if (members.some((s) => s.state.region))
      return "请先还原所选手机的局部投屏";
    if (
      members.some(
        (s) => s.studio.mode.value === "play" || s.automation?.running.value,
      )
    )
      return "请先停止手势回放";
    stop();
    message.value = "";
    active.value = [...members];
    for (const s of members.slice(1)) held.set(s, new Map());
    return "";
  }
  function forward(
    source: Session,
    send: (s: Session, c: Controller) => Promise<void> | void,
  ) {
    const members = active.value;
    if (members[0] !== source) return;
    if (
      members.some(
        (s) =>
          !s.state.running || !s.state.scrcpy?.controller || s.state.region,
      )
    ) {
      stop("设备状态变化，群控已停止");
      return;
    }
    for (const s of members.slice(1)) {
      const result = send(s, s.state.scrcpy.controller);
      if (result)
        result.catch(() => {
          if (active.value === members) stop("发送失败，群控已停止");
        });
    }
  }
  function touch(source: Session, packet: Touch) {
    if (packet.action !== 0 && packet.action !== 1 && packet.action !== 2)
      return;
    forward(source, (s, c) => {
      const pointers = held.get(s);
      if (packet.action !== 0 && !pointers.has(packet.pointerId)) return;
      const p = remap(packet, s.state.width, s.state.height);
      if (packet.action === 1) pointers.delete(packet.pointerId);
      else pointers.set(packet.pointerId, p);
      return c.injectTouch(p);
    });
  }
  function scroll(source: Session, packet: Scroll) {
    forward(source, (s, c) =>
      c.injectScroll(remap(packet, s.state.width, s.state.height)),
    );
  }
  function key(source: Session, keyCode: AndroidKeyCode) {
    source.automation?.recorder?.recordKey(keyCode);
    void sendKey(source, keyCode).catch(console.warn);
    if (
      keyCode === AndroidKeyCode.AndroidBack ||
      keyCode === AndroidKeyCode.AndroidHome ||
      keyCode === AndroidKeyCode.AndroidAppSwitch
    ) {
      forward(source, (s) => sendKey(s, keyCode));
    }
  }
  return { active, message, start, stop, touch, scroll, key };
}
