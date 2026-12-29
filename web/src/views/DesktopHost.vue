<script setup lang="ts">
import { onMounted, ref, shallowReactive, watch } from "vue";
import SharePanel from "./SharePanel.vue";
import { createSharing, type ShareSource } from "../sharing";

const session = /^#([\w-]{43})-(crop|full)$/.exec(location.hash);
history.replaceState(null, "", location.pathname);
const preview = ref<HTMLCanvasElement>();
const ready = ref(false);
const ended = ref("");
const switching = ref(false);
let source = "";
const state = shallowReactive<ShareSource>({
  running: false,
  width: 0,
  height: 0,
  rotation: 0,
  decoder: { snapshot: async () => null },
  scrcpy: {
    controller: {
      injectTouch: async (p) => control([p.action, p.pointerX, p.pointerY]),
      injectKeyCode: async (p) => {
        if (p.action === 0) await control([3, p.keyCode, 0]);
      },
    },
  },
});
const sharing = createSharing(
  state,
  "https://shuipashui.github.io/MirrorDesk/",
);
const { phase } = sharing;

async function post(path: string, command?: unknown) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "X-MirrorDesk": session[1], "X-Source": source },
    body: JSON.stringify(command),
    credentials: "omit",
    keepalive: path === "/stop",
    signal: AbortSignal.timeout(15000),
  });
  if (!response.ok)
    throw new Error(response.status === 409 ? await response.text() : "");
  return response;
}

let queue = Promise.resolve(),
  lease = 0,
  confirmed = 0;
function control(command: string | number[]) {
  const id = lease,
    origin = source;
  queue = queue
    .then(async () => {
      if (
        ended.value ||
        switching.value ||
        origin !== source ||
        (command !== "revoke" && id !== lease)
      )
        return;
      await post("/control", command);
      if (command === "grant" && id === lease) confirmed = id;
    })
    .catch(() => {
      if (origin !== source || switching.value) return;
      if (command === "revoke") finish("已断开分享");
      else if (id === lease) sharing.deny();
    });
  return queue;
}
watch(
  phase,
  (now, previous) => {
    if (now !== "control" && previous !== "control") return;
    ++lease;
    confirmed = 0;
    void control(now === "control" ? "grant" : "revoke");
  },
  { flush: "sync" },
);

