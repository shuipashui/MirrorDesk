<!-- Modified by MirrorDesk for local USB workbench -->
<template><v-app><DeviceView /></v-app></template>
<script setup>
import DeviceView from './views/DeviceView.vue'
</script>
<style>
:root {
  --border: rgba(24, 24, 27, 0.08);
  --border-hover: rgba(24, 24, 27, 0.16);
  --muted: rgba(24, 24, 27, 0.5);
  --cta-bg: linear-gradient(135deg, #6366f1 0%, #8b5cf6 100%);
  --cta-hover: linear-gradient(135deg, #4f46e5 0%, #7c3aed 100%);
}

html,
body,
#app {
  height: 100%;
}

body {
  margin: 0;
  padding: 0;
  font-family: -apple-system, BlinkMacSystemFont, 'Inter', 'Segoe UI', Roboto, sans-serif;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}

.app-toolbar {
  border-bottom: 1px solid var(--border) !important;
}

*::-webkit-scrollbar {
  width: 6px;
  height: 6px;
}
*::-webkit-scrollbar-track {
  background: transparent;
}
*::-webkit-scrollbar-thumb {
  background: rgba(24, 24, 27, 0.12);
  border-radius: 3px;
}
*::-webkit-scrollbar-thumb:hover {
  background: rgba(24, 24, 27, 0.2);
}
</style>
