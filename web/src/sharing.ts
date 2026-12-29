import { createPictureSource } from "./shareFrames";
import { ref } from "vue";
import { AndroidKeyCode, ScrcpyPointerId } from "@yume-chan/scrcpy";
import type { ScrcpyState } from "./components/Scrcpy/scrcpy-state";
import { framePoint } from "./components/Scrcpy/display";
import { createLink, token, type Link } from "./shareLink";

type Controller = NonNullable<NonNullable<ScrcpyState["scrcpy"]>["controller"]>;
export type ShareSource = Pick<
  ScrcpyState,
  | "width"
  | "height"
  | "rotation"
  | "region"
  | "running"
  | "shareFrame"
  | "stopShare"
> & {
  scrcpy?: { controller?: Pick<Controller, "injectTouch" | "injectKeyCode"> };
  decoder?: { snapshot(): Promise<Blob | null> };
};

export const keys = [
  ["返回", AndroidKeyCode.AndroidBack],
  ["回桌面", AndroidKeyCode.AndroidHome],
  ["最近任务", AndroidKeyCode.AndroidAppSwitch],
] as const;

export function areaOf(state: ShareSource) {
  const [x, y, w, h] = state.region ?? [0, 0, state.width, state.height];
  return {
    x,
    y,
    w,
    h,
    width: state.width,
    height: state.height,
    rotation: state.rotation,
  };
}
type Area = ReturnType<typeof areaOf>;
export function remotePoint(a: Area, u: number, v: number) {
  if (
    !Number.isFinite(u) ||
    !Number.isFinite(v) ||
    u < 0 ||
    v < 0 ||
    u > 1 ||
    v > 1
  )
    return;
  const p = framePoint(u, v, a.w, a.h, a.rotation);
  return { x: p.x + a.x, y: p.y + a.y };
}
// Only a single held finger and three navigation keys. Never dispatch through group control.
export function createRemoteInput(
  state: ShareSource,
  area: Area,
  failed: () => void,
) {
  const controller = state.scrcpy.controller;
  let held: { x: number; y: number },
    lease = "",
    timer: number,
    lastKey = -Infinity;
  function touch(action: 0 | 1 | 2, p: { x: number; y: number }) {
    void controller
      .injectTouch({
        action,
        pointerId: ScrcpyPointerId.Finger,
        videoWidth: area.width,
        videoHeight: area.height,
        pointerX: p.x,
        pointerY: p.y,
        pressure: action === 1 ? 0 : 1,
        actionButton: 1,
        buttons: action === 1 ? 0 : 1,
      })
      .catch(failed);
  }
  function release() {
    clearTimeout(timer);
    if (held) touch(1, held);
    held = undefined;
  }
  function grant(value = "") {
    release();
    lease = value;
  }
  function handle(m: any) {
    if (
      !lease ||
      m?.lease !== lease ||
      !state.running ||
      controller !== state.scrcpy?.controller
    )
      return;
    if (m.type === "nav") {
      const item = keys.find((k) => k[0] === m.key);
      if (
        !item ||
        !!state.region ||
        held ||
        area.w !== area.width ||
        area.h !== area.height ||
        performance.now() - lastKey < 120
      )
        return;
      lastKey = performance.now();
      const keyCode = item[1];
      void (async () => {
        for (const action of [0, 1] as const)
          await controller.injectKeyCode({
            action,
            keyCode,
            repeat: 0,
            metaState: 0,
          });
      })().catch(failed);
      return;
    }
    if (m.type !== "finger") return;
    const p = remotePoint(area, m.u, m.v);
    if (!p) return;
    if (m.action === "down" && !held) {
      held = p;
      touch(0, p);
      timer = window.setTimeout(release, 10000);
    } else if (m.action === "move" && held) {
      held = p;
      touch(2, p);
    } else if (m.action === "up" && held) {
      held = p;
      release();
    }
  }
  return { grant, handle, release };
}

