# Sonar 1.1.2 加载器只读审计（libsonar.dylib）

对象：`telegram-tweak/sonar-inspect/usr/lib/Sonar/libsonar.dylib`
（fat 0xcafebabe，arm64 slice 偏移 0x4000，181440 B，UUID bf3662205c0e363096ac6acdcc8b9f9b）
辅助：`libsafemode.dylib`、`sonarctl`、`TGUpdateFix12-r3.dylib`（设备上 0.2.2 的
sha256=992cbb71a3f0437bc80568ada7f549722de59be70a5332009c2546f8de989887，
等于本目录 `TGUpdateFix12-r3.dylib`）。

本目录脚本（均只读）：
- `macho.py`：fat/thin Mach-O 解析
- `dump.py`：段/节/LC/symtab 打印
- `strings.py`：__cstring 字符串+地址
- `binds.py`：bind / lazy-bind / rebase / __stubs 解析
- `disasm.py`：capstone 反汇编，自动注解字符串引用、stub→符号、GOT/LAZY 槽
- `sonarctl.disasm.txt` / `libsonar.disasm.txt` / `ours.disasm.txt`：已生成的清单

复现：
```
python telegram-tweak\sonar-audit-tmp\dump.py telegram-tweak\sonar-inspect\usr\lib\Sonar\libsonar.dylib
python telegram-tweak\sonar-audit-tmp\disasm.py telegram-tweak\sonar-inspect\usr\lib\Sonar\libsonar.dylib telegram-tweak\sonar-audit-tmp\libsonar.disasm.txt
python telegram-tweak\sonar-audit-tmp\strings.py telegram-tweak\sonar-inspect\usr\lib\Sonar\libsonar.dylib
```

---

## 1. 确证：libsonar 的 tweak 加载方式

### 1.1 入口：libsonar 自己的 constructor
`__mod_init_func` @ 0x202e8（__DATA_CONST，S_MOD_INIT_FUNC_POINTERS）内容 = `0xf100`。
`0xf100` 是 Sonar 的初始化函数（签名 `(argc, argv, envp, apple[])`），流程：

| 地址 | 行为 |
|---|---|
| 0xf11c | `0x18540()`：打开并 mmap `/var/mobile/Library/Preferences/.sonar_config.bin`（要求 fstat size 恰为 120），返回映射指针存 0x246d8 |
| 0xf130 | `0xfd80()`：CPU family/cache line/page size 探测；仅 iOS>=26 才 dlopen `/usr/lib/systemhook.dylib` |
| 0xf148 | `config[0x38] != 1 && getenv("SONAR_LOADER")==NULL` 时，用 apple[] 里的 `executable_path=` 串做 `0xebb4()` 判定，命中则**直接 return（不加载任何 tweak）** |
| 0xf18c | `0x8d0c(apple)`：进程初始化（见 1.2） |
| 0xf194 | `0x1840c()`：读 boot-arg/env `security_config`，写 `0x246e0` 特性位 |
| 0xf1a4 | `_NSGetProgname()=="SonarManager"` → return |
| 0xf1fc | `getenv("DYLD_INSERT_LIBRARIES")=="/usr/lib/Sonar/libsonar.dylib"` → `unsetenv` |
| 0xf248 | SpringBoard 里 `0x853c("/usr/lib/Sonar/libsafemode.dylib")`（即 dlopen） |
| 0xf25c | **`if (0x24588+0x98 != 0) return;`（本进程禁用 tweak 的运行时标志）** |
| 0xf264 | `0x16b48()` 安全模式判定，真则 return |
| 0xf26c | `0x16c58()` ← 真正的 tweak 加载器 |

### 1.2 `0x8d0c`：进程初始化（决定“本进程要不要 tweak”）
- 0x8d28：`0x24588+0xa0 = 0`（dlopen 模式）
- 0x8d2c/0x8d48：`dlopen(exec_path, 0x14 /*RTLD_NOLOAD|RTLD_LOCAL*/)`，失败且 dlerror 含
  `"image not already loaded"` 则 `dlopen(exec_path, 4 /*RTLD_LOCAL*/)`
