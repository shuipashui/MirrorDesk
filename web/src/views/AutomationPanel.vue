<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import {
  actions,
  step,
  validStep,
  type Step,
  type Action,
} from "../automation";
import { useSession } from "../session";
import { useWorkbench } from "../workbench";
const { state, studio, automation, phone } = useSession();
const { enabled, bindings, scripts, warning, running } = automation;
const { group } = useWorkbench();
const emit = defineEmits(["run"]);
const mapping = ref(true),
  preview = ref(""),
  code = ref(""),
  current = ref(step()),
  editing = ref(-1);
const draft = ref<Step[]>([]),
  name = ref(""),
  selected = ref("");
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
onMounted(refresh);
onUnmounted(() => {
  version++;
  URL.revokeObjectURL(preview.value);
});
function choose(t: Action) {
  current.value = step(t);
}
function pick(e: PointerEvent) {
  const img = e.currentTarget as HTMLElement;
  if (!spatial.value) return;
  if (e.type === "pointerdown") img.setPointerCapture(e.pointerId);
  else if (!img.hasPointerCapture(e.pointerId)) return;
  const r = img.getBoundingClientRect();
  const pct = (v: number) =>
    Math.max(0, Math.min(100, Math.round(v * 1000) / 10));
  const x = pct((e.clientX - r.left) / r.width),
    y = pct((e.clientY - r.top) / r.height);
  if (e.type === "pointerdown" || !swipe.value)
    Object.assign(current.value, { x, y });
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
  if (s.type === "等待") return s.type + " " + s.ms + " ms";
  if (s.type === "点击" || s.type === "滑动")
    return (
      s.type +
      " " +
      s.x +
      "%, " +
      s.y +
      "%" +
      (s.type === "滑动" ? " → " + s.toX + "%, " + s.toY + "%" : "") +
      " · " +
      s.ms +
      " ms"
    );
  return s.type;
}
function add() {
  if (!validStep(current.value)) {
    warning.value = "坐标范围 0 至 100，时长 16 至 60000 毫秒";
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
}
function remove() {
  if (!confirm("删除脚本「" + selected.value + "」？")) return;
  scripts.value = scripts.value.filter((s) => s.name !== selected.value);
  selected.value = "";
  load();
}
function run() {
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
      <button :class="{ active: mapping }" @click="mapping = true">
        键位映射
      </button>
      <button :class="{ active: !mapping }" @click="mapping = false">
        操作脚本
      </button>
      <label v-if="mapping"
        ><input type="checkbox" v-model="enabled" />启用映射</label
      >
      <button class="right" @click="refresh">
        <v-icon size="16">mdi-refresh</v-icon> 刷新画面
      </button>
    </div>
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
          <select v-model="selected" @change="load" aria-label="选择脚本">
            <option value="">新建脚本</option>
            <option v-for="s in scripts" :key="s.name">{{ s.name }}</option>
          </select>
          <button v-if="selected" @click="remove">删除脚本</button>
        </div>
        <div class="row">
          <input
            v-if="mapping"
            class="key"
            placeholder="点击后按键"
            aria-label="绑定按键"
            readonly
            :value="code.replace(/^Key/, '')"
            @keydown="listen"
          />
          <select
            aria-label="动作"
            :value="current.type"
            @change="
              choose(($event.target as HTMLSelectElement).value as Action)
            "
          >
            <option
              v-for="a in actions"
              v-show="!mapping || a !== '等待'"
              :key="a"
            >
              {{ a }}
            </option>
          </select>
          <label v-if="spatial || current.type === '等待'"
            ><input
              type="number"
              min="16"
              max="60000"
              v-model.number="current.ms"
              aria-label="时长"
            />
            ms</label
          >
        </div>
        <p v-if="spatial">
          {{
            swipe ? "在预览图拖动，从 1 滑到 2" : "点击预览图选取位置"
          }}，坐标按手机原始画面计算。
        </p>
        <div class="row" v-if="spatial">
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
        <div class="row">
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
          <div class="steps">
            <p v-if="!draft.length">
              逐步添加点击、滑动、等待或导航动作，点击步骤可修改。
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
        <p v-if="warning" role="alert">{{ warning }}</p>
      </div>
    </div>
  </section>
</template>
<style scoped>
.automation {
  font-size: 13px;
  color: #1b4840;
}
.layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr);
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
  max-height: 190px;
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
