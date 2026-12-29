<!-- Modified by MirrorDesk for local USB workbench -->
<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue';
import {
    AndroidKeyCode,
    AndroidMotionEventAction,
    AndroidMotionEventButton,
    ScrcpyPointerId,
    type ScrcpySetClipboardControlMessage,
} from '@yume-chan/scrcpy';
import { useSession } from '../../session';
import { useWorkbench } from '../../workbench';
const session = useSession();
const { client, state, studio,automation } = session;
const { group, mouseNav, indicator } = useWorkbench();
const dot = ref<HTMLElement>();
function showDot(e: PointerEvent) {
    if (!dot.value || indicator.value !== 'yes') return;
    const r = videoContainer.value.getBoundingClientRect();
    const { style } = dot.value;
    style.left = e.clientX - r.left + 'px';
    style.top = e.clientY - r.top + 'px';
    dot.value.animate(
        [
            { opacity: 1, scale: '.5' },
            { opacity: 0, scale: '1.6' },
        ],
        { duration: 440 },
    );
}

const { recordTouch } = studio;
const emit = defineEmits(['failure','ready']);
const videoContainer = ref<HTMLDivElement | null>(null);
const pictureReady = ref(false);

const MOUSE_EVENT_BUTTON_TO_ANDROID_BUTTON = [
    AndroidMotionEventButton.Primary,
    AndroidMotionEventButton.Tertiary,
    AndroidMotionEventButton.Secondary,
    AndroidMotionEventButton.Back,
    AndroidMotionEventButton.Forward,
];

const activePointers = new Set<number>();

const touchPipelineReady = () => pictureReady.value && !!state.scrcpy?.controller && !!state.canvas;
const isReady = () => touchPipelineReady() && document.activeElement === videoContainer.value;

const isPointInCanvas = (clientX: number, clientY: number): boolean => {
    if (!state.canvas) return false;
    if (state.region) {
        const [x, y, w, h] = state.region;
        const pt = state.clientPositionToDevicePosition(clientX, clientY);
        if (pt.x < x || pt.x > x + w || pt.y < y || pt.y > y + h) return false;
    }
    const rect = state.canvas.getBoundingClientRect();
    return (
        clientX >= rect.left && clientX <= rect.right && clientY >= rect.top && clientY <= rect.bottom
    );
};

const handleWheel = (e: WheelEvent) => {
    if (!touchPipelineReady() || !isPointInCanvas(e.clientX, e.clientY)) return;
    e.preventDefault();
    e.stopPropagation();

    const { x, y } = state.clientPositionToDevicePosition(e.clientX, e.clientY);
    const packet = {
        videoWidth: state.width!,
        videoHeight: state.height!,
        pointerX: x,
        pointerY: y,
        scrollX: -e.deltaX / 100,
        scrollY: -e.deltaY / 100,
        buttons: 0,
    };
    void state.scrcpy.controller.injectScroll(packet).catch(console.warn);
    group.scroll(session, packet);
};

const injectTouch = (action: AndroidMotionEventAction, e: PointerEvent) => {
    if (!touchPipelineReady()) return;

    const { pointerType } = e;
    const pointerId: bigint = pointerType === 'mouse' ? ScrcpyPointerId.Finger : BigInt(e.pointerId);

    const { x, y } = state.clientPositionToDevicePosition(e.clientX, e.clientY);

    const packet = {
        action,
        pointerId,
        videoWidth: state.width!,
        videoHeight: state.height!,
        pointerX: x,
        pointerY: y,
        pressure: e.pressure,
        actionButton: MOUSE_EVENT_BUTTON_TO_ANDROID_BUTTON[e.button],
        buttons: e.buttons,
    };
    recordTouch(packet);
    automation.recorder.recordTouch(packet);
    void state.scrcpy.controller.injectTouch(packet).catch(console.warn);
    group.touch(session, packet);
};

