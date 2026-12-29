<script setup lang="ts">
import { nextTick, ref, onUnmounted, computed } from "vue";
import { preferPictures } from "../shareFrames";
import {
  createLink,
  invitation,
  supportIssue,
  connectionError,
  type Link,
} from "../shareLink";
import logo from "../assets/logo.svg";
let hash = location.hash;
history.replaceState(null, "", location.pathname + location.search);
const player = ref<HTMLElement>();
const expanded = ref(false);
function fullChanged() {
  expanded.value = !!document.fullscreenElement;
}
async function fullscreen() {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await player.value.requestFullscreen();
  } catch {}
}
const supportsFull = !!document.fullscreenEnabled;
const picture = ref<HTMLCanvasElement>(),
  compatible = ref(preferPictures(navigator.userAgent)),
  canSwitch = ref(false),
  delayed = ref(false),
  problem = ref(supportIssue());
const video = ref<HTMLVideoElement>(),
  response = ref(""),
  code = ref(""),
  note = ref(""),
  lease = ref(""),
  pending = ref(false),
  cropped = ref(false),
  copied = ref(false),
  ready = ref(false),
  pause = ref(false);
const mode = ref<"welcome" | "waiting" | "paired" | "watch" | "ended">(
  "welcome",
);
const replyField = ref<HTMLInputElement>();
let lan = false,
  link: Link,
  videoStream: MediaStream,
  finger: number | undefined,
  last = { u: 0, v: 0 },
  lastMove = 0;
try {
  lan = invitation(hash).lan;
  if (window.self !== window.top) throw Error();
} catch {
  end("请在浏览器中打开完整的分享链接");
}
const nav = ["返回", "回桌面", "最近任务"];
const stateText = computed(() =>
  lease.value ? "已获控制" : pending.value ? "等待授权" : "仅观看",
);
let poll: number,
  deadline: number,
  epoch = 0,
  waiting = false,
  requestedAt = 0;
