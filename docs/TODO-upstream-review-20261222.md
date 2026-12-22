# UniXNU 上游审查项核查与本地待办（2026-12-22）

> 核查基准时间：2026-12-22 08:45 (UTC+8)（09:00 UTC+8 复核上游 6 仓 HEAD 无变化；P1 两项与实机唤醒问题均已在本地完成修复与 host 单测）
> 本地工作区基线：`macos_on_mipad6spro @ cd5ea2a`、`UniXNU @ 7b998687`、`UniXNU-sheng @ 6dd7b4b`、`NativeMetal @ 3093b23`、`Adreno740 @ 0bd6c5e`、`UniXNU-sm8550-common @ 507be68`
> 上游基线：`UniXNU/UniXNU @ 6281515`、`UniXNU/UniXNU-sheng @ 70a7880`、`UniXNU/NativeMetal @ 7b8620c`、`UniXNU/AppleKeyStoreState @ f08daaa`、`UniXNU/Adreno740 @ 0bd6c5e`、`UniXNU/UniXNU-sm8550-common @ 507be68`

---

## P1：本地优先修复（真实存在、影响日常显示/GPU 稳定性，且上游尚未修复）

### [x] 1. 修复 DPU9 旧显示缓冲区提前释放（原审查第 8 项）— 已本地修复（`UniXNU-sm8550-common @ 7496bd5`、`UniXNU-sheng @ e0405b0`）
- **位置**：`UniXNU-sheng` → `ShengDpu9Backend.cpp`（约 `654-663` 行）
- **核查结论**：**真实存在（已在本地 host mock 复现：`latched=0, old_key_busy=0, new_key_busy=1`）**。当前在写完新地址、尚未确认硬件完成 FLUSH/vsync latch 前就将旧缓冲区状态释放，存在 GPU 提前覆写正在扫描输出帧的风险（可能引发花屏/闪回旧帧/撕裂）。
- **上游进度**：未修复（`UniXNU-sheng @ 70a7880` 无相关改动，无在途 PR）。
- **修复方向**：
  - 将旧 buffer 的 `retire/release` 延后到确认硬件 latch（vblank / FLUSH clear）之后。
  - 保留 pending/active 双槽位追踪，避免在 `latched == 0` 时释放 `old_key`。
  - 补充 host 单元测试覆盖 `commit -> pre-latch -> post-latch` 状态迁移。

### [x] 2. 修复 GPU / DPU9 扫描输出释放唤醒断链（原审查第 9 项）— 已本地修复（`UniXNU-sm8550-common @ 7496bd5`、`UniXNU-sheng @ e0405b0`、`GopFramebuffer @ 0b9eb64`）
- **位置**：
  - `UniXNU-sm8550-common` → `Sm8550Dpu9Sync.h`（约 `135-157` 行）
  - `UniXNU-sheng` → `ShengDpu9Backend.cpp`（约 `715-718` 行）
  - `Adreno740` → `NativeAdrenoPublish.cpp`（约 `1121-1137` 行）
- **核查结论**：**真实存在**。`waitCoord.waiters` 计数器与实际等待路径脱节，导致 `waiters` 恒为 0，`native_dpu_scanout_released()` 跳过唤醒，等待侧退化为 250 ms 轮询/超时睡眠，直接拉高帧延迟与卡顿风险。
- **上游进度**：未修复（`UniXNU-sm8550-common @ 507be68`、`Adreno740 @ 0bd6c5e`、`UniXNU-sheng @ 70a7880` 均无改动，无在途 PR）。
- **修复方向**：
  - 打通 `Adreno740` 等待路径与 `Sm8550Dpu9Sync` / `ShengDpu9Backend` 的 waiter 计数与 `thread_wakeup` 语义（或取消对失联 `waiters` 计数的错误短路判断）。
  - 确认在 `dpu-vblank=1` 与非 vblank 模式下都能及时唤醒，不再落入 250 ms 盲等。
  - 补充同步原语 host 单测。

---


