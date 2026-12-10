/* Telegram 11.12 update UI fix for iOS 12 — r5 (diagnose + repair variant).
 *
 * r4 proved on device that the dismissal route works (MATCHED -> PROXY_DISMISS_CALLED
 * -> VIEW_DETACHED) yet the app UI stayed unresponsive to touches afterwards.
 * r5 keeps that route but (a) dismisses animated, exactly like Telegram's own
 * "Skip" button (controller.presentingViewController?.dismiss(animated: true)),
 * and (b) after the dismissal dumps window/interaction state and repairs the two
 * states that can swallow every touch: UIApplication's ignoring-interaction
 * counter, and a window with userInteractionEnabled = NO.
 *
 * No method is swizzled. The only writes are to its own log file.
 */
typedef unsigned long usize;
typedef long isize;
typedef unsigned long long u64;
typedef void *Obj;
typedef void *Class;
typedef void *Sel;
typedef signed char Bool;
#define NIL ((void *)0)

extern Class objc_getClass(const char *);
extern Class object_getClass(Obj);
extern const char *class_getName(Class);
extern Class class_getSuperclass(Class);
extern Sel sel_registerName(const char *);
extern void objc_msgSend(void);
extern int open(const char *, int, ...);
extern int close(int);
extern isize write(int, const void *, usize);
extern const char *getenv(const char *);
extern int snprintf(char *, usize, const char *, ...);
extern char *strstr(const char *, const char *);
extern int getpid(void);
extern void dispatch_after_f(u64, void *, void *, void (*)(void *));
extern u64 dispatch_time(u64, long long);
extern char _dispatch_main_q[];

typedef struct { double x, y, w, h; } Rect;

static int fd;
static unsigned log_lines;
static char log_path[1024];

static void record(const char *event, const char *a, const char *b) {
    if (fd < 0 || log_lines > 200) return;
    log_lines++;
    char line[512];
    int n = snprintf(line, sizeof(line), "pid=%d %s%s%s%s%s\n", getpid(), event,
                     a ? " " : "", a ? a : "", b ? " " : "", b ? b : "");
    if (n > 0) {
        if ((usize)n >= sizeof(line)) n = (int)sizeof(line) - 1;
        write(fd, line, n);
    }
}

static Sel S(const char *s) { return sel_registerName(s); }
static Obj msg0(Obj o, const char *s) { return ((Obj (*)(Obj, Sel))objc_msgSend)(o, S(s)); }
static double msgd(Obj o, const char *s) { return ((double (*)(Obj, Sel))objc_msgSend)(o, S(s)); }
static Bool msgb(Obj o, const char *s) { return ((Bool (*)(Obj, Sel))objc_msgSend)(o, S(s)); }
static Rect msgr(Obj o, const char *s) { return ((Rect (*)(Obj, Sel))objc_msgSend)(o, S(s)); }
static const char *name_of(Obj o) { return o ? class_getName(object_getClass(o)) : "nil"; }
static Bool resp(Obj o, const char *s) {
    return o && ((Bool (*)(Obj, Sel, Sel))objc_msgSend)(o, S("respondsToSelector:"), S(s));
}
static usize count(Obj arr) { return arr ? ((usize (*)(Obj, Sel))objc_msgSend)(arr, S("count")) : 0; }

static Obj app_obj(void) {
    Class c = objc_getClass("UIApplication");
    if (!c || !resp((Obj)c, "sharedApplication")) return NIL;
    return ((Obj (*)(Obj, Sel))objc_msgSend)((Obj)c, S("sharedApplication"));
}

/* -1 unknown (no private accessor), else 0/1 */
static int ignoring_state(Obj app) {
    if (!app || !resp(app, "_isIgnoringInteractionEvents")) return -1;
    return ((Bool (*)(Obj, Sel))objc_msgSend)(app, S("_isIgnoringInteractionEvents")) ? 1 : 0;
}

static void log_windows(const char *tag) {
    Obj app = app_obj();
    char head[160];
    snprintf(head, sizeof(head), "windows=%lu ignore=%d dump=%s",
             count(resp(app, "windows") ? msg0(app, "windows") : NIL),
             ignoring_state(app), tag);
    record("STATE", head, NIL);
    Obj wins = app && resp(app, "windows") ? msg0(app, "windows") : NIL;
    usize n = count(wins);
    if (n > 10) n = 10;
    for (usize i = 0; i < n; i++) {
        Obj w = ((Obj (*)(Obj, Sel, usize))objc_msgSend)(wins, S("objectAtIndex:"), i);
        if (!w) continue;
        Rect r = resp(w, "frame") ? msgr(w, "frame") : (Rect){0, 0, 0, 0};
        char info[240];
        snprintf(info, sizeof(info), "frame=%.0f,%.0f %.0fx%.0f hidden=%d alpha=%.2f ui=%d",
                 r.x, r.y, r.w, r.h,
                 resp(w, "isHidden") ? (int)msgb(w, "isHidden") : -1,
                 resp(w, "alpha") ? msgd(w, "alpha") : 1.0,
                 resp(w, "isUserInteractionEnabled") ? (int)msgb(w, "isUserInteractionEnabled") : -1);
        record("WINDOW", name_of(w), info);
        if (resp(w, "rootViewController")) {
            Obj rvc = msg0(w, "rootViewController");
            record("WINDOW_ROOT", name_of(rvc), NIL);
            Obj vc = rvc;
            for (int k = 0; vc && k < 6; k++) {
                if (!resp(vc, "presentedViewController")) break;
                Obj p = msg0(vc, "presentedViewController");
                if (!p) break;
                record("PRESENTED", name_of(p), NIL);
                vc = p;
            }
        }
    }
    if (resp(app, "keyWindow")) record("KEY_WINDOW", name_of(msg0(app, "keyWindow")), NIL);
}

