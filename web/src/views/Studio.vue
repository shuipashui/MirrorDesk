<script setup>
import { computed, ref, shallowRef, watch, onUnmounted, nextTick } from "vue";
import AutomationPanel from "./AutomationPanel.vue";
import SharePanel from "./SharePanel.vue";
import TransferPanel from "./TransferPanel.vue";
import { drawMark, tools } from "../annotations";
import { useWorkbench } from "../workbench";
const { group, sessions, metrics } = useWorkbench();
import { useSession } from "../session";
const { state, studio, phone, automation, sharing } = useSession();
const {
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
const text = ref("");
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
const automationPanel = ref();
function review() {
  automation.recorder.finish();
  tab.value = "自动化";
  open();
  automationPanel.value?.scrollEnd();
}
const dialog = ref(),
  tab = ref("截图"),
  canvas = ref(),
  tool = ref("框选"),
  color = ref("#ff493e"),
  weight = ref(4),
  caption = ref(""),
  zoom = ref(false),
  marks = shallowRef([]),
  undone = shallowRef([]),
  reference = ref(""),
  compare = ref(false),
  split = ref(50);
const drafts = new WeakMap();
const box = computed(
  () => marks.value.findLast((m) => m.type === "框选")?.rect,
);
function commit(mark) {
  marks.value = [...marks.value, mark];
  undone.value = [];
  draw();
}
function history(redo = false) {
  const [from, to] = redo ? [undone, marks] : [marks, undone];
  if (!from.value.length || compare.value || drag) return;
  to.value = [...to.value, from.value.at(-1)];
  from.value = from.value.slice(0, -1);
  draw();
}
function shortcut(e) {
  if (
    tab.value !== "截图" ||
    !selected.value ||
    !(e.ctrlKey || e.metaKey) ||
    e.target.matches("input,textarea,select")
  )
    return;
  const k = e.key.toLowerCase();
  if (!["s", "z", "y", "c"].includes(k)) return;
  e.preventDefault();
  if (k === "s" || k === "c") output(k === "c");
  else history(k === "y" || e.shiftKey);
}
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
    if (dt < 300) return;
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
watch(notice, (msg, _, cleanup) => {
  if (!msg) return;
  const timeout = setTimeout(() => {
    notice.value = "";
  }, 4600);
  cleanup(() => clearTimeout(timeout));
});
function open() {
  automation.recorder.finish();
  if (tab.value === "自动化") automationPanel.value?.refresh();
  sample();
  dialog.value.showModal();
  load();
}
async function edit() {
  tab.value = "截图";
  open();
  await capture();
}
function showSharing() {
  tab.value = "远程分享";
  open();
}
defineExpose({ open, edit, review, showSharing });
const cancel = (e) => {
  if (e.key === "Escape" && automation.recorder.recording.value) {
    e.preventDefault();
    e.stopImmediatePropagation();
    review();
    return;
  }
  if (e.key === "Escape" && automation.running.value) {
    e.preventDefault();
    e.stopImmediatePropagation();
    automation.stop();
  }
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
  sharing.stop();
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
const capturing = ref(false);
async function captureAll() {
  capturing.value = true;
  const owner = state.scrcpy;
  const devices = [...sessions.value].sort(
    (a, b) => Number(a.state === state) - Number(b.state === state),
  );
  try {
    const result = await Promise.allSettled(
      devices.map(async (s) => ({ s, blob: await s.state.decoder.snapshot() })),
    );
    let saved = 0;
    for (const item of result) {
      if (!owner || owner !== state.scrcpy) return;
      if (item.status !== "fulfilled" || !item.value.blob) continue;
      const { s, blob } = item.value;
      await saveShot(
        blob,
        s.state === state,
        false,
        s.phone.name || s.phone.serial,
      );
      saved++;
    }
    notice.value = "已截取 " + saved + " / " + devices.length + " 台手机";
  } catch {
    notice.value = "部分画面未就绪，请稍后再试";
  } finally {
    capturing.value = false;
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
watch(selected, (current, previous) => {
  if (previous) drafts.set(previous, [marks.value, undone.value]);
  [marks.value, undone.value] = drafts.get(current) ?? [[], []];
  compare.value = false;
  zoom.value = false;
  reference.value = shots.value.find((s) => s !== current)?.url || "";
});
watch([selected, tab, reference], load);
async function load() {
  const id = ++version;
  image = other = drag = null;
  await nextTick();
  if (!canvas.value || !selected.value || tab.value !== "截图") return;
  const a = new Image(),
    b = new Image();
  a.src = selected.value.url;
  const second = shots.value.find((s) => s.url === reference.value);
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
  for (const m of marks.value) if (m.type !== "框选") drawMark(g, m);
  if (drag && drag.type !== "框选") drawMark(g, drag);
  const selection = drag?.type === "框选" ? drag.rect : box.value;
  if (selection && !clean) {
    const [x, y, b, d] = selection;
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
    if (drag || e.button !== 0) return;
    const type = tool.value;
    if (type === "文字" && !caption.value.trim()) {
      notice.value = "请先输入文字，再点击图片放置";
      return;
    }
    c.setPointerCapture(e.pointerId);
    drag = {
      type,
      id: e.pointerId,
      color: color.value,
      width: Math.max(1.5, (Math.max(c.width, c.height) / 1300) * weight.value),
      path: [[x, y]],
      rect: [x, y, 0, 0],
      label:
        type === "序号"
          ? 1 + marks.value.filter((m) => m.type === "序号").length
          : caption.value.trim(),
    };
  }
  if (!drag || e.pointerId !== drag.id) return;
  if (e.type === "pointercancel" || e.type === "lostpointercapture") {
    drag = null;
    draw();
    return;
  }
  const [a, b] = drag.path[0];
  const w = Math.abs(x - a),
    h = Math.abs(y - b);
  drag.rect = [Math.min(a, x), Math.min(b, y), w, h];
  if (drag.type === "画笔") drag.path.push([x, y]);
  else drag.path[1] = [x, y];
  if (e.type === "pointerup") {
    const mark = drag;
    drag = null;
    if (
      ["文字", "序号"].includes(mark.type) ||
      (["箭头", "画笔"].includes(mark.type)
        ? w + h > 2 || mark.path.length > 4
        : w > 3 && h > 3)
    ) {
      commit(mark);
      return;
    }
  }
  draw();
}
function region() {
  if (
    !image ||
    !box.value ||
    selected.value?.session !== state.scrcpy ||
    state.width !== image.width ||
    state.height !== image.height
  ) {
    notice.value = "请用当前方向的完整投屏截图重新框选";
    return;
  }
  group.stop("切换局部投屏，群控已停止");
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
  if (!image || drag || compare.value) return;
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
  if (!blob) {
    notice.value = "导出失败，请缩小图片后重试";
    return;
  }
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
  <span
    v-if="connected && metrics === 'yes' && stats.length"
    class="live"
    title="浏览器渲染帧率与视频码率"
  >
    {{ stats.at(-1)[0] }} FPS · {{ stats.at(-1)[1] }} Mb/s
  </span>
  <button
    v-if="
      automation.running.value && automation.progress.value.startsWith('脚本 ')
    "
    class="stop"
    @click="automation.stop()"
  >
    ■ 停止 {{ automation.progress.value }}
  </button>
  <button v-if="mode" class="stop" @click="stop">
    ■ {{ mode === "play" ? "停止回放" : "停止录制" }}
  </button>
  <button v-if="cropped" class="entry" @click="restore">还原</button>
  <button class="entry" @click="open">
    <v-icon size="17">mdi-view-grid-outline</v-icon> 工具
  </button>
  <dialog @keydown="shortcut" ref="dialog" aria-label="工具工作台">
    <div v-if="phone" class="owner">
      {{ phone.name || "Android 手机" }} · {{ phone.serial }}
    </div>
    <header>
      <button
        v-for="t of connected
          ? ['截图', '手势', '自动化', '文件', '性能', '输入']
          : ['截图', '手势', '性能', '输入']"
        :class="{ on: t === tab }"
        @click="tab = t"
      >
        {{ t }}
      </button>
      <button
        class="remote"
        :class="{ on: tab === '远程分享' }"
        :disabled="!connected"
        title="连接手机后分享"
        @click="tab = '远程分享'"
      >
        <v-icon size="16">mdi-cast</v-icon> 远程分享
      </button>
      <button v-if="notice" class="feedback" role="status" @click="notice = ''">
        {{ notice }} ×
      </button>
      <button class="end" aria-label="关闭" @click="dialog.close()">✕</button>
    </header>
    <section v-if="tab === '截图'">
      <div class="row">
        <button v-if="connected" :disabled="!ready" class="on" @click="capture">
          截取全屏
        </button>
        <button
          v-if="connected && sessions.length > 1"
          :disabled="capturing || !ready"
          @click="captureAll"
        >
          <v-icon size="16">mdi-camera-burst</v-icon>多机截图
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
      <div class="row editbar" v-if="selected && !compare">
        <button
          title="撤销 Ctrl+Z"
          aria-label="撤销"
          :disabled="!marks.length"
          @click="history()"
        >
          <v-icon size="17">mdi-undo</v-icon>
        </button>
        <button
          title="重做 Ctrl+Y"
          aria-label="重做"
          :disabled="!undone.length"
          @click="history(true)"
        >
          <v-icon size="17">mdi-redo</v-icon>
        </button>
        <button @click="zoom = !zoom">
          {{ zoom ? "适应窗口" : "原始大小" }}
        </button>
        <template v-if="tool !== '框选'">
          <input
            v-if="tool !== '马赛克'"
            type="color"
            v-model="color"
            title="标注颜色"
            aria-label="标注颜色"
          />
          <select v-if="tool !== '遮盖'" v-model="weight" aria-label="标注粗细">
            <option
              v-for="(label, i) in ['细', '中', '粗', '特粗']"
              :value="[2, 4, 7, 11][i]"
            >
              {{ label }}
            </option>
          </select>
          <input
            v-if="tool === '文字'"
            v-model="caption"
            placeholder="输入文字后点图放置"
            maxlength="100"
            aria-label="标注文字"
          />
        </template>
        <button v-if="box" @click="commit({ type: '框选', rect: null })">
          清除选区
        </button>
        <button v-if="selected.session" :disabled="!box" @click="region">
          局部投屏
        </button>
        <button class="end" @click="output(true)" title="复制 Ctrl+C">
          复制
        </button>
        <button class="on" @click="output(false)" title="下载 Ctrl+S">
          <v-icon size="15">mdi-download</v-icon>下载
        </button>
      </div>
      <div class="row" v-if="compare">
        <span>左侧为当前原图，右侧对比</span>
        <select class="refpicker" v-model="reference" aria-label="选择对比图片">
          <option
            v-for="(s, i) in shots.filter((s) => s !== selected)"
            :value="s.url"
          >
            {{ i + 1 }} · {{ s.source }} {{ s.time }}
          </option>
        </select>
        <input aria-label="对比分界" type="range" v-model="split" />
      </div>
      <div v-show="selected" class="workspace">
        <div class="palette" v-if="!compare">
          <button
            v-for="(icon, t) of tools"
            :key="t"
            :class="{ on: t === tool }"
            @click="tool = t"
            :title="t"
          >
            <v-icon size="18">{{ icon }}</v-icon
            >{{ t }}
          </button>
        </div>
        <div class="stage" :class="{ zoom: zoom && !compare }">
          <canvas
            ref="canvas"
            @pointerdown="pointer"
            @pointermove="pointer"
            @pointerup="pointer"
            @pointercancel="pointer"
            @lostpointercapture="pointer"
          />
        </div>
      </div>
      <div class="status" v-if="selected">
        <span v-if="box && !compare"
          >选区 {{ box[2] }} × {{ box[3] }} px · 复制与下载仅导出选区</span
        >
        <span v-else-if="compare">拖动滑块对比原图</span>
        <span v-else>{{
          tool === "框选"
            ? "拖动框选裁剪范围"
            : tool === "马赛克"
              ? "拖动添加马赛克，敏感信息建议用遮盖"
              : tool === "序号"
                ? "点击添加连续编号"
                : tool === "文字"
                  ? "输入文字后点击放置"
                  : "拖动画面添加标注"
        }}</span>
        <span>{{ shots.length }} / 12</span>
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
          <img :src="s.url" /><span
            v-if="s.source"
            class="source"
            :title="s.source"
            >{{ s.source }}</span
          >{{ s.time }}
        </button>
      </div>
    </section>
    <AutomationPanel
      ref="automationPanel"
      v-else-if="tab === '自动化'"
      @run="dialog.close()"
    />
    <SharePanel
      v-else-if="tab === '远程分享'"
      :state="state"
      :sharing="sharing"
      :busy="
        !!mode ||
        automation.running.value ||
        automation.recorder.recording.value
      "
      @start="group.stop('开始分享时已停止群控')"
    />
    <TransferPanel v-else-if="tab === '文件'" />
    <section v-else-if="tab === '手势'">
      <h2>手势录制</h2>
      <div v-if="connected" class="row">
        <button @click="tab = '自动化'">前往操作脚本 →</button>
        需要等待、返回、回桌面或编辑步骤时，使用操作脚本。
      </div>
      <p>
        只记录投屏区的单指点击、长按和滑动，最多 4000
        个触控事件。新录制覆盖上一次。断开这台手机后清空，按 Esc 停止。
      </p>
      <div class="row">
        <button
          class="on"
          :disabled="
            !ready ||
            !!mode ||
            automation.running.value ||
            sharing.phase.value !== 'idle'
          "
          @click="
            begin();
            dialog.close();
          "
        >
          开始录制
        </button>
        <button
          :disabled="
            !count ||
            !!mode ||
            !ready ||
            automation.running.value ||
            sharing.phase.value !== 'idle'
          "
          @click="
            dialog.close();
            group.stop('回放期间已停止群控');
            replay();
          "
        >
          回放一次
        </button>
        <button
          v-if="automation.running.value"
          class="stop"
          @click="automation.stop()"
        >
          ■ 停止 {{ automation.progress.value }}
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
.live {
  white-space: nowrap;
  font-size: 11px;
  color: #337563;
  font-variant-numeric: tabular-nums;
  padding: 0 4px;
}
.owner {
  margin: 0 0 10px;
  font-size: 13px;
  color: #37685d;
  overflow-wrap: anywhere;
}
dialog {
  margin: auto;
  width: min(1040px, 96vw);
  max-height: 94dvh;
  overflow: auto;
  border: none;
  border-radius: 20px;
  color: #16372e;
  padding: 14px 18px;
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
  padding-bottom: 9px;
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
  max-height: 100%;
  object-fit: contain;
  flex: none;
  touch-action: none;
  cursor: crosshair;
}
.strip {
  flex-wrap: nowrap;
  overflow: auto;
  margin: 10px 0;
}
.strip button {
  flex: none;
  flex-direction: column;
  font-size: 11px;
  padding: 6px;
}
img {
  width: 78px;
  height: 42px;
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
.workspace {
  display: flex;
  gap: 10px;
  align-items: stretch;
  min-width: 0;
}
.stage {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: safe center;
  justify-content: safe center;
  overflow: auto;
  height: clamp(308px, calc(94dvh - 342px), 78dvh);
  background: #172a2b;
}
.stage.zoom canvas {
  max-width: none;
  max-height: none;
  flex: none;
}
.palette {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 2px;
  background: #f0f6f4;
  border-radius: 12px;
  padding: 4px;
}
.palette button {
  font-size: 11px;
  flex-direction: column;
  justify-content: center;
  padding: 3px 8px;
  gap: 1px;
}
.editbar button {
  padding: 6px 10px;
}
select,
.editbar input {
  background: #f0f6f4;
  font-size: 13px;
  border: 1px solid #dbe8e4;
  padding: 5px 8px;
  border-radius: 8px;
  appearance: auto;
  min-width: 0;
  max-width: 100%;
}
input[type="color"] {
  padding: 1px;
  width: 32px;
  height: 30px;
}
.status {
  font-size: 12px;
  display: flex;
  justify-content: space-between;
  padding: 7px 1px;
  color: #56726d;
}
.source {
  overflow: hidden;
  max-width: 90px;
  text-overflow: ellipsis;
}
.strip {
  margin: 0;
}
.strip button {
  gap: 2px;
}
dialog .feedback {
  background: #e5f7ed;
  color: #145b4d;
  white-space: normal;
}
@media (max-width: 650px) {
  .workspace {
    flex-direction: column;
    gap: 6px;
  }
  .palette {
    flex-direction: row;
    overflow: auto;
    justify-content: safe center;
  }
  .stage {
    flex: auto;
    height: 43dvh;
  }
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
