<script setup lang="ts">
import { computed, provide, ref, watch, nextTick } from "vue";
import { sessionKey, type Session } from "../session";
import { useWorkbench } from "../workbench";
import { navigation } from "../automation";
import { rememberMode } from "../inputMode";
import Studio from "./Studio.vue";
import DeviceShell from "../components/Device/DeviceShell.vue";
import DeviceLogcat from "../components/Device/DeviceLogcat.vue";
import DeviceInfo from "../components/Device/DeviceInfo.vue";
import VideoContainer from "../components/Device/VideoContainer.vue";
import NavigationBar from "../components/Device/NavigationBar.vue";
import AppManager from "../components/Device/AppManager.vue";
const props = defineProps<{
  session: Session;
  multi: boolean;
  focused: boolean;
}>();
const emit = defineEmits(["focus", "disconnect"]);
provide(sessionKey, props.session);
const manager = ref(false),
  tab = ref(0);
const tabs = [
  { title: "基础信息", component: DeviceInfo },
  { title: "应用管理", component: AppManager },
  { title: "终端", component: DeviceShell },
  { title: "Logcat", component: DeviceLogcat },
];
const phone = props.session.phone;
const studio = ref();
const { group } = useWorkbench();
const role = computed(() => group.active.value.indexOf(props.session));
watch(role, (v) => {
  if (v >= 0) manager.value = false;
});
const { sidebar, state, input, hidFor } = props.session;
const switching = ref(false),
  mountedVideo = ref(true),
  tip = ref("");
const modeTitle = computed(() => (hidFor(input.value) ? "HID" : "标准"));
let previous = "",
  rotation = 0;
function storeMode(choice: string) {
  input.value = choice;
  rememberMode(phone, choice);
}
async function switchMode(choice: string) {
  if (switching.value || !state.running) return;
  if (hidFor(choice) === state.hid) {
    storeMode(choice);
    return;
  }
  if (
    props.session.automation.recorder.recording.value ||
    props.session.recorder.recording ||
    props.session.studio.mode.value ||
    props.session.automation.running.value
  ) {
    tip.value = "请先停止当前录制或回放";
    return;
  }
  if (role.value >= 0) group.stop("切换触控方式，群控已停止");
  switching.value = true;
  const old = state.scrcpy;
  rotation = state.rotation;
  previous = input.value;
  mountedVideo.value = false;
  await nextTick();
  let timer: number;
  try {
    await Promise.race([
      old.close().then(() => old.exited),
      new Promise<never>((_, reject) => {
        timer = window.setTimeout(
          () => reject(new Error("投屏重启超时，请重新连接这台设备")),
          8000,
        );
      }),
    ]);
    if (!props.session.client.device) return;
    state.hid = hidFor(choice);
    input.value = choice;
    mountedVideo.value = true;
  } catch (error) {
    emit("disconnect", String(error));
  } finally {
    clearTimeout(timer);
  }
}
function ready() {
  if (!switching.value) return;
  state.rotation = rotation;
  switching.value = false;
  storeMode(input.value);
  if (previous) tip.value = "已切换为" + modeTitle.value + "触控";
  previous = "";
}
async function failure(reason: string) {
  if (!switching.value || !previous || !props.session.client.device) {
    emit("disconnect", reason);
    return;
  }
  mountedVideo.value = false;
  await nextTick();
  state.hid = hidFor(previous);
  input.value = previous;
  previous = "";
  tip.value = "切换失败，正在恢复原触控方式";
  mountedVideo.value = true;
}
const dragOver = ref(false);
const { transfer, automation, sharing } = props.session;
const { phase } = sharing;
watch(phase, (v, old) => {
  if (v === "idle" && old !== "idle" && sharing.error.value)
    tip.value = sharing.error.value;
});
const { recording, last } = automation.recorder;
watch(recording, (active) => {
  if (active) manager.value = false;
});
const { busy, percent, status } = transfer;
function drag(e: DragEvent) {
  if (!e.dataTransfer.types.includes("Files")) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = busy.value ? "none" : "copy";
  dragOver.value = true;
}
async function drop(e: DragEvent) {
  dragOver.value = false;
  if (busy.value) return;
  const list = Array.from(e.dataTransfer.files);
  if (!list.length) return;
  await transfer.send(list);
  tip.value = name + " · " + status.value;
}
function manage() {
  if (role.value >= 0) group.stop("打开设备管理，群控已停止");
  if (recording.value) automation.recorder.finish();
  manager.value = !manager.value;
}
const name =
  phone.name || props.session.client.device?.banner.model || phone.serial;
