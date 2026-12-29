// Modified by MirrorDesk for local USB workbench
// 导入外部依赖
import type { Adb } from '@yume-chan/adb';
import { fitFrame, framePoint } from './display';
import touchUrl from '../../assets/scrcpy-server-touch-v3.3.3.jar?url';
import { AdbScrcpyClient, AdbScrcpyOptions3_3_3 } from '@yume-chan/adb-scrcpy';
// import { VERSION, BIN } from '@yume-chan/fetch-scrcpy-server';
import { PcmPlayer } from '@yume-chan/pcm-player';
import {
    ScrcpyCodecOptions,
    h264ParseConfiguration,
    ScrcpyInstanceId,
    ScrcpyVideoCodecId,
    DefaultServerPath,
} from '@yume-chan/scrcpy';
import type {
    ScrcpyMediaStreamPacket,
    ScrcpyMediaStreamConfigurationPacket,
    ScrcpyMediaStreamDataPacket,
} from '@yume-chan/scrcpy';
import { Consumable, InspectStream, ReadableStream, WritableStream } from '@yume-chan/stream-extra';
import type { VideoFrameRenderer } from "@yume-chan/scrcpy-decoder-webcodecs";
import {
    WebCodecsVideoDecoder,
    WebGLVideoFrameRenderer,
    BitmapVideoFrameRenderer,
} from "@yume-chan/scrcpy-decoder-webcodecs";

// 导入本地依赖
import { ScrcpyKeyboardInjector, HidKeyboardInjector, type KeyboardInjector } from './input';
import type { VideoRecorder } from './recorder';

// @ts-ignore
import SCRCPY_SERVER_BIN from '../../../public/scrcpy-server-v3.3.3?binary';

// 常量定义
const DEFAULT_VIDEO_CODEC = 'h264';
const DEFAULT_MAX_SIZE = 1920;
const DEFAULT_DISPLAY_ID = 0;
const DEFAULT_POWER_ON = true;
const DEFAULT_FPS = 30;
const DEFAULT_BITRATE = 8000000;

export class ScrcpyState {
    // 基本状态
    running = false;
    fullScreenContainer: HTMLDivElement | null = null;
    rendererContainer: HTMLDivElement | null = null;
    canvas?: HTMLVideoElement | HTMLCanvasElement;
    isFullScreen = false;
    region?: number[];
    receivedBytes = 0;
    width = 0;
    height = 0;
    private _rotation = 0;
    onAspect?: (ratio:number) => void;
    onVideoReady?: () => void;
    shareFrame?: (frame:VideoFrame)=>void;
    stopShare?: ()=>void;
    // 解码器和视频相关
    decoder: WebCodecsVideoDecoder | undefined = undefined;
    videoCodec: 'h264' | 'h265' = DEFAULT_VIDEO_CODEC;
    videoBitRate = DEFAULT_BITRATE;
    maxSize = DEFAULT_MAX_SIZE;
    maxFps = DEFAULT_FPS;
    displayId = DEFAULT_DISPLAY_ID;
    powerOn = DEFAULT_POWER_ON;

    // 设备和连接相关
    device: Adb | undefined = undefined;
    scrcpy: AdbScrcpyClient<AdbScrcpyOptions3_3_3<boolean>> | undefined = undefined;
    keyboard: KeyboardInjector | undefined = undefined;
    audioPlayer: PcmPlayer<unknown> | undefined = undefined;

    // 性能指标
    fps = '0';
    bitRatesCount = 0;
    connecting = false;

    constructor(private readonly recorder: VideoRecorder, public hid = false) {}

    get rotation(): number {
        return this._rotation;
    }

    set rotation(value: number) {
        this._rotation = value;
        this.updateVideoContainer();
    }

    // 更新视频容器
    updateVideoContainer(): void {
        if (!this.canvas || !this.rendererContainer) {
            return;
        }

        const containerRect = this.rendererContainer.getBoundingClientRect();
        const containerWidth = containerRect.width;
        const containerHeight = containerRect.height;

        if (
            containerWidth === 0 ||
            containerHeight === 0 ||
            this.width === 0 ||
            this.height === 0
        ) {
            return;
        }

        if (this.region && (this.region[4] !== this.width || this.region[5] !== this.height)) {
            this.region = undefined;
        }
        const [, , w, h] = this.region ?? [0, 0, this.width, this.height];
        this.onAspect?.(this.rotation & 1 ? h / w : w / h);
        Object.assign(this.canvas.style, fitFrame(this.width, this.height, containerWidth,
            containerHeight, this.rotation, this.region));
    }

