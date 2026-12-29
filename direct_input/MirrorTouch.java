package com.genymobile.scrcpy.control;

import android.os.SystemClock;
import android.view.KeyEvent;
import android.view.MotionEvent;
import com.genymobile.scrcpy.display.DisplayInfo;
import com.genymobile.scrcpy.model.Point;
import com.genymobile.scrcpy.model.Size;
import com.genymobile.scrcpy.wrappers.ServiceManager;
import java.io.IOException;

/** MirrorDesk: single-contact touchscreen and consumer keys for the physical display. */
final class MirrorTouch {
    // Keep IDs separate from scrcpy's keyboard, mouse and gamepads.
    private static final int TOUCH = 60, KEYS = 61, PASTE = 62;
    private final UhidManager hid;
    private int held;
    private DisplayInfo display;
    private long finger;
    private int lastX, lastY;

    private static byte[] hex(String s) {
        String raw = s.replace(" ", "");
        byte[] bytes = new byte[raw.length() / 2];
        for (int i = 0; i < bytes.length; i++) {
            bytes[i] = (byte) Integer.parseInt(raw.substring(2*i, 2*i+2), 16);
        }
        return bytes;
    }

    MirrorTouch(UhidManager hid) throws IOException {
        this.hid = hid;
        // Digitizer / Touch Screen. Contact ID and count distinguish direct
        // input from the indirect touchpad that Android creates for ABS_X/Y.
        hid.open(TOUCH, 0, 0, "MirrorDesk Touch", hex(
            "05 0d 09 04 a1 01 09 22 a1 02 09 42 15 00 25 01 75 01 95 01 81 02 " +
            "75 07 81 03 09 51 75 08 25 0a 81 02 05 01 09 30 09 31 15 00 26 ff 7f " +
            "75 10 95 02 81 02 c0 05 0d 09 54 15 00 25 0a 75 08 95 01 81 02 c0"));
        // Consumer page: AC Back, AC Home, Volume +/-, Power, AL Task Manager.
        hid.open(KEYS, 0, 0, "MirrorDesk Keys", hex(
            "05 0c 09 01 a1 01 0a 24 02 0a 23 02 09 e9 09 ea 09 30 0a a2 01 15 00 25 01 75 01 95 06 81 02 95 02 81 03 c0"));
        // A separate Ctrl+V report never cancels keys held on the user's keyboard.
        hid.open(PASTE, 0, 0, "MirrorDesk Paste", hex(
            "05 01 09 06 a1 01 05 07 19 e0 29 e7 15 00 25 01 75 01 95 08 81 02 " +
            "19 00 29 1b 25 1b 75 08 95 01 81 00 c0"));
    }

    void paste() {
        try {
            hid.writeInput(PASTE, new byte[]{1, 25});
            hid.writeInput(PASTE, new byte[]{0, 0});
        } catch (IOException e) {
            com.genymobile.scrcpy.util.Ln.e("HID paste failed", e);
        }
    }

    boolean key(int code, int action) throws IOException {
        int mask;
        switch (code) {
            case KeyEvent.KEYCODE_BACK: mask = 1; break;
            case KeyEvent.KEYCODE_HOME: mask = 2; break;
            case KeyEvent.KEYCODE_VOLUME_UP: mask = 4; break;
            case KeyEvent.KEYCODE_VOLUME_DOWN: mask = 8; break;
            case KeyEvent.KEYCODE_POWER: mask = 16; break;
            case KeyEvent.KEYCODE_APP_SWITCH: mask = 32; break;
            default: return false;
        }
        held = action == KeyEvent.ACTION_DOWN ? held | mask : held & ~mask;
        hid.writeInput(KEYS, new byte[]{(byte)held});
        return true;
    }

    private static int axis(int value, int length) {
        return Math.max(0, Math.min(32767, (int)((value + .5) * 32768 / length)));
    }

    // scrcpy has already applied scale, crop and video rotation. Android's
    // touchscreen expects natural orientation, even in landscape.
    private void move(int x, int y) throws IOException {
        Size size = display.getSize();
        int u = axis(x, size.getWidth()), v = axis(y, size.getHeight());
        switch (display.getRotation()) {
            case 1: lastX = 32767-v; lastY = u; break;
            case 2: lastX = 32767-u; lastY = 32767-v; break;
            case 3: lastX = v; lastY = 32767-u; break;
            default: lastX = u; lastY = v;
        }
        report(true);
    }

    private void report(boolean down) throws IOException {
        hid.writeInput(TOUCH, new byte[]{(byte)(down ? 1 : 0), 1,
            (byte) lastX, (byte)(lastX >> 8), (byte) lastY, (byte)(lastY >> 8), 1});
    }

    private void release() throws IOException {
        if (display != null) {
            report(false);
            display = null;
        }
    }

    void touch(int action, long id, Point p) throws IOException {
        if (display != null && id != finger) return;
        if (action == MotionEvent.ACTION_CANCEL || p == null) {
            release();
        } else if (action == MotionEvent.ACTION_DOWN) {
            release();
            display = ServiceManager.getDisplayManager().getDisplayInfo(0);
            if (display == null) return;
            finger = id;
            move(p.getX(), p.getY());
        } else if (display != null && action == MotionEvent.ACTION_MOVE) {
            move(p.getX(), p.getY());
        } else if (action == MotionEvent.ACTION_UP) {
            release();
        }
    }

    void scroll(Point p, float h, float v) throws IOException {
        if (display != null || p == null || (h == 0 && v == 0)) return;
        display = ServiceManager.getDisplayManager().getDisplayInfo(0);
        if (display == null) return;
        Size size = display.getSize();
        int unit = Math.min(size.getWidth(), size.getHeight()) / 8;
        int dx = Math.round(-h * unit), dy = Math.round(v * unit);
        int x = Math.max(1-Math.min(0,dx), Math.min(size.getWidth()-2-Math.max(0,dx), p.getX()));
        int y = Math.max(1-Math.min(0,dy), Math.min(size.getHeight()-2-Math.max(0,dy), p.getY()));
        // Ease out so a single notch does not launch a long fling.
        if (dx == 0 && dy == 0) {
            display = null;
            return;
        }
        for (int i = 0; i <= 6; ++i) {
            float t = 1 - i / 6f;
            move(x + Math.round(dx*(1-t*t*t)), y + Math.round(dy*(1-t*t*t)));
            SystemClock.sleep(9);
        }
        release();
    }
}
