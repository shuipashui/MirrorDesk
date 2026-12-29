"""Build MirrorDesk's optional x64 Windows client from unmodified scrcpy 4.1 sources.

Run with python build_client.py PATH_TO_BUILD_DIRECTORY. See README.md.
"""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import os
import re
import shutil
import subprocess
import sys

import pefile


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools/scrcpy/scrcpy-win64-v4.1"
WORK = Path(sys.argv[1]).resolve()
ZIG = WORK / "compiler/ziglang/zig.exe"
os.chdir(WORK)
os.environ["ZIG_GLOBAL_CACHE_DIR"] = str(WORK / "cache")
os.environ["ZIG_LOCAL_CACHE_DIR"] = str(WORK / "local-cache")


def replace_once(file, before, after):
    text = file.read_text(encoding="utf-8")
    if text.count(before) != 1:
        raise ValueError(f"Unexpected scrcpy source in {file}")
    file.write_text(text.replace(before, after), encoding="utf-8")


def prepare_sources():
    # Keep the upstream tree intact so each build starts from clean files.
    app = Path("client")
    shutil.copytree("scrcpy-4.1/app/src", app / "src", dirs_exist_ok=True)
    src = app / "src"
    # The wrapper stops the local bridge on every exit path.
    bridge = (ROOT / "direct_input/share.inc").read_text(encoding="utf-8")
    replace_once(src / "scrcpy.c", "static enum scrcpy_exit_code\nevent_loop(struct scrcpy *s, bool has_screen) {\n    SDL_Event event;\n    while (SDL_WaitEvent(&event)) {",
                 bridge + """
static enum scrcpy_exit_code
event_loop(struct scrcpy *s, bool has_screen, struct md_bridge *bridge,
           const char *name) {
    SDL_Event event;
    while (md_wait(s, &event, bridge, name)) {""")
    replace_once(src / "scrcpy.c", "    ret = event_loop(s, options->window);", """
    struct md_bridge bridge = {0};
    const char *md_name = options->window && options->video_playback && controller
                        ? getenv("MIRRORDESK_CHANNEL") : NULL;
    ret = event_loop(s, options->window, &bridge, md_name);
    md_close(&bridge, controller);""")
    replace_once(src / "controller.c", "static int\nrun_controller(void *data) {", '''
// Modified by MirrorDesk. Combine adjacent IME commits for a single UI frame.
// Never reorder text across a mouse click, editing key, or explicit paste.
static bool md_commit(const struct sc_control_msg *msg) {
    return msg->type == SC_CONTROL_MSG_TYPE_SET_CLIPBOARD
        && msg->set_clipboard.sequence == UINT64_MAX;
}

static void md_coalesce(struct sc_controller *controller, struct sc_control_msg *msg) {
    struct sc_control_msg_queue *q = &controller->queue;
    const sc_tick end = sc_tick_now() + SC_TICK_FROM_MS(16);
    msg->set_clipboard.sequence = 0; // local marker, never sent on the wire
    size_t size = strlen(msg->set_clipboard.text);
    while (!controller->stopped) {
        if (sc_vecdeque_is_empty(q)) {
            if (!sc_cond_timedwait(&controller->msg_cond, &controller->mutex, end)) {
                break;
            }
            continue;
        }
        struct sc_control_msg *next = &q->data[q->origin];
        if (!md_commit(next)) {
            break;
        }
        size_t n = strlen(next->set_clipboard.text);
        if (n > SC_CONTROL_MSG_CLIPBOARD_TEXT_MAX_LENGTH - size) {
            break;
        }
        char *joined = realloc(msg->set_clipboard.text, size + n + 1);
        if (!joined) {
            break;
        }
        memcpy(joined + size, next->set_clipboard.text, n + 1);
        msg->set_clipboard.text = joined;
        size += n;
        sc_control_msg_destroy(sc_vecdeque_popref(q));
    }
}

static int
run_controller(void *data) {''')
    replace_once(src / "controller.c", "            msg = sc_vecdeque_pop(&controller->queue);", '''
            msg = sc_vecdeque_pop(&controller->queue);
            if (md_commit(&msg)) {
                md_coalesce(controller, &msg);
            }''')
    replace_once(src / "control_msg.c", "    return msg->type != SC_CONTROL_MSG_TYPE_UHID_CREATE", '''
    // Modified by MirrorDesk: keep committed text and editing keys in FIFO order
    // even when the control socket temporarily falls behind pointer events.
    return msg->type != SC_CONTROL_MSG_TYPE_SET_CLIPBOARD
        && msg->type != SC_CONTROL_MSG_TYPE_INJECT_TEXT
        && msg->type != SC_CONTROL_MSG_TYPE_INJECT_KEYCODE
        && msg->type != SC_CONTROL_MSG_TYPE_UHID_CREATE''')
    replace_once(src / "keyboard_sdk.c", "    msg.type = SC_CONTROL_MSG_TYPE_INJECT_TEXT;", r'''
    // Modified by MirrorDesk: SDL sends committed UTF-8 text here, not
    // preedit updates. Android's KeyCharacterMap cannot type Chinese.
    if (kb->key_inject_mode == SC_KEY_INJECT_MODE_TEXT) {
        const unsigned char *p = (const unsigned char *) event->text;
        while (*p && *p < 128) {
            ++p;
        }
        if (*p || strlen(event->text) > SC_CONTROL_MSG_INJECT_TEXT_MAX_LENGTH) {
            if (strlen(event->text) > SC_CONTROL_MSG_CLIPBOARD_TEXT_MAX_LENGTH) {
                LOGW("Committed text too long");
                return;
            }
            msg.type = SC_CONTROL_MSG_TYPE_SET_CLIPBOARD;
            msg.set_clipboard.sequence = UINT64_MAX; // local IME marker
            msg.set_clipboard.paste = true;
            msg.set_clipboard.text = strdup(event->text);
            if (!msg.set_clipboard.text) {
                LOG_OOM();
                return;
            }
            if (!sc_controller_push_msg(kb->controller, &msg)) {
                free(msg.set_clipboard.text);
                LOGW("Could not deliver committed text");
            }
            return;
        }
    }
    msg.type = SC_CONTROL_MSG_TYPE_INJECT_TEXT;''')
    replace_once(src / "screen.c", "    ok = SDL_StartTextInput(screen->window);", '''
    // Modified by MirrorDesk: only one IME handles a keystroke.
    ok = (params->kp && params->kp->hid) || SDL_StartTextInput(screen->window);''')
    replace_once(src / "input_manager.c", "        case SDL_EVENT_MOUSE_BUTTON_UP:", '''
            // Modified by MirrorDesk: anchor Windows IME at the last tap.
            if (event->button.button == SDL_BUTTON_LEFT && im->kp && !im->kp->hid) {
                SDL_Rect caret = {(int)event->button.x, (int)event->button.y, 1, 24};
                SDL_SetTextInputArea(im->screen->window, &caret, 0);
            }
            sc_input_manager_process_mouse_button(im, &event->button);
            break;
        case SDL_EVENT_MOUSE_BUTTON_UP:''')
    (app / "config.h").write_text('''#define SCRCPY_VERSION "4.1"
#define PORTABLE 1
#define PREFIX "."
#define DEFAULT_LOCAL_PORT_RANGE_FIRST 27183
#define DEFAULT_LOCAL_PORT_RANGE_LAST 27199
#define HAVE_STRDUP 1
#define HAVE_ASPRINTF 1
#define HAVE_VASPRINTF 1
''')
    (Path("ffmpeg-8.1.2") / "libavutil/avconfig.h").write_text(
        "#define AV_HAVE_BIGENDIAN 0\n#define AV_HAVE_FAST_UNALIGNED 1\n")
    meson = Path("scrcpy-4.1/app/meson.build").read_text()
    return [app / item for item in re.findall(r"'(src/[^']+\.c)'", meson.split("feature_test_macros =")[0])] + [
        src / item for item in ("util/command.c", "sys/win/file.c", "sys/win/process.c")]