    async pushServer(): Promise<void> {
        const device = this.device;
        if (!device) return;
        let binary = SCRCPY_SERVER_BIN;
        if (this.hid) {
            const response = await fetch(touchUrl);
            if (!response.ok) throw Error('HID 触控组件加载失败，请刷新页面重试');
            binary = await response.arrayBuffer();
            if (this.device !== device) return;
        }
        const stream = new ReadableStream<Consumable<Uint8Array>>({
            start(controller) {
                controller.enqueue(new Consumable(new Uint8Array(binary)));
                controller.close();
            },
        });
        await AdbScrcpyClient.pushServer(device, stream);
    }

    // 数据包类型检查
    private isConfigurationPacket(
        packet: ScrcpyMediaStreamPacket
    ): packet is ScrcpyMediaStreamConfigurationPacket {
        return packet.type === 'configuration';
    }

    private isDataPacket(packet: ScrcpyMediaStreamPacket): packet is ScrcpyMediaStreamDataPacket {
        return packet.type === 'data';
    }

    // 启动方法
    async start(device: Adb) {
        if (!device || !this.rendererContainer) {
            throw new Error('无效的参数');
        }
        this.device = device;
        try {
            if (!this.decoder) {
                throw new Error('没有可用的解码器');
            }
            this.connecting = true;
            const presets = { economy:[960,30,3000000], normal:[1920,30,8000000], fluid:[1920,60,12000000] };
            try {
                const key = localStorage.getItem('md:quality') as keyof typeof presets;
                if (Object.hasOwn(presets,key)) [this.maxSize,this.maxFps,this.videoBitRate]=presets[key];
            } catch {}
            await this.pushServer();
            if (this.device !== device) return;
            const videoCodecOptions = new ScrcpyCodecOptions();
            const options = new AdbScrcpyOptions3_3_3({
                maxSize: this.maxSize,
                videoBitRate: this.videoBitRate,
                videoCodec: this.videoCodec,
                maxFps: this.maxFps,
                displayId: this.displayId,
                powerOn: this.powerOn,
                audio: false, // 禁用音频
                logLevel: 'debug',
                scid: ScrcpyInstanceId.random(),
                sendDeviceMeta: false,
                sendDummyByte: false,
                videoCodecOptions,
            });

            const session = await AdbScrcpyClient.start(
                this.device,
                DefaultServerPath,
                options
            );

            if (this.device !== device) {
                await session.close();
                return;
            }
            this.scrcpy = session;

            this.scrcpy.output.pipeTo(
                new WritableStream<string>({
                    write(chunk) {
                        console.log(`[服务器] ${chunk}`);
                    },
                })
            ).catch(() => {});

            if (this.scrcpy.videoStream) {
                const videoStream = await this.scrcpy.videoStream;
                if (this.device !== device) return;
                if (!videoStream) {
                    throw new Error('获取视频流失败');
                }
                const { metadata: videoMetadata, stream: videoPacketStream } = videoStream;
                // 初始化视频大小
                this.width = videoMetadata.width ?? 0;
                this.height = videoMetadata.height ?? 0;
                this.updateVideoContainer();

                // 设置录制器的视频元数据
                this.recorder.setVideoMetadata(videoMetadata);

                if (this.decoder && videoPacketStream) {
                    videoPacketStream
                        .pipeThrough(
                            new InspectStream((packet: ScrcpyMediaStreamPacket) => {
                                // 将数据包传递给录制器
                                if (this.device !== device) return;
                                this.receivedBytes += packet.data.byteLength;
                                this.recorder.addVideoPacket(packet);
                                try {
                                    if (this.isConfigurationPacket(packet)) {
                                        try {
                                            const { croppedWidth, croppedHeight } =
                                                h264ParseConfiguration(packet.data);
                                            if (croppedWidth > 0 && croppedHeight > 0) {
                                                this.width = croppedWidth;
                                                this.height = croppedHeight;
                                                if (this.running) this.onVideoReady?.();
                                                this.updateVideoContainer();
                                            }
                                        } catch (error) {
                                            console.error('解析配置出错:', error);
                                        }
                                    } else if (this.isDataPacket(packet)) {
                                        if (packet.data instanceof Uint8Array) {
                                            this.bitRatesCount += packet.data.byteLength;
                                        }
                                    }
                                } catch (error) {
                                    console.error('处理数据包出错:', error);
                                }
                            })
                        )
                        .pipeTo(this.decoder.writable)
                        .catch((error) => {
                            console.error('处理数据包出错:', error);
                        });
                }
            }

            if (this.hid) {
                const keyboard = new HidKeyboardInjector(session);
                await keyboard.open();
                if (this.device !== device) return;
                this.keyboard = keyboard;
            } else {
                this.keyboard = new ScrcpyKeyboardInjector(session);
            }
            this.connecting = false;

            this.running = true;
            if (this.width && this.height) this.onVideoReady?.();
            return this.scrcpy;
        } catch (e) {
            if (this.device !== device) return;
            this.dispose();
            throw e;
        }
    }

