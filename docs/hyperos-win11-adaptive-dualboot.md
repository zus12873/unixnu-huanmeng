# 小米平板 6S Pro（`sheng` / SM8550）HyperOS 3 + Windows 11 26H2 自适应双系统完整方案

- **实机验证日期**：2026-12-15 ~ 2026-12-16
- **实机验证设备**：Xiaomi Pad 6S Pro 12.4（`sheng`，SM8550，`12 GB + 512 GB`）
- **验证状态**：**双系统实机验证全部正常**（HyperOS 3 `OS3.0.305.0.WNXMIXM` 与 Windows 11 Pro 26H2 ARM64 均正常启动、50:50 自适应分区与星夜毛玻璃双系统启动菜单实机生效）
- **开源协议隔离说明**：`SharkyWoA/UEFI-sheng` 与 `SharkyWoA/SharkyWoA-sheng` 为 AGPL-3.0 衍生项目，所有双系统固件与安装器代码严格隔离在独立的个人 fork 仓库，**绝不混入 BSD/APSL 的 UniXNU（macOS）仓库**；本文档仅记录完整方法、架构设计与交付 SOP。

---

## 1. 配套源码仓库与分支

| 仓库 | 分支 | 核心内容 |
|---|---|---|
| [`zus12873/SharkyWoA-UEFI-sheng`](https://github.com/zus12873/SharkyWoA-UEFI-sheng/tree/feat/adaptive-dualboot) | `feat/adaptive-dualboot` | 单镜像动态内存（8/12/16/24 GB）UEFI + `3048×2032` 星夜毛玻璃 `幻梦OuO` 双语启动菜单 + GitHub Actions 自动编译（已绿灯：`runs/49544874880`，`c4ff4a3`） |
| [`zus12873/SharkyWoA-sheng`](https://github.com/zus12873/SharkyWoA-sheng/tree/feat/adaptive-dualboot) | `feat/adaptive-dualboot` | 按比例自适应 GPT 分区引擎（`gen_dual_gpt.py`）、尾部 9 GiB `winstage` 首启零拷贝回收、跨 ROM 受保护分区尺寸校验（`--verify-sizes` / `--base-gpt`）、Windows 桌面一键切回澎湃工具（`Switch-ToHyperOS.bat`）与完整 SOP（`50a3b20`） |

---

## 2. 方案四大核心设计

### 2.1 单镜像动态内存适配（告别 8 / 12 / 16 GB 分开编译）
- **三级内存推导链路**（`UEFI-sheng/Library/MemoryMapLib/MemoryMapLib.c`）：
  1. **Tier 1（ABL FDT 多节点扫描）**：扫描全部 `/memory*` 节点并扩大工作数组至 `SHENG_WORK_LIMIT=256`，切割前排序合并碎片，跳过非 `DXE Heap` 描述符冗余切分（防止触发 `MAX_ARM_MEMORY_REGION_DESCRIPTOR_COUNT=128` 静默回退），并强制守护 16 GB 机型的 `[0xBFCBFF000, 0xBFCC00000)` 保留页与低端 `[0x8B8700000, 0x8C0000000)` 切口。
  2. **Tier 2（SMEM v12 Item 402 回退）**：同款排序合并 + 硬件保留区守护。
  3. **Tier 3（静态保底）**：安全回退至 8 GB 已知可用区间，避免异常黑屏。
- **SEC → DXE 硬件摘要交接**（`ShengHwInfo.h` + `ShengPlatformSecLib.c`）：SEC 阶段在固定地址 `0xA760C000` 写入魔数校验的 `SHENG_MEM_SUMMARY`，供 DXE 启动菜单实时展示真实物理内存与 UFS 总容量（如 `12 GB 内存 · 512 GB 存储` 或 `16 GB 内存 · 1 TB 存储`）。
- 同一份 `UEFI-sheng.img`（`1,032 KiB`）与 `SILICIUM_UEFI.fd`（`3.00 MiB`，FV 富余 `2,140.9 KiB`）通刷自用 `12+512` 与客户 `16+1TB` 设备，零重编。

### 2.2 按比例自适应硬盘分区与 9 GiB 尾部回收
- `installer/gen_dual_gpt.py` 在 Fastboot 阶段自动读取实机 `userdata` 容量并支持 `--ratio 50:50` / `40:60` / `30:70` / 自定义比例（默认 `--ratio-basis total`，将 Android 固定系统分区计入 HyperOS 侧总配额，确保整盘真正按比例分配）。
- **Tail 尾部布局（默认 `--stage-layout tail`）**：
  - `part29 userdata` → `part30 winesp (512 MiB FAT32)` → `part31 win11 (NTFS)` → `part32 winstage (9 GiB FAT32)`；
  - Windows 首次进入桌面并通过校验后，`WinShengInit.ps1` 自动删除 `part32 winstage` 并无损扩展 `C:`，完整回收 9 GiB。
- **跨 ROM 防护**：刷写 `partition:0` 前自动核验 `super` / `rescue` / `metadata` / `devinfo` / `misc` 五项受保护分区字节数（`--verify-sizes`）；若目标机 ROM 模板与内置 OS3.0.303.0 不同，支持通过 `--base-gpt <lun0_gpt.bin>` 直接继承客户机原生 GPT 与 Disk GUID。

| 分区（50:50 `total` + `tail`） | `12 GB + 512 GB` 实机实测 | `16 GB + 1 TB` 自适应规划 |
|---|---|---|
| `part29 userdata`（HyperOS 用户区） | `233.45 GiB`（含系统 `245.26 GiB`） | `462.85 GiB`（含系统 `474.65 GiB`） |
| `part30 winesp`（EFI） | `512 MiB` | `512 MiB` |
| `part31 win11`（Windows C 盘） | `235.75 GiB` → 回收后 **`244.76 GiB`** | `465.15 GiB` → 回收后 **`474.15 GiB`** |
| `part32 winstage`（安装暂存区） | `9.00 GiB`（首启自动合并回 `C:`） | `9.00 GiB`（首启自动合并回 `C:`） |

### 2.3 3048×2032 原生星夜毛玻璃双语启动菜单（`幻梦OuO` IP 定制）
- 纯整数零浮点、零堆内存 GOP 帧缓冲渲染内核（`SharkyBootMenu.h`）：
  - **星夜雪山壁纸 + 实时毛玻璃**：`gen_boot_menu_bg.py` 将 3:2 夜景原图烘焙为 `610×406` 4×4 Bayer 抖动 RGB565（`SharkyBootMenuBg.h`，消除夜空色带，LZMA 压缩约 88 KiB）；卡片与功能胶囊内实时执行 4-tap 双线性 Kawase 模糊实现真实磨砂玻璃透底效果。
  - **个人 IP + 实时时钟**：左上角圆形头像（`SharkyBootMenuBrand.h`，`160×160` RGB565 + 解析圆弧银边）与 `幻梦OuO`；右上角经 `gRT->GetTime()` 读取硬件 RTC 时钟（中文模式下对 Qualcomm UTC RTC 自动折算 UTC+8，未校时自动隐藏）及预留交互图标位（后续计划接入分钟刷新 + 语言/倒计时设置持久化）。
  - **交互与零闪烁刷新**：堆叠宽幅发光毛玻璃卡片、同行 `[★ 默认]` 徽章、右侧 SDF 圆形对勾指示器、10Hz 零闪烁圆形进度环倒计时、一体化毛玻璃功能胶囊（`切换默认系统 | Fastboot 线刷 | 关机`）与底部实体圆角键帽提示；支持音量键 + 电源键与 USB-C 外接键盘，并在 `winesp:\sharky-boot.cfg` 持久化默认系统、语言与倒计时。
  - **更换品牌素材**：替换 `UEFI-sheng/Resources/brand_avatar.jpg` 与 `Resources/brand_bg.jpg` 后运行 `uv run --with pillow python3 scripts/gen_boot_menu_brand.py` 与 `gen_boot_menu_bg.py`，推送触发 GitHub Actions 约 4 分钟即产出新固件。

### 2.4 单槽双系统驻留 + Windows 桌面一键切回澎湃
- **单槽多系统修补（`--flash-uefi dualboot`）**：在 WinPE 阶段使用 `WinShengUefiFlash.exe --dualboot` 将原厂 HyperOS `boot_a` 内核与 `BootShim.Dualboot.bin` + `SILICIUM_UEFI.fd` 原地合成为单槽双系统镜像并 100% 回读校验（保留 `slot a` 活跃、永不占用 `slot b`）。
- **一键切回澎湃（`Switch-ToHyperOS.bat`）**：部署于 Windows 桌面与开始菜单；双击自动提权临时挂载 `WINESP`，无损写入 `once=hyperos` 后重启，UEFI 读取并立刻消费 `once=` 后通过 PMK8550 SDAM2（`"SHKY"`）免菜单直达原厂 HyperOS，不产生启动循环。

---

## 3. 端到端刷机与交付步骤（复现指南）

### 第一步：准备主机环境与产物
```bash
# macOS 安装依赖
brew install android-platform-tools wimlib dosfstools mtools

# 拉取两个隔离的个人 fork 仓库（放在独立目录，不要放进本仓库内）
mkdir -p ~/sharkywoa-sheng-adaptive && cd ~/sharkywoa-sheng-adaptive
git clone -b feat/adaptive-dualboot https://github.com/zus12873/SharkyWoA-sheng.git
git clone -b feat/adaptive-dualboot https://github.com/zus12873/SharkyWoA-UEFI-sheng.git
```
1. 将上游 `SharkyWoA/SharkyWoA-sheng` Release 中的 `dist/`（签名驱动、固件、GPU/Video UMD、工具）解压到 `SharkyWoA-sheng/dist/`。
2. 从 `zus12873/SharkyWoA-UEFI-sheng` GitHub Actions 下载最新编译产物，覆盖 `SharkyWoA-sheng/dist/` 内的 `UEFI-sheng.img`、`SILICIUM_UEFI.fd`、`BootShim.Dualboot.bin`（及兼容别名）。

### 第二步：确保平板处于干净原厂 HyperOS 状态（且 BL 解锁）
- 若平板此前刷过 macOS 或其他非原厂 `boot_a`，先用对应版本官方 HyperOS 线刷包恢复完整原厂系统：
  - **绝对禁止运行 `flash_all_lock`**（必须保持 Bootloader 解锁）。
  - 在 macOS 上不要直接运行含 BSD 不兼容 `grep -oP` 的小米 `flash_all.sh`，建议用 `awk` 校完 `product=sheng` 与 `anti` 后按 `flash_all.sh` 分区顺序刷入（含 `crclist` / `sparsecrclist`），最后执行 `fastboot set_active a` 与 `fastboot reboot bootloader` 停在 Fastboot。
- 核验安全状态：
  ```bash
  fastboot getvar product             # 必须为 sheng
  fastboot getvar unlocked            # 必须为 yes
  fastboot getvar current-slot        # 必须为 a（永不切到 b）
  fastboot getvar slot-retry-count:a  # 若 <= 4，执行 fastboot set_active a
  ```

### 第三步：一键执行 50:50 自适应双系统安装
> 如主机系统盘剩余空间不足 20 GiB，请将 `WORK_DIR` 指向高速外置盘（切勿将 `TMPDIR` 指向 exFAT 外置盘，否则 macOS `hdiutil attach` 挂载 ISO 会报 `Permission denied`）。

```bash
WORK_DIR=/Volumes/12873/sharkywoa_work \
bash SharkyWoA-sheng/installer/install.sh \
  --action install \
  --mode dual \
  --ram auto \
  --ratio 50:50 \
  --ratio-basis total \
  --stage-layout tail \
  --reclaim-stage yes \
  --repartition yes \
  --wipe-userdata yes \
  --user sheng \
  --pass "" \
  --boot-lang zh \
  --boot-default "Windows 11" \
  --boot-timeout 5 \
  --flash-uefi dualboot \
  --download-iso \
  --non-interactive
```
- 已有本地官方微软 ARM64 ISO 时，将 `--download-iso` 改为 `--iso /path/to/Win11_ARM64_en-US.iso`。
- 客户 `16 GB + 1 TB` 机型使用**完全相同的命令与镜像**，安装器会自动检测 1 TB 容量并按 50:50 切分（各约 474 GiB）。

### 第四步：实机收尾与验收清单
1. **WinPE 自动安装（5–10 分钟，勿断电）**：自动格式化 `WIN11` + `WINESP`、释放 Windows 11 Pro、注入 12 项 SM8550 驱动与 UMD、写入 `sharky-boot.cfg`、原地修补单槽双系统 `boot_a` 并自动重启。
2. **启动菜单验收**：核对星夜毛玻璃界面、左上 `幻梦OuO` 头像、实时硬件规格（`12/16 GB 内存 · 512 GB/1 TB 存储 · SM8550`）、`Windows 11` + `小米澎湃 OS` 双卡片及音量/电源键导航。
3. **Windows 11 验收**：首次进桌面等待 `WinShengInit.ps1` 自动回收 9 GiB `winstage` 至 `C:` 并确认桌面出现 `Switch to HyperOS`、任务管理器显示完整物理内存、Wi-Fi / 触控 / 音频 / GPU 正常。
4. **HyperOS 验收**：双击 `Switch to HyperOS` 自动直达 HyperOS 3 初始化并进入桌面，确认存储容量为预期 50% 区间；重启平板确认回到星夜毛玻璃启动菜单。

---

## 4. 关键避坑记录（实机踩坑总结）

1. **`install.sh` 的 `fb_get_part_size` 解析修复（`SharkyWoA-sheng @ 3b5689f`）**：对尚未创建的 `winesp`/`win11` 执行 `fastboot getvar partition-size:<p>` 时，错误行 `getvar:partition-size:winesp FAILED (remote: ...)` 会被宽泛的 `index($0, ...)` 误匹配为有效值；已修复为严格匹配行首 `partition-size:<p>:` 且校验十六进制/十进制整数。
2. **macOS `hdiutil attach` 挂载点限制**：`generate_payload.py` 挂载 ISO 必须使用 APFS/HFS 临时目录（系统默认 `TMPDIR`），只把 `WORK_DIR` 指向外置 exFAT 盘即可。
3. **缩容 `userdata` 必须清空 `userdata + metadata`**：否则 HyperOS 的 F2FS 文件系统会按旧分区长度校验失败并掉进 Recovery。
4. **CI 主机测试与 SEC 兼容性（`UEFI-sheng @ 2c25d61` / `43010eb`）**：Linux `ctypes` 加载 UBSan 共享库需加 `-fsanitize-trap=undefined`；`ShengPlatformSecLib` 不依赖 `BaseMemoryLib` 的 `CopyMem`，改用零依赖字节拷贝循环。
