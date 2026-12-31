# sheng macOS 27.3 待办清单

更新于 2026-12-31（外部核对补充；条目基线 2026-12-24）。这里跟踪本轮审查和当前开发任务。实机记录、构建版本和回退包见 [HANDOFF.md](HANDOFF.md)，旧审查及模拟器崩溃证据见 [12 月 22 日审查记录](docs/TODO-upstream-review-20261222.md)。

- **发布顺序**　先解决 P0，再完成对应功能的 P1 验收。双系统、OTA 的未提交实现仍在变动，动手前核对实际版本。
- **实机顺序**　保留 `chipname1` 回退包。先单独验收 `decclose1`，再做 Chrome 对照。Simulator、虚拟卷组、GPU 改动分开验证。向平板发送任何内容前须取得当次同意。
- **状态**　“待修”有源码依据，“待验证”指尚未确认实机影响或根因，“待上机”指已有实现。完成后勾选并附提交、测试结果或交接条目，区分主机和实机证据。
- **外部核对口径（2026-12-31）**　带“2026-12-31 核对”的条目只核对了公开上游源码、PR 或 Issue，不代表本工作区已同步或已实机验证；未同步到本工作区对应仓库、或未完成实机复测的条目保留未勾选。

## P0 · 数据安全

- [ ] **OTA-01　禁止正常启动项清空 Data**（上游核心已修；残余加固 PR #1 待合入，本地同步待核对）
  `ota-system/publisher/ota-publish.py`、`client/unixnu-ota.py`、`gui/Sources/Engine.swift` 只拒绝 `data-reset=1`。`UniXNU/drivers/RamBlock/NativeRamBlock.cpp` 的 `discardRequested()` 对 1 和 2 都会重建可写覆盖层。三端统一拒绝普通 `args` 中的 `data-reset`，只保留明确确认的安装菜单 `confirm_args`。验证两种重置值、缺失或错误的默认项、默认指向安装项、正常启动及手动确认菜单。核对 `data-persist`、`log-reserve` 变化对旧数据的影响。
  2026-12-31 核对：公开 `zus12873/UniXNU-Updater@c8c9c8b` 已包含 publisher/client/GUI 三端核心修复；残余加固见开放 PR <https://github.com/zus12873/UniXNU-Updater/pull/1>（confirm 豁免收窄、data-persist 0→N、verify TOML 语义、测试）。本工作区 `ota-system/` 未纳入 git，需先同步并跑验收后再勾选。
- [ ] **UFS-01　统一双系统刷写、选根与读日志目标**（待修，阻塞无人值守刷写）
  `UniXNU-sheng/scripts/run-sheng-unattended.sh` 默认写 `userdata`，`drivers/ShengUfs/RootLayout.h` 默认优先选 `macos`。整分区写入要求显式指定目标，校验 GPT、容量、镜像清单及 `ufs-part` 一致。同步 `build-userdata-root-image.py`、`package/linux-log/init`、`scripts/read-sheng-log.py`。模拟等大分区、目标缺失或冲突时，断言没有刷写。禁止设槽位 b 为活动槽位，按本机规则只在 a 的重试次数 ≤ 4 时补回。

## P1 · 双系统与更新可靠性

- [ ] **OTA-02　更新中断后保留完整备份**（待修）
  `gui/Sources/Update.swift` 和 `client/unixnu-ota.py` 重试时会先删旧备份。持久化更新阶段，恢复前保留原始备份，回退前预检整套文件。修复 Swift 忽略恢复错误却提示成功的问题。GUI、CLI、后台更新互斥，写入期间防止正常退出。模拟每个文件替换后中断、重试、备份尾部损坏和恢复写失败，确认可恢复到一致版本且提示准确。长期评估双目录切换。
- [ ] **OTA-03　限制认证信息的发送范围**（上游已修，待本地同步核对）
  `gui/Sources/Core.swift` 与 Python 下载器在 `auth_hosts` 和 `base_url` 均为空时允许任意候选主机使用令牌。仅向明确授权的源站发送，重定向后重新判断。用本地测试服务验证源站、镜像、跨站跳转和未配置授权主机四种情况。
  2026-12-31 核对：`c8c9c8b` 的 `Core.swift`/`unixnu-ota.py` 已默认拒绝未授权发送；`test_ota_acceptance.py::test_06_ota03_auth_token_scope_and_redirects` 覆盖授权主机、裸主机仅 HTTPS 443、跨站重定向剥离 Authorization、`auth_hosts:null` 不回退 `base_url`。本地 `ota-system` 同步前保留未勾选。
