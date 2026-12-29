<script setup>
import { ref, watch, onUnmounted, nextTick } from "vue";
import { useSession } from "../session";
const { state, studio, phone } = useSession();
const {
  hidden,
  shots,
  selected,
  clearShots,
  saveShot,
  notice,
  mode,
  count,
  begin,
  stop,
  reset,
  replay,
} = studio;
import { saveAs } from "file-saver";
const quality = ref("normal"),
  text = ref("");
try {
  quality.value = localStorage.getItem("md:quality") || "normal";
} catch {}
watch(quality, (v) => {
  try {
    localStorage.setItem("md:quality", v);
  } catch {
    notice.value = "无法保存设置";
  }
});
async function send() {
  try {
    await state.scrcpy.controller.setClipboard({
      sequence: 0n,
      paste: true,
      content: text.value,
    });
    text.value = "";
    dialog.value.close();
  } catch {
    notice.value = "发送失败，请检查连接";
  }
}
const props = defineProps({ connected: Boolean });
const dialog = ref(),
  tab = ref("截图"),
  canvas = ref(),
  tool = ref("框选"),
  box = ref(),
  marks = ref([]),
  compare = ref(false),
  split = ref(50);
const stats = ref([]),
  cropped = ref(false),
  ready = ref(false);
let timer,
  prev,
  image,
  other,
  drag,
  version = 0;
