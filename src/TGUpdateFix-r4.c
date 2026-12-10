/* Telegram 11.12 update UI fix for iOS 12 — r4.
 *
 * r4 keeps exactly the dismissal route that r3's device log proved working:
 *   UpdateInfoItemNode -> nearest ItemListController -> presentingViewController
 *   must be UIViewControllerPresentingProxy -> dismissViewControllerAnimated:NO
 * but installs NO method swizzling at all (r3 also hooked UIView and
 * _ASDisplayView didMoveToWindow, the only r3 code that can affect unrelated
 * view lifecycle). Detection is a bounded, timer-driven scan only.
 *
 * The verified container changed on 2026-12-10; logs are therefore opened from
 * getenv("HOME") first, never from a hard-coded container UUID.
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
static char alt_path[256];

static void record(const char *event, const char *a, const char *b) {
    if (fd < 0 || log_lines > 120) return;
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
static Bool resp(Obj o, const char *s) {
    return o && ((Bool (*)(Obj, Sel, Sel))objc_msgSend)(o, S("respondsToSelector:"), S(s));
}
static const char *name_of(Obj o) { return o ? class_getName(object_getClass(o)) : "nil"; }

static int has(Obj o, const char *needle) {
    Class c = o ? object_getClass(o) : NIL;
    for (int i = 0; c && i < 12; i++, c = class_getSuperclass(c)) {
        const char *n = class_getName(c);
        if (n && strstr(n, needle)) return 1;
    }
    return 0;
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

static int dismissal_pending;
static unsigned matched, dismissed, scans;
static Obj hold_view;

static void dismiss_update(void *context) {
    (void)context;
    Obj view = hold_view;
    if (view && marker_view(view)) {
        Obj owner = controller_of(view);
        record("NODE_OWNER", name_of(owner), NIL);
        if (owner && has(owner, "ItemListController") && resp(owner, "presentingViewController")) {
            Obj proxy = msg0(owner, "presentingViewController");
            record("PRESENTING", name_of(proxy), NIL);
            if (proxy && has(proxy, "UIViewControllerPresentingProxy")
                    && resp(proxy, "dismissViewControllerAnimated:completion:")) {
                ((Obj (*)(Obj, Sel))objc_msgSend)(proxy, S("retain"));
                ((void (*)(Obj, Sel, Bool, Obj))objc_msgSend)
                    (proxy, S("dismissViewControllerAnimated:completion:"), 0, NIL);
                record("PROXY_DISMISS_CALLED", NIL, NIL);
                if (resp(view, "window") && !msg0(view, "window")) {
                    dismissed++;
                    record("VIEW_DETACHED", NIL, NIL);
                } else {
                    record("VIEW_STILL_ATTACHED", NIL, NIL);
                }
                ((void (*)(Obj, Sel))objc_msgSend)(proxy, S("release"));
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

static unsigned budget;
static void scan(Obj view, int depth) {
    if (!view || depth > 24 || budget == 0 || dismissal_pending) return;
    budget--;
    if (marker_view(view)) {
        if (resp(view, "window") && !msg0(view, "window")) return;
        matched++;
        record("MATCHED_UPDATE_NODE", name_of(msg0(view, "asyncdisplaykit_node")), NIL);
        dismissal_pending = 1;
        ((Obj (*)(Obj, Sel))objc_msgSend)(view, S("retain"));
        hold_view = view;
        dispatch_after_f(dispatch_time(0, 50000000LL), _dispatch_main_q, NIL, dismiss_update);
        return;
    }
    if (!resp(view, "subviews")) return;
    Obj children = msg0(view, "subviews");
    usize n = children ? ((usize (*)(Obj, Sel))objc_msgSend)(children, S("count")) : 0;
    if (n > 200) n = 200;
    for (usize i = 0; i < n && budget && !dismissal_pending; i++)
        scan(((Obj (*)(Obj, Sel, usize))objc_msgSend)(children, S("objectAtIndex:"), i), depth + 1);
}

static unsigned attempts;
static void tick(void *unused) {
    (void)unused;
    attempts++;
    if (!dismissal_pending && dismissed < 4) {
        Class ac = objc_getClass("UIApplication");
        if (ac && resp((Obj)ac, "sharedApplication")) {
            Obj app = ((Obj (*)(Obj, Sel))objc_msgSend)((Obj)ac, S("sharedApplication"));
            if (app && resp(app, "windows")) {
                Obj wins = msg0(app, "windows");
                usize n = wins ? ((usize (*)(Obj, Sel))objc_msgSend)(wins, S("count")) : 0;
                if (n > 12) n = 12;
                budget = 1200;
                scans++;
                for (usize i = 0; i < n && budget && !dismissal_pending; i++)
                    scan(((Obj (*)(Obj, Sel, usize))objc_msgSend)(wins, S("objectAtIndex:"), i), 0);
            }
        }
    }
    if (attempts == 1 || attempts == 10 || attempts == 25)
        record("SCAN", scans ? "tick" : "noscans", NIL);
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
        snprintf(alt_path, sizeof(alt_path), "/tmp/TGUpdateFix-v2.log");
        fd = open(alt_path, 0x209, 0644);
    }
    record("CTOR_R4_NO_SWIZZLE", home ? home : "NO_HOME", fd >= 0 ? "log=ok" : "log=FAIL");
    dispatch_after_f(dispatch_time(0, 300000000LL), _dispatch_main_q, NIL, tick);
}
