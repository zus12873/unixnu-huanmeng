# 音频发闷、拓展坞下游不识别、触摸开机不可用：解决方案

> 2026-12-22 用户批准。基线镜像：`usbhostfix10-dispfix2-audiofix5`。进度写在文末"执行记录"和 `HANDOFF.md`。

## Context

平板现在跑 `usbhostfix10-dispfix2-audiofix5`，有三个问题：

1. **触摸**：开机后一直不可用。
2. **OTG**：拓展坞能插上，但接在坞上的设备不识别。
3. **音乐**：声音不通透、发闷。

USB 已改 10 轮、音频已改 5 轮，多数是"改代码 → 重编 → 上机才知道不对"。这次改成**先一次性取证，定位到具体哪一层，再各改一处**。三个问题的根因目前都**没有确认**，下面写的是线索和判定办法。

目标：触摸开机可用；坞上的键鼠和 U 盘能识别；音乐恢复到 12 月 4–8 日的听感，并有测量数据证明。

## 调查中的新发现

**触摸**
- `usbhostfix8` 开机时触摸能用，只是唤醒后失灵。所以回归范围很窄，主要嫌疑是：
  - `UniXNU-sheng e0405b0` 对 `TouchProbe.cpp` 的改动；
  - `GopFramebuffer 0b9eb64` 新增的 `setPanelOffState()`，它在面板开关时会唤醒触摸线程并向触控芯片发命令；
  - `QcomDwc3` 的两次提交（`dbc4289`、`61bc36d`）。
- `armTouchIrq()` 用上升沿中断。如果开中断时引脚已经是高电平，这一次边沿会丢。唤醒路径补了这个检查，开机路径没有。

**USB**
- **`IOPMrootDomain ChildrenPowerState=0` 被当成了根因，这个解读不对。** 按 XNU 源码 `IOServicePM.cpp`，它只记录"子节点请求了多少供电"，是结果，不能说明电源树没开。
- 现在的强制供电代码自相矛盾：
  - `makeUsable()` 和 `changePowerStateToPriv()` 写的是同一个请求项（`gIOPMPowerClientDevice`），端口驱动自己调用时也写它，会互相覆盖。
  - 直接调 `setPowerState(3)` 绕过了 IOPM，记录的状态和实际状态会不一致。
  - fix10 每 250 ms 重复一次，可能让下游口反复挂起和恢复。
- 参考项目 `breezeczz/UniXNU-caihong`（同版本 macOS，据我们的记录 Hub 已跑通）每个端口只强制一次，不发 IOPM 请求，不重复。
- **同一个绿联坞在这台平板的 Windows 下也不识别**（HANDOFF 12-21 待办）。坞本身、供电或 PD 协商还没有排除。
- **没接显示器也会动 USB3 的 PHY**（代码已确认）。`dp=3` 默认开启，坞一进 DP 模式，`ShengDp.cpp` 的 `runDpDiscoveryLocked()` 就先切 PS5169 和 QMP PHY，之后才判断有没有显示器。这时 USB3 Hub 可能正在枚举，链路会被打断。
- **进 Host 的条件过严**（代码已确认）。`cableChanged()` 要求 UCSI 的"USB"标志为 1。坞进入 DP 模式后，这个标志可能被清掉，Host 会整个退出，坞上设备全部消失。caihong 对外设型伙伴一律进 Host。
- **带供电的坞可能进不了 Host**。坞给平板供电时可能被报成 DFP，现在的代码会当成电脑，切到 Device 角色。

以上几条都是真实缺陷或差异，但哪一条是这次的主因，要等取证。

**音频**
- audiofix5 只把 Dolby 参数退回了 12 月 4 日版本，**其余改动还在**：
  - 音量曲线在 12 月 8 日（`cd88bb`）改过，正好是好听版本的终点。同样 70% 音量，送进 Dolby 的信号高了 13 dB（−19.2 → −6.2 dB），而 Dolby 不知道音量变化（`preg=0`），可能更早触发分频段压缩。
  - `7ed4a70`（12 月 20 日）改了功放的 3 个寄存器位，原厂 Dolby 通路也受影响，没有做过对比。
- 高音单元只有 TLH、BLH 两个，吃的是第 3、4 声道。这两个声道有没有完整高频**从未验证**。如果没有，怎么调 EQ 都会闷。

## 阶段 0：一次性只读取证（用户已同意；不写文件、不改参数、不重启）

SSH 采集，原始输出只放仓库外：