function sample() {
  const now = performance.now(),
    d = state.decoder;
  ready.value = !!(state.scrcpy?.controller && d && state.width);
  cropped.value = !!state.region;
  if (!ready.value) {
    prev = null;
    return;
  }
  const p = {
    now,
    frames: d.framesRendered,
    bytes: state.receivedBytes,
    skips: d.framesSkipped,
  };
  if (prev && p.frames >= prev.frames) {
    const dt = now - prev.now;
    stats.value = [
      ...stats.value.slice(-59),
      [
        Math.round(((p.frames - prev.frames) * 1000) / dt),
        +(((p.bytes - prev.bytes) * 0.008) / dt).toFixed(2),
        p.skips - prev.skips,
      ],
    ];
  }
  prev = p;
}
timer = setInterval(sample, 1000);
function open() {
  try {
    quality.value = localStorage.getItem("md:quality") || "normal";
  } catch {}
  sample();
  dialog.value.showModal();
  load();
}
defineExpose({ open });
const cancel = (e) => {
  if (e.key === "Escape" && mode.value) stop();
};
window.addEventListener("keydown", cancel, true);
function clear() {
  text.value = "";
  reset();
  clearShots();
  stats.value = [];
  prev = null;
  cropped.value = false;
}
watch(
  () => props.connected,
  (on) => {
    if (!on) clear();
  },
);
onUnmounted(() => {
  clearInterval(timer);
  window.removeEventListener("keydown", cancel, true);
  clear();
});
async function capture() {
  try {
    const blob = await state.decoder.snapshot();
    if (!blob) throw Error();
    await saveShot(blob, true);
  } catch {
    notice.value = "截图失败，请等待画面加载";
  }
}
async function add(e) {
  const files = Array.from(e.target.files).slice(0, 12);
  e.target.value = "";
  for (const file of files)
    try {
      await saveShot(file);
    } catch {
      notice.value = "请选择有效图片，最大 1600 万像素";
    }
}
watch([selected, tab], () => {
  box.value = null;
  marks.value = [];
  compare.value = false;
  load();
});
async function load() {
  const id = ++version;
  image = other = drag = null;
  await nextTick();
  if (!canvas.value || !selected.value || tab.value !== "截图") return;
  const a = new Image(),
    b = new Image();
  a.src = selected.value.url;
  const second = shots.value.find((s) => s !== selected.value);
  if (second) b.src = second.url;
  try {
    await a.decode();
    if (second) await b.decode();
    if (id !== version || !canvas.value) return;
    image = a;
    other = second ? b : null;
    canvas.value.width = a.naturalWidth;
    canvas.value.height = a.naturalHeight;
    draw();
  } catch {
    if (id === version) notice.value = "图片加载失败";
  }
}
function draw(clean = false) {
  if (!image || !canvas.value) return;
  const c = canvas.value,
    g = c.getContext("2d"),
    w = c.width,
    h = c.height;
  g.clearRect(0, 0, w, h);
  g.drawImage(image, 0, 0);
  g.lineWidth = Math.max(2, w / 230);
  if (compare.value && other) {
    const x = (w * split.value) / 100;
    g.save();
    g.beginPath();
    g.rect(x, 0, w - x, h);
    g.clip();
    g.drawImage(other, 0, 0, w, h);
    g.restore();
    g.fillStyle = "#12d6a3";
    g.fillRect(x, 0, g.lineWidth, h);
    return;
  }
  g.strokeStyle = "#ff493e";
  g.lineCap = "round";
  for (const m of marks.value) {
    if (m.type === "矩形") g.strokeRect(...m.rect);
    else {
      g.beginPath();
      for (const p of m.path) g.lineTo(...p);
      g.stroke();
    }
  }
  if (box.value && !clean) {
    const [x, y, b, d] = box.value;
    g.fillStyle = "#031b2699";
    g.beginPath();
    g.rect(0, 0, w, h);
    g.rect(x, y, b, d);
    g.fill("evenodd");
    g.strokeStyle = "#50efcd";
    g.strokeRect(x, y, b, d);
  }
}
watch([compare, split], () => draw());
function pointer(e) {
  if (compare.value || !image) return;
  const c = canvas.value,
    r = c.getBoundingClientRect();
  const pos = (v, max) => Math.min(max, Math.max(0, Math.round(v * max)));
  const x = pos((e.clientX - r.left) / r.width, c.width),
    y = pos((e.clientY - r.top) / r.height, c.height);
  if (e.type === "pointerdown") {
    c.setPointerCapture(e.pointerId);
    drag = { type: tool.value, path: [[x, y]], rect: [x, y, 0, 0] };
    if (tool.value !== "框选") marks.value.push(drag);
  }
  if (!drag) return;
  const [a, b] = drag.path[0];
  drag.rect = [
    Math.min(a, x),
    Math.min(b, y),
    Math.abs(x - a),
    Math.abs(y - b),
  ];
  drag.path.push([x, y]);
  if (drag.type === "框选")
    box.value = drag.rect[2] > 4 && drag.rect[3] > 4 ? drag.rect : null;
  if (e.type === "pointerup" || e.type === "pointercancel") drag = null;
  draw();
}
function region() {
  if (
    !box.value ||
    selected.value?.session !== state.scrcpy ||
    state.width !== image.width ||
    state.height !== image.height
  ) {
    notice.value = "请用当前方向的完整投屏截图重新框选";
    return;
  }
  state.region = [...box.value, state.width, state.height];
  state.updateVideoContainer();
  cropped.value = true;
  dialog.value.close();
}
function restore() {
  state.region = undefined;
  cropped.value = false;
  state.updateVideoContainer();
}
async function output(copy) {
  if (!image) return;
  draw(true);
  const c = canvas.value,
    out = document.createElement("canvas");
  const [x, y, w, h] = (!compare.value && box.value) || [
    0,
    0,
    c.width,
    c.height,
  ];
  out.width = w;
  out.height = h;
  out.getContext("2d").drawImage(c, x, y, w, h, 0, 0, w, h);
  draw();
  const blob = await new Promise((r) => out.toBlob(r));
  if (!copy) return saveAs(blob, "MirrorDesk-" + Date.now() + ".png");
  try {
    await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
    notice.value = "已复制图片";
  } catch {
    notice.value = "无法复制，请下载图片";
  }
}
function series(i) {
  const max = Math.max(1, ...stats.value.map((row) => row[i]));
  return stats.value
    .map((row, j) =>
      [(60 - stats.value.length + j) * 10, 68 - (row[i] * 62) / max].join(","),
    )
    .join(" ");
}
</script>
<template>
  <button v-if="mode" class="stop" @click="stop">
    ■ {{ mode === "play" ? "停止回放" : "停止录制" }}
  </button>
  <button v-if="cropped" class="entry" @click="restore">还原</button>
  <button class="entry" @click="open">
    <v-icon size="17">mdi-view-grid-outline</v-icon> 工具
  </button>
  <dialog ref="dialog" aria-label="工具工作台">
    <div v-if="phone" class="owner">
      {{ phone.name || "Android 手机" }} · {{ phone.serial }}
    </div>
    <header>
      <button
        v-for="t of ['截图', '手势', '性能', '工具栏', '输入']"
        :class="{ on: t === tab }"
        @click="tab = t"
      >
        {{ t }}
      </button>
      <button disabled class="remote" title="远程分享尚未开放">
        <v-icon size="16">mdi-cast</v-icon> 远程分享 · 筹备中
      </button>
      <button class="end" aria-label="关闭" @click="dialog.close()">✕</button>
    </header>
    <section v-if="tab === '截图'">
      <div class="row">
        <button v-if="connected" :disabled="!ready" class="on" @click="capture">
          截取全屏
        </button>
        <label
          >导入图片<input
            hidden
            type="file"
            accept="image/png,image/jpeg,image/webp"
            multiple
            @change="add"
        /></label>
        <button
          v-if="shots.length > 1"
          :class="{ on: compare }"
          @click="compare = !compare"
        >
          对比
        </button>
        <button v-if="selected" class="end" @click="clearShots">
          清空历史
        </button>
      </div>
      <div v-if="selected && !compare" class="row">
        <button
          v-for="t of ['框选', '画笔', '矩形']"
          :class="{ on: t === tool }"
          @click="tool = t"
        >
          {{ t }}
        </button>
        <button
          @click="
            marks.pop();
            draw();
          "
        >
          撤销
        </button>
        <button
          v-if="box"
          @click="
            box = null;
            draw();
          "
        >
          清除选区
        </button>
        <button v-if="selected.session" :disabled="!box" @click="region">
          局部投屏
        </button>
        <button class="end" @click="output(true)">复制</button
        ><button class="on" @click="output(false)">下载</button>
      </div>
      <p v-if="compare">
        左侧为所选截图，右侧为其余截图中最新的一张（缩放对齐）<input
          aria-label="对比分界"
          type="range"
          v-model="split"
        />
      </p>
      <div class="stage" v-show="selected">
        <canvas
          ref="canvas"
          @pointerdown="pointer"
          @pointermove="pointer"
          @pointerup="pointer"
          @pointercancel="pointer"
        />
      </div>
      <div v-if="!selected" class="empty">
        <v-icon size="42">mdi-image-multiple-outline</v-icon>
        <h3>截图时间线</h3>
        导入两张图片即可拖动对比，也可以连接手机后截图。
      </div>
      <div class="strip">
        <button
          v-for="s of shots"
          :class="{ on: selected === s }"
          @click="selected = s"
        >
          <img :src="s.url" />{{ s.time }}
        </button>
      </div>
      <p>
        仅在本页保留最近 12
        张。切换图片会清除标注，框选后复制或下载选区。局部投屏仅改变显示，录屏仍保留全屏。
      </p>
    </section>
    <section v-else-if="tab === '手势'">
      <h2>手势录制</h2>
      <p>
        只记录投屏区的单指点击、长按和滑动，最多 4000
        个触控事件。新录制覆盖上一次。断开这台手机后清空，按 Esc 停止。
      </p>
      <div class="row">
        <button
          class="on"
          :disabled="!ready || !!mode"
          @click="
            begin();
            dialog.close();
          "
        >
          开始录制
        </button>
        <button
          :disabled="!count || !!mode || !ready"
          @click="
            dialog.close();
            replay();
          "
        >
          回放一次
        </button>
        <button v-if="mode" @click="stop">停止</button>{{ count }} 个事件
      </div>
      <p v-if="!ready">请先连接手机并等待画面出现。</p>
    </section>
    <section v-else-if="tab === '性能'">
      <h2>投屏性能 · 最近 60 秒</h2>
      <p>
        {{
          ready
            ? state.width +
              " × " +
              state.height +
              " · 浏览器端实时统计，静止画面帧率会降低"
            : "连接手机后开始采样"
        }}
      </p>
      <div
        v-for="(name, i) of ['渲染 FPS', '视频 Mbps', '每秒跳过帧数']"
        class="metric"
      >
        {{ name }}　<strong>{{ stats.at(-1)?.[i] ?? "—" }}</strong>
        <svg viewBox="0 0 600 74" preserveAspectRatio="none">
          <polyline
            :points="series(i)"
            fill="none"
            stroke="#14836c"
            stroke-width="2"
          />
        </svg>
      </div>
    </section>
    <section v-else-if="tab === '输入'">
      <h2>中文输入</h2>
      <p>先点击手机的输入框，再用电脑输入。发送会覆盖手机剪贴板。</p>
      <textarea
        style="
          border: 1px solid #abc;
          border-radius: 8px;
          padding: 12px;
          width: 100%;
        "
        placeholder="输入要粘贴的文字"
        v-model="text"
        rows="5"
        maxlength="8000"
      ></textarea>
      <button :disabled="!ready || !text" class="on" @click="send">
        发送到手机
      </button>
    </section>
    <section v-else>
      <h2>投屏画质</h2>
      <p>下次连接生效，分辨率与帧率为上限。</p>
      <div class="row">
        <button
          v-for="(name, k) in {
            economy: '省流 960p · 30',
            normal: '均衡 1920p · 30',
            fluid: '流畅 1920p · 60',
          }"
          :class="{ on: quality === k }"
          @click="quality = k"
        >
          {{ name.replace("p", " px") }}
        </button>
      </div>
      <h2>投屏快捷工具</h2>
      <p>勾选要隐藏的工具，偏好保存在当前浏览器。导航、全屏和录屏始终可用。</p>
      <div class="row">
        <label
          v-for="name of [
            '截图',
            '隐私模式',
            '旋转',
            '通知栏',
            '音量 + ',
            '音量 -',
            '电源',
          ]"
          ><input v-model="hidden" type="checkbox" :value="name" /> 隐藏{{
            name
          }}</label
        >
      </div>
      <button @click="hidden = []">恢复默认</button>
    </section>
    <p v-if="notice" role="status">
      {{ notice }} <button @click="notice = ''">知道了</button>
    </p>
  </dialog>
