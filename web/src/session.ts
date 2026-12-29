import { createSharing } from "./sharing";
import { ref, inject, type InjectionKey } from "vue";
import type { AdbDaemonWebUsbDevice as Phone } from "@yume-chan/adb-daemon-webusb";
import { AdbClient } from "./components/Scrcpy/adb-client";
import { VideoRecorder } from "./components/Scrcpy/recorder";
import { ScrcpyState } from "./components/Scrcpy/scrcpy-state";
import { createAutomation } from "./automation";
import { createTransfer } from "./transfer";
import { preference } from "./workbench";
import { createStudio } from "./studio";
import { useHid } from "./components/Scrcpy/display";

let nextId = 0;
export function createSession(
  phone?: Phone,
  client = new AdbClient(),
  mode = "auto",
) {
  const banner = client.device?.banner;
  const hidFor = (choice: string) =>
    useHid(choice, phone?.name, banner?.product, banner?.model, banner?.device);
  const recorder = new VideoRecorder();
  const state = new ScrcpyState(recorder, hidFor(mode));
  return {
    id: ++nextId,
    hidFor,
    input: ref(mode),
    aspect: ref(0.48),
    sidebar: phone?.raw.serialNumber
      ? preference("sidebar:" + phone.serial, "on")
      : ref("on"),
    phone,
    client,
    transfer: createTransfer(client),
    automation: createAutomation(state, phone?.raw.serialNumber),
    recorder,
    state,
    sharing: createSharing(state),
    studio: createStudio(state),
  };
}
export type Session = ReturnType<typeof createSession>;
export const sessionKey: InjectionKey<Session> = Symbol("mirror");
export function useSession() {
  const session = inject(sessionKey);
  if (!session) throw Error("Missing device session");
  return session;
}
