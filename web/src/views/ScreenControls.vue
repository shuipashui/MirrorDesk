<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useWorkbench } from "../workbench";
const { sessions, group } = useWorkbench();
const { active, message } = group;
const config = ref<HTMLDialogElement>(),
  lead = ref(0),
  followers = ref<number[]>([]),
  error = ref("");
const emit = defineEmits(["grid", "filter"]);
type Preset = { name: string; ids: string[] };
const presets = ref<Preset[]>([]),
  preset = ref(""),
  name = ref("");
const key = "md:device-groups";
try {
  const stored = JSON.parse(localStorage.getItem(key) || "[]");
  if (Array.isArray(stored))
    presets.value = stored.filter(
      (p) =>
        typeof p?.name === "string" &&
        Array.isArray(p.ids) &&
        p.ids.length > 1 &&
        p.ids.every((id) => typeof id === "string"),
    );
} catch {}
const members = computed(() =>
  [
    sessions.value.find((s) => s.id === lead.value),
    ...targets.value.filter((s) => followers.value.includes(s.id)),
  ].filter(Boolean),
);
function save(next: Preset[]) {
  try {
    localStorage.setItem(key, JSON.stringify(next));
    presets.value = next;
    error.value = "";
    return true;
  } catch {
    error.value = "浏览器未允许保存分组";
    return false;
  }
}
function saveGroup() {
  const title = name.value.trim();
  const ids = members.value.map((s) => s.phone.raw.serialNumber);
  if (
    !title ||
    ids.length < 2 ||
    ids.some((id) => !id) ||
    new Set(ids).size !== ids.length
  ) {
    error.value = "请填写组名并选择至少两台有独立序列号的手机";
    return;
  }
  if (
    presets.value.some((p) => p.name === title) &&
    !confirm("更新分组「" + title + "」的主控和成员？")
  )
    return;
  if (
    save([
      ...presets.value.filter((p) => p.name !== title),
      { name: title, ids },
    ])
  )
    preset.value = title;
}
function removeGroup() {
  if (
    confirm("删除分组「" + preset.value + "」？") &&
    save(presets.value.filter((p) => p.name !== preset.value))
  )
    preset.value = name.value = "";
}
function applyPreset() {
  const item = presets.value.find((p) => p.name === preset.value);
  name.value = preset.value;
  error.value = "";
  if (!item) return;
  const selected = item.ids.map((id) =>
    sessions.value.filter((s) => s.phone.raw.serialNumber === id),
  );
  if (selected.some((matches) => matches.length !== 1)) {
    followers.value = [];
    error.value = "分组有手机未连接或无法唯一识别，请检查设备后重新选择。";
    return;
  }
  lead.value = selected[0][0].id;
  followers.value = selected.slice(1).map((matches) => matches[0].id);
}
function onlyMembers() {
  emit(
    "filter",
    members.value.map((s) => s.id),
  );
  config.value.close();
}
const targets = computed(() =>
  sessions.value.filter((s) => s.id !== lead.value),
);
watch(sessions, () => {
  if (config.value?.open) config.value.close();
});
function configure() {
  lead.value = sessions.value[0].id;
  followers.value = targets.value.map((s) => s.id);
  error.value = "";
  if (preset.value) applyPreset();
  config.value.showModal();
}
function changeLeader(event: Event) {
  const next = Number((event.target as HTMLSelectElement).value);
  followers.value = followers.value.map((id) =>
    id === next ? lead.value : id,
  );
  lead.value = next;
}
function begin() {
  const source = sessions.value.find((s) => s.id === lead.value);
  if (!source) return;
  const others = targets.value.filter((s) => followers.value.includes(s.id));
  error.value = group.start([source, ...others]);
  if (!error.value) {
    emit("grid");
    config.value.close();
  }
}
</script>
<template>
  <button
    v-if="active.length"
    class="ctrl stop"
    title="停止群控 (Esc)"
    @click="group.stop()"
  >
    ■ 停止群控 · {{ active.length }}
  </button>
  <button v-else-if="sessions.length > 1" class="ctrl" @click="configure">
    <v-icon size="18">mdi-cellphone-link</v-icon>群控
  </button>
  <dialog class="settings" ref="config">
    <h3>设置群控</h3>
    <p>
      请先让手机停在相同页面。点击和滑动按屏幕比例同步，界面布局不同可能点到其他内容。
    </p>
    <div class="options" v-if="presets.length">
      <select v-model="preset" aria-label="选择设备分组" @change="applyPreset">
        <option value="">自选设备</option>
        <option v-for="p of presets" :value="p.name">
          {{ p.name }} · {{ p.ids.length }} 台
        </option>
      </select>
      <button v-if="preset" @click="removeGroup">删除组</button>
    </div>
    <b>主控手机</b>
    <select :value="lead" aria-label="主控手机" @change="changeLeader">
      <option v-for="s of sessions" :value="s.id">
        {{ s.phone.name }} · {{ s.phone.serial }}
      </option>
    </select>
    <b>跟随手机</b>
    <label v-for="s of targets" :key="s.id"
      ><input type="checkbox" v-model="followers" :value="s.id" />{{
        s.phone.name
      }}
      · {{ s.phone.serial }}</label
    >
    <div class="options save">
      <input
        v-model="name"
        placeholder="分组名称"
        aria-label="分组名称"
        maxlength="32"
      /><button
        @click="saveGroup"
        :disabled="!name.trim() || !followers.length"
      >
        保存分组
      </button>
    </div>
    <p>
      同步触控、滚轮、返回、桌面和最近任务。键盘、粘贴、录制回放和电源保持独立。按
      Esc 停止。
    </p>
    <p role="alert" v-if="error">{{ error }}</p>
    <footer>
      <button :disabled="!followers.length" @click="onlyMembers">
        只看所选</button
      ><button @click="config.close()">取消</button
      ><button class="primary" :disabled="!followers.length" @click="begin">
        开始群控
      </button>
    </footer>
  </dialog>
  <v-snackbar
    :model-value="!!message"
    @update:model-value="message = ''"
    :timeout="3500"
    >{{ message }}</v-snackbar
  >
