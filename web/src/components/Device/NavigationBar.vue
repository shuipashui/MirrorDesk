<!-- Modified by MirrorDesk for local USB workbench -->
<script setup lang="ts">
import { computed, ref, onMounted, onUnmounted } from 'vue';
import { AndroidKeyCode, AndroidScreenPowerMode } from '@yume-chan/scrcpy';
import { useSession } from '../../session';
import { useWorkbench } from '../../workbench';
const session = useSession();
const { state, recorder, studio } = session;
const { group, camera } = useWorkbench();
const emit = defineEmits(['collapse', 'edit']);
const { hidden, saveShot } = studio;
const props = defineProps({
    direction: {
        type: String,
        default: 'vertical',
        validator: (value) => ['vertical', 'horizontal'].includes(String(value)),
    },
});

const className = computed(() => (props.direction === 'horizontal' ? 'flex-row' : 'flex-column'));

const isFullscreen = ref(false);
const isScreenOn = ref(true);
const isExpandNotificationPanel = ref(false);
const isRecording = ref(false);
const recordingTime = ref('00:00:00');

let unsubscribe = null;

onMounted(() => {
    unsubscribe = recorder.onStateChange((state) => {
        isRecording.value = state.isRecording;
        recordingTime.value = state.currentTime;
    });
});

onUnmounted(() => {
    if (unsubscribe) {
        unsubscribe();
    }
});

async function takeScreenshot() {
    if (!state.decoder) {
        console.error('截图失败: 解码器不可用');
        return;
    }

    try {
        const blob = await state.decoder.snapshot();
        if (blob) {
            await saveShot(blob, true, true);
        } else {
            console.error('截图失败: 没有可用的视频帧');
        }
    } catch (error) {
        console.error('截图保存失败:', error);
    }
}

function recording() {
    state.fullScreenContainer.focus();
    try {
        if (isRecording.value) {
            recorder.stopRecording();
        } else {
            if (!recorder.canRecord) {
                console.error('Cannot start recording: video metadata is not set');
                return;
            }
            recorder.startRecording();
            state.scrcpy.controller.resetVideo();
        }
    } catch (error) {
        console.error('录制操作失败:', error);
    }
}

function fullscreenChanged() {
    isFullscreen.value =
        !!document.fullscreenElement && document.fullscreenElement === state.fullScreenContainer;
}
onMounted(() => document.addEventListener('fullscreenchange', fullscreenChanged));
onUnmounted(() => document.removeEventListener('fullscreenchange', fullscreenChanged));

function toggleFullScreen() {
    if (!document.fullscreenElement) {
        state.fullScreenContainer.requestFullscreen().catch((err) => {
            console.error(`无法进入全屏模式: ${err.message}`);
        });
    } else {
        document.exitFullscreen();
    }
}

async function toggleScreen() {
    state.fullScreenContainer.focus();
    try {
        if (isScreenOn.value) {
            await state.scrcpy.controller.setScreenPowerMode(AndroidScreenPowerMode.Off);
        } else {
            await state.scrcpy.controller.setScreenPowerMode(AndroidScreenPowerMode.Normal);
        }
        isScreenOn.value = !isScreenOn.value;
    } catch (err) {
        console.error(`切换屏幕状态时出错: ${err.message}`);
    }
}

function press(keyCode: AndroidKeyCode) {
    state.fullScreenContainer?.focus({ preventScroll: true });
    group.key(session, keyCode);
}

function rotateView() {
    state.rotation = (state.rotation + 1) % 4;
}
function rotatePhone() {
    void state.scrcpy?.controller?.rotateDevice().catch(console.warn);
}

async function notificationPanel() {
    state.fullScreenContainer.focus();
    try {
        if (!isExpandNotificationPanel.value) {
            await state.scrcpy.controller.expandNotificationPanel();
        } else {
            await state.scrcpy.controller.collapseNotificationPanel();
        }
        isExpandNotificationPanel.value = !isExpandNotificationPanel.value;
    } catch (err) {
        console.error(`展开/收起通知面板时出错: ${err.message}`);
    }
}

type ToolbarButton = {
    icon: string;
    label: string;
    onClick: () => void;
    size?: string;
    hint?: string;
    secondary?: () => void;
    isActive?: boolean;
};