### [x] 实机唤醒异常修复（2026-12-22 08:47 实机现象：`to_boot=1` 闪苹果加载画面 + `wake=3/2/1/1` 触控失灵）
- **本地提交**：`GopFramebuffer @ 0b9eb64`、`UniXNU-sheng @ e0405b0`
- **根因与修复**：
  - **闪苹果加载画面**：`NativeLegacyDisplay.cpp` 在 blank swap（原 1862 行）、copy fallback（原 1980 行）和 `stop()` 中先调 `directToBoot()` 将 DPU 切回从未清空的 boot GOP framebuffer（`kBootIova`），再填黑/拷帧。已改为 blank swap 先填黑 + `dsb sy` 再 `directToBoot()`，并在 `directToBoot()` 内部增加 `bootFbCleared` 守卫，首次切回前强制清空为黑屏。
  - **唤醒后触控失灵**：① `TouchProbe.cpp` 在 `TouchDisplayWake` 走 `!healthy -> restoreScan(true)` 后直接 `continue` 跳过了 `touch_lid_feed_step` 与 `syncModes()`，且未清理重载期间锁存的 TLMM IRQ / 检查已拉高的上升沿引脚；已改为清 IRQ 锁存、若引脚已拉高即补发 `TouchFrameReady`，并继续走完 `lidFeed` 与 `syncModes()`。② `NativeLegacyDisplay.cpp` 翻转 `native_legacy_panel_off` 时此前从未通知 `TouchProbe`，已通过 `setPanelOffState()` 在状态变化时调用弱符号 `sheng_touch_lid_changed()` 立即唤醒触控线程。
- **构建状态（2026-12-22 18:10 UTC+8 更新）**：已叠加 `usbhostfix10`（`QcomDwc3 @ 61bc36d`，Hub 下游端口平衡电源状态 3 + 清除 `GUCTL3.SPLITDISABLE`）与 `dispfix2`（`GopFramebuffer @ 3c25590`、`UniXNU-sheng @ 3d79b0b`）重编 12G RELEASE（`release-build-fix10-dispfix2-audiofix5.log`），离线审计全部 PASS，打包至 `/Volumes/12873/sharkywoa_work/macos-27-stage-usbhostfix10-dispfix2-audiofix5-12g-20261222/`（`boot-12gb.img` `339cfcaa…`，`payload.img` `7602d5ab…`，sealed `kernel.macho` `5af583ab…`）；尚未实机验证。
- **构建状态（2026-12-22 12:02 UTC+8 更新）**：已连同 Hub 下游 `cc=4` 修复（`QcomDwc3 @ dbc4289`）构建 12G RELEASE（`release-build-fix9-dispfix1-audiofix5-r2.log`，`--local-module` 锁定 `GopFramebuffer @ 0b9eb64`），离线二进制/启动镜像审计全部 PASS，已打包至 `/Volumes/12873/sharkywoa_work/macos-27-stage-usbhostfix9-dispfix1-audiofix5-12g-20261222/`（`boot-12gb.img` sha256 `0ab0a266…`，`payload.img` sha256 `6b809c49…`）；尚未实机验证。

## P2：本地评估与增量同步（低紧迫度或已大部分缓解）

### [ ] 3. 补全 NativeMetal 命令缓冲提交竞争的剩余边界（原审查第 6 项）
- **位置**：`NativeMetal` → `NativeAdrenoMetalV2.mm`（上游 `24d1597` 对应 `27373-27388, 37569-37615`）
- **核查结论**：上游确有该问题，但本地 `3093b23` 已有 `_prepareCommitForOpenRenderPassOutDeferred:` 并将 `_renderEncoderBusy` 保持到 resolve blit 结束，主路径已缓解；仅剩超时回退路径与并行 encoder 场景的边界缺口。
- **上游进度**：未修提交竞争，但上游 `NativeMetal` 已推进到 `7b8620c`（合入 PR #95 RW buffer 一致性/A750 优化、PR #96 并行 shader 编译）。
- **行动项**：同步/评估上游 `NativeMetal @ 7b8620c` 时一并补齐超时回退与并行 encoder 同步边界。

### [ ] 4. 评估同步今天凌晨上游新合入的 sheng/主线改进
- `UniXNU @ 6281515`：
  - PR #418：默认关闭 Spotlight 索引
  - PR #420：prelink `smbfs`
  - PR #421：升级 `NativeMetal` 至 `7b8620c`（并行 shader 编译 + v500–v503 修复）
- `UniXNU-sheng @ 70a7880`：
  - PR #274：接入软件 keybag 回调并在 macOS 27.3 启用 `aks-keybag=1`
  - PR #279：在 macOS 27.3 启用 `dpu-vblank=1`
  - PR #281：新增 `kern.unixnu_als_diag`

---

## P3：仅跟踪上游（本地影响极低或非阻塞）

