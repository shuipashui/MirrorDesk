// MirrorDesk: local opt-in frame and input bridge. Runs on scrcpy's UI thread.
// A per-process name is passed at launch. Python creates the mapping only
// while the local owner has opened the sharing panel. No network code here.
#define MD_SIDE 1280
#define MD_SIZE (4096 + MD_SIDE * MD_SIDE * 3 / 2)
struct md_bridge {
    volatile LONG *mem;
    uint64_t next, pressed;
    int x, y, w, h;
};

static void md_finger(struct md_bridge *b, struct sc_controller *controller,
                      int action, int x, int y, int w, int h) {
    struct sc_control_msg msg = {
        .type = SC_CONTROL_MSG_TYPE_INJECT_TOUCH_EVENT,
        .inject_touch_event = {
            .action = action, .pointer_id = SC_POINTER_ID_GENERIC_FINGER,
            .position = {.screen_size = {w,h}, .point = {x,y}},
            .pressure = action == 1 ? 0.0f : 1.0f,
            .buttons = action == 1 ? 0 : 1, .action_button = 1
        }
    };
    if (sc_controller_push_msg(controller, &msg)) {
        b->x = x; b->y = y; b->w = w; b->h = h;
        if (!action) b->pressed = GetTickCount64();
        if (action == 1) b->pressed = 0;
    }
}

static void md_release(struct md_bridge *b, struct sc_controller *controller) {
    if (b->pressed) md_finger(b, controller, 1, b->x, b->y, b->w, b->h);
}

static void md_close(struct md_bridge *b, struct sc_controller *controller) {
    md_release(b,controller);
    if (b->mem) UnmapViewOfFile((void *) b->mem);
    b->mem = NULL;
}

// Copy only a requested frame. Always read the decoded frame owned by this
// window, including scrcpy's own cropping. No desktop or other window capture.
static void md_frame(volatile LONG *m, AVFrame *f, int orientation) {
    int w = f->width, h = f->height;
    if (w < 2 || h < 2 || w > 16384 || h > 16384 ||
        (f->format != AV_PIX_FMT_YUV420P && f->format != AV_PIX_FMT_YUVJ420P) ||
        orientation < 0 || orientation > 3) {
        InterlockedExchange(&m[2], -1);
        return;
    }
    int longest = w > h ? w : h;
    int dw = (longest > MD_SIDE ? w * MD_SIDE / longest : w) & ~1;
    int dh = (longest > MD_SIDE ? h * MD_SIDE / longest : h) & ~1;
    if (dw < 2 || dh < 2) { InterlockedExchange(&m[2], -1); return; }
    uint8_t *dst = (uint8_t *) m + 4096;
    for (int plane = 0; plane < 3; plane++) {
        int shift = plane != 0;
        int sw = w >> shift, sh = h >> shift;
        int tw = dw >> shift, th = dh >> shift;
        if (!f->data[plane] || f->linesize[plane] < sw) {
            InterlockedExchange(&m[2], -1);
            return;
        }
        for (int y=0; y<th; y++) {
            const uint8_t *row = f->data[plane] + (ptrdiff_t)(y*sh/th)*f->linesize[plane];
            if (sw == tw) memcpy(dst,row,tw);
            else for (int x=0; x<tw; x++) dst[x] = row[x*sw/tw];
            dst += tw;
        }
    }
    m[3]=w; m[4]=h; m[5]=dw; m[6]=dh; m[7]=orientation;
    InterlockedExchange(&m[2], 1);
}

static void md_tick(struct md_bridge *b, const char *name, AVFrame *frame,
                    int orientation, struct sc_controller *controller) {
    uint64_t now = GetTickCount64();
    if (!b->mem) {
        if (now < b->next) return;
        b->next = now + 300;
        HANDLE map = OpenFileMappingA(FILE_MAP_WRITE, FALSE, name);
        if (!map) return;
        b->mem = MapViewOfFile(map, FILE_MAP_WRITE, 0,0,MD_SIZE);
        CloseHandle(map);
        if (!b->mem) return;
    }
    volatile LONG *m = b->mem;
    if (m[0] != 1) { md_close(b,controller); return; }
    if (b->pressed && now - b->pressed > 10000) md_release(b,controller);
    if (frame && frame->width && m[1] && !m[2]) md_frame(m,frame,orientation);
    if (!m[10]) md_release(b,controller);
    // SPSC ring: input records carry source dimensions to reject stale taps.
    for (int count=0; count<64 && m[9]!=m[8]; count++) {
        unsigned tail = (unsigned)m[9] & 63;
        volatile LONG *p = m + 16 + tail * 6;
        int action=p[0], x=p[1], y=p[2], w=p[3], h=p[4], grant=p[5];
        InterlockedExchange(&m[9], (tail+1)&63);
        if (!grant || grant!=m[10] || !frame || w!=frame->width || h!=frame->height ||
            orientation!=m[7]) continue;
        if (action==3 && (x==3 || x==4 || x==187)) {
            for(int a=0;a<2;a++) {
                struct sc_control_msg msg = {.type=SC_CONTROL_MSG_TYPE_INJECT_KEYCODE,
                    .inject_keycode={.action=a,.keycode=x}};
                sc_controller_push_msg(controller,&msg);
            }
        } else if (action>=0 && action<=2 && x>=0 && x<w && y>=0 && y<h &&
                   (action==0 ? !b->pressed : b->pressed)) {
            md_finger(b,controller,action,x,y,w,h);
        }
    }
}

static int md_wait(struct scrcpy *s, SDL_Event *event, struct md_bridge *b, const char *name) {
    if (!name) return SDL_WaitEvent(event);
    for (;;) {
        md_tick(b,name,s->screen.frame,s->screen.orientation,&s->controller);
        if (SDL_WaitEventTimeout(event,b->mem ? 10 : 300)) {
            if (b->mem && (event->type==SDL_EVENT_MOUSE_BUTTON_DOWN ||
                 event->type==SDL_EVENT_FINGER_DOWN || event->type==SDL_EVENT_KEY_DOWN)) {
                md_release(b,&s->controller);
                InterlockedExchange(&b->mem[10],0);
            }
            // Only the current mini host opts in. Leave normal phone scrolling unchanged.
            if (s->screen.window && (event->type == SDL_EVENT_MOUSE_WHEEL ||
                (event->type == SDL_EVENT_MOUSE_BUTTON_DOWN &&
                 event->button.button == SDL_BUTTON_LEFT && event->button.clicks == 2))) {
                HWND hwnd = SDL_GetPointerProperty(SDL_GetWindowProperties(s->screen.window),
                                                  SDL_PROP_WINDOW_WIN32_HWND_POINTER, NULL);
                if (hwnd && GetPropW(hwnd, L"MirrorDesk.Mini") && GetParent(hwnd)) {
                    int delta = 0;
                    if (event->type == SDL_EVENT_MOUSE_WHEEL) {
                        if (!event->wheel.y) continue;
                        delta = event->wheel.y > 0 ? 1 : -1;
                        if (event->wheel.direction == SDL_MOUSEWHEEL_FLIPPED) delta = -delta;
                    }
                    fprintf(stdout, "MirrorDesk Mini: %d\n", delta);
                    fflush(stdout);
                    continue;
                }
            }
            return 1;
        }
    }
}
