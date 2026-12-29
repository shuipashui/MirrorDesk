<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch, nextTick } from "vue";
import {
  actions,
  direction,
  titleOf,
  step,
  validStep,
  type Step,
  type Action,
} from "../automation";
import { useSession } from "../session";
import { useWorkbench } from "../workbench";
const { state, studio, automation, phone, sharing } = useSession();
const { enabled, bindings, scripts, warning, running } = automation;
const { group, sessions } = useWorkbench();
const emit = defineEmits(["run"]);
const mapping = ref(false),
  preview = ref(""),
  code = ref(""),
  current = ref(step()),
  editing = ref(-1);
const { draft, scriptName: name, scriptId: selected, recorder } = automation;
const steps = ref<HTMLElement>();
const icons = [
  "gesture-tap",
  "gesture-swipe",
  "timer-outline",
  "arrow-left",
  "home-outline",
  "view-grid-outline",
];
function setMode(keys: boolean) {
  if (mapping.value === keys) return;
  mapping.value = keys;
  current.value = step();
  editing.value = -1;
  warning.value = "";
}
function record() {
  if (sharing.phase.value !== "idle") {
    warning.value = "请先停止远程分享";
    return;
  }
  if (running.value || studio.mode.value) {
    warning.value = "请先停止手势录制或回放";
    return;
  }
  if (sessions.value.some((s) => s.automation.recorder.recording.value)) {
    warning.value = "请先完成另一台手机的录制";
    return;
  }
  if (!recorder.begin()) return;
  group.stop("录制操作时已停止群控");
  editing.value = -1;
  choose("点击");
  emit("run");
}
function scrollEnd() {
  nextTick(() => {
    if (steps.value) steps.value.scrollTop = steps.value.scrollHeight;
  });
}
watch(() => draft.value.length, scrollEnd);
function quick(t: Action) {
  choose(t);
  if (!mapping.value && editing.value < 0 && !spatial.value && t !== "等待")
    add();
}
function changeDraft(e: Event) {
  const picker = e.target as HTMLSelectElement;
  const saved = scripts.value.find((s) => s.name === selected.value);
  if (
    draft.value.length &&
    (saved?.name !== name.value.trim() ||
      JSON.stringify(saved?.steps) !== JSON.stringify(draft.value)) &&
    !confirm("当前步骤还没保存，切换脚本会丢失修改。继续切换？")
  ) {
    picker.value = selected.value;
    return;
  }
  selected.value = picker.value;
  load();
}
function resetDraft() {
  if (draft.value.length && !confirm("清空当前步骤？已保存的脚本会保留。"))
    return;
  selected.value = "";
  load();
}
function preset(axis: "x" | "y", forward: boolean) {
  current.value = {
    ...step("滑动"),
    ms: current.value.ms,
    ...(axis === "x"
      ? { x: forward ? 25 : 75, toX: forward ? 75 : 25, y: 50, toY: 50 }
      : { y: forward ? 25 : 75, toY: forward ? 75 : 25 }),
  };
}
const waitSeconds = computed({
  get: () => current.value.ms / 1000,
  set: (v: number) => (current.value.ms = Math.round(v * 1000)),
});
const spatial = computed(() => ["点击", "滑动"].includes(current.value.type));
const swipe = computed(() => current.value.type === "滑动");
let version = 0;
async function refresh() {
  const token = ++version;
  try {
    const blob = await state.decoder?.snapshot();
    if (token !== version) return;
    if (!blob) throw Error();
    URL.revokeObjectURL(preview.value);
    preview.value = URL.createObjectURL(blob);
  } catch {
    warning.value = "请等待画面就绪后再刷新";
  }
}
defineExpose({ refresh, scrollEnd });
onMounted(refresh);
onUnmounted(() => {
  version++;
  URL.revokeObjectURL(preview.value);
});
function choose(t: Action) {
  warning.value = "";
  current.value = step(t);
}
let origin: { x: number; y: number; type: Action };
function pick(e: PointerEvent) {
  const img = e.currentTarget as HTMLElement;
  if (
    !e.isPrimary ||
    !spatial.value ||
    (e.type === "pointerdown" && e.button !== 0)
  )
    return;
  if (e.type === "pointerdown") img.setPointerCapture(e.pointerId);
  else if (!img.hasPointerCapture(e.pointerId)) return;
  const r = img.getBoundingClientRect();
  const pct = (v: number) =>
    Math.max(0, Math.min(100, Math.round(v * 1000) / 10));
  const x = pct((e.clientX - r.left) / r.width),
    y = pct((e.clientY - r.top) / r.height);
  if (e.type === "pointerdown") {
    origin = { x: e.clientX, y: e.clientY, type: current.value.type };
    Object.assign(current.value, { x, y });
  } else if (
    origin?.type === "点击" &&
    !swipe.value &&
    Math.hypot(e.clientX - origin.x, e.clientY - origin.y) > 5
  ) {
    current.value.type = "滑动";
    current.value.ms = 300;
  }
  if (swipe.value) Object.assign(current.value, { toX: x, toY: y });
}
function listen(e: KeyboardEvent) {
  if (e.key === "Tab" || e.key === "Escape") return;
  e.preventDefault();
  if (
    !e.ctrlKey &&
    !e.altKey &&
    !e.metaKey &&
    /^(Key[A-Z]|Digit\d|Arrow(Up|Down|Left|Right)|Space|Numpad\d)$/.test(e.code)
  ) {
    code.value = e.code;
    warning.value = "";
  } else warning.value = "请按字母、数字、空格或方向键";
}
function summary(s: Step) {
  if (s.type === "等待") return "等待 " + s.ms / 1000 + " 秒";
  if (s.type === "滑动") return direction(s) + "滑动 · " + s.ms + " ms";
  if (s.type === "点击")
    return (
      (s.ms >= 500 ? "长按" : "点击") +
      " (" +
      s.x +
      "%, " +
      s.y +
      "%) · " +
      s.ms +
      " ms"
    );
  return titleOf(s.type);
}
function add() {
  if (
    swipe.value &&
    current.value.x === current.value.toX &&
    current.value.y === current.value.toY
  ) {
    warning.value = "请在预览图上按住拖动，或者选择滑动方向";
    return;
  }
  if (!validStep(current.value)) {
    warning.value =
      current.value.type === "等待"
        ? "等待时间应在 0.016 到 60 秒之间"
        : "坐标范围 0 至 100，时长 16 至 60000 毫秒";
    return;
  }
  const copy = { ...current.value };
  if (mapping.value) {
    if (!code.value) return;
    bindings.value = [
      ...bindings.value.filter((k) => k.code !== code.value),
      { code: code.value, step: copy },
    ];
    enabled.value = true;
    code.value = "";
  } else {
    if (editing.value < 0) draft.value.push(copy);
    else draft.value.splice(editing.value, 1, copy);
    editing.value = -1;
  }
  warning.value = "";
}
function move(i: number, delta: number) {
  draft.value.splice(i + delta, 0, ...draft.value.splice(i, 1));
  editing.value = -1;
}
function load() {
  choose("点击");
  const script = scripts.value.find((s) => s.name === selected.value);
  draft.value = script?.steps.map((s) => ({ ...s })) || [];
  name.value = selected.value;
  editing.value = -1;
}
function save() {
  const title = name.value.trim();
  if (!title || !draft.value.length) return;
  if (
    scripts.value.some((s) => s.name === title) &&
    !confirm("覆盖脚本「" + title + "」？")
  )
    return;
  scripts.value = [
    ...scripts.value.filter((s) => s.name !== title),
    { name: title, steps: draft.value.map((s) => ({ ...s })) },
  ];
  selected.value = title;
  studio.notice.value = "已保存脚本「" + title + "」";
}
function remove() {
  if (!confirm("删除脚本「" + selected.value + "」？")) return;
  scripts.value = scripts.value.filter((s) => s.name !== selected.value);
  selected.value = "";
  load();
}
function run() {
  if (sharing.phase.value !== "idle") {
    warning.value = "请先停止远程分享";
    return;
  }
  if (!state.running || state.region || studio.mode.value || running.value) {
    warning.value = "请还原完整投屏并停止其他录制或回放";
    return;
  }
  if (
    !confirm(
      "仅在 " +
        (phone.name || phone.serial) +
        " 执行 " +
        draft.value.length +
        " 步。请先核对手机界面，按 Esc 停止。",
    )
  )
    return;
  group.stop("执行脚本时群控已停止");
  emit("run");
  void automation.run(draft.value.map((s) => ({ ...s })));
}
</script>
<template>
  <section class="automation">
    <div class="row">
      <button :class="{ active: !mapping }" @click="setMode(false)">
        操作脚本
      </button>
      <button :class="{ active: mapping }" @click="setMode(true)">
        键位映射
      </button>
      <label v-if="mapping"
        ><input type="checkbox" v-model="enabled" />启用映射</label
      >
      <button class="right" @click="refresh">
        <v-icon size="16">mdi-refresh</v-icon> 刷新画面
      </button>
    </div>
    <div class="record" v-if="!mapping">
      <button class="active" :disabled="running" @click="record">
        <v-icon size="17">mdi-record-circle-outline</v-icon>
        {{ draft.length ? "继续录制" : "录制操作" }}
      </button>
      <div>
        录制时直接操作手机画面。按住拖动即可录下滑动，返回、回桌面和最近任务用上方按钮。<br />
        <span
          >两次操作之间停顿 0.3 秒以上，自动添加等待。按 Esc
          完成，步骤可编辑。</span
        >
      </div>
    </div>
    <p v-if="warning" role="alert">{{ warning }}</p>
    <div class="layout">
      <div class="stage">
        <div
          class="picture"
          v-if="preview"
          @pointerdown.prevent="pick"
          @pointermove="pick"
          @pointerup="pick"
        >
          <img :src="preview" draggable="false" alt="手机画面预览" />
          <svg v-if="spatial" viewBox="0 0 100 100" preserveAspectRatio="none">
            <line
              v-if="swipe"
              :x1="current.x"
              :y1="current.y"
              :x2="current.toX"
              :y2="current.toY"
              vector-effect="non-scaling-stroke"
              stroke-width="3"
              stroke="#5af5c8"
            />
          </svg>
          <b
            v-if="spatial"
            :style="{ left: current.x + '%', top: current.y + '%' }"
            >1</b
          >
          <b
            v-if="swipe"
            :style="{ left: current.toX + '%', top: current.toY + '%' }"
            >2</b
          >
        </div>
        <span v-else>等待画面</span>
      </div>
      <div class="controls">
        <div v-if="!mapping" class="row">
          <select :value="selected" @change="changeDraft" aria-label="选择脚本">
            <option value="">新建脚本</option>
            <option v-for="s in scripts" :key="s.name">{{ s.name }}</option>
          </select>
          <button v-if="selected" @click="remove">删除脚本</button>
          <button v-if="draft.length" @click="resetDraft">新建</button>
        </div>
        <div class="row" v-if="mapping">
          <input
            class="key"
            placeholder="点击后按键"
            aria-label="绑定按键"
            readonly
            :value="code.replace(/^Key/, '')"
            @keydown="listen"
          />
          选择下方动作，再保存映射
        </div>
        <div class="choices" role="group" aria-label="动作">
          <button
            v-for="(a, i) in actions"
            :key="a"
            v-show="!mapping || a !== '等待'"
            :class="{ chosen: current.type === a }"
            :aria-pressed="current.type === a"
            @click="quick(a)"
          >
            <v-icon size="17">{{ "mdi-" + icons[i] }}</v-icon
            >{{ titleOf(a) }}
          </button>
        </div>
        <template v-if="spatial">
          <p>
            {{
              swipe
                ? "在预览图按住鼠标，从 1 拖到 2，或选一个方向。"
                : "在预览图单击选点，按住拖动可切换为滑动。"
            }}预览不会操作手机。
          </p>
          <div class="row" v-if="swipe">
            <button @click="preset('y', false)">↑ 上滑</button>
            <button @click="preset('y', true)">↓ 下滑</button>
            <button @click="preset('x', false)">← 左滑</button>
            <button @click="preset('x', true)">→ 右滑</button>
          </div>
        </template>
        <div v-if="current.type === '等待'" class="row wait">
          <label
            >等待
            <input
              type="number"
              min="0.016"
              max="60"
              step="0.1"
              v-model.number="waitSeconds"
              aria-label="等待秒数"
            />
            秒</label
          >
          <button v-for="v in [0.5, 1, 2, 5]" :key="v" @click="waitSeconds = v">
            {{ v }} 秒
          </button>
        </div>
        <p v-else-if="!mapping && !spatial && editing < 0">
          点击导航动作会直接添加一步，运行脚本时才会操作手机。
        </p>
        <details v-if="spatial">
          <summary>微调坐标（%）</summary>
          <div class="row">
            <label
              >X
              <input
                type="number"
                v-model.number="current.x"
                min="0"
                max="100"
              />%</label
            >
            <label
              >Y
              <input
                type="number"
                v-model.number="current.y"
                min="0"
                max="100"
              />%</label
            >
            <template v-if="swipe">
              <label
                >→ X
                <input
                  type="number"
                  v-model.number="current.toX"
                  min="0"
                  max="100"
                />%</label
              >
              <label
                >Y
                <input
                  type="number"
                  v-model.number="current.toY"
                  min="0"
                  max="100"
                />%</label
              >
            </template>
          </div>
        </details>
        <div
          class="row"
          v-if="mapping || spatial || current.type === '等待' || editing >= 0"
        >
          <label v-if="spatial"
            >{{ swipe ? "滑动" : "按住" }}时长<input
              type="number"
              min="16"
              max="60000"
              v-model.number="current.ms"
              aria-label="时长"
            />毫秒</label
          >
          <button
            class="active"
            :disabled="mapping && (!code || current.type === '等待')"
            @click="add"
          >
            {{ mapping ? "保存映射" : editing >= 0 ? "更新步骤" : "添加步骤" }}
          </button>
          <button v-if="!mapping && editing >= 0" @click="editing = -1">
            取消编辑
          </button>
        </div>
        <template v-if="mapping">
          <p>
            点击投屏后按键生效。映射仅用于本机完整画面，群控时暂停。重新连接需再次启用。
          </p>
          <div class="item" v-for="(b, i) in bindings" :key="b.code">
            <button
              @click="
                code = b.code;
                current = { ...b.step };
              "
            >
              {{ b.code.replace(/^Key/, "") }} · {{ summary(b.step) }}
            </button>
            <button class="right" @click="bindings.splice(i, 1)">移除</button>
          </div>
        </template>
        <template v-else>
          <strong>步骤 · {{ draft.length }}</strong>
          <span class="hint" v-if="draft.length"
            >点击步骤可修改，↑ ↓ 调整顺序</span
          >
          <div class="steps" ref="steps">
            <p v-if="!draft.length">
              点「录制操作」开始，或手动添加步骤。返回、回桌面和最近任务点一下即可添加。
            </p>
            <div class="item" v-for="(s, i) in draft" :key="i">
              <button
                :class="{ active: editing === i }"
                @click="
                  editing = i;
                  current = { ...s };
                "
              >
                {{ i + 1 }}. {{ summary(s) }}
              </button>
              <button
                title="上移"
                class="right"
                :disabled="!i"
                @click="move(i, -1)"
              >
                ↑
              </button>
              <button
                title="下移"
                :disabled="i === draft.length - 1"
                @click="move(i, 1)"
              >
                ↓
              </button>
              <button
                title="删除步骤"
                @click="
                  draft.splice(i, 1);
                  editing = -1;
                "
              >
                ×
              </button>
            </div>
          </div>
          <div class="row">
            <input v-model="name" placeholder="脚本名称" maxlength="32" />
            <button :disabled="!draft.length || !name.trim()" @click="save">
              保存脚本
            </button>
            <button
              class="active"
              :disabled="!draft.length || running"
              @click="run"
            >
              运行一次
            </button>
          </div>
        </template>
        <p v-if="!phone.raw.serialNumber">
          设备没有 USB 序列号，设置仅本次有效。
        </p>
      </div>
    </div>
  </section>