const handlePointerDown = (e: PointerEvent) => {
    if (!touchPipelineReady() || !isPointInCanvas(e.clientX, e.clientY)) return;

    if(automation.running.value){automation.stop();return;}
    if(session.sharing.phase.value==="control") session.sharing.deny();
    videoContainer.value?.focus({ preventScroll: true });
    e.preventDefault();
    e.stopPropagation();

    if (e.pointerType === 'mouse' && mouseNav.value === 'yes' && [1, 2].includes(e.button)) {
        group.key(session, e.button === 2 ? AndroidKeyCode.AndroidBack : AndroidKeyCode.AndroidHome);
        return;
    }
    showDot(e);
    (e.currentTarget as HTMLDivElement)?.setPointerCapture(e.pointerId);
    activePointers.add(e.pointerId);
    injectTouch(AndroidMotionEventAction.Down, e);
};

const handlePointerMove = (e: PointerEvent) => {
    // These are finger events. Only an active drag has a position to send.
    if (!activePointers.has(e.pointerId) || !touchPipelineReady()) return;
    e.preventDefault();
    e.stopPropagation();
    injectTouch(AndroidMotionEventAction.Move, e);
};

const handlePointerUp = (e: PointerEvent) => {
    if (!touchPipelineReady()) return;

    const wasDragging = activePointers.has(e.pointerId);
    if (!wasDragging) return;

    e.preventDefault();
    e.stopPropagation();

    activePointers.delete(e.pointerId);

    try {
        (e.currentTarget as HTMLDivElement)?.releasePointerCapture(e.pointerId);
    } catch {
        // pointer capture may already be released
    }

    injectTouch(AndroidMotionEventAction.Up, e);
};

const handlePointerCancel = (e: PointerEvent) => {
    automation.recorder.cancelTouch(e.pointerType === 'mouse' ? ScrcpyPointerId.Finger : BigInt(e.pointerId));
    if (!touchPipelineReady()) return;

    if (activePointers.has(e.pointerId)) {
        activePointers.delete(e.pointerId);
        injectTouch(AndroidMotionEventAction.Up, e);
    }
};

/** 浏览器意外释放 capture 时补发 Up，防止设备端一直按住 */
const handleLostPointerCapture = (e: PointerEvent) => {
    if (activePointers.has(e.pointerId)) automation.recorder.cancelTouch(e.pointerType === 'mouse' ? ScrcpyPointerId.Finger : BigInt(e.pointerId));
    if (!touchPipelineReady()) return;
    if (!activePointers.has(e.pointerId)) return;
    activePointers.delete(e.pointerId);
    injectTouch(AndroidMotionEventAction.Up, e);
};

const handleContextMenu = (e: MouseEvent) => {
    if (isPointInCanvas(e.clientX, e.clientY)) e.preventDefault();
};

const handlePaste = async () => {
    if (!isReady() || !state.scrcpy || !state.scrcpy.controller) return;
    try {
        const clipboardText = await navigator.clipboard.readText();
        if (!isReady()) return;

        const clipboardMessage: Omit<ScrcpySetClipboardControlMessage, 'type'> = {
            sequence: BigInt(0),
            paste: true,
            content: clipboardText,
        };

        await state.scrcpy.controller.setClipboard(clipboardMessage);
    } catch (error) {
        console.error('粘贴到设备失败:', error);
    }
};

const handleKeyEvent = (e: KeyboardEvent) => {
    if (!isReady() || !state.keyboard || e.key === 'Tab') return;
    e.preventDefault();
    e.stopPropagation();

    const { type, code, ctrlKey, metaKey } = e;

    if (automation.recorder.recording.value && code === "Escape") return;
    const binding=!automation.recorder.recording.value && automation.enabled.value && !ctrlKey && !metaKey && !e.altKey && automation.bindings.value.find(item=>item.code===code);
    if(binding){
        if(type==="keydown" && !e.repeat && !studio.mode.value && !state.region && !activePointers.size){
            if(group.active.value.includes(session)){group.message.value='请先停止群控，再使用键位映射';return}
            void automation.run([binding.step],binding.code)
        }
        return
    }
    if (type === 'keydown' && (ctrlKey || metaKey)) {
        if (code === 'KeyV') {
            handlePaste();
            return;
        }
    }

    void state.keyboard[type === 'keydown' ? 'down' : 'up'](code).catch(console.warn);
};