- 0x8db8：`task_info(TASK_DYLD_INFO)` 取全部 image 信息，建表
- 0x9168/0x9178：`_dyld_register_func_for_add_image(cb@0xa004)`、
  `_dyld_register_func_for_remove_image(cb@0xa360)` —— **仅用于维护 Sonar 自己的
  image 表 / interpose-rebind 记账，不参与初始化**
- 0x9ba0：`getenv("SONAR_LOADER")`
  - 非空：`0x24588+0x98 = 0`（允许加载），`unsetenv("SONAR_LOADER")`
  - 空：走 jailbreak-kind 分支，某些分支把 `+0x98` 置 1（**禁用 tweak**）
- 0x9fc4：`0x24588+0xa0 = 1`

### 1.3 `0x16c58`：加载器本体（唯一入口，0xf26c 调用）
```
if (byte@0x24568) return 0;                 // 每进程只跑一次
if (0x5294() != 0) return -1;               // 建 image/registry 表（OOM 才失败）
if (access("/usr/lib/TweakInject",0)==0)      dir = 0x16ea0("/usr/lib/TweakInject");
else if (access("/Library/MobileSubstrate/DynamicLibraries",0)==0)
                                              dir = 0x16ea0(".../DynamicLibraries");
byte@0x24568 = 1; byte@0x24569 = 0x17440();  // 是否 .app/.xpc 或 SpringBoard
pass1: for each entry { h = 0x118e4(entry.plist); entry.matched = 0x174ec(h); 0x11ba8(h); }
pass2: for each entry if (entry.matched) 0x853c(entry.dylib);   // ← dlopen
```
`0x16ea0` 是目录扫描器：
- `opendir(dir)`, 只收集**名字里含 `.plist`** 的项（跳过 `.`/`..`）
- 统计个数 → `qsort` → 分配 0x18 字节/条
- 每条由 plist 路径生成 dylib 路径：`strstr(path,".plist")` 处 `strcpy(...,".dylib")`，
  再 `access(dylib, F_OK)`，不存在就丢弃
- 结构：`{ char* plist; char* dylib; u8 matched; }`

### 1.4 `0x853c`：**就是 dlopen，不是手工 mmap，不自建 image，不自己调初始化**
```
if (0x24588+0xa0 == -1) return NULL;        // 未初始化
int flags = 5;                               // RTLD_LAZY(1)|RTLD_LOCAL(4)
if (0x24588+0xa0 == 4 && !0x83f8(path))      // 受限模式且不在白名单
    flags |= 0x80000000;                     // Sonar 私有位
return dlopen(path, flags);                  // 0x1b7b0 = _dlopen
```
- 0x857c `mov w9,#5`；0x85a8 `ldr w0,[sp,#0x10]`（path）；0x85ac `ldr w1,[sp,#0xc]`；
  0x85b0 `bl _dlopen`。
- 全文件只有这一处“加载 tweak”，`MSMapImage`/`vm_map`/`vm_remap`（0xff18、0x15044…）
  只用于可执行 trampoline 和 sonarctl 的进程注入，**不在 tweak 加载链上**。
- `0x11ba8(h)` 只是释放 plist 解析树（0x1158c）。

**结论**：Sonar 对每个 tweak 的“加载”= `dlopen(dylib_path, RTLD_LAZY|RTLD_LOCAL)`。
没有“映射但不执行 __mod_init_func”的设计。dlopen 成功 ⇒ dyld 必须执行该 image 的
initializer（见第 4 节）。加载前唯一的文件系统动作是 `access()`，不会把 dylib 映射进进程。

### 1.5 plist 解析
`0x118e4`：`open(plist,O_RDONLY)` → `fstat` → `mmap(PROT_READ)` → `0x117d4` 嗅探
（`bplist` / `?xml`）→ `0x11bd8`(bplist) 或 `0x11c3c`(XML) → 返回树；`0x11ba8` 释放。
XML 词法常量：`<plist version="1.0">`、`<dict>`、`<dict/>`、`<key>`、`<array>`、`<string>`、
`<integer>`、`<real>`、`<true/>`、`<false/>`（__cstring 0x1ca44 起）。

---

## 2. 确证：过滤规则（plist schema）

`0x174ec(dict)`，类型字节：**dict=1, array=0, string=2**：