function resetTransport() {
  clearInterval(poll);
  clearTimeout(deadline);
  waiting = ready.value = delayed.value = pause.value = false;
  epoch++;
}
function nextPicture() {
  if (!compatible.value || document.hidden || mode.value !== "watch") return;
  const now = performance.now();
  if (waiting && now - requestedAt < 1000) return;
  if (waiting && now - requestedAt >= 1000) delayed.value = true;
  requestedAt = now;
  waiting = true;
  link.send({ type: "picture" });
}
function changeDisplay(images: boolean) {
  if (mode.value !== "watch") return;
  release();
  resetTransport();
  compatible.value = images && canSwitch.value;
  if (compatible.value) {
    video.value?.pause();
    if (video.value) video.value.srcObject = null;
    nextPicture();
    poll = window.setInterval(nextPicture, 110);
    deadline = window.setTimeout(() => {
      if (!ready.value) delayed.value = true;
    }, 4500);
  } else {
    if (canSwitch.value) link.send({ type: "stream" });
    if (videoStream) void play();
    deadline = window.setTimeout(() => {
      if (!ready.value && canSwitch.value) changeDisplay(true);
      else if (!ready.value) delayed.value = true;
    }, 3000);
  }
}
function displayFrame(blob: Blob) {
  if (!compatible.value || mode.value !== "watch" || !waiting) return;
  const cycle = epoch;
  const image = new Image();
  const url = URL.createObjectURL(blob);
  image.onload = () => {
    URL.revokeObjectURL(url);
    const el = picture.value;
    if (cycle !== epoch || !el) return;
    waiting = false;
    if (
      !image.width ||
      !image.height ||
      image.width > 1280 ||
      image.height > 1280
    ) {
      delayed.value = true;
      return;
    }
    if (el.width !== image.width || el.height !== image.height) {
      el.width = image.width;
      el.height = image.height;
    }
    el.getContext("2d").drawImage(image, 0, 0);
    ready.value = true;
    delayed.value = false;
  };
  image.onerror = () => {
    URL.revokeObjectURL(url);
    if (cycle === epoch) {
      waiting = false;
      delayed.value = true;
    }
  };
  image.src = url;
}
function videoReady() {
  if (
    mode.value === "watch" &&
    !compatible.value &&
    video.value?.videoWidth &&
    video.value.readyState >= 2 &&
    !video.value.paused
  ) {
    ready.value = true;
    delayed.value = pause.value = false;
  }
}
function fallback() {
  if (mode.value === "watch" && !compatible.value && canSwitch.value)
    changeDisplay(true);
}
function end(reason = "本次分享已结束") {
  resetTransport();
  if (picture.value) picture.value.width = 0;
  link?.close();
  videoStream?.getTracks().forEach((t) => t.stop());
  if (video.value) video.value.srcObject = null;
  if (document.fullscreenElement)
    void document.exitFullscreen().catch(() => {});
  mode.value = "ended";
  note.value = reason;
  hash = response.value = code.value = lease.value = "";
  finger = undefined;
}
function leave() {
  end();
}
function start() {
  if (mode.value !== "welcome" || problem.value) return;
  mode.value = "waiting";
  link = createLink(false, lan, {
    invite() {},
    reply(text) {
      response.value = text;
    },
    connected() {
      response.value = "";
    },
    picture: displayFrame,
    event(msg) {
      if (msg.type === "no-video") fallback();
      if (msg.type === "picture-error" && compatible.value)
        delayed.value = true;
      if (
        msg.type === "code" &&
        mode.value === "waiting" &&
        /^\d{6}$/.test(msg.code)
      ) {
        code.value = msg.code;
        mode.value = "paired";
      }
      if (msg.type === "view" && ["paired", "watch"].includes(mode.value)) {
        const first = mode.value === "paired";
        mode.value = "watch";
        if (first) {
          canSwitch.value = msg.pictures === true;
          changeDisplay(compatible.value);
        }
        code.value = lease.value = "";
        pending.value = false;
        finger = undefined;
        if (typeof msg.cropped === "boolean") cropped.value = msg.cropped;
      }
      if (msg.type === "grant" && mode.value === "watch" && pending.value) {
        pending.value = false;
        lease.value = msg.lease;
      }
    },
    track(track) {
      if (mode.value !== "watch") {
        track.stop();
        end("未授权的视频");
        return;
      }
      videoStream = new MediaStream([track]);
      if (!compatible.value) void play();
      track.onended = fallback;
    },
    fail: end,
  });
  void link.start(hash).catch((e) => end(connectionError(e)));
  hash = "";
}
async function play() {
  const cycle = epoch;
  try {
    await nextTick();
    const el = video.value;
    if (!el || !videoStream || compatible.value || mode.value !== "watch")
      return;
    el.muted = true;
    el.defaultMuted = true;
    el.playsInline = true;
    if (el.srcObject !== videoStream) el.srcObject = videoStream;
    await el.play();
    videoReady();
  } catch {
    if (cycle === epoch && !compatible.value) {
      if (canSwitch.value) fallback();
      else pause.value = true;
    }
  }
}
async function copy() {
  try {
    await navigator.clipboard.writeText(response.value);
    copied.value = true;
  } catch {
    replyField.value?.select();
  }
}
function toggle() {
  if (!lease.value && !pending.value) {
    pending.value = true;
    link.send({ type: "request" });
  } else {
    release();
    link.send({ type: "release" });
    lease.value = "";
    pending.value = false;
  }
}
function release() {
  if (finger !== undefined && lease.value)
    link.send({ type: "finger", lease: lease.value, action: "up", ...last });
  finger = undefined;
}
function pointer(e: PointerEvent) {
  if (!lease.value || !e.isPrimary || !ready.value || delayed.value) return;
  const down = e.type === "pointerdown";
  if (down ? finger !== undefined || e.button !== 0 : finger !== e.pointerId)
    return;
  const el = e.currentTarget as HTMLElement,
    r = el.getBoundingClientRect(),
    ratio = compatible.value
      ? picture.value.width / picture.value.height
      : video.value.videoWidth / video.value.videoHeight;
  const w = Math.min(r.width, r.height * ratio),
    h = w / ratio;
  if (!w || !h) return;
  const u = (e.clientX - r.left - (r.width - w) / 2) / w,
    v = (e.clientY - r.top - (r.height - h) / 2) / h;
  if (down) {
    if (u < 0 || u > 1 || v < 0 || v > 1) return;
    el.setPointerCapture(e.pointerId);
    finger = e.pointerId;
  }
  e.preventDefault();
  last = { u: Math.max(0, Math.min(u, 1)), v: Math.max(0, Math.min(v, 1)) };
  if (e.type === "pointerup") {
    release();
    return;
  }
  if (!down && performance.now() - lastMove < 16) return;
  lastMove = performance.now();
  link.send({
    type: "finger",
    action: down ? "down" : "move",
    lease: lease.value,
    ...last,
  });
}
function hidden() {
  if (document.hidden && (lease.value || pending.value)) toggle();
  if (!document.hidden && mode.value === "watch") {
    if (compatible.value) nextPicture();
    else if (videoStream) void play();
  }
}
document.addEventListener("fullscreenchange", fullChanged);
window.addEventListener("pagehide", leave);
window.addEventListener("blur", release);
document.addEventListener("visibilitychange", hidden);
onUnmounted(() => {
  document.removeEventListener("fullscreenchange", fullChanged);
  window.removeEventListener("pagehide", leave);
  window.removeEventListener("blur", release);
  document.removeEventListener("visibilitychange", hidden);
  leave();
});
</script>
<template>
  <main ref="player" :class="{ live: mode === 'watch' }">
    <header>
      <img :src="logo" width="25" height="25" alt="" /><b>MirrorDesk</b>
      <small>{{ mode === "watch" ? stateText : "远程分享" }}</small>
      <button
        class="switch"
        v-if="mode === 'watch' && canSwitch"
        @click="changeDisplay(!compatible)"
      >
        {{ compatible ? "切换视频" : "兼容画面" }}
      </button>
      <button
        v-if="mode === 'watch' && supportsFull"
        class="switch"
        @click="fullscreen"
      >
        {{ expanded ? "还原" : "全屏" }}
      </button>
      <button class="end" v-if="mode !== 'ended'" @click="leave">退出</button>
    </header>
    <section v-if="mode !== 'watch'">
      <template v-if="mode === 'welcome'">
        <h1>有人邀请你观看手机画面</h1>
        <p>
          {{
            lan
              ? "局域网手动配对，请确保双方在同一可信网络。"
              : "自动连接通过 PeerJS 与 STUN 配对，可用于同一 Wi-Fi 或不同网络。"
          }}直连时双方可能看到对方的网络地址。
        </p>
        <p>请确认邀请来自可信的人。无需连接 USB，也无需开启摄像头或麦克风。</p>
        <p v-if="problem" role="alert">{{ problem }}</p>
        <template v-else>
          <label class="prefer"
            ><input type="checkbox" v-model="compatible" />
            优先使用兼容画面（适合 Alook 等手机浏览器）</label
          >
          <button class="primary" @click="start">接受邀请</button>
        </template>
      </template>
      <template v-if="mode === 'waiting'">
        <h1>{{ response ? "请把回执发给分享者" : "正在建立连接…" }}</h1>
        <template v-if="response">
          <p>请让分享者在原来的邀请窗口粘贴这段回执。回执只对本次配对有效。</p>
          <input
            ref="replyField"
            readonly
            aria-label="配对回执"
            :value="response"
            @focus="replyField.select()"
          />
          <button class="primary" @click="copy">
            {{ copied ? "已复制，等待配对" : "复制回执" }}
          </button>
        </template>
      </template>
      <template v-if="mode === 'paired'">
        <h1>请把配对码告诉分享者</h1>
        <strong>{{ code }}</strong>
        <p>等待对方确认观看。请勿把配对码告诉其他人。</p>
      </template>
      <template v-if="mode === 'ended'">
        <h1>已结束</h1>
        <p>{{ note }}</p>
        <a href="./">打开 MirrorDesk</a>
      </template>
    </section>
    <div v-if="mode === 'watch'" class="screen">
      <div
        class="display"
        :class="{ interactive: lease }"
        @pointerdown="pointer"
        @pointermove="pointer"
        @pointerup="pointer"
        @pointercancel="release"
        @lostpointercapture="release"
        @contextmenu.prevent
      >
        <video
          v-if="!compatible"
          @playing="videoReady"
          @loadeddata="videoReady"
          @error="fallback"
          muted
          playsinline
          webkit-playsinline
          autoplay
          ref="video"
          disablepictureinpicture
          disableremoteplayback
        ></video>
        <canvas v-else ref="picture"></canvas>
      </div>
      <span v-if="delayed" class="preparing" role="status"
        >{{
          canSwitch
            ? "暂未收到画面，请确认投屏端仍在显示手机。"
            : "请先刷新投屏端网页，重新创建分享。"
        }}<br />
        <button v-if="canSwitch" @click="changeDisplay(compatible)">
          重试接收
        </button>
      </span>
      <span v-else-if="!ready && !pause" class="preparing">{{
        compatible ? "正在加载兼容画面…" : "正在接收画面…"
      }}</span>
      <button v-if="pause" class="preparing" @click="play">播放画面</button>
    </div>
    <footer v-if="mode === 'watch'">
      <template v-if="lease && !cropped">
        <button
          v-for="key in nav"
          :key="key"
          @click="link.send({ type: 'nav', key, lease })"
        >
          {{ key }}
        </button>
      </template>
      <button class="primary" :disabled="!ready" @click="toggle">
        {{ lease ? "放弃控制" : pending ? "取消申请" : "申请控制" }}
      </button>
    </footer>
  </main>
