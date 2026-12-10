/* Telegram 11.12 update UI fix for iOS 12 — r6.
 *
 * Device evidence: r4 (no swizzling, animated:NO dismissal) dismissed the update
 * screen every launch, yet afterwards every touch in the app was dead, and it
 * stayed dead with the original AntiTGUpdate plugin removed. So the dismissal
 * call itself leaves the app unresponsive.
 *
 * r6 keeps the same verified scan + dismiss route but
 *   - dismisses animated, exactly like Telegram's own Skip button,
 *   - after the dismissal reports window / presented-controller / interaction
 *     state at +1.2s and +3s,
 *   - and repairs the two states that swallow all touches: UIApplication's
 *     ignoring-interaction counter and a window/root view with interaction off.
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

static int fd;
static unsigned log_lines;
static char log_path[1024];

static void record(const char *event, const char *a, const char *b) {
    if (fd < 0 || log_lines > 150) return;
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
static const char *name_of(Obj o) { return o ? class_getName(object_getClass(o)) : "nil"; }
static Bool resp(Obj o, const char *s) {
    return o && ((Bool (*)(Obj, Sel, Sel))objc_msgSend)(o, S("respondsToSelector:"), S(s));
}
static usize count(Obj arr) { return arr ? ((usize (*)(Obj, Sel))objc_msgSend)(arr, S("count")) : 0; }
static Obj at(Obj arr, usize i) { return ((Obj (*)(Obj, Sel, usize))objc_msgSend)(arr, S("objectAtIndex:"), i); }
static Obj app_obj(void) {
    Class c = objc_getClass("UIApplication");
    if (!c || !resp((Obj)c, "sharedApplication")) return NIL;
    return ((Obj (*)(Obj, Sel))objc_msgSend)((Obj)c, S("sharedApplication"));
}
static int ignoring_state(Obj app) {
    if (!app || !resp(app, "_isIgnoringInteractionEvents")) return -1;
    return ((Bool (*)(Obj, Sel))objc_msgSend)(app, S("_isIgnoringInteractionEvents")) ? 1 : 0;
}

static void log_state(const char *tag) {
    Obj app = app_obj();
    Obj wins = app && resp(app, "windows") ? msg0(app, "windows") : NIL;
    usize n = count(wins);
    char head[200];
    snprintf(head, sizeof(head), "%s win=%lu ign=%d key=%s", tag, n, ignoring_state(app),
             name_of(app && resp(app, "keyWindow") ? msg0(app, "keyWindow") : NIL));
    record("STATE", head, NIL);
    for (usize i = 0; i < n && i < 8; i++) {
        Obj w = at(wins, i);
        if (!w) continue;
        char info[220];
        snprintf(info, sizeof(info), "ui=%d hid=%d alpha=%.2f",
                 resp(w, "isUserInteractionEnabled") ? (int)msgb(w, "isUserInteractionEnabled") : -1,
                 resp(w, "isHidden") ? (int)msgb(w, "isHidden") : -1,
                 resp(w, "alpha") ? msgd(w, "alpha") : 1.0);
        record("WIN", name_of(w), info);
        if (resp(w, "rootViewController")) {
            Obj rvc = msg0(w, "rootViewController");
            record("ROOT", name_of(rvc), NIL);
            Obj v = resp(rvc, "view") ? msg0(rvc, "view") : NIL;
            if (v) {
                char vi[160];
                snprintf(vi, sizeof(vi), "ui=%d subs=%lu hidden=%d",
                         resp(v, "isUserInteractionEnabled") ? (int)msgb(v, "isUserInteractionEnabled") : -1,
                         count(resp(v, "subviews") ? msg0(v, "subviews") : NIL),
                         resp(v, "isHidden") ? (int)msgb(v, "isHidden") : -1);
                record("ROOTVIEW", name_of(v), vi);
            }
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
}

static void repair(void) {
    Obj app = app_obj();
    int ended = 0;
    for (int i = 0; i < 8 && ignoring_state(app) > 0; i++) {
        ((void (*)(Obj, Sel))objc_msgSend)(app, S("endIgnoringInteractionEvents"));
        ended++;
    }
    if (ended) {
        char t[64];
        snprintf(t, sizeof(t), "ended=%d", ended);
        record("REPAIR_IGNORE", t, NIL);
    }
    Obj wins = app && resp(app, "windows") ? msg0(app, "windows") : NIL;
    usize n = count(wins);
    for (usize i = 0; i < n && i < 8; i++) {
        Obj w = at(wins, i);
        if (w && resp(w, "isUserInteractionEnabled") && !msgb(w, "isUserInteractionEnabled")) {
            ((void (*)(Obj, Sel, Bool))objc_msgSend)(w, S("setUserInteractionEnabled:"), 1);
            record("REPAIR_WIN_UI", name_of(w), NIL);
        }
        if (w && resp(w, "rootViewController")) {
            Obj rvc = msg0(w, "rootViewController");
            Obj v = rvc && resp(rvc, "view") ? msg0(rvc, "view") : NIL;
            if (v && resp(v, "isUserInteractionEnabled") && !msgb(v, "isUserInteractionEnabled")) {
                ((void (*)(Obj, Sel, Bool))objc_msgSend)(v, S("setUserInteractionEnabled:"), 1);
                record("REPAIR_VIEW_UI", name_of(v), NIL);
            }
        }
    }
}

static void dump_views(Obj view, int depth) {
    if (!view || depth > 3 || log_lines > 140) return;
    char info[180];
    snprintf(info, sizeof(info), "d=%d ui=%d hid=%d alpha=%.2f subs=%lu",
             depth,
             resp(view, "isUserInteractionEnabled") ? (int)msgb(view, "isUserInteractionEnabled") : -1,
             resp(view, "isHidden") ? (int)msgb(view, "isHidden") : -1,
             resp(view, "alpha") ? msgd(view, "alpha") : 1.0,
             count(resp(view, "subviews") ? msg0(view, "subviews") : NIL));
    record("VIEW", name_of(view), info);
    if (!resp(view, "subviews")) return;
    Obj subs = msg0(view, "subviews");
    usize n = count(subs);
    if (n > 12) n = 12;
    for (usize i = 0; i < n; i++) dump_views(at(subs, i), depth + 1);
}

static void step3(void *unused) {
    (void)unused;
    log_state("post2");
    Obj app = app_obj();
    Obj wins = app && resp(app, "windows") ? msg0(app, "windows") : NIL;
    Obj w = count(wins) ? at(wins, 0) : NIL;
    Obj rvc = w && resp(w, "rootViewController") ? msg0(w, "rootViewController") : NIL;
    Obj v = rvc && resp(rvc, "view") ? msg0(rvc, "view") : NIL;
    if (v) dump_views(v, 0);
}

static void step1(void *unused) {
    (void)unused;
    log_state("post1");
    repair();
    log_state("post1b");
    dispatch_after_f(dispatch_time(0, 1800000000LL), _dispatch_main_q, NIL, step3);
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
static int dismissal_pending;
static unsigned matched, dismissed, scans, attempts, budget;

static void dismiss_update(void *context) {
    (void)context;
    Obj view = hold_view;
    if (view && marker_view(view)) {
        Obj owner = controller_of(view);
        if (owner && resp(owner, "presentingViewController")) {
            Obj proxy = msg0(owner, "presentingViewController");
            if (proxy && strstr(name_of(proxy), "UIViewControllerPresentingProxy")
                    && resp(proxy, "dismissViewControllerAnimated:completion:")) {
                log_state("pre");
                ((Obj (*)(Obj, Sel))objc_msgSend)(proxy, S("retain"));
                ((void (*)(Obj, Sel, Bool, Obj))objc_msgSend)
                    (proxy, S("dismissViewControllerAnimated:completion:"), 1, NIL);
                record("PROXY_DISMISS_CALLED", "animated=1", NIL);
                ((void (*)(Obj, Sel))objc_msgSend)(proxy, S("release"));
                dismissed++;
                dispatch_after_f(dispatch_time(0, 1200000000LL), _dispatch_main_q, NIL, step1);
            } else {
                record("ERR_NO_PRESENTING_PROXY", name_of(proxy), NIL);
            }
        } else {
            record("ERR_NO_ITEMLIST_OWNER", name_of(owner), NIL);
        }
    }
    if (view) ((void (*)(Obj, Sel))objc_msgSend)(view, S("release"));
    hold_view = NIL;
    dismissal_pending = 0;
}

static void scan(Obj view, int depth) {
    if (!view || depth > 24 || budget == 0 || dismissal_pending) return;
    budget--;
    if (marker_view(view)) {
        if (resp(view, "window") && !msg0(view, "window")) return;
        matched++;
        record("MATCHED_UPDATE_NODE", name_of(msg0(view, "asyncdisplaykit_node")), NIL);
        record("NODE_OWNER", name_of(controller_of(view)), NIL);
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
        scan(at(children, i), depth + 1);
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
            scan(at(wins, i), 0);
    }
    if (attempts == 1 || attempts == 10 || attempts == 25) record("SCAN", "tick", NIL);
    if (attempts < 25 && dismissed == 0)
        dispatch_after_f(dispatch_time(0, 1200000000LL), _dispatch_main_q, NIL, tick);
}

__attribute__((constructor)) static void initialize(void) {
    fd = -1;
    const char *home = getenv("HOME");
    if (home && home[0]) {
        snprintf(log_path, sizeof(log_path), "%s/Documents/TGUpdateFix-v2.log", home);
        fd = open(log_path, 0x209, 0644);
    }
    if (fd < 0) {
        snprintf(log_path, sizeof(log_path), "/tmp/TGUpdateFix-v2.log");
        fd = open(log_path, 0x209, 0644);
    }
    record("CTOR_R6_ANIMATED_DISMISS", home ? home : "NO_HOME", fd >= 0 ? "log=ok" : "log=FAIL");
    dispatch_after_f(dispatch_time(0, 300000000LL), _dispatch_main_q, NIL, tick);
}