</template>
<style scoped>
.automation {
  font-size: 13px;
  color: #1b4840;
}
.record {
  background: #eaf6f1;
  padding: 12px 14px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  line-height: 1.65;
  margin-bottom: 14px;
}
.record button {
  padding: 10px 14px;
}
.record span {
  color: #50756c;
}
.hint {
  margin-left: 10px;
  font-size: 12px;
  color: #57756e;
}
.controls {
  min-width: 0;
}
.choices {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}
.choices button {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 6px;
  padding: 9px 3px;
}
.choices .chosen {
  background: #ddf2e9;
  box-shadow: inset 0 0 0 1px #3e977c;
  color: #145749;
  font-weight: 600;
}
.wait {
  margin-top: 14px;
}
details {
  margin-bottom: 12px;
}
summary {
  cursor: pointer;
  margin-bottom: 8px;
  color: #466961;
}
.layout {
  display: grid;
  grid-template-columns: minmax(0, 0.88fr) minmax(0, 1.2fr);
  gap: 16px;
}
.stage {
  background: #15282a;
  border-radius: 12px;
  display: flex;
  justify-content: center;
  align-items: center;
  color: white;
  min-height: 300px;
  overflow: hidden;
}
.picture {
  position: relative;
  max-width: 100%;
  touch-action: none;
  cursor: crosshair;
}
img {
  display: block;
  max-height: 54dvh;
  max-width: 100%;
  pointer-events: none;
}
svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
b {
  position: absolute;
  transform: translate(-50%, -50%);
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border: 2px solid white;
  border-radius: 50%;
  background: #147860;
  pointer-events: none;
}
.row,
.item,
label {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.row {
  margin: 0 0 12px;
}
.item {
  flex-wrap: nowrap;
  margin-bottom: 4px;
}
button,
select,
input:not([type="checkbox"]) {
  padding: 7px 9px;
  border-radius: 8px;
  font-size: 13px;
  background: #eef5f2;
  color: #184c42;
}
select,
input:not([type="checkbox"]) {
  border: 1px solid #cfddd8;
  background: white;
  appearance: auto;
  max-width: 155px;
  min-width: 0;
}
input[type="number"] {
  width: 69px;
}
input.key {
  width: 115px;
}
input {
  accent-color: #156759;
}
button:hover {
  background: #daeae5;
}
button.active {
  background: #146e5b;
  color: white;
}
button:disabled {
  opacity: 0.42;
}
.right {
  margin-left: auto;
}
.steps {
  max-height: 150px;
  overflow: auto;
  margin: 8px 0;
}
p {
  margin: 8px 0 14px;
  color: #5e7671;
  line-height: 1.65;
}
p[role="alert"] {
  color: #9a3b22;
}
@media (max-width: 740px) {
  .record {
    background: #eaf6f1;
    padding: 12px 14px;
    border-radius: 12px;
    display: flex;
    align-items: center;
    gap: 14px;
    flex-wrap: wrap;
    line-height: 1.65;
    margin-bottom: 14px;
  }
  .record button {
    padding: 10px 14px;
  }
  .record span {
    color: #50756c;
  }
  .hint {
    margin-left: 10px;
    font-size: 12px;
    color: #57756e;
  }
  .controls {
    min-width: 0;
  }
  .choices {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 6px;
  }
  .choices button {
    display: flex;
    justify-content: center;
    align-items: center;
    gap: 6px;
    padding: 9px 3px;
  }
  .choices .chosen {
    background: #ddf2e9;
    box-shadow: inset 0 0 0 1px #3e977c;
    color: #145749;
    font-weight: 600;
  }
  .wait {
    margin-top: 14px;
  }
  details {
    margin-bottom: 12px;
  }
  summary {
    cursor: pointer;
    margin-bottom: 8px;
    color: #466961;
  }
  .layout {
    grid-template-columns: 1fr;
  }
  .stage {
    min-height: 130px;
  }
  img {
    max-height: 32dvh;
  }
}
</style>