</template>
<style scoped>
main {
  position: fixed;
  inset: 0;
  overflow: hidden;
  overscroll-behavior: none;
  padding-top: env(safe-area-inset-top);
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  background: #f3f8f6;
  color: #163d35;
  font:
    14px/1.65 system-ui,
    sans-serif;
}
header,
footer {
  display: flex;
  align-items: center;
  flex-shrink: 0;
  gap: 8px;
  padding: 10px max(14px, env(safe-area-inset-right)) 10px
    max(14px, env(safe-area-inset-left));
  background: #fff;
}
header b {
  font-size: 17px;
}
header small {
  color: #176b54;
  background: #e4f4eb;
  border-radius: 6px;
  padding: 3px 8px;
}
section {
  box-sizing: border-box;
  width: min(430px, 93vw);
  margin: auto;
  background: white;
  border-radius: 18px;
  padding: 26px;
  box-shadow: 0 12px 50px #23432d12;
  overflow: auto;
}
h1 {
  font-size: 19px;
}
p {
  margin: 14px 0;
  color: #536b63;
}
strong {
  font-size: 36px;
  letter-spacing: 6px;
  font-variant-numeric: tabular-nums;
}
input:not([type="checkbox"]) {
  width: 100%;
  border: 1px solid #ccdcd7;
  padding: 10px;
  margin-bottom: 12px;
  border-radius: 8px;
}
button,
a {
  padding: 10px 14px;
  border-radius: 9px;
  cursor: pointer;
  background: #ebf3f0;
  color: #155949;
  font-weight: 600;
}
.primary {
  background: #116e5a;
  color: white;
}
.end {
  margin-left: auto;
  background: #fff0ed;
  color: #a83930;
}
.screen {
  flex: 1 1 0;
  overflow: hidden;
  min-height: 0;
  background: #111b1e;
  position: relative;
}
.preparing {
  color: white;
  position: absolute;
  top: 50%;
  transform: translateY(-50%);
  text-align: center;
  left: 0;
  right: 0;
}
button:disabled {
  opacity: 0.5;
}
.prefer {
  display: block;
  margin: 16px 0;
}
.prefer input {
  accent-color: #116e5a;
}
.preparing button {
  margin-top: 10px;
}
.switch {
  padding: 6px 8px;
  font-size: 12px;
}
@media (max-width: 500px) {
  header b {
    display: none;
  }
}
.display,
video,
canvas {
  position: absolute;
  inset: 0;
  overflow: hidden;
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
  user-select: none;
  -webkit-touch-callout: none;
}
video,
canvas {
  pointer-events: none;
}
.interactive {
  cursor: crosshair;
  touch-action: none;
}
footer {
  justify-content: center;
  padding-bottom: max(10px, env(safe-area-inset-bottom));
  gap: 6px;
  flex-wrap: wrap;
}
@media (max-width: 420px), (max-height: 500px) {
  header,
  footer {
    padding: 5px max(8px, env(safe-area-inset-right)) 5px
      max(8px, env(safe-area-inset-left));
    gap: 5px;
  }
  footer {
    padding-bottom: max(5px, env(safe-area-inset-bottom));
  }
  button {
    padding: 8px;
    font-size: 13px;
  }
}
@media (max-width: 360px) {
  .live header img {
    display: none;
  }
  .live header {
    gap: 3px;
  }
  .live .switch,
  .live .end,
  .live header small {
    padding: 6px;
    font-size: 12px;
  }
}
</style>
