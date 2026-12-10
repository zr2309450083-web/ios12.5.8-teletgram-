/* TGWitness — read-mostly state reporter for the Telegram iOS 12 update screen.
 *
 * Runs beside the existing dismissal tweak (r4) and never scans or dismisses.
 * At 14s / 22s / 40s after process start it records window, root-controller,
 * presented-controller and interaction state, then repairs the two states that
 * swallow every touch: UIApplication's ignoring-interaction counter and a
 * window / root view with user interaction disabled.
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
extern Sel sel_registerName(const char *);
extern void objc_msgSend(void);
extern int open(const char *, int, ...);
extern isize write(int, const void *, usize);
extern const char *getenv(const char *);
extern int snprintf(char *, usize, const char *, ...);
extern int getpid(void);
extern void dispatch_after_f(u64, void *, void *, void (*)(void *));
extern u64 dispatch_time(u64, long long);
extern char _dispatch_main_q[];

static int fd;
static unsigned log_lines;
static char log_path[1024];

static void record(const char *event, const char *a, const char *b) {
    if (fd < 0 || log_lines > 100) return;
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
static usize count(Obj a) { return a ? ((usize (*)(Obj, Sel))objc_msgSend)(a, S("count")) : 0; }
static Obj at(Obj a, usize i) { return ((Obj (*)(Obj, Sel, usize))objc_msgSend)(a, S("objectAtIndex:"), i); }
static Obj app_obj(void) {
    Class c = objc_getClass("UIApplication");
    if (!c || !resp((Obj)c, "sharedApplication")) return NIL;
    return ((Obj (*)(Obj, Sel))objc_msgSend)((Obj)c, S("sharedApplication"));
}
static int ignoring_state(Obj app) {
    if (!app || !resp(app, "_isIgnoringInteractionEvents")) return -1;
    return ((Bool (*)(Obj, Sel))objc_msgSend)(app, S("_isIgnoringInteractionEvents")) ? 1 : 0;
}

static void dump_views(Obj view, int depth) {
    if (!view || depth > 3 || log_lines > 95) return;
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
    if (n > 10) n = 10;
    for (usize i = 0; i < n; i++) dump_views(at(subs, i), depth + 1);
}

static void check(const char *tag, int with_views) {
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
        char info[200];
        snprintf(info, sizeof(info), "ui=%d hid=%d alpha=%.2f",
                 resp(w, "isUserInteractionEnabled") ? (int)msgb(w, "isUserInteractionEnabled") : -1,
                 resp(w, "isHidden") ? (int)msgb(w, "isHidden") : -1,
                 resp(w, "alpha") ? msgd(w, "alpha") : 1.0);
        record("WIN", name_of(w), info);
        if (resp(w, "rootViewController")) {
            Obj rvc = msg0(w, "rootViewController");
            record("ROOT", name_of(rvc), NIL);
            Obj v = resp(rvc, "view") ? msg0(rvc, "view") : NIL;
            Obj vc = rvc;
            for (int k = 0; vc && k < 6; k++) {
                if (!resp(vc, "presentedViewController")) break;
                Obj p = msg0(vc, "presentedViewController");
                if (!p) break;
                record("PRESENTED", name_of(p), NIL);
                vc = p;
            }
            if (with_views && v) dump_views(v, 0);
        }
    }
    /* repair */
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
    record("CHECK_DONE", tag, NIL);
}

static void at40(void *u) { (void)u; check("t40", 1); }
static void at22(void *u) { (void)u; check("t22", 0); dispatch_after_f(dispatch_time(0, 18000000000LL), _dispatch_main_q, NIL, at40); }
static void at14(void *u) { (void)u; check("t14", 0); dispatch_after_f(dispatch_time(0, 8000000000LL), _dispatch_main_q, NIL, at22); }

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
    record("CTOR_WITNESS", home ? home : "NO_HOME", fd >= 0 ? "log=ok" : "log=FAIL");
    dispatch_after_f(dispatch_time(0, 14000000000LL), _dispatch_main_q, NIL, at14);
}
