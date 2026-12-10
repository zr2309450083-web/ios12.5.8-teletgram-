/* Read-only runtime introspection for Telegram update UI on iOS 12.
 * Installs no hooks and changes no application state; only reads class names
 * of windows/controllers and writes its own log files.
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
extern int close(int);
extern isize write(int, const void *, usize);
extern const char *getenv(const char *);
extern int snprintf(char *, usize, const char *, ...);
extern int getpid(void);
extern void dispatch_after_f(u64, void *, void *, void (*)(void *));
extern u64 dispatch_time(u64, long long);
extern char _dispatch_main_q[];

static int fds[6];
static int nfds;
static char home[400];

static void emit(const char *text) {
    usize n = 0;
    while (text[n]) n++;
    for (int i = 0; i < nfds; i++) if (fds[i] >= 0) write(fds[i], text, n);
}
static void line(const char *event, const char *a, const char *b) {
    char buf[600];
    int n = snprintf(buf, sizeof(buf), "pid=%d %s%s%s%s%s\n", getpid(), event,
                     a ? " " : "", a ? a : "", b ? " " : "", b ? b : "");
    if (n > 0) { if ((usize)n >= sizeof(buf)) n = (int)sizeof(buf) - 1; emit(buf); }
}
static Sel S(const char *s) { return sel_registerName(s); }
static Obj msg0(Obj o, const char *s) { return ((Obj (*)(Obj, Sel))objc_msgSend)(o, S(s)); }
static double msgd(Obj o, const char *s) { return ((double (*)(Obj, Sel))objc_msgSend)(o, S(s)); }
static Bool msgb(Obj o, const char *s) { return ((Bool (*)(Obj, Sel))objc_msgSend)(o, S(s)); }
static const char *cname(Obj o) { return o ? class_getName(object_getClass(o)) : "nil"; }
static Bool resp(Obj o, const char *s) {
    return o && ((Bool (*)(Obj, Sel, Sel))objc_msgSend)(o, S("respondsToSelector:"), S(s));
}
static Obj idx(Obj arr, usize i) {
    return ((Obj (*)(Obj, Sel, usize))objc_msgSend)(arr, S("objectAtIndex:"), i);
}
static usize count(Obj arr) { return arr ? ((usize (*)(Obj, Sel))objc_msgSend)(arr, S("count")) : 0; }

static void chain(Obj vc) {
    for (int i = 0; vc && i < 5; i++) {
        if (!resp(vc, "presentedViewController")) break;
        Obj p = msg0(vc, "presentedViewController");
        if (!p) break;
        line("PRESENTED_CHAIN", cname(p), NIL);
        vc = p;
    }
}
static unsigned dumps;
static void dump(void *unused) {
    (void)unused;
    dumps++;
    Class ac = objc_getClass("UIApplication");
    if (!ac || !resp((Obj)ac, "sharedApplication")) { line("NO_UIAPPLICATION", NIL, NIL); return; }
    Obj app = ((Obj (*)(Obj, Sel))objc_msgSend)((Obj)ac, S("sharedApplication"));
    if (!app) { line("NO_SHARED_APPLICATION", NIL, NIL); return; }
    Obj win = resp(app, "windows") ? msg0(app, "windows") : NIL;
    usize wn = count(win);
    char head[120];
    snprintf(head, sizeof(head), "windows=%lu dump=%u", wn, dumps);
    line("WINDOW_DUMP", head, NIL);
    usize limit = wn > 10 ? 10 : wn;
    for (usize i = 0; i < limit; i++) {
        Obj w = idx(win, i);
        if (!w) continue;
        char info[220];
        double lvl = resp(w, "windowLevel") ? msgd(w, "windowLevel") : 0;
        Bool hid = resp(w, "hidden") ? msgb(w, "hidden") : 0;
        double alpha = resp(w, "alpha") ? msgd(w, "alpha") : 1;
        snprintf(info, sizeof(info), "level=%.1f hidden=%d alpha=%.2f", lvl, (int)hid, alpha);
        line("WINDOW", cname(w), info);
        if (resp(w, "rootViewController")) {
            Obj rvc = msg0(w, "rootViewController");
            line("WINDOW_ROOT", cname(w), cname(rvc));
            chain(rvc);
        }
    }
    if (resp(app, "keyWindow")) {
        Obj k = msg0(app, "keyWindow");
        line("KEY_WINDOW", cname(k), NIL);
    }
    if (dumps < 3) dispatch_after_f(dispatch_time(0, 4000000000LL), _dispatch_main_q, NIL, dump);
}
__attribute__((constructor)) static void initialize(void) {
    const char *h = getenv("HOME");
    usize i = 0;
    if (h) { while (h[i] && i + 1 < sizeof(home)) { home[i] = h[i]; i++; } }
    home[i] = 0;
    char paths[6][512];
    int n = 0;
    if (h) snprintf(paths[n++], sizeof(paths[0]), "%s/Documents/UIProbe.log", home);
    snprintf(paths[n++], sizeof(paths[0]),
             "/private/var/mobile/Containers/Data/Application/A44B7E9B-A36E-4D4D-8B30-0C5FDF9765D9/Documents/UIProbe.log");
    snprintf(paths[n++], sizeof(paths[0]), "/var/mobile/Documents/UIProbe.log");
    snprintf(paths[n++], sizeof(paths[0]), "/tmp/UIProbe.log");
    snprintf(paths[n++], sizeof(paths[0]), "/var/mobile/Library/Logs/UIProbe.log");
    nfds = 0;
    for (int k = 0; k < n; k++) {
        int fd = open(paths[k], 0x209, 0644);
        fds[nfds++] = fd;
    }
    char ok[64];
    int m = 0;
    for (int k = 0; k < nfds && m + 2 < (int)sizeof(ok); k++) { ok[m++] = fds[k] >= 0 ? 'Y' : 'N'; }
    ok[m] = 0;
    line("CTOR_PROBE", h ? home : "NO_HOME", ok);
    dispatch_after_f(dispatch_time(0, 2000000000LL), _dispatch_main_q, NIL, dump);
}