| 项目 | 采集内容 | 需要用户配合 |
|---|---|---|
| 触摸 | `kern.unixnu_disp_diag` 的 `[touch]` 行，隔 5 秒采两次；`kern.unixnu_touch_diag`；HID 服务的 `ioreg` | 第二次采集时手指在屏上滑动 |
| USB | `kern.unixnu_usb_diag`、`kern.unixnu_dp_status`、`ioreg -p IOPower` 与 `IOUSB`、`com.apple.usb` 日志；插坞前、插坞后、坞上插设备后各一次 | 按提示插拔 |
| 音频 | 音量值；`[audio-sync]`、`[audio-io]`、`[audio-service]`、`[amps]` 计数，播放前后各一次 | 放同一首歌 |

**用户能做的对照测试（不用重编）**
1. 坞和同一个设备插到 Mac 上，看是否正常。
2. 坞接上独立供电，再插平板。
3. 换一个普通 USB 2.0 Hub，只接键盘或鼠标。
4. 同一首歌分别用 **37%** 和 **70%** 音量听。37% 约等于旧曲线的 70%。
5. 用 Safari 放同一首歌，和 Music.app 对比。
6. 系统声音设置里把平衡拉到最左、最右，听哪边高音更亮。

**关口**：取证后先报告结论，说明每个问题落在哪一层，再动代码。

## 阶段 1：触摸（最先修，范围最窄）

| `[touch]` 表现 | 结论 | 修法 |
|---|---|---|
| `st<4` 或 `err≠0` | SPI 或固件初始化失败 | 按失败阶段修；重点查与 USB 初始化争用共享资源（`AppsSmmuLock`、RPMh TCS 2） |
| `st=4`，中断数不涨 | 开机边沿丢失 | 开中断后检查引脚电平，已为高就补一次读帧；`restoreScan()` 同样处理 |
| 中断涨，帧数 `fr` 不涨 | 被当成合盖或息屏而丢帧，或帧头无效 | 修 `native_legacy_panel_off` / 合盖状态；面板未就绪时不向触控芯片发命令 |
| 帧数涨，但系统没反应 | HID 或 WindowServer 层 | 查 `HidInputProbe.cpp` 和触摸屏 HID 服务 |

- 在 `[touch]` 行增加 `panel_off`、`lid`、跳过帧数，以后一眼能看出来。
- 如果证据指向 `e0405b0` 或 `0b9eb64`，只回退对应那一段，保留清黑屏修复。

文件：`UniXNU-sheng/package/TouchProbe.cpp`、`BootDiagExport.c`，`UniXNU/drivers/GopFramebuffer/NativeLegacyDisplay.cpp`。

## 阶段 2：拓展坞

先看对照测试 1–3。**如果坞在 Mac 上也不正常，或接供电、换 Hub 后就好了，先查供电和 PD，不改 xHCI。**

### 2.1 按层定位

从下往上查，停在第一个不通过的层，只修那一层。

| 层 | 通过标准 | 看哪里 | 不通过时 |
|---|---|---|---|
| 1 供电 | 坞和设备有电 | 对照测试 2、3 | 查 VBUS 输出和 PD |
| 2 角色 | 伙伴类型正确；插入后切换次数 `n` 不再增加 | `usb_diag` 的 `ucsi=`、`role:` | 改动 A |
| 3 PHY | DP 激活前后，根口一直保持连接 | `dp_status`、`p1/p2`、`retimer=` | 改动 B |
| 4 端口供电 | Hub 下游口稳定在 On，不来回跳 | `ioreg -p IOPower`、`pm=` | 改动 C |
| 5 枚举 | 下游设备能读到描述符，没有 `cc=4` | `ff1:`、`lf1:`、USB 日志 | 改动 D |
| 6 类驱动 | 键鼠、存储驱动已匹配 | `ioreg -p IOUSB`、`diskutil` | 查对应驱动是否预链接 |

### 2.2 改动设计

**A. 角色判断**
- 抽成纯函数，放新文件 `QcomUsbRole.h`，便于主机测试。`cableChanged()` 只负责调用。
- 伙伴是外设（UFP 或带线缆的 UFP）→ 进 Host，不再看"USB"标志。
- 伙伴是 DFP，且走 PD、支持 DP 模式（带供电的坞）→ 用现有的 `ucsi_request_data_host()` 请求一次角色交换，失败就保持原状。它与小米快充认证共用，同一时间只允许一方发起。
- 伙伴是普通电脑或充电器 → 保持现状。
- 明确拔出时立即退出 Host；其他状态抖动等 500 ms 再决定。