static int repair_interaction(void) {
    Obj app = app_obj();
    int before = ignoring_state(app);
    int ended = 0;
    for (int i = 0; i < 8 && ignoring_state(app) > 0; i++) {
        ((void (*)(Obj, Sel))objc_msgSend)(app, S("endIgnoringInteractionEvents"));
        ended++;
    }
    if (ended) {
        char t[96];
        snprintf(t, sizeof(t), "ended=%d now=%d", ended, ignoring_state(app));
        record("REPAIR_IGNORE", t, NIL);
    }
    Obj wins = app && resp(app, "windows") ? msg0(app, "windows") : NIL;
    usize n = count(wins);
    for (usize i = 0; i < n && i < 10; i++) {
        Obj w = ((Obj (*)(Obj, Sel, usize))objc_msgSend)(wins, S("objectAtIndex:"), i);
        if (w && resp(w, "isUserInteractionEnabled") && !msgb(w, "isUserInteractionEnabled")) {
            ((void (*)(Obj, Sel, Bool))objc_msgSend)(w, S("setUserInteractionEnabled:"), 1);
            record("REPAIR_WINDOW_UI", name_of(w), NIL);
        }
        if (w && resp(w, "rootViewController")) {
            Obj rvc = msg0(w, "rootViewController");
            Obj v = rvc && resp(rvc, "view") ? msg0(rvc, "view") : NIL;
            if (v && resp(v, "isUserInteractionEnabled") && !msgb(v, "isUserInteractionEnabled")) {
                ((void (*)(Obj, Sel, Bool))objc_msgSend)(v, S("setUserInteractionEnabled:"), 1);
                record("REPAIR_ROOTVIEW_UI", name_of(v), NIL);
            }
        }
    }
    return before;
}

static void dump_views(Obj view, int depth) {
    if (!view || depth > 4 || log_lines > 190) return;
    char info[200];
    Rect r = resp(view, "frame") ? msgr(view, "frame") : (Rect){0, 0, 0, 0};
    snprintf(info, sizeof(info), "d=%d frame=%.0f,%.0f %.0fx%.0f hidden=%d alpha=%.2f ui=%d",
             depth, r.x, r.y, r.w, r.h,
             resp(view, "isHidden") ? (int)msgb(view, "isHidden") : -1,
             resp(view, "alpha") ? msgd(view, "alpha") : 1.0,
             resp(view, "isUserInteractionEnabled") ? (int)msgb(view, "isUserInteractionEnabled") : -1);
    record("VIEW", name_of(view), info);
    if (!resp(view, "subviews")) return;
    Obj subs = msg0(view, "subviews");
    usize n = count(subs);
    if (n > 30) n = 30;
    for (usize i = 0; i < n; i++)
        dump_views(((Obj (*)(Obj, Sel, usize))objc_msgSend)(subs, S("objectAtIndex:"), i), depth + 1);
}

static int marker_view(Obj view) {
    if (!resp(view, "asyncdisplaykit_node")) return 0;
    Obj node = msg0(view, "asyncdisplaykit_node");
    if (!node) return 0;
    const char *n = name_of(node);
    return n && strstr(n, "TelegramUpdateUI") && strstr(n, "UpdateInfoItemNode");
}

static Obj controller_of(Obj view) {
    Obj r = view;
    Class vc = objc_getClass("UIViewController");
    for (int i = 0; r && i < 50; i++) {
        if (vc && ((Bool (*)(Obj, Sel, Class))objc_msgSend)(r, S("isKindOfClass:"), vc)) return r;
        if (!resp(r, "nextResponder")) break;
        r = msg0(r, "nextResponder");
    }
    return NIL;
}

static Obj hold_view;
static Obj hold_proxy;
static int dismissal_pending;
static unsigned matched, dismissed, scans, attempts;
static unsigned budget;

static void diagnose2(void *unused);

static void diagnose1(void *unused) {
    (void)unused;
    log_windows("post1");
    record("POST_VIEW", name_of(hold_view),
           hold_view && resp(hold_view, "window")
               ? (msg0(hold_view, "window") ? "attached" : "detached") : "nil");
    repair_interaction();
    log_windows("post1b");
    dispatch_after_f(dispatch_time(0, 3000000000LL), _dispatch_main_q, NIL, diagnose2);
}

