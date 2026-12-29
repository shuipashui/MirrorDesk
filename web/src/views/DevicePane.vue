<script setup lang="ts">
import { provide, ref } from "vue";
import { sessionKey, type Session } from "../session";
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
defineEmits(["focus", "disconnect"]);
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
const name =
  phone.name || props.session.client.device?.banner.model || phone.serial;
</script>
<template>
  <section class="pane" :aria-label="name">
    <header>
      <strong :title="name + ' · ' + phone.serial">{{ name }}</strong>
      <small v-if="session.state.hid" title="已启用 HID 触控">HID</small>
      <Studio connected />
      <button
        :class="{ on: manager }"
        title="设备管理"
        :aria-pressed="manager"
        @click="manager = !manager"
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
    <div class="body">
      <div class="screen">
        <VideoContainer @failure="$emit('disconnect', $event)" />
        <NavigationBar />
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
  align-items: center;
  padding: 6px;
  gap: 4px;
  background: linear-gradient(130deg, #fbfdfc, #f4f8f7);
}
.screen :deep(.video-wrapper) {
  flex: 1;
  min-width: 0;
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
  header span {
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