**B. DP 与 USB3 共用 PHY 的切换顺序**
- 没有检测到显示器（HPD 为低）时，不切 PS5169 和 QMP，USB3 保持原样。
- 检测到显示器后按固定顺序切：保持 USB3 PHY 复位 → 切模式 → 释放 → 等链路恢复 → Hub 重新枚举一次。
- 坞占用 4 条 DP 通道时，USB3 物理上不可用，只保留 USB 2.0，并先停 USB3 端口再切时钟。
- 如果先进 DP、后进 Host，`superSpeedInit()` 现在会直接返回失败。要改成按当前 DP 模式初始化 USB3。

**C. 端口供电**
- 改用 caihong 的做法：自上而下，每个端口、Hub、设备只做一次成对切换。
- 去掉对端口的 `makeUsable()`、`changePowerStateTo*()` 和 250 ms 重复强制。
- 枚举中的设备不碰；端口重新插拔后才允许再做一次。
- 如果取证显示是上级节点限制了供电，就在那一级修正电源注册，不对下游强制。

**D. 传输与中断**
- 先用镜像里已有的参数对照，不改代码：`usb-max-intrs1=1`（所有事件走硬件中断，和 caihong 的单中断方式更接近）、`usb-ss=0`、`usb-host-quirks`。
- 如果 `usb-max-intrs1=1` 稳定，就设为默认，并删掉 100 µs 轮询。
- 去掉 `ringDoorbell()` 里的 20 ms 忙等，改到工作循环外恢复端口。

**E. 诊断**
- `usb_diag` 增加角色切换历史（时间、原因、UCSI 状态），以及每个 Hub 下游口一行（位置、供电状态、VID/PID、最后错误码）。

### 2.3 上机方式

- 新增可写 sysctl `kern.unixnu_usb_policy`，按位开关 A、B、C，重插坞即生效；设为 0 就是 fix10 的行为。**一个镜像就能逐项对比**，也不占启动参数长度。
- 顺序：无供电坞只接键盘 → 加 U 盘 → 坞接供电 → 坞接显示器 → 正反插和热插拔。
- **临时可用方案**：如果只有 USB3 部分不通，先用 `usb-ss=0` 走 USB 2.0，让键鼠和 U 盘能用，再继续查 USB3。
- **止损**：这一轮仍不通，就停下来和用户讨论是否换方案，不出 fix12。

文件：
- `QcomDwc3`（分支 `local/usb-host-fix-20261221`）：`QcomDwc3.cpp`、`QcomUcsi.h`、新增 `QcomUsbRole.h`、`tests/ucsi_host.cpp`
- `UniXNU-sheng/package/`：`ShengDp.cpp`（`runDpDiscoveryLocked()`）、`ShengBattery.cpp`、`BootDiagExport.c`

## 阶段 3：音频

**先能测量，再改。** 新增 `scripts/audio-response/`（只用 Python 标准库）：生成 20 个 Dolby 频点的阶梯音 WAV，用 Mac 麦克风录音，算出各频点电平。往平板传 WAV 前再问用户。

新增诊断 sysctl，运行时切换，默认不改变现状：
- `kern.unixnu_amp_solo`：只让指定功放出声，确认两个高音单元有没有高频。
- `kern.unixnu_amp_compat`：切换 `7ed4a70` 的 3 个寄存器位。

按顺序排查，确认一项才改一项：

1. **高音单元没有高频** → 修第 3、4 声道的映射或 Dolby 输出矩阵。
2. **37% 明显比 70% 通透** → 把音量同步给 Dolby 的 `preg` 参数；做不到就恢复旧音量曲线，代价是同一刻度声音变小。
3. **寄存器切换有差别** → 原厂通路恢复旧值。
4. **只有 Music.app 发闷** → 转查 `MusicBridge` 的解码输出。
5. 以上都排除后，才重新调 `speaker_landscape` 参数。

播放计数如有重同步、丢帧或空洞，单独修时序，不和音色混在一起。

文件：`UniXNU-sheng/package/AudioProbe.cpp`、`ShengCs35l43.c`、`hal/ShengAudioVolume.h`、`scripts/sheng_stock_audio.py`。

## 阶段 4：构建与上机

- **需要插上 T7**：`/Volumes/12873` 和 `UniXNUBuild` 在写方案时都没挂载。
- 沿用 fix10 的构建命令和 12 GiB 设置，在本机外置盘上构建。
- `GopFramebuffer` 检出停在 `0bf473b`，不是 fix10 用的 `3c25590`。构建时必须用 `--local-module` 锁定，否则会丢掉 dispfix2。
- `QcomDwc3` 工作树在外置盘上，挂载前不要执行 `git worktree prune`。提交本身在本机仓库里，是安全的。
- 三个子系统可以合进一个镜像。触摸和音频各只带一处行为改动；USB 的 A、B、C 由 sysctl 分别开关。
- 打新目录，不覆盖 fix10，随时可以退回。刷机、改启动参数、传文件都逐次问用户。
- 每步更新 `HANDOFF.md` 并单独提交；不推送、不开 PR、不写 AI 署名。

