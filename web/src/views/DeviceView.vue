<!-- Modified by MirrorDesk for simultaneous USB devices. -->
<script setup lang="ts">
import {
  computed,
  onMounted,
  onUnmounted,
  ref,
  shallowRef,
  provide,
} from "vue";
import PairedDevices from "../components/Device/PairedDevices.vue";
import SettingsPage from "./SettingsPage.vue";
import ScreenControls from "./ScreenControls.vue";
import {
  createWorkbench,
  workbenchKey,
  columnsFor,
  cursors,
} from "../workbench";
import logo from "../assets/logo.svg";
import Studio from "./Studio.vue";
import Welcome from "./Welcome.vue";
import DevicePane from "./DevicePane.vue";
import { createSession, sessionKey, type Session } from "../session";
const picker = ref(),
  focused = ref<number>();
const supported = !!navigator.usb && !!window.VideoDecoder;
const sessions = shallowRef<Session[]>([]);
provide(sessionKey, createSession());
const filter = ref<number[]>([]);
const visible = computed(() =>
  sessions.value.filter(
    (s) => !filter.value.length || filter.value.includes(s.id),
  ),
);
function show(ids: number[] = []) {
  for (const s of sessions.value)
    if (ids.length && !ids.includes(s.id)) {
      s.automation.stop();
      s.sharing.stop();
    }
  filter.value = ids;
  focused.value = undefined;
}
function preventFileNavigation(e: DragEvent) {
  if (e.dataTransfer?.types.includes("Files")) e.preventDefault();
}
const bench = createWorkbench(sessions);
provide(workbenchKey, bench);
const { group, cursor, columns } = bench;
const ww = ref(window.innerWidth),
  hh = ref(window.innerHeight);
function size() {
  ww.value = window.innerWidth;
  hh.value = window.innerHeight;
}
const gridStyle = computed(() => ({
  "--cols": focused.value
    ? 1
    : columnsFor(
        ww.value,
        hh.value - 48,
        visible.value.map((s) => s.aspect.value),
        columns.value,
      ),
  "--mouse": cursors.find((c) => c[0] === cursor.value)?.[1] ?? "default",
}));
function escape(e: KeyboardEvent) {
  if (e.key === "Escape") for (const s of sessions.value) s.sharing.deny();
  if (e.key === "Escape" && group.active.value.length) {
    e.preventDefault();
    e.stopImmediatePropagation();
    group.stop();
  }
}
function hide() {
  if (document.hidden || document.fullscreenElement)
    for (const s of sessions.value) s.automation.stop();
  if (document.hidden || document.fullscreenElement)
    group.stop("已离开多屏视图，群控已停止");
}
function focus(id: number) {
  for (const s of sessions.value)
    if (s.id !== id) {
      s.automation.stop();
      s.sharing.stop();
    }
  group.stop("单独查看时已停止群控");
  focused.value = focused.value ? undefined : id;
}
onMounted(() => {
  window.addEventListener("resize", size);
  window.addEventListener("dragover", preventFileNavigation);
  window.addEventListener("drop", preventFileNavigation);
  window.addEventListener("keydown", escape, true);
  document.addEventListener("visibilitychange", hide);
  document.addEventListener("fullscreenchange", hide);
});
onUnmounted(() => {
  group.stop();
  window.removeEventListener("resize", size);
  window.removeEventListener("dragover", preventFileNavigation);
  window.removeEventListener("drop", preventFileNavigation);
  window.removeEventListener("keydown", escape, true);
  document.removeEventListener("visibilitychange", hide);
  document.removeEventListener("fullscreenchange", hide);
});
function update(next: Session[]) {
  if (
    next.length > sessions.value.length ||
    next.length < 2 ||
    !next.some((s) => s.id === focused.value)
  )
    focused.value = undefined;
  if (group.active.value.some((s) => !next.includes(s)))
    group.stop("群控设备已断开，同步已停止");
  if (
    next.length > sessions.value.length ||
    filter.value.some((id) => !next.some((s) => s.id === id))
  )
    show();
  sessions.value = next;
}
</script>
<template>
  <v-app-bar flat height="48" color="surface">
    <div class="bar">
      <img :src="logo" alt="" width="22" height="22" />
      <strong>MirrorDesk</strong>
      <div class="devices">
        <PairedDevices ref="picker" @sessions="update" />
      </div>
      <SettingsPage />
      <button v-if="filter.length" class="add" @click="show()">显示全部</button>
      <ScreenControls @grid="show()" @filter="show($event)" />
      <button
        class="add"
        v-if="sessions.length"
        @click="picker.handleAddDevice()"
        title="添加 USB 设备"
      >
        <v-icon size="18">mdi-plus</v-icon><span>添加设备</span>
      </button>
      <div v-show="!sessions.length">
        <Studio :connected="false" />
      </div>
      <v-btn
        v-if="!sessions.length"
        icon
        variant="text"
        size="small"
        color="secondary"
        href="https://github.com/shuipashui/MirrorDesk"
        target="_blank"
        rel="noopener noreferrer"
        title="源码仓库"
      >
        <v-icon size="20">mdi-github</v-icon>
      </v-btn>
    </div>
  </v-app-bar>
  <v-main>
    <div class="stage" v-if="!sessions.length">
      <Welcome :supported="supported" @connect="picker.handleAddDevice()" />
    </div>
    <div
      v-else
      class="stage grid"
      :style="gridStyle"
      :class="{
        multi: sessions.length > 1 && !focused,
      }"
    >
      <DevicePane
        v-for="s in sessions"
        :key="s.id"
        v-show="focused ? focused === s.id : visible.includes(s)"
        :session="s"
        :multi="sessions.length > 1"
        :focused="s.id === focused"
        @focus="focus(s.id)"
        @disconnect="picker?.disconnect(s, $event)"
      />
    </div>
  </v-main>
</template>
<style scoped>
.bar,
.devices,
.add {
  display: flex;
  align-items: center;
  gap: 8px;
}
.bar {
  width: 100%;
  padding: 0 12px;
  font-size: 13px;
  letter-spacing: 0.04em;
  height: 100%;
  border-bottom: 1px solid #e2ebe8;
}
.devices {
  min-width: 0;
  flex: 1;
}
.add {
  white-space: nowrap;
  letter-spacing: 0;
  padding: 7px 12px;
  background: #e8f5f0;
  color: #176555;
  font-weight: 600;
  border-radius: 9px;
  gap: 4px;
}
.add:hover {
  background: #d6eee7;
}
.stage {
  height: calc(100dvh - 48px);
  overflow: auto;
}
.grid {
  display: grid;
  grid-template-columns: repeat(var(--cols), minmax(0, 1fr));
  grid-auto-rows: minmax(300px, 1fr);
  padding: 10px;
  gap: 10px;
  background: #ecf3f1;
}
@media (max-width: 719px) {
  .grid {
    padding: 5px;
    gap: 6px;
  }
  .multi {
    grid-auto-rows: minmax(380px, 1fr);
  }
  .add span,
  .bar strong {
    display: none;
  }
  .bar {
    gap: 5px;
    padding: 0 5px;
  }
}
</style>
