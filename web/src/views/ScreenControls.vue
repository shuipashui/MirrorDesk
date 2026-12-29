<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useWorkbench } from "../workbench";
const { sessions, group } = useWorkbench();
const { active, message } = group;
const config = ref<HTMLDialogElement>(),
  lead = ref(0),
  followers = ref<number[]>([]),
  error = ref("");
const emit = defineEmits(["grid"]);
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
  config.value.showModal();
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
    <b>主控手机</b>
    <select
      v-model="lead"
      aria-label="主控手机"
      @change="followers = targets.map((s) => s.id)"
    >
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
    <p>
      同步触控、滚轮、返回、桌面和最近任务。键盘、粘贴、录制回放和电源保持独立。按
      Esc 停止。
    </p>
    <p role="alert" v-if="error">{{ error }}</p>
    <footer>
      <button @click="config.close()">取消</button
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