    // 停止方法
    async stop() {
        // 首先请求关闭客户端
        await this.scrcpy?.close();
        this.dispose();
    }

    // 清理方法
    dispose(): void {
        this.stopShare?.();
        this.connecting = false;
        // 否则一些数据包可能仍会到达解码器
        this.decoder?.dispose();
        this.decoder = undefined;
        this.keyboard?.dispose();
        this.keyboard = undefined;

        this.audioPlayer?.stop();
        this.audioPlayer = undefined;

        this.fps = '0';

        if (this.isFullScreen) {
            document.exitFullscreen();
            this.isFullScreen = false;
        }

        this.scrcpy = undefined;
        this.device = undefined;
        this.canvas = undefined;
        this.width=this.height=this._rotation=0;
        this.region=undefined;
        this.running = false;
        this.onVideoReady = undefined;
        this.onAspect = undefined;
    }

    // 创建视频帧渲染器
    createVideoFrameRenderer(): {
        renderer: VideoFrameRenderer;
        element: HTMLVideoElement | HTMLCanvasElement;
    } {
        // 优先使用 Canvas 渲染器，便于 captureStream 捕获视频流
        if (WebGLVideoFrameRenderer.isSupported) {
            const renderer = new WebGLVideoFrameRenderer();
            return { renderer, element: renderer.canvas as HTMLCanvasElement };
        }

        const renderer = new BitmapVideoFrameRenderer();
        return { renderer, element: renderer.canvas as HTMLCanvasElement };
    }

    setRendererContainer(container: HTMLDivElement): void {
        if (this.decoder?.renderer) {
            console.log('渲染器容器已更改', this.decoder);
            this.rendererContainer = null;
            this.canvas?.remove();
            this.dispose();
        }

        this.fullScreenContainer = container;
        this.rendererContainer = container;

        // 确保容器可以正确定位子元素
        container.style.position = 'relative';
        container.style.overflow = 'hidden';
        container.style.backgroundColor = 'transparent';

        const { renderer, element } = this.createVideoFrameRenderer();
        this.decoder = new WebCodecsVideoDecoder({
            codec: ScrcpyVideoCodecId.H264,
            renderer: {
                setSize: (w,h) => renderer.setSize(w,h),
                draw: (frame) => {
                    this.shareFrame?.(frame);
                    return renderer.draw(frame);
                },
            },
        });
        container.appendChild(element);
        this.canvas = element;
        // 初始化视频容器
        this.updateVideoContainer();
    }

    getCanvas(): HTMLVideoElement | HTMLCanvasElement | undefined {
        if (!this.scrcpy) {
            return;
        }
        return this.canvas;
    }

    clientPositionToDevicePosition(clientX: number, clientY: number): { x: number; y: number } {
        const viewRect = this.canvas!.getBoundingClientRect();
        return framePoint((clientX - viewRect.x) / viewRect.width,
            (clientY - viewRect.y) / viewRect.height, this.width, this.height, this.rotation);
    }
}