1. 根必须是 dict（0x1750c）。
2. `Filter` 必须存在且是 dict（0x17520–0x17554）。
3. `CoreFoundationVersion`（根或 Filter 内，必须是 array）→ `0x178f8` 比较；
   本机 CF 版本即 config+0x18=0x627(1575)。
4. `Filter.Bundles` 存在且是 **array**（0x175f4 `cbnz` 要求 type==0）。遍历元素（string）：
   - `"com.apple.Security"` → 直接真
   - `0x5044(elem)`：**elem 是否属于“本进程已加载的 bundle id 列表”**
     （列表 0x243c0/0x243c8，由 0x5294 从 image 表逐项 `0x47a0`→`0x4938` 填充；
      `0x4938` 用 FNV-1a(0x54a0) 在 `.sonar_cache.bin` 里按路径查 CFBundleIdentifier，
      miss 时解析并回填）
   - 命中且 `0x17ab8(elem)==false` → 真
   - 命中但 `0x17ab8(elem)==true`（含 `com.apple.UIKit/TextInput/TextEntry`、以 `UI` 结尾、
     或存在 AAAInjectionFoundation.plist 时的 `com.apple.Foundation`）→ 仅当进程是
     `.app`/SpringBoard（0x24569）才真
5. 没有 Bundles 时看 `Filter.Executables`（array），与 `_NSGetProgname()` 逐项 `strcmp`
   （0x7798 = `*_NSGetProgname`，即 "Telegram"）。
6. 再看 `Filter.Classes`（仅当 0x24588+0x9e 置位），对每项 `objc_getClass` 非空即真。
7. 全不命中 → false。

**对我们的 307 字节 plist**：`Filter{Bundles:[ph.telegra.Telegraph]}` 与
AntiTGUpdate 的 plist **逐字节相同**（sha256 319a58e6…，三份都一样）。
所以 schema 合法；唯一会让它“匹配不上”的点是第 4 步——主可执行文件的
`__info_plist`→CFBundleIdentifier 没有进列表（或 cache 命中墓碑）。若匹配失败，
结果应是**根本不 dlopen、也就不会出现在 lsof 映射里**，而不是“映射了但不初始化”。

---

## 3. 安全模式 / 缓存 / 配置（确证 + 少量推断）

### 3.1 运行时“禁用 tweak”标志
- 每进程全局 `0x24588+0x98`：0=允许，非 0=跳过加载器（0xf25c）。
- 由 `0x8d0c` 在 `SONAR_LOADER` 缺失时按 jailbreak 类型置位；`SONAR_LOADER` 存在则清 0。
- **不落盘**。

### 3.2 安全模式（0x16b48，ctor 0xf264 调用）
`config[0x28]==1 && config[0x2c]==1` → 真；否则再查环境
`SONAR_SAFEMODE` / `DISABLE_TWEAKS` / `_SafeMode` / `_MSSafeMode` / `_LHSafeMode`，
以及 `/basebin/.safe_mode`、`/var/mobile/.safe_mode` 是否存在。
真 → **整个进程不加载任何 tweak**（不是单个 tweak 黑名单）。

### 3.3 `.sonar_config.bin`（120 B，直接 mmap 的 C 结构，0x18540）
本机副本 `telegram-tweak/sonar-config-after-test3.bin`：

| off | 值 | 含义（默认构造器 0x18824 对照） |
|---|---|---|
| 0x00/02/04 | 12 / 5 / 8 | iOS 12.5.8 |
| 0x08 | 18 | Darwin 18 |
| 0x18 | 0x627 | CFBundleVersion=1575（与 CoreFoundationVersion 过滤比较） |
| 0x28 | 1 | tweaks enabled（推测；sonarctl -t/-d 对应） |
| **0x2c** | **0** | **safemode = off** |
| 0x34 | 0 | 无 /var/jb（rootful） |
| 0x38 | 0 | “loader 直启”标志（非 1 时依赖 SONAR_LOADER 环境） |
| 0x3c | 0xcbf | 能力位（含 0x80 → 走 cache 路径、0x800 iOS<=16、0x10 硬件断点…） |
| 0x40 | 0xc0 | 硬件断点/观察点可用 |
| 0x44/0x48 | 6 / 4 | 断点/观察点槽位数 |
| 0x4c–0x77 | 0 | 空 |