</script>
<template>
  <section
    class="pane"
    :class="{ leader: role === 0, following: role > 0 }"
    :aria-label="name"
  >
    <header>
      <small v-if="role >= 0" class="role">{{
        role === 0 ? "主控" : "跟随"
      }}</small>
      <strong :title="name + ' · ' + phone.serial">{{ name }}</strong>
      <v-menu location="bottom" :offset="5">
        <template #activator="{ props: menu }">
          <button
            v-bind="menu"
            class="mode"
            :disabled="switching"
            aria-label="切换触控方式"
            title="切换触控方式"
          >
            {{ switching ? "切换中" : modeTitle
            }}<v-icon size="13">mdi-chevron-down</v-icon>
          </button>
        </template>
        <v-list density="compact" rounded="lg">
          <v-list-subheader>仅重启此设备的画面</v-list-subheader>
          <v-list-item
            v-for="(title, k) in {
              auto: '自动识别',
              sdk: '标准触控',
              hid: 'HID 触控',
            }"
            :key="k"
            :active="input === k"
            @click="switchMode(k)"
            >{{ title }}</v-list-item
          >
        </v-list>
      </v-menu>
      <v-snackbar
        :model-value="!!tip"
        :timeout="3000"
        @update:model-value="tip = ''"
        >{{ tip }}</v-snackbar
      >
      <Studio ref="studio" connected />
      <button
        :class="{ on: manager }"
        title="设备管理"
        :aria-pressed="manager"
        @click="manage"
      >
        <v-icon size="18">mdi-tune</v-icon><span>设备管理</span>
      </button>
      <button
        v-if="multi"
        :title="focused ? '返回多屏' : '单独查看'"
        @click="$emit('focus')"
      >
        <v-icon size="18">{{
          focused ? "mdi-view-grid-outline" : "mdi-arrow-expand"
        }}</v-icon>
      </button>
      <button title="断开此设备" class="close" @click="$emit('disconnect')">
        <v-icon size="18">mdi-close</v-icon>
      </button>
    </header>
    <div class="record-strip" v-if="phase !== 'idle'">
      <button @click="studio.showSharing()">
        <v-icon size="15">mdi-cast</v-icon>
        {{
          phase === "control"
            ? "访客控制中"
            : phase === "view"
              ? "分享中 · 仅观看"
              : phase === "request"
                ? "访客申请控制"
                : phase === "confirm"
                  ? "核对配对码"
                  : "等待访客"
        }}
        · 管理
      </button>
      <button v-if="phase === 'control'" @click="sharing.deny">收回控制</button>
      <button class="finish" style="margin-left: auto" @click="sharing.stop()">
        停止分享
      </button>
    </div>
    <div class="record-strip" v-if="recording">
      <span role="status"
        >● 录制中 · {{ automation.draft.value.length }} 步
        <span v-if="last">· {{ last }}</span></span
      >
      <button
        v-for="key of navigation"
        :key="key.code"
        @click="group.key(session, key.code)"
      >
        {{ key.type === "桌面" ? "回桌面" : key.type }}
      </button>
      <button class="finish" @click="studio.review()">完成录制</button>
      <small
        >按住鼠标左键拖动可录滑动，停顿满 0.3
        秒自动记为等待。滚轮不录入。</small
      >
    </div>
    <div class="body">
      <div
        class="screen"
        @dragover="drag"
        @dragleave.self="dragOver = false"
        @drop.prevent="drop"
        :style="{ '--aspect': session.aspect.value }"
      >
        <div v-if="dragOver" class="drop" @dragleave="dragOver = false">
          <span>{{
            busy ? "文件传输中" : "发送到 " + name + " · Download"
          }}</span>
        </div>
        <div v-if="busy" class="progress" role="status">
          {{ percent }}% · {{ status }}
        </div>
        <VideoContainer v-if="mountedVideo" @failure="failure" @ready="ready" />
        <NavigationBar
          v-show="sidebar === 'on'"
          @collapse="sidebar = 'off'"
          @edit="studio.edit()"
        />
        <button
          v-if="sidebar === 'off'"
          class="restore"
          title="展开侧栏"
          aria-label="展开侧栏"
          @click="sidebar = 'on'"
        >
          <v-icon size="16">mdi-chevron-left</v-icon>
        </button>
      </div>
      <aside v-if="manager">
        <nav>
          <button
            v-for="(item, index) in tabs"
            :key="index"
            :class="{ on: tab === index }"
            @click="tab = index"
          >
            {{ item.title }}
          </button>
        </nav>
        <div class="content">
          <KeepAlive
            ><component :is="tabs[tab].component" :device-meta="phone"
          /></KeepAlive>
        </div>
      </aside>
    </div>
  </section>