static void diagnose2(void *unused) {
    (void)unused;
    log_windows("post2");
    Obj app = app_obj();
    Obj wins = app && resp(app, "windows") ? msg0(app, "windows") : NIL;
    usize n = count(wins);
    for (usize i = 0; i < n && i < 2; i++) {
        Obj w = ((Obj (*)(Obj, Sel, usize))objc_msgSend)(wins, S("objectAtIndex:"), i);
        if (w && resp(w, "rootViewController")) {
            Obj rvc = msg0(w, "rootViewController");
            Obj v = rvc && resp(rvc, "view") ? msg0(rvc, "view") : NIL;
            if (v) dump_views(v, 0);
        }
    }
}

static void dismiss_update(void *context) {
    (void)context;
    Obj view = hold_view;
    Obj proxy = hold_proxy;
    if (view && proxy && marker_view(view)) {
        Obj owner = controller_of(view);
        if (owner && resp(owner, "presentingViewController")) {
            Obj p = msg0(owner, "presentingViewController");
            if (p && strstr(name_of(p), "UIViewControllerPresentingProxy")
                    && resp(p, "dismissViewControllerAnimated:completion:")) {
                log_windows("pre");
                ((Obj (*)(Obj, Sel))objc_msgSend)(p, S("retain"));
                ((void (*)(Obj, Sel, Bool, Obj))objc_msgSend)
                    (p, S("dismissViewControllerAnimated:completion:"), 1 /* animated, like Telegram's Skip */, NIL);
                record("PROXY_DISMISS_CALLED", "animated=1", NIL);
                ((void (*)(Obj, Sel))objc_msgSend)(p, S("release"));
                dismissed++;
                dispatch_after_f(dispatch_time(0, 1500000000LL), _dispatch_main_q, NIL, diagnose1);
            } else {
                record("ERR_NO_PRESENTING_PROXY", name_of(p), NIL);
            }
        } else {
            record("ERR_NO_ITEMLIST_OWNER", name_of(owner), NIL);
        }
    }
    if (view) ((void (*)(Obj, Sel))objc_msgSend)(view, S("release"));
    if (proxy) ((void (*)(Obj, Sel))objc_msgSend)(proxy, S("release"));
    hold_view = NIL;
    hold_proxy = NIL;
    dismissal_pending = 0;
}

static void scan(Obj view, int depth) {
    if (!view || depth > 24 || budget == 0 || dismissal_pending) return;
    budget--;
    if (marker_view(view)) {
        if (resp(view, "window") && !msg0(view, "window")) return;
        matched++;
        record("MATCHED_UPDATE_NODE", name_of(msg0(view, "asyncdisplaykit_node")), NIL);
        Obj owner = controller_of(view);
        record("NODE_OWNER", name_of(owner), NIL);
        if (owner && resp(owner, "presentingViewController")) {
            Obj p = msg0(owner, "presentingViewController");
            record("PRESENTING", name_of(p), NIL);
            if (p) ((Obj (*)(Obj, Sel))objc_msgSend)(p, S("retain"));
            hold_proxy = p;
        }
        dismissal_pending = 1;
        ((Obj (*)(Obj, Sel))objc_msgSend)(view, S("retain"));
        hold_view = view;
        dispatch_after_f(dispatch_time(0, 50000000LL), _dispatch_main_q, NIL, dismiss_update);
        return;
    }
    if (!resp(view, "subviews")) return;
    Obj children = msg0(view, "subviews");
    usize n = count(children);
    if (n > 200) n = 200;
    for (usize i = 0; i < n && budget && !dismissal_pending; i++)
        scan(((Obj (*)(Obj, Sel, usize))objc_msgSend)(children, S("objectAtIndex:"), i), depth + 1);
}

static void tick(void *unused) {
    (void)unused;
    attempts++;
    if (!dismissal_pending && dismissed < 1) {
        Obj app = app_obj();
        Obj wins = app && resp(app, "windows") ? msg0(app, "windows") : NIL;
        usize n = count(wins);
        if (n > 12) n = 12;
        budget = 1200;
        scans++;
        for (usize i = 0; i < n && budget && !dismissal_pending; i++)
            scan(((Obj (*)(Obj, Sel, usize))objc_msgSend)(wins, S("objectAtIndex:"), i), 0);
    }
    if (attempts == 1 || attempts == 10 || attempts == 25)
        record("SCAN", "tick", NIL);
    if (attempts < 25 && dismissed == 0)
        dispatch_after_f(dispatch_time(0, 1200000000LL), _dispatch_main_q, NIL, tick);
}

__attribute__((constructor)) static void initialize(void) {
    fd = -1;
    const char *home = getenv("HOME");
    if (home && home[0]) {
        snprintf(log_path, sizeof(log_path), "%s/Documents/TGUpdateFix-v3.log", home);
        fd = open(log_path, 0x209, 0644);
    }
    if (fd < 0) {
        snprintf(log_path, sizeof(log_path), "/tmp/TGUpdateFix-v3.log");
        fd = open(log_path, 0x209, 0644);
    }
    record("CTOR_R5_ANIMATED_DISMISS", home ? home : "NO_HOME", fd >= 0 ? "log=ok" : "log=FAIL");
    dispatch_after_f(dispatch_time(0, 300000000LL), _dispatch_main_q, NIL, tick);
}