**没有任何 per-tweak 黑名单字段**。`+0x2c=0` ⇒ 采集时不是安全模式。

### 3.4 `.sonar_cache.bin`（528008 B = 0x80E88）
`0x18cf4` 要求 fstat size 恰为 **0x80E88** 才 mmap（0x18d54 立即数）。
结构（0x4938/0x54a0 反推，确证）：
```
header: u32 slots = 4000 (0xFA0); u32 used = 431 (0x1AF)
record[4000], stride 132 (0x84): { u32 fnv1a(path); char key[128]; }
```
key 例子：`com.apple.UIKit`、`com.apple.Foundation`、`ph.telegra.Telegraph`、
`AABBCCDD`（空槽/墓碑标记）。
**它是“路径→bundle id”的缓存**，用于 Filter.Bundles 判定；全文件 820 个可打印串里
没有任何 `.dylib` / `TGUpdateFix12` / `AntiTG` / Tweak 字样 ⇒ **不含 tweak 黑名单**。

### 3.5 libsafemode.dylib
只是 SpringBoard 里的安全模式 UI（`SONAR_SAFEMODE`/`SONAR_EARLY_BOOT`、
"Exit Safemode" 弹窗、状态栏改写、IOHID 按键），**不参与 app 内 tweak 加载决策**，
也不写黑名单。

---

## 4. dyld 侧：什么情况下会“映射了但 __mod_init_func 不执行”

对**格式合法的 dylib + 成功的 dlopen**，dyld 2/3 没有“跳过 initializer”的正常路径：
- 非 lazy 符号解析失败 ⇒ dlopen 失败返回 NULL（dyld 会卸载 image，不会留映射）；
- lazy 符号问题 ⇒ dlopen 成功但**首次调用该符号时崩**（这不是“跳过初始化”，是初始化中途崩）；
- `__mod_init_func` 只要 section type == S_MOD_INIT_FUNC_POINTERS 且指针已 rebase 就会被调用；
- 不存在靠 MH_* 头标志或弱符号跳过 initializer 的机制。

因此“映射存在 + 构造函数完全没跑”只能来自：
1. **不是 dlopen 映射的**（外部 mmap/进程注入，如 `sonarctl -i`、`MSMapImage`、调试器）；
2. 构造函数**跑了并在中途崩**，被 Sonar 的异常端口/安全模式吞掉后继续运行；
3. 构造函数根本没被调（image 不是由 dyld 正常加载，或加载发生在别的进程）。

我们在 r3 上逐项核对（`check_ours.py` 输出）：

| 检查点 | 结果 |
|---|---|
| filetype | 6 = MH_DYLIB |
| flags | 0x100085 = MH_NOUNDEFS|MH_DYLDLINK|MH_TWOLEVEL|MH_NO_REEXPORT_AUTO（与 AntiTGUpdate 相同） |
| LC_BUILD_VERSION | platform 2(iOS), minos/sdk 0xC0000 = 12.0 |
| LC_DYLD_INFO_ONLY | rebase 16 B / bind 64 B / lazy 400 B / export 8 B |
| __mod_init_func | 0x4018 @ __DATA_CONST，flags 0x9(S_MOD_INIT_FUNC_POINTERS)，值 0x1678 |
| rebase 表 | 20 条，含 0x4018 与 19 个 __la_symbol_ptr(0x8000–0x8090) |
| 非 lazy 绑定 | GOT: __dispatch_main_q→libSystem(ord2)、_objc_msgSend→libobjc(ord1)、dyld_stub_binder→libSystem |
| lazy 绑定 | 19 个，全部指 libobjc/libSystem：getenv/open/write/snprintf/strstr/pthread_main_np/dispatch_*/objc_* |
| __stubs | 19 个 stub 与 indirect symbol 一一对应 |
| 加密 | 无 LC_ENCRYPTION_INFO；code signature 528 B @0xCBF0 |

**结论**：r3 从 dyld 角度是“正常可加载、必须初始化”的库。不存在头字段导致跳过的证据。