</template>
<style scoped>
.record-strip {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  background: #fff8f4;
  color: #993e2c;
  padding: 5px 9px;
  font-size: 12px;
  border-bottom: 1px solid #f3ddd6;
}
.record-strip > span {
  margin-right: auto;
  font-weight: 600;
}
.record-strip small {
  width: 100%;
  font-size: 12px;
  color: #78584e;
  background: none;
  padding: 0;
  font-weight: 400;
}
.record-strip button {
  background: white;
  border: 1px solid #eedad5;
  padding: 4px 7px;
}
.record-strip button:hover {
  background: #ffe6df;
}
.record-strip .finish,
.record-strip .finish:hover {
  background: #aa382e;
  color: white;
}
.pane {
  display: flex;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
  container-type: inline-size;
  overflow: hidden;
  background: #fff;
  border: 1px solid #d9e5e1;
  border-radius: 14px;
  color: #21443e;
}
.pane:focus-within {
  border-color: #57a894;
  box-shadow: 0 0 0 1px #57a89444;
}
header,
nav,
.body,
.screen {
  display: flex;
  min-height: 0;
  min-width: 0;
}
header,
nav {
  flex: none;
  align-items: center;
  gap: 4px;
  padding: 6px 9px;
  border-bottom: 1px solid #e8eeeb;
  font-size: 13px;
}
strong {
  white-space: nowrap;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  padding-left: 4px;
  margin-right: auto;
}
small {
  border-radius: 5px;
  font-weight: 600;
  background: #e0f4eb;
  color: #106452;
  padding: 2px 6px;
  margin-right: 4px;
}
button {
  white-space: nowrap;
  border-radius: 8px;
  padding: 6px;
  display: inline-flex;
  gap: 5px;
  align-items: center;
  justify-content: center;
}
.mode {
  padding: 4px 6px;
  background: #e0f4eb;
  color: #106452;
  font-size: 12px;
  gap: 0;
}
button:hover,
.on {
  background: #e8f5f0;
  color: #106452;
}
.close:hover {
  background: #ffeeee;
  color: #ac3030;
}
.body,
.screen {
  flex: 1;
  position: relative;
}
.screen {
  container-type: size;
  justify-content: center;
  align-items: center;
  padding: 6px;
  gap: 4px;
  background: linear-gradient(130deg, #fbfdfc, #f4f8f7);
}
.screen :deep(.video-wrapper) {
  flex: 0 1 auto;
  width: calc((100cqh - 6px) * var(--aspect) + 6px);
  min-width: 0;
}
.drop,
.progress {
  position: absolute;
  z-index: 4;
  color: #124d42;
  background: #e9faf4ed;
  border-radius: 12px;
  display: grid;
  place-items: center;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.drop {
  inset: 8px;
  border: 2px dashed #418b77;
  padding: 12px;
}
.drop span {
  pointer-events: none;
}
.progress {
  bottom: 10px;
  max-width: 85%;
  padding: 7px 12px;
  pointer-events: none;
}
.restore {
  background: #e1efe9;
  color: #1a6b58;
  flex: none;
  padding: 0;
  width: 19px;
  height: 54px;
  border-radius: 0 9px 9px 0;
}
.leader {
  border-color: #d0803b;
  box-shadow: 0 0 0 1px #d0803b;
}
.leader .role {
  background: #a44c1b;
  color: white;
}
.following {
  border-color: #479b86;
}
.following .role {
  background: #176856;
  color: white;
}
aside {
  display: flex;
  flex-direction: column;
  min-width: 305px;
  width: 48%;
  max-width: 65%;
  resize: horizontal;
  direction: rtl;
  overflow: auto;
  border-left: 1px solid #e8eeeb;
  background: white;
}
aside > * {
  direction: ltr;
}
nav button {
  flex: 1;
  font-size: 12px;
}
.content {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  overflow: auto;
}
.content > * {
  flex: 1;
  min-height: 0;
  min-width: 0;
}
@container (max-width:720px) {
  aside {
    position: absolute;
    inset: 0;
    min-width: 0;
    width: 100%;
    max-width: none;
    resize: none;
    z-index: 1;
  }
  header > button span {
    display: none;
  }
}
@container (max-width:470px) {
  header {
    padding: 5px;
    gap: 2px;
    flex-wrap: wrap;
  }
  strong {
    flex: 1;
    min-width: 54px;
  }
  header :deep(.entry),
  header :deep(.stop) {
    padding: 6px;
    font-size: 12px;
  }
}
</style>