</template>
<style scoped>
.entry,
.stop,
dialog button,
dialog label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background: #eff4f3;
  color: #23413e;
  border-radius: 9px;
  font-size: 13px;
  font-weight: 550;
  padding: 8px 12px;
  cursor: pointer;
  white-space: nowrap;
}
.stop {
  background: #ad3442;
  color: white;
}
.owner {
  margin: 0 0 10px;
  font-size: 13px;
  color: #37685d;
  overflow-wrap: anywhere;
}
dialog {
  margin: auto;
  width: min(840px, 96vw);
  max-height: 94dvh;
  overflow: auto;
  border: none;
  border-radius: 20px;
  color: #16372e;
  padding: 18px;
  box-shadow: 0 30px 100px #061e2740;
}
dialog::backdrop {
  background: #0d242a77;
}
header,
.row,
.strip {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
header {
  border-bottom: 1px solid #e7eeeb;
  padding-bottom: 14px;
}
dialog button.remote:disabled {
  opacity: 1;
  color: #677473;
  background: #f4f6f6;
  font-weight: 400;
  cursor: not-allowed;
}
.end {
  margin-left: auto;
}
section {
  padding-top: 6px;
}
h2 {
  font-size: 19px;
}
dialog button.on {
  background: #156759;
  color: white;
}
button:hover,
label:hover {
  filter: brightness(0.93);
}
button:disabled {
  opacity: 0.4;
  cursor: default;
}
.stage,
.empty {
  background: #142329;
  border-radius: 12px;
  display: grid;
  place-items: center;
  min-height: 150px;
}
.empty {
  background: #f1f7f5;
  text-align: center;
  font-size: 14px;
  padding: 40px 8px;
  gap: 10px;
}
canvas {
  max-width: 100%;
  max-height: 44dvh;
  touch-action: none;
  cursor: crosshair;
}
.strip {
  flex-wrap: nowrap;
  overflow: auto;
  margin: 10px 0;
}
.strip button {
  flex-direction: column;
  font-size: 11px;
  padding: 6px;
}
img {
  width: 68px;
  height: 50px;
  object-fit: contain;
}
p {
  font-size: 13px;
  color: #546866;
  margin: 10px 0;
  line-height: 1.8;
  white-space: normal;
}
input {
  accent-color: #156759;
}
input[type="range"] {
  width: 100%;
}
.metric {
  padding: 10px;
  background: #f4f8f6;
  margin-top: 8px;
  border-radius: 12px;
  font-size: 13px;
}
svg {
  display: block;
  width: 100%;
  height: 74px;
}
@media (max-width: 520px) {
  dialog {
    padding: 9px;
  }
  dialog button,
  .entry,
  .stop {
    padding: 6px;
  }
}
</style>