我们的 constructor（0x1678）本身（`ours.disasm.txt`）：
```
x0="HOME"; getenv;                       // 0x1684/0x1688
snprintf(buf,0x400,"%s/Documents/TGUpdateFix-v1.log",HOME)   // 0x16a0–0x16ac
0x16f0("CTOR_STARTED_IOS12_BUILD")       // ← 同步 open/write，不是异步
dispatch_after_f(main_q, 10ms, block@0x1838)   // 之后才异步做 UI 扫描
```
`0x16f0` 日志函数：`snprintf("pid=%d %s%s%s\n")` → `open(path,0x209)` →
`write` → `close`，然后**依次**再试 `/tmp/TGUpdateFix-v1.log`、
`/var/mobile/Library/Logs/TGUpdateFix-v1.log`（每处 `fd<0` 就跳过）。
所以“CTOR_STARTED”这条日志是**构造函数内同步**写的，不存在“dispatch 没跑所以没日志”。

---

## 5. 排序与下一步（最小代价、只读）

### 最可能顺序
1. **构造函数跑过但日志路径全部不可写**：HOME 不存在/不是该容器，且 `/tmp`
   与 `/var/mobile/Library/Logs` 被 app 沙盒拒绝。支持：0.2.0(r1) 能启动即崩，
   证明 dlopen+ctor 确实执行过；r3 与 r1 只差 18 个 lazy literal。反驳点：正常
   app 的 HOME 一定存在且 Documents 可写。
   → 最低成本核查：**用通配符**找，而不是写死 UUID：
   `find /private/var/mobile/Containers/Data/Application -maxdepth 3 -name 'TGUpdateFix-v1.log' -o -name 'UIProbe.log'`
   并检查 `/private/var/tmp/TGUpdateFix-v1.log`（`/tmp` 是其符号链接）。
   A44B7E9B… 这个 UUID 若是旧的（重装/迁移会变），现有 404 全是假阴性。
2. **ctor 在首次外部调用处崩，被 Sonar 的异常处理吞掉**：映射保留、初始化未完成、
   app 不崩。支持：r1 崩溃；lsof 有映射。核查：CrashReporter 里 Telegram 的 ips 是否
   在 TGUpdateFix12 的 PC 上（`/var/mobile/Library/Logs/CrashReporter/` 或
   `/Library/Sonar/Logs/`，deb 里预建了该目录），r3 安装后是否仍有短时崩溃/重启。
3. **映射不是 Sonar dlopen 产生的**（例如曾用 `sonarctl -i/--inject-dylib`，或另一
   注入器手工 vm_remap）：这种情况天然不执行 initializer。核查：`sonarctl -h` 用法回显、
   安装脚本/历史命令、以及去掉 plist 后映射是否消失（写操作，需授权）。
4. **Filter.Bundles 未命中 → 从未 dlopen**：与“有映射”直接冲突，只在第 3 条成立时自洽。
   核查：`.sonar_cache.bin` 中搜索 `ph.telegra.Telegraph`（已确认存在 6 条），
   以及主可执行 image 的 bundle id 是否进表；这一步只能靠 Sonar 自身日志。

### 推荐的最小验证动作（全部只读）
1. `find /private/var/mobile/Containers/Data/Application -maxdepth 3 \( -name 'TGUpdateFix-v1.log' -o -name 'UIProbe.log' \) -ls`
2. `ls -la /private/var/tmp /tmp` 与 `/Library/Sonar/Logs`
3. `ls -la /var/mobile/Library/Logs/CrashReporter/ | grep -i tele`（看 r3 安装后是否仍有崩溃）
4. `sonarctl -h`（确认是否曾用 `-i` 注入；看 `-t/-d` 当前状态的回显）
5. 若以上都空：在 Telegram 的 `Documents` 里放一个**同 schema 但改名为**
   `ZZProbe.plist`+`ZZProbe.dylib`（拷贝现有 probe）不解决问题；真正判别只需一次
   **无任何 lazy 绑定的纯 syscall 构造函数**（`svc #0x80` 直接 write 到
   `/private/var/mobile/Documents/`），有日志=dyld 正常初始化，无日志=image 未被初始化。

> 注：第 5 条需要构建/安装，超出本次只读范围，仅为下一步建议。