const handleBlur = () => {
    void state.keyboard?.reset().catch(() => {});
};

const resize = new ResizeObserver(() => state.updateVideoContainer());

onMounted(() => {
    if (videoContainer.value) {
        videoContainer.value.addEventListener('wheel', handleWheel, { passive: false });
        videoContainer.value.addEventListener('blur', handleBlur);
        resize.observe(videoContainer.value);
    }
    if (client.device && videoContainer.value) {
        const device = client.device;
        const fail = (error: unknown) => {
            if (videoContainer.value && client.device === device) emit('failure', String(error));
        };
        void (async () => {
            state.setRendererContainer(videoContainer.value!);
            state.onAspect = (ratio) => {
                session.aspect.value = ratio;
            };
            let lastFrame = '';
            state.onVideoReady = () => {
                if (!pictureReady.value) emit('ready');
                pictureReady.value = true;
                const size = state.width + 'x' + state.height;
                if (lastFrame && lastFrame !== size) {
                    automation.stop();
                    if (group.active.value.includes(session))
                        group.stop('设备画面尺寸改变，群控已停止');
                }
                lastFrame = size;
            };
            const scrcpy = await state.start(device);
            if (!videoContainer.value || client.device !== device) return;
            if (!scrcpy) {
                fail('scrcpy 未能启动');
                return;
            }
            scrcpy.exited.then(() => fail('scrcpy 进程已退出'), fail);
        })().catch(fail);
    }
});

onUnmounted(() => {
    automation.stop();
    resize.disconnect();
    state.dispose();
    activePointers.clear();
});
</script>

<template>
    <div class="video-wrapper">
        <span class="loading" v-if="!pictureReady" role="status">正在启动投屏…</span>
        <div
            ref="videoContainer"
            class="video-container"
            :class="{ 'video-container--fade-in': pictureReady }"
            tabindex="0"
            @keydown="handleKeyEvent"
            @keyup="handleKeyEvent"
            @pointerdown="handlePointerDown"
            @pointermove="handlePointerMove"
            @pointerup="handlePointerUp"
            @pointercancel="handlePointerCancel"
            @lostpointercapture="handleLostPointerCapture"
            @contextmenu="handleContextMenu"
        >
            <i ref="dot" class="touch-dot"></i>
        </div>
    </div>
</template>

<style scoped>
.video-wrapper {
    position: relative;
    width: 100%;
    height: 100%;
    min-height: 0;
    display: flex;
    justify-content: center;
    align-items: center;
    background: transparent;
}

.video-container {
    position: relative;
    width: 100%;
    height: 100%;
    min-height: 0;
    background-color: rgba(24, 24, 27, 0.04);
    cursor: var(--mouse, default);
    overflow: hidden;
    outline: none;
    touch-action: none;
    transition: background-color 0.35s ease;
}

.touch-dot {
    position: absolute;
    z-index: 2;
    pointer-events: none;
    opacity: 0;
    translate: -50% -50%;
    width: 26px;
    height: 26px;
    border-radius: 50%;
    border: 2px solid white;
    background: #12c79888;
    box-shadow: 0 0 0 1px #145649;
}
.loading {
    position: absolute;
    font-size: 13px;
    color: #46655f;
}

.video-container--fade-in {
    background-color: transparent;
}

.video-container :deep(canvas) {
    display: block;
    position: absolute;
    top: 50%;
    left: 50%;
    transform: translate(-50%, -50%);
    max-width: none;
    max-height: none;
    background-color: transparent;
    box-shadow: 0 0 0 2px #303133;
    border-radius: 9px;
    box-sizing: border-box;
    padding: 0;
    margin: 0;
    opacity: 0;
    transition: opacity 0.45s ease;
}

.video-container--fade-in :deep(canvas) {
    opacity: 1;
}
</style>