- [ ] **OTA-04　确认目标为本机 macos_esp**（待修）
  `gui/Sources/Engine.swift`、Python `find_esp()` 会优先选中带 `unixnu.toml` 的已挂载 FAT 卷。核对内部设备来源、分区身份和根镜像。模拟外接启动盘、多个候选和缺少内部 ESP，无法唯一确认时零写入。
- [ ] **OTA-05　隔离安装器测试**（上游已修，待本地同步核对）
  `client/Install-OTA-Updater.command` 中两个环境变量的 `$` 被转义，跳过 `launchctl` 和暂停的选项失效。修复变量展开，在 `tests/test_ota_e2e.py` 的临时 HOME 用例中隔离 `launchctl`，验证不会操作登录用户的后台任务。
  2026-12-31 核对：`c8c9c8b` 的安装器已正确展开 `${UNIXNU_OTA_NO_PAUSE:-0}`/`${UNIXNU_OTA_SKIP_LAUNCHCTL:-0}`；安装器测试使用受限 PATH、临时 HOME 与 `launchctl` 桩，`SKIP=1` 不调用、`SKIP=0` 只调用桩、`NO_PAUSE=1` 不暂停。本机无 macOS 运行环境，未重跑该 Darwin 测试。
- [ ] **OTA-06　统一发布端及两套客户端的验收样本**（待补测试）
  覆盖升级、降级、缺文件、根镜像不匹配、GPU addon 兼容性、启动参数超长、空间不足和 OTA-01 至 OTA-05 的错误路径。确认拒绝时受保护文件、原版本和完整备份保持不变。
- [ ] **UFS-02　防止日志预留量计算下溢**（上游修复 PR #30 OPEN，尚未合入）
  `UniXNU-sheng/drivers/ShengUfs/NativeUfs.cpp` 的 `native_ufs_log_open()` 在无符号减法前检查预留量与分区大小，核对日志、导出区和根镜像保护区。覆盖预留量大于或等于分区、保护区差一块，均应拒绝打开写窗口。
  2026-12-31 核对：修复已提 <https://github.com/UniXNU/ShengUfs/pull/30>（`cda4ec51`，OPEN，2026-12-30）；上游 `main` 仍含旧的无符号下溢路径，故本条保持未勾选。
- [ ] **UFS-03　ESP 整笔请求先做边界检查**（待修）
  `NativeUfsEsp::doAsyncReadWrite()` 目前按片检查，后片越界时前片可能已经写入。乘 512 和分片前校验整个范围。验证跨片越界零写入、非对齐写保留邻接扇区、Data／日志／ESP 三个写窗口互斥，把 `tests/EspLayout.cpp` 纳入主机检查。
- [ ] **UFS-04　让双系统版本可复现**（待集成）
  设备仓 `b1bbf0e` 固定 `ShengUfs d9cdb02`，本地 `042be35` 才有专用分区选根，ESP 驱动及测试仍有未提交改动。完整提交驱动、测试与配套脚本，更新依赖指针或构建清单，验证干净检出可复现单系统和双系统布局。

## P1 · 视频与显示稳定性

- [ ] **VT-01　验收 `decclose1`**（已打包，待上机）
  镜像 `QcomIris 5d78a21`，独立修复分支 `1a355eb`，见交接 `0-decclose1-20261224`。Chrome 快速切换视频至少 30 次，加载 4K HEVC 时关闭、反复开关多标签页，复测 Safari、AirPlay 和锁屏视频。确认后续视频仍能播放，逐会话核对 `dinv` 剩余帧非零时后续有 `-dec`，记录队列发送失败和解码线程阻塞情况。
- [ ] **VT-02　消除工作线程退出与会话释放竞争**（源码风险，待验证）
  `QcomIris-pr-decode-close/kernel/VtHost.cpp` 的 `workerMain()` 清除 `workerRunning` 后解锁再唤醒，`stopWorker()` 在锁外读取状态。统一退出与最后一次访问的锁保护，覆盖主动关闭、空闲退出和驱逐并发，验证会话释放后工作线程不再访问它。