def import_lib(dll):
    path = Path(dll)
    with pefile.PE(str(TOOLS / dll), fast_load=True) as pe:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"]])
        names = [s.name.decode("ascii") for s in pe.DIRECTORY_ENTRY_EXPORT.symbols if s.name]
    spec = path.with_suffix(".def")
    lib = path.with_suffix(".lib")
    spec.write_text(f"LIBRARY {dll}\nEXPORTS\n" + "\n".join(names) + "\n")
    subprocess.run([ZIG, "dlltool", "-m", "i386:x86-64", "-d", spec, "-l", lib], check=True)
    return lib


sources = prepare_sources()
libs = [import_lib(f) for f in ("SDL3.dll", "avcodec-62.dll", "avformat-62.dll",
                                "avutil-60.dll", "swresample-6.dll")]
out = Path("scrcpy-direct.exe")
cc = [ZIG, "cc", "-target", "x86_64-windows-gnu"]


def compile_source(source):
    obj = source.with_suffix(".o")
    subprocess.run([*cc, "-std=gnu11", "-O2", "-DNDEBUG", "-D_GNU_SOURCE",
                    "-Iclient", "-Iclient/src", "-ISDL-release-3.4.12/include", "-Iffmpeg-8.1.2",
                    "-c", source, "-o", obj], check=True)
    return obj


with ThreadPoolExecutor(4) as pool:
    objects = list(pool.map(compile_source, sources))
subprocess.run([*cc, "-s", *objects, *libs, "-lws2_32", "-lshell32", "-o", out], check=True)
shutil.copy2(out, TOOLS / out.name)