- [ ] **原审查第 1 项**：上游 `macos.yml` 缺 `--os`（Issue #392 仍 open，上游未修；本地脚本不依赖该 CI）。
- [ ] **原审查第 2 项**：Secure Enclave / CryptoKit P-256（Issue #413 仍 open；`AppleKeyStoreState @ f08daaa` 已补 macOS 27.3 keybag/FileVault selector，但 `refKeyEnabled()` 与非对称 P-256 仍未支持；且原审查对 selector 43 因果链未证实）。
- [ ] **原审查第 3 项**：Docs CI VitePress 内存耗尽 — **上游已部分修复**（PR #419 `f897a13` 将 Node 堆调至 8192 MB，`docs.yml` 已过，`sync-devices.yml` 仍待上游跟进）。
- [ ] **原审查第 4 项**：`fetch-sheng-dts.py` 缓存未绑定 commit 且无重试（上游未修；本地开发低影响）。
- [ ] **原审查第 5 项**：`components.toml` 与 git submodule 版本偏差（上游未修；本地构建以实际 submodule/deps 为准）。
- [ ] **原审查第 7 项**：`ShengDpu9Backend.cpp` 动态刷新率 / VFP DCS 桩实现（上游未修；按需再做）。

## Hub 下游 `cc=4`（2026-12-22）

- [x] 本地修复 `QcomDwc3 @ dbc4289`：默认 quirks `0x40e`（bit10 HS Hub 稳定项）、`walkHostTreePower` 不再在枚举期抢改 Hub 下游口/未枚举设备电源态、`ir1` 排空空转修复、USB 2.0 根口 `p1` U3 唤醒兜底。已编入 `usbhostfix9-dispfix1-audiofix5` 12G RELEASE 并通过离线审计；待实机验证，未推送上游。

## dispfix1 开机卡苹果 Logo（2026-12-22）

- [x] 根因：`dpu9ScanoutReleased()`（`ops->scanoutReleased` hook）反调 `native_dpu_scanout_released()`，后者又调用该 hook，首帧 latch 时互相递归导致内核栈溢出。
- [x] 本地修复 `UniXNU-sheng @ 3d79b0b`（hook 不再反调）+ `GopFramebuffer @ 3c25590`（`latchTick()` 统一走 `native_dpu_scanout_released()`）；host 单测全部 PASS。
- [x] 已重编 `usbhostfix9-dispfix2-audiofix5` 12G RELEASE 并离线审计 PASS，打包至 `/Volumes/12873/sharkywoa_work/macos-27-stage-usbhostfix9-dispfix2-audiofix5-12g-20261222/`（`boot-12gb.img` sha256 `9f653f94…`，`payload.img` sha256 `138afb64…`）；尚未实机验证，未推送上游。dispfix1 请勿再刷。

---

## P2 / 长期探索：高通 Hexagon NPU → Apple CoreML / ANE 开源桥接移植评估（2026-12-22）

### [ ] 评估将 `sqlsec/Snapdragon-Hackintosh` 的 Hexagon NPU + CoreML/ANE 4 层桥接移植到小米平板 6S Pro（`sheng` / SM8550）
- **参考仓库**：`sqlsec/Snapdragon-Hackintosh`（非内核硬解 Apple HWX 机器码，而是 4 层全栈开源桥接）
- **核心架构（4 层）**：
  1. `tools/stage1-kc/native-cdsp/`：XNU 内核 CDSP + QTEE PAS + FastRPC 驱动
  2. `tools/cdsp-npu/npu_skel.c` + `npu_hmx*.h`：运行在高通 Hexagon HMX/HVX 上的自研开源算子库
  3. `tools/cdsp-npu/npud/x1e_npud.c`：多进程 NPU 调度守护进程
  4. `tools/cdsp-npu/ane_bridge/` + `ane_system/x1e_aned.mm`：用户态桥接 `Espresso` / `CoreML` 图编译并接管 `aned`（另含 `ggml-x1e-npu` 支持 `llama.cpp`）
- **参考实测收益（原作者 X1E）**：中英文实况文本 `832.5 -> 630.0 ms`、超分热态 `25.75 -> 10.41 ms`、Geekbench Metal `+8.05%`。
- **待评估行动项（针对 `sheng` / SM8550）**：
  - [ ] 核对 SM8550 CDSP 固件加载 / QTEE PAS / FastRPC 与 X1E 的差异，以及 Hexagon ISA（HVX/HMX 版本）兼容性。
  - [ ] 评估 `native-cdsp` 接入现有 `UniXNU` / `UniXNU-sheng` 内核与 `aned` 用户态桥接在 macOS 27.3 上的适配成本与稳定性。