function finish(message = "已关闭分享管理页") {
  if (ended.value) return;
  ended.value = message;
  state.running = false;
  sharing.stop();
  if (session) void post("/stop").catch(() => {});
}
async function readFrame() {
  if (ended.value) return;
  try {
    const before = confirmed;
    const response = await post("/frame");
    if (ended.value) return;
    if (response.status === 204) {
      if (!switching.value) {
        switching.value = true;
        sharing.reframe();
        preview.value.width = preview.value.width;
      }
      window.setTimeout(readFrame, 150);
      return;
    }
    const next = response.headers.get("X-Source");
    const buf = await response.arrayBuffer();
    if (ended.value) return;
    const [width, height, rotation, grant] = new Uint32Array(buf, 0, 4);
    if (before && before === confirmed && !grant) sharing.deny();
    const canvas = preview.value;
    const ctx = canvas.getContext("2d", { alpha: false });
    if (!ready.value || next !== source) {
      source = next;
      switching.value = false;
      Object.assign(state, { width, height, rotation, running: true });
      state.region =
        response.headers.get("X-Cropped") === "1"
          ? [0, 0, width, height, width, height]
          : undefined;
      sharing.reframe();
      canvas.width = rotation % 2 ? height : width;
      canvas.height = rotation % 2 ? width : height;
      ctx.translate(canvas.width / 2, canvas.height / 2);
      ctx.rotate((rotation * Math.PI) / 2);
    }
    const frame = new VideoFrame(new Uint8Array(buf, 16), {
      format: "I420",
      codedWidth: width,
      codedHeight: height,
      timestamp: Math.round(performance.now() * 1000),
    });
    try {
      ctx.drawImage(frame, -width / 2, -height / 2);
      state.shareFrame?.(frame);
    } finally {
      frame.close();
    }
    ready.value = true;
    window.setTimeout(
      readFrame,
      ["view", "request", "control"].includes(phase.value) ? 55 : 250,
    );
  } catch (error) {
    finish(
      error instanceof Error && error.message && !(error instanceof TypeError)
        ? error.message
        : "投屏或分享已断开",
    );
  }
}
onMounted(() => {
  if (!session || self !== top) return finish("页面已失效");
  if (typeof VideoFrame === "undefined" || !AbortSignal.timeout)
    return finish("请把新版 Chrome 或 Edge 设为默认浏览器后重试");
  window.addEventListener("keydown", (event) => {
    if (event.key === "Escape") sharing.deny();
  });
  window.addEventListener("pagehide", () => finish(), { once: true });
  void readFrame();
});
</script>
<template>
  <main>
    <header>
      <b>MirrorDesk</b> 桌面版
      <button v-if="!ended" @click="finish()">结束并断开</button>
    </header>
    <div v-if="ended" class="message">
      <h2>{{ ended }}</h2>
      <p>可以关闭此页。再次分享时，请在桌面版点击「远程分享」。</p>
    </div>
    <div v-else class="layout">
      <aside>
        <canvas v-show="ready" ref="preview"></canvas>
        <span>{{
          switching
            ? "正在切换投屏画面…"
            : !ready
              ? "正在读取投屏画面…"
              : phase === "control"
                ? "访客可控制 · 在投屏窗口点击可收回"
                : phase === "view" || phase === "request"
                  ? "访客正在观看"
                  : "本机预览 · 尚未发送画面"
        }}</span>
      </aside>
      <article>
        <SharePanel desktop v-if="ready" :state="state" :sharing="sharing" />
        <p class="note">
          分享时请保持此页打开。关闭此页会结束分享，桌面投屏继续运行。
        </p>
      </article>
    </div>
  </main>
</template>
<style>
* {
  box-sizing: border-box;
}
body {
  margin: 0;
  background: #f2f7f6;
  color: #173d35;
  font:
    15px/1.6 "Segoe UI",
    "Microsoft YaHei",
    sans-serif;
}
h2,
button {
  margin: 0;
}
button,
input {
  border: 0;
  font: inherit;
}
main {
  width: min(1060px, 94vw);
  margin: 4vh auto;
}
header {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 20px;
  color: #55716b;
  font-size: 14px;
}
header b {
  font-size: 21px;
  color: #126957;
}
header button {
  margin-left: auto;
  padding: 7px 14px;
  color: #933329;
  border: 1px solid #e6d7d5;
  background: white;
  border-radius: 10px;
  cursor: pointer;
}
.layout {
  display: grid;
  grid-template-columns: minmax(230px, 34%) 1fr;
  gap: 22px;
  align-items: start;
}
aside,
article,
.message {
  border-radius: 18px;
  box-shadow: 0 8px 38px #16392e0a;
}
article,
.message {
  min-width: 0;
  background: white;
  padding: clamp(16px, 3vw, 32px);
  border: 1px solid #dce9e5;
}
aside {
  background: #122724;
  color: #c9e1da;
  text-align: center;
  font-size: 13px;
  overflow: hidden;
  padding: 14px;
}
canvas {
  width: 100%;
  height: min(62vh, 590px);
  object-fit: contain;
  display: block;
  margin-bottom: 12px;
}
.note {
  margin: 20px 0 0;
  padding-top: 14px;
  border-top: 1px solid #e4eceb;
  color: #536a66;
  font-size: 13px;
}
@media (max-width: 790px) {
  .layout {
    grid-template-columns: 1fr;
  }
  canvas {
    height: 28vh;
  }
}
</style>
