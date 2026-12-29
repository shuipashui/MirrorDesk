<!-- Modified by MirrorDesk for simultaneous USB devices. -->
<script setup lang="ts">
import { ref, shallowRef, provide } from "vue";
import PairedDevices from "../components/Device/PairedDevices.vue";
import logo from "../assets/logo.svg";
import Studio from "./Studio.vue";
import Welcome from "./Welcome.vue";
import DevicePane from "./DevicePane.vue";
import { createSession, sessionKey, type Session } from "../session";
const picker = ref(),
  studio = ref(),
  focused = ref<number>();
const supported = !!navigator.usb && !!window.VideoDecoder;
const sessions = shallowRef<Session[]>([]);
provide(sessionKey, createSession());
function update(next: Session[]) {
  if (
    next.length > sessions.value.length ||
    next.length < 2 ||
    !next.some((s) => s.id === focused.value)
  )
    focused.value = undefined;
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
      <button
        class="add"
        v-if="sessions.length"
        @click="picker.handleAddDevice()"
        title="添加 USB 设备"
      >
        <v-icon size="18">mdi-plus</v-icon>添加设备
      </button>
      <div v-show="!sessions.length">
        <Studio ref="studio" :connected="false" />
      </div>
      <v-btn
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
      <Welcome
        @studio="studio.open()"
        :supported="supported"
        @connect="picker.handleAddDevice()"
      />
    </div>
    <div
      v-else
      class="stage grid"
      :class="{
        multi: sessions.length > 1 && !focused,
        many: sessions.length > 4,
      }"
    >
      <DevicePane
        v-for="s in sessions"
        :key="s.id"
        v-show="!focused || focused === s.id"
        :session="s"
        :multi="sessions.length > 1"
        :focused="s.id === focused"
        @focus="focused = focused ? undefined : s.id"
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
  grid-template-columns: minmax(0, 1fr);
  grid-auto-rows: minmax(300px, 1fr);
  padding: 10px;
  gap: 10px;
  background: #ecf3f1;
}
@media (min-width: 720px) {
  .multi {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (min-width: 1230px) {
  .multi.many {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 719px) {
  .grid {
    padding: 5px;
    gap: 6px;
  }
  .multi {
    grid-auto-rows: minmax(380px, 1fr);
  }
  .bar strong {
    display: none;
  }
  .bar {
    gap: 5px;
    padding: 0 5px;
  }
}
</style>
