# Telegram iOS 12 强制更新页修复（iPhone 6 / iOS 12.5.8 / Telegram 11.12.1）

> 目标：让 Telegram 11.12.1 在 iOS 12.5.8 上不再被“必须更新”的页面挡住，同时 App 完全可用。
>
> 结论：在两台注入目录里放置一个**不做任何方法交换**的 dylib（定时扫描 + 调用 Telegram 自己的关闭路径），更新页会在启动后约 10～20 秒自动关闭；关闭后聊天、归档、返回全部正常。

## TL;DR

| 项目 | 内容 |
|---|---|
| 运行环境 | iPhone 6（iPhone7,2）、iOS 12.5.8、Telegram 11.12.1（`ph.telegra.Telegraph`） |
| 注入器 | Sonar 1.1.2（`com.staturnz.sonar`），注入点 `/usr/lib/TweakInject` |
| 使用组件 | `TGUpdateFix12.dylib`（r4，关闭更新页，零 swizzle）+ `TGWitness.dylib`（只读看门狗） |
| 关键关闭路径 | `presentingViewController.dismissViewControllerAnimated:completion:` 的**无动画**版本 |
| 设备日志 | `logs/TGUpdateFix-v2.log`（关闭链路）、`logs/TGUpdateFix-v3.log`（窗口/交互状态） |
| 撤销 | 删除 4 个文件（dylib + plist ×2），重启 Telegram |

## 现象

Telegram 11.12.1 启动后会弹出一个 ItemList 形式的“新版本”页面（`TelegramUpdateUI.UpdateInfoItemNode`，宿主 `ItemListUI.ItemListController`，由 `UIViewControllerPresentingProxy` 以 modal 呈现）。该版本对 iOS 12 是 blocking 更新，页面没有 Skip 按钮，于是用户被永久挡在门外。

## 修复原理

`TGUpdateFix12.dylib`（r4）在 constructor 里启动一个定时器：启动后 0.3 秒起每 1.2 秒扫一次所有窗口的视图树（每轮预算 1200 节点、深度 ≤24），找到 `asyncdisplaykit_node` 类名同时包含 `TelegramUpdateUI` 与 `UpdateInfoItemNode` 的视图后：

1. 取它的最近 `UIViewController`（`ItemListUI.ItemListController`）；
2. 取 `presentingViewController`，要求类名包含 `UIViewControllerPresentingProxy`；
3. 调用 `dismissViewControllerAnimated:completion:`（animated = NO）；
4. 检查该视图 `window` 是否为空来确认分离。

**不做任何 swizzling、不 hook 任何系统方法**，因此不会影响无关视图的生命周期。

`TGWitness.dylib` 是独立的只读看门狗：进程启动后 14s / 22s / 40s 记录窗口数量、key window、根控制器、`presented` 链、每个窗口与根视图的 `userInteractionEnabled`；如果发现窗口/根视图的交互被关闭，会恢复它。它只写自己的日志，不参与关闭动作。

## 目录结构

```
src/
  TGUpdateFix-r4.c        最终采用的关闭逻辑（零 swizzle）
  TGWitness.c             只读看门狗 + 交互恢复
  experiments/            r5、r6、UI 探针（未采用，见“未采用版本”）
  linker/                 libobjc.tbd、libSystem.tbd（zig 静态链接用）
tools/
  fix-lazy-literals.py    修复 iOS 12 懒绑定指针字面量
  sign-local-macho.py     生成并校验最小 ad-hoc SHA-256 签名
  verify-ios12-linkage.py 校验 __stubs/__la_symbol_ptr 与签名
  filza-usb.py            通过 Filza 的 WebDAV 走 USB 传文件（GET/PUT/DELETE）
  build-and-send-0.2.4.py 打包 0.2.4 deb + 上传 + 回读
  place-r4-files.py       直接把 r4 放进注入目录（绕过 dpkg）
  deploy-witness.py       部署 TGWitness
  check-r4-state.py / fetch-r4-logs.py / probe-delete.py  设备状态与日志采集
  restore-r4.py / swap-to-r5.py / disable-antitgupdate.py 回滚与试验脚本
artifacts/
  TGUpdateFix12-r4.dylib  最终使用的二进制（sha256 9E207A93…CAAC1，52000 B）
  TGWitness.dylib         看门狗（sha256 6486AF7A…B320，51520 B）
  telegram-update-fix-ios12_0.2.4_iphoneos-arm.deb   0.2.4 包（在这台设备上 dpkg 解包失败，见下）
  telegram-update-fix-recovery_0.2.3_iphoneos-arm.deb 恢复包（无 dylib）
docs/设备部署说明.md      面向使用者的部署/撤销说明
docs/sonar-loader-audit.md Sonar 加载链与 dyld 初始化的静态审计
docs/研究记录.md           从“日志 404”到“页面关闭成功”的完整推理链
logs/                     设备实测日志（容器 UUID 已脱敏）
```