- [ ] **VT-03　收齐关闭时尚未应答的请求**（待补边界）
  `endSession()` 和 `teardown()` 可能清掉尚未回复的 `finishWanted`。覆盖 `dfin → dinv`、`dfin → -dec`、设备报错、`Demt` 延迟回复、同步和异步混合、4K HEVC 及 P010。每个需回复的请求和每个异步帧只完成一次，接收线程不等待客户端回包。
- [ ] **VT-04　处理完成通知入队失败**（待修）
  `VtHost.cpp` 的 `dropOutstanding()` 在发送前移除帧，`VtParavirt.cpp` 入队可能失败。明确失败时的待交付状态或会话终止路径，补传输失败计数和队列满测试，验证没有静默丢帧或无限等待。
- [ ] **VT-05　统一视频日志环容量**（同步新版 QcomIris 前）
  启用 `QCOM_IRIS_HEAP_TABLES` 时新版 `vt_host_trace` 只有 8 项，`UniXNU-sheng/package/BootLog.c` 仍按 64 项读取。共享容量定义或提供读取接口，验证两种配置和环绕读取。`decclose1` 仍为 64 项。
- [ ] **GPU-01　复现 Chrome 雪花和导航栏绘制错误**（Issue #4 已定位到 FastSync；NativeMetal PR #155 已合入上游，待本工作区复测）
  默认基线、仅开 `NATIVE_METAL_SPLIT_ALL_BARRIERS`、仅开 `NATIVE_METAL_DISABLE_FAST_SYNC`、仅禁用 UBWC、禁用 Skia Graphite、禁用硬件视频解码分别对照。每组完全退出再启动，核对 GPU 进程参数、实际解码器和编码格式，同一视频实际播放至少 20 分钟。分别记录视频区域、空白标签导航栏和整屏异常，截图与外部录像对照。此前双开同步选项的短时观察不能归因。
  2026-12-31 核对：[Issue #4](https://github.com/zus12873/unixnu-huanmeng/issues/4) 报告 Chromium/Electron 白/黑块来自 NativeMetal FastSync（关闭 FastSync 后 0/48 轮花屏，其余开关未消除）；NativeMetal [PR #155](https://github.com/UniXNU/NativeMetal/pull/155)（zus12873，2026-12-29 合入，merge commit `2ff51c48`）修复 A740 纹理屏障与 SYSMEM fast-clear 同步，PR 说明称 Chrome 159 在关闭两处快捷路径的构建上通过慢速视觉检查，FastSync 保持开启。该 PR 与 Issue #4 高度相关但不完全等价；需先在包含 #155 的构建上按 Issue #4 方法复测（12GB/16GB、Chrome/ZCode/抖音）后再勾选。
- [ ] **GPU-02　保证 DPU9 扫描缓冲切换期间读到一致状态**（并发风险，未证实与花屏有关）
  `UniXNU-sm8550-common/kits/Sm8550Platform/dpu/Sm8550Dpu9Sync.h` 中读线程先看到旧 live，晋升后又看到已清空的 staged，可能漏判新缓冲忙。补确定性交错测试，覆盖锁存前、中、后及多图层。验收时确认新缓冲持续受保护、旧缓冲仅在锁存后释放、等待者能及时唤醒。

## P1 · Simulator

- [ ] **SIM-01　独立验证通用系统库挂载**（`UniXNU 796368ae` 已实现，待上机）
  `decclose1` 未包含此补丁。保持 `owner-vg-vfs=0`，核对 `/usr/lib/system` 下 kernel、platform、pthread 三份库的实际来源与 arm64 架构，确认 Cryptex 视图未变。仅有 `mount 0, probe 0` 不足以验收。检查 `launchd_sim`、模拟器 `Booted`、SpringBoard、简单应用、AMFI `-420` 和正常重启时的卸载行为。

## P2 · 稳定性与工程维护

- [ ] **GPU-03　补齐 NativeMetal 并行编码器提交保护**　`NativeMetal/objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm` 等待 250 ms 超时后仍可能在子命令回放前提交。覆盖超时、最后一个编码器结束和并发提交，验证无提前回调、漏绘制或挂起。
- [ ] **GPU-04　追踪内屏偶发黑闪**　按交接 `0-flickdiag1-20261223` 记录 `i1/i2`、`uerr`、`mdp_khz` 和实际缓冲格式。切换压缩扫描后确认缓冲已重建，分别测试接坞与未接坞。
- [ ] **VT-06　稳定编码器主机测试**　`tests/vthost_host.cpp` 的 `sawStrideScanline`、`sawFrameRate` 断言偶发失败。核对异步固件处理时序，等待明确的处理完成条件，连续运行并保留原断言。
- [ ] **VFS-01　修复虚拟卷组边界**　`UniXNU 2fcc75f3` 默认关闭。处理强制卸载失败后 `active` 未恢复、`sys_base` 低位 inode 在目录枚举与属性查询中不一致。SIM-01 后独立验证 `stat`、`getattrlist`、目录枚举、`fsgetpath`、Finder、App Store 和重启。
- [ ] **NET-01　定位 iPhone 即时热点**　核对 `identityservicesd` 注册状态和 CompanionLink 的 Host Count，再评估蓝牙身份广播及 `QcaBluetooth#8`、`UniXNU-sheng#192`。已开启的热点能够被发现。
- [ ] **PWR-01　区分接电自动开机和 fastboot 标记**　仅在断开坞和充电器后做关机对照。结合 PMIC 开机原因、按键、PSCI 和固件版本判断。当前 `BootLog.c` 的 `boot_reset_arm()` 仅在 `autoreset` 非零时主动写入 bootloader 标记，单开 `uefi-watchdog` 不触发该写入。
- [ ] **AUD-01　复测中高音量发闷**　相同曲目和响度下比较原厂调音、`speaker_landscape` 与降低输入电平，记录削波、静音及听感。
- [ ] **SYS-01　分析后台崩溃和功耗**　按崩溃栈归类 `CacheDeleteExtension`、`spotlightknowledged.updater`，对照 Spotlight 索引期间和结束后的温度、负载及空闲功耗。
- [ ] **BUILD-01　隔离构建并固化来源**　`scripts/build-12g-release.sh` 为并发构建隔离输出和缓存、保护同目录写入。记录实际仓库及覆盖依赖版本、工作树差异、最终启动参数、镜像哈希、Data 布局和回退包。替换 `scripts/freeze-baseline-manifest.py` 中已删除的 DP 工作树路径。
  2026-12-31 核对：脚本中已删除的 `UniXNU-sheng-feat-usbc-dp` 引用已改为 `UniXNU-sheng`（去掉重复的 dry-run/清单行）；`python -m py_compile` 与 `--help` 通过，完整工作区生成依赖本机嵌套仓库与 macOS 环境、本轮未跑；并发构建隔离和来源固化仍未做，本条保持未勾选。
- [ ] **DOC-01　整理历史交接记录**　保留最新基线和验证入口，归档旧构建与已被更正的判断。后续在本清单更新状态，详细证据按问题归档。

## P3 · 长期方向

- [ ] **VT-07　评估硬件编码**　先处理 VT-05、VT-06，再评估 `QcomIris b42b99f` 的编码实现，验证 AirPlay 兼容性、时延、功耗与回退。
- [ ] **CAM-01　摄像头**　沿用 [摄像头路线图](docs/superpowers/plans/2026-12-03-cd86-sleep-fingerprint-pen-camera-roadmap.md)，评估 SM8550 CSI、Spectra 和传感器支持。
- [ ] **NPU-01　Hexagon 与 CoreML 适配评估**　沿用 12 月 22 日审查记录，先核对 CDSP、FastRPC、HVX/HMX 与上层接口的兼容性。
- [ ] **PERF-01　游戏性能与画质**　显示稳定后再推进 [A740 性能计划](docs/superpowers/plans/2026-12-15-sheng-a740-cp2077-30fps-plan.md)，独立跟踪 MTLFX 砖纹、帧时间及持续功耗。

## 已验证或转观察

- [x] `chipname1` 已验证芯片与显卡名称、坞上切分辨率。保留实际可用内存读数，USB 断开若复现再记录插头方向和线缆状态。
- [x] 一线通换坞、USB Hub 下游枚举、低速键盘重连及触摸唤醒主要路径已有实机通过记录。Windows 坞识别已恢复，原因未确定。
- [x] 12 月 22 日清单中的主要上游同步已按 `0-upsync1-20261223` 处理。保留本机 keybag 回退兼容策略与 Spotlight 设置。