export function createSharing(state: ShareSource, baseUrl?: string) {
  const phase = ref<
    | "idle"
    | "preparing"
    | "invited"
    | "confirm"
    | "view"
    | "request"
    | "control"
  >("idle");
  const error = ref(""),
    url = ref(""),
    local = ref(false),
    remaining = ref(0);
  let link: Link,
    stream: MediaStream,
    interval: number,
    deadline: number,
    code = "",
    area: Area;
  let input: ReturnType<typeof createRemoteInput>;
  let client: ShareSource["scrcpy"];
  let refreshStatic: number;
  let requestPicture: () => void, requestVideo: () => void;
  let resetSurface: () => void;
  // Only the desktop host can replace a source inside an existing session.
  // Browser mirroring continues to fail closed on an unexpected change.
  function reframe() {
    if (!link || !state.running || client !== state.scrcpy) return;
    deny();
    Object.assign(area, areaOf(state));
    resetSurface?.();
    if (phase.value === "view")
      link.send({ type: "view", cropped: !!state.region, pictures: true });
  }
  function valid() {
    return (
      state.running &&
      client === state.scrcpy &&
      state.width === area.width &&
      state.height === area.height &&
      state.rotation === area.rotation &&
      (state.region?.[0] ?? 0) === area.x &&
      (state.region?.[1] ?? 0) === area.y &&
      (state.region?.[2] ?? state.width) === area.w &&
      (state.region?.[3] ?? state.height) === area.h
    );
  }
  function stop(reason = "") {
    clearInterval(interval);
    window.removeEventListener("pagehide", leave);
    phase.value = "idle";
    code = url.value = "";
    error.value = reason;
    clearInterval(refreshStatic);
    resetSurface = requestPicture = requestVideo = undefined;
    state.shareFrame = undefined;
    state.stopShare = undefined;
    input?.grant();
    input = undefined;
    stream?.getTracks().forEach((t) => t.stop());
    stream = undefined;
    link?.close();
    link = undefined;
  }
  function deny() {
    if (phase.value !== "control" && phase.value !== "request") return;
    input?.grant();
    phase.value = "view";
    link.send({ type: "view" });
  }
  function allow() {
    if (phase.value !== "request" || !valid() || Date.now() >= deadline) return;
    const lease = token();
    input.grant(lease);
    phase.value = "control";
    link.send({ type: "grant", lease });
  }
  function leave() {
    stop();
  }
  function start(lan: boolean, turn?: RTCIceServer) {
    stop();
    if (window.top !== window.self) {
      error.value = "请在独立浏览器窗口中使用分享";
      return;
    }
    if (
      !state.running ||
      !state.width ||
      !state.height ||
      !state.scrcpy?.controller ||
      !state.decoder
    ) {
      error.value = "请等待这台手机的投屏画面就绪";
      return;
    }
    client = state.scrcpy;
    area = areaOf(state);
    if (
      area.w < 4 ||
      area.h < 4 ||
      area.x < 0 ||
      area.y < 0 ||
      area.x + area.w > area.width ||
      area.y + area.h > area.height
    ) {
      error.value = "请重新框选分享区域";
      return;
    }
    local.value = lan;
    phase.value = "preparing";
    deadline = Date.now() + 300000;
    remaining.value = 300;
    window.addEventListener("pagehide", leave);
    state.stopShare = () => stop("投屏已断开，分享已结束");
    let burst = 0,
      period = Date.now();
    const current = createLink(true, lan, {
      invite(hash) {
        url.value =
          (baseUrl || location.origin + location.pathname) + "?share=2" + hash;
        phase.value = "invited";
      },
      reply() {},
      track() {},
      connected() {
        url.value = "";
        code = String(
          crypto.getRandomValues(new Uint32Array(1))[0] % 1000000,
        ).padStart(6, "0");
        phase.value = "confirm";
        current.send({ type: "code", code });
      },
      event(m) {
        if (current !== link || !valid() || Date.now() >= deadline) {
          if (current === link) stop("分享已失效");
          return;
        }
        if (Date.now() - period >= 1000) {
          burst = 0;
          period = Date.now();
        }
        if (++burst > 180) {
          stop("请求过于频繁，已停止分享");
          return;
        }
        // Both transports remain unavailable until the host accepts the code.
        if (m.type === "picture") requestPicture?.();
        if (m.type === "stream") requestVideo?.();
        if (m.type === "request" && phase.value === "view")
          phase.value = "request";
        if (m.type === "release") deny();
        if (phase.value === "control") input?.handle(m);
      },
      fail(reason) {
        if (current === link) stop(reason);
      },
    });
    link = current;
    interval = window.setInterval(() => {
      if (!valid()) {
        stop("投屏范围或方向改变，已停止分享");
        return;
      }

      remaining.value = Math.ceil((deadline - Date.now()) / 1000);
      if (remaining.value <= 0) stop("分享已到期");
    }, 500);
    void current.start("", turn).catch((e) => {
      if (link === current) stop(e.message || "无法创建分享");
    });
  }
  async function answer(reply: string) {
    error.value = "";
    const current = link;
    if (!local.value || phase.value !== "invited") return;
    try {
      if (!(await current.answer(reply)) && link === current)
        error.value = "回执不匹配，请重新复制";
    } catch {
      if (link === current) stop("配对回执无效，请重新创建");
    }
  }
  async function approve(value: string) {
    if (phase.value !== "confirm") return;
    if (!code || value !== code || !valid() || Date.now() >= deadline) {
      stop("配对码不匹配或已过期，邀请已作废");
      return;
    }
    code = "";
    const current = link;
    deadline = Date.now() + 30 * 60000;
    remaining.value = 1800;
    phase.value = "view";
    const failed = () => {
      if (current === link) stop("画面或触控连接异常，分享已结束");
    };
    input = createRemoteInput(state, area, failed);
    try {
      // CSS clipping and rotation are local presentation only. Draw from decoder frames
      // to an isolated canvas that never contains pixels outside the selected area.
      const surface = document.createElement("canvas"),
        ctx = surface.getContext("2d", { alpha: false });
      let last = -Infinity,
        dw: number,
        dh: number,
        pictures = false;
      let sendPicture: ReturnType<typeof createPictureSource>;
      resetSurface = () => {
        const { w, h, rotation } = area;
        const scale = Math.min(1, 1280 / Math.max(w, h));
        dw = 2 * Math.max(1, Math.floor((w * scale) / 2));
        dh = 2 * Math.max(1, Math.floor((h * scale) / 2));
        surface.width = rotation % 2 ? dh : dw;
        surface.height = rotation % 2 ? dw : dh;
        ctx.translate(surface.width / 2, surface.height / 2);
        ctx.rotate((rotation * Math.PI) / 2);
        ctx.imageSmoothingEnabled = false;
        last = -Infinity;
        const source = createPictureSource(
          surface,
          () =>
            sendPicture === source &&
            current === link &&
            valid() &&
            Date.now() < deadline &&
            pictures &&
            last !== -Infinity,
          current.picture,
        );
        sendPicture = source;
      };
      resetSurface();
      const draw = (frame: VideoFrame | ImageBitmap) => {
        if (current !== link) return;
        if (!valid() || Date.now() >= deadline) {
          stop("投屏范围改变或分享已到期");
          return;
        }

        const fw = "displayWidth" in frame ? frame.displayWidth : frame.width;
        const fh =
          "displayHeight" in frame ? frame.displayHeight : frame.height;
        if (fw !== area.width || fh !== area.height) {
          stop("手机画面大小改变，分享已结束");
          return;
        }
        try {
          const { x, y, w, h } = area;
          ctx.drawImage(frame, x, y, w, h, -dw / 2, -dh / 2, dw, dh);
          last = performance.now();
        } catch {
          failed();
        }
      };
      requestPicture = () => {
        pictures = true;
        if (stream) stream.getVideoTracks()[0].enabled = false;
        const source = sendPicture;
        void source().catch(() => {
          if (source === sendPicture && current === link)
            current.send({ type: "picture-error" });
        });
      };
      requestVideo = () => {
        pictures = false;
        if (stream) {
          stream.getVideoTracks()[0].enabled = true;
          return;
        }
        try {
          stream = surface.captureStream(24);
          void current
            .beginVideo(stream)
            .catch(() => current.send({ type: "no-video" }));
        } catch {
          current.send({ type: "no-video" });
        }
      };
      state.shareFrame = draw;
      // Repaint static screens after the receiver's video transceiver starts.
      const started = performance.now();
      refreshStatic = window.setInterval(() => {
        if (!valid() || Date.now() >= deadline) {
          stop("投屏范围改变或分享已到期");
          return;
        }
        const now = performance.now();
        if (
          !pictures &&
          stream &&
          last !== -Infinity &&
          now - last >= (now - started < 4000 ? 90 : 850)
        ) {
          ctx.save();
          ctx.resetTransform();
          ctx.drawImage(surface, 0, 0);
          ctx.restore();
          last = now;
        }
      }, 100);
      // A static Android screen might not emit a new frame immediately.
      void state.decoder
        .snapshot()
        .then(async (blob) => {
          if (!blob || last !== -Infinity || current !== link) return;
          const image = await createImageBitmap(blob);
          if (last === -Infinity) draw(image);
          image.close();
        })
        .catch(() => {});
      current.send({ type: "view", cropped: !!state.region, pictures: true });
    } catch {
      failed();
    }
  }
  return {
    phase,
    error,
    url,
    remaining,
    local,
    start,
    answer,
    approve,
    reframe,
    deny,
    allow,
    stop,
  };
}