## 验证

**主机测试（先写会失败的用例，再改）**
- 触摸：`check-touch-lid-host.py`，新增"开中断时引脚已为高"和"开机时面板先关后开"。
- 显示：`GopFramebuffer/Test/check-scaled-swap.py`、`check-dpu9-backend-host.py`。
- USB：`tests/ucsi_host.cpp`，新增：
  - 角色：外设且 USB 标志为 0 时进 Host；带供电的坞只请求一次角色交换；抖动 500 ms 内不退出；电脑和充电器行为不变。
  - 供电：每个端口只切换一次，枚举中不碰，重插后可再做一次。
- DP：`check-sheng-dp-host.py`，新增"HPD 为低时不切 PHY"。这个脚本末尾有一处与 `ShengUfs` 相关的旧失败，先记录现状再对比。
- 音频：`check-audio-lifecycle-host.py`、`check-audio-stock-host.py`、`check-cs35l43-host.py`、`check-audio-enhancement-host.py`。
- 通用：`check-log-formats.py`，以及打包前的离线二进制审计。

**上机验收**

| 问题 | 通过标准 |
|---|---|
| 触摸 | 连续 3 次冷启动，进桌面即可点按和滑动；息屏、合盖唤醒各 3 次仍可用 |
| 拓展坞 | 坞上键盘、鼠标、U 盘都出现在 `ioreg -p IOUSB`；U 盘能挂载并读写；坞有无供电、有无显示器四种组合都可用；热插拔 5 次、正反插、插着坞冷启动都正常 |
| USB 不退化 | 直插 T7 仍是 USB3 并能挂载；接电脑和充电器的行为不变；外接显示器仍能出画面 |
| 音频 | 两个高音单元单独测都有高频；修复前后有频响对比数据；用户盲听同一首歌确认不闷；连续播放 10 分钟重同步、丢帧、空洞都不增加 |

没上过机的结果一律标 `Not run on hardware`。

## 本轮不做

- 不合并上游今天的 `UniXNU-sheng#273`：它改的是非 Dolby 通路的麦克风默认周期，我们用的是 10 ms，不受影响。
- 查过上游 `UniXNU/*` 近期的 PR 和 issue，没有这三个问题的现成修复。`QcomDwc3#2`（拓展坞 Host 加固）仍是未合并的 PR，只作参考。

## 执行记录

- 2026-12-22：方案批准，开始阶段 0。
- 2026-12-22：阶段 0 第一轮只读取证完成，详见 `HANDOFF.md` 的 `0-evidence-touch-dock-audio-20261222`。
  - 触摸：唤醒后失灵的根因已定位；睡眠前是否能识别手指还要再测。
  - 拓展坞：第 2、3、4 层通过，停在第 5 层（枚举），对应改动 D。启动参数残留 `usb-host-quirks=0x8400`，要先清掉再复测。
  - 音频：没有可读的计数，等听感对照。
- 2026-12-22：触摸唤醒修复和音频诊断已写好并打包（未上机），详见 `HANDOFF.md` 的 `0-touchfix1-audiodiag1-and-usb-host-pr-20261222`。`kern.unixnu_amp_compat` 本轮未做：还原 `7ed4a70` 需要寄存器默认值，目前没有。
- 2026-12-22：USB Host 已验证部分开出 Draft PR：`QcomDwc3#5`、`UniXNU-sheng#283`。
- 2026-12-22：触摸修复实机通过（冷启动 1 次、息屏唤醒 2 次），合盖和整机睡眠待测。拓展坞在默认参数下仍失败，排除测试参数。
- 2026-12-22：音频排除两项：高音单元有高频输出（听感），播放 204 s 无重同步、无丢帧。
- 2026-12-22：拓展坞根因定位在平台层（USB 设备没有按层级挂进电源树），修复和调音切换开关已打包，待上机，详见 `HANDOFF.md` 的 `0-usbpm1-daptune1-20261222`。
- 2026-12-22：拓展坞修复实机首测通过：插坞冷启动，二级 Hub、网卡、T7 全部识别，无传输错误。热插拔和睡眠待测。
- 2026-12-22：修复一线通换回拓展坞后的 HDMI 黑屏和 USB 失效，已打包待上机，详见 `HANDOFF.md` 的 `0-replugfix1-20261222`。带盘睡眠掉线未解决。