</template>
<style scoped>
.save {
  margin-top: 12px;
}
.save input {
  min-width: 0;
  flex: 1;
  padding: 6px 9px;
  border: 1px solid #d7e5e2;
  border-radius: 8px;
}
.options select {
  min-width: 0;
  appearance: auto;
}
.ctrl,
.options,
footer,
label {
  display: flex;
  align-items: center;
  gap: 6px;
}
button,
select {
  font-size: 13px;
  white-space: nowrap;
  letter-spacing: 0;
  padding: 7px 10px;
  border-radius: 9px;
  color: #21584f;
  background: #edf5f2;
  font-weight: 550;
}
button:hover {
  background: #d4ede7;
}
.stop,
.stop:hover {
  color: #fff;
  background: #b1432c;
}
.settings {
  padding: 15px 18px 18px;
  background: white;
  box-shadow: 0 14px 45px #1c53432b;
  border: 1px solid #dfebe8;
  border-radius: 16px;
  color: #20483f;
  font-size: 13px;
  line-height: 1.6;
  max-height: 85dvh;
  overflow: auto;
}
dialog {
  width: min(410px, 94vw);
  margin: auto;
}
dialog::backdrop {
  background: #0a29275c;
}
b {
  display: block;
  margin: 10px 0 6px;
}
select {
  width: 100%;
}
label {
  margin-top: 10px;
  cursor: pointer;
  overflow-wrap: anywhere;
}
input {
  accent-color: #11755c;
}
button[aria-pressed="true"],
.primary {
  background: #146e5b;
  color: white;
}
button:disabled {
  opacity: 0.45;
}
footer {
  justify-content: flex-end;
  margin-top: 16px;
}
p {
  margin: 10px 0;
  color: #536b67;
}
p[role="alert"] {
  color: #a33f2a;
}
@media (max-width: 650px) {
  .ctrl span {
    display: none;
  }
  .ctrl {
    padding: 7px 6px;
    gap: 2px;
  }
}
</style>