const buttons = computed((): ToolbarButton[] => [
    {
        icon: 'mdi-camera-outline',
        label: '截图',
        onClick: camera.value === 'save' ? takeScreenshot : () => emit('edit'),
        secondary: camera.value === 'save' ? () => emit('edit') : takeScreenshot,
        hint: camera.value === 'save' ? '截图下载 · 右键编辑' : '截图并编辑 · 右键直接下载',
    },
    {
        icon: isRecording.value ? 'mdi-stop-circle' : 'mdi-radiobox-marked',
        label: isRecording.value ? `录制中 ${recordingTime.value}` : '录制',
        onClick: recording,
        isActive: isRecording.value,
    },
    {
        icon: isFullscreen.value ? 'mdi-fullscreen-exit' : 'mdi-fullscreen',
        label: '全屏',
        onClick: toggleFullScreen,
    },
    {
        icon: isScreenOn.value ? 'mdi-eye-outline' : 'mdi-eye-off-outline',
        label: '隐私模式',
        onClick: toggleScreen,
    },
    {
        icon: 'mdi-screen-rotation',
        label: '旋转',
        size: '16',
        onClick: rotateView,
        secondary: rotatePhone,
        hint: '旋转画面 90° · 右键请求手机旋转',
    },
    { icon: 'mdi-bell-outline', label: '通知栏', onClick: notificationPanel },
    { icon: 'mdi-volume-plus', label: '音量 + ', onClick: () => press(AndroidKeyCode.VolumeUp) },
    { icon: 'mdi-volume-minus', label: '音量 -', onClick: () => press(AndroidKeyCode.VolumeDown) },
    {
        icon: 'mdi-power-standby',
        label: '电源',
        onClick: () => press(AndroidKeyCode.Power),
    },
]);
</script>

<template>
    <div class="nav-root">
        <button class="tb-btn collapse" title="收起侧栏" aria-label="收起侧栏" @click="emit('collapse')">
            <v-icon size="18">mdi-chevron-right</v-icon>
        </button>

        <div class="toolbar-wrap">
            <div class="toolbar" :class="className">
                <button
                    v-for="(button, index) in buttons.filter((b) => !hidden.includes(b.label))"
                    :key="index"
                    class="tb-btn"
                    :class="{ 'tb-btn--active': button.isActive }"
                    :title="button.hint || button.label"
                    :aria-label="button.label"
                    @contextmenu.prevent="button.secondary?.()"
                    @click="button.onClick"
                >
                    <v-icon
                        :icon="button.icon"
                        :color="button.isActive ? '#ef4444' : undefined"
                        :size="button.size || '18'"
                    />
                </button>

                <span class="tb-sep" />

                <button class="tb-btn" title="返回" @click="press(AndroidKeyCode.AndroidBack)">
                    <v-icon size="18">mdi-arrow-left</v-icon>
                </button>

                <button class="tb-btn" title="桌面" @click="press(AndroidKeyCode.AndroidHome)">
                    <v-icon size="18">mdi-circle-outline</v-icon>
                </button>

                <button class="tb-btn" title="菜单" @click="press(AndroidKeyCode.AndroidAppSwitch)">
                    <v-icon size="18">mdi-square-outline</v-icon>
                </button>
            </div>
        </div>
    </div>
</template>

<style scoped>
.nav-root {
    max-height: 100%;
    flex: none;
    overflow: auto;
    display: flex;
    flex-direction: column;
    align-items: center;
}

.tb-btn.collapse {
    position: sticky;
    top: 0;
    z-index: 1;
    background: #e4f1ec;
    color: #16745f;
    border-radius: 9px;
    margin-bottom: 4px;
}
.toolbar-wrap {
    flex: none;
    display: flex;
    align-items: center;
    justify-content: center;
}

.toolbar {
    display: flex;
    align-items: center;
    gap: 2px;
    padding: 4px;
    background: rgb(var(--v-theme-surface));
    border: 1px solid var(--border);
    border-radius: 12px;
}

.tb-btn {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 32px;
    height: 32px;
    border: none;
    background: transparent;
    cursor: pointer;
    color: rgba(24, 24, 27, 0.7);
    transition:
        background 0.15s ease,
        color 0.15s ease;
    flex-shrink: 0;
    padding: 0;
}

.tb-btn.collapse:hover {
    background: #d5ebe3;
}
.tb-btn:hover {
    background: rgba(24, 24, 27, 0.06);
}

.tb-btn:active {
    background: rgba(24, 24, 27, 0.1);
}

.tb-btn--active {
    background: rgba(239, 68, 68, 0.08);
}

.tb-sep {
    width: 1px;
    height: 20px;
    margin: 0 4px;
    background: var(--border);
}

.flex-column {
    flex-direction: column;
}

.flex-column .tb-sep {
    width: 20px;
    height: 1px;
    margin: 4px 0;
}

.flex-row {
    flex-direction: row;
}
</style>