## 部署（本机实测过的做法）

```sh
# 1) 把 dylib + plist 放进两个注入目录（Sonar 优先读 /usr/lib/TweakInject）
PUT /usr/lib/TweakInject/TGUpdateFix12.dylib
PUT /usr/lib/TweakInject/TGUpdateFix12.plist
PUT /Library/MobileSubstrate/DynamicLibraries/TGUpdateFix12.dylib
PUT /Library/MobileSubstrate/DynamicLibraries/TGUpdateFix12.plist
PUT /usr/lib/TweakInject/TGWitness.dylib
PUT /usr/lib/TweakInject/TGWitness.plist
# 2) 完全退出 Telegram 再打开（不需要 respring）
```

`tools/filza-usb.py` 提供了 `one_usb_device()` / `request(device_id, method, path, body, headers)`，`tools/place-r4-files.py` 与 `tools/deploy-witness.py` 是可直接复用的示例（写后必须 GET 回读比对 sha256）。

plist 就是标准的 tweak 过滤器：

```xml
<key>Filter</key><dict><key>Bundles</key><array><string>ph.telegra.Telegraph</string></array></dict>
```

## 构建

```sh
zig cc -target aarch64-ios.12.0 -shared -fPIC -O2 -nostdlib -fno-stack-protector \
  -Wall -Wextra -Werror -Lsrc/linker \
  -Wl,-install_name,/usr/lib/TweakInject/TGUpdateFix12.dylib -Wl,-headerpad,0x1000 \
  src/TGUpdateFix-r4.c src/linker/libobjc.tbd -o r4-unsigned.dylib
python tools/fix-lazy-literals.py r4-unsigned.dylib r4-fixed.dylib repair.json
python tools/sign-local-macho.py r4-fixed.dylib TGUpdateFix12-r4.dylib
python tools/verify-ios12-linkage.py check TGUpdateFix12-r4.dylib
```

必须走 `fix-lazy-literals → 签名 → 校验` 三步：iOS 12 的 dyld 对 `__la_symbol_ptr` 里的相对字面量很敏感，直接 `-lazy_bind` 生成的库会在 `objc_msgSend` 首次调用时崩。

## 已验证

- `r3`（0.2.2）在真实 Telegram 中连续 10 个进程完成 `MATCHED → OWNER → PRESENTING → DISMISS → VIEW_DETACHED`
- `r4` 在 6 个以上进程复现同样链路（`logs/TGUpdateFix-v2.log`）
- 关闭后 14/22/40 秒：`win=1`、`ui=1`、`hidden=0`、`presented` 链为空，视图树为 Telegram 正常结构（`logs/TGUpdateFix-v3.log`）
- 用户实测：更新页消失后可以立即进入聊天、归档与返回

## 已知限制 / 坑

1. **更新页会先出现约 10～20 秒**。它是模态页，这段时间点击无效是正常的；页面自动关闭后即可使用。
2. **dpkg 在这台设备上装不了本包**：`unable to open '/usr/lib/TweakInject/TGUpdateFix12.dylib.dpkg-new': No such file or directory`（目录存在、可写、可读，Filza 直接 PUT 正常）。因此最终采用**直接放置文件**的方式，dpkg 数据库仍显示 0.2.3（recovery 包）。不要在 Sileo 里重装/升级该包。
3. **大于约 64 KB / 17 个签名页的库没能被 Sonar 加载**：r5/r6（68816 B）在同一构建链、同一签名脚本下，设备上完全没有 ctor 日志；51～52 KB 的 r4 与 TGWitness 正常加载。未定论，只作为约束记录。
4. 原插件 `AntiTGUpdate`（声明最低 iOS 14）在 iOS 12 上找不到目标类后进入 `global mode` 并安装全局 view hook（日志反复 `global mode (class not found)`），已被移出注入目录；它与本修复不兼容。
5. 早期“constructor 没执行 / 日志写不出”是假阴性：当时一直在读已经失效的旧 data container UUID。`docs/研究记录.md` 记录了完整推理链。

## 未采用版本

- `src/experiments/TGUpdateFix-r5.c`：改为 animated dismiss + 状态上报 + 交互修复；设备未加载（见限制 3）。
- `src/experiments/TGUpdateFix-r6.c`：同上但自包含；同样未加载。
- `src/experiments/TGUpdateProbe.c`：只读窗口探测（UIProbe 0.3.0），用于确认更新页期间 `windows=1`。

## 许可证

MIT，见 [LICENSE](LICENSE)。`artifacts/` 里的二进制由上表源码构建。
