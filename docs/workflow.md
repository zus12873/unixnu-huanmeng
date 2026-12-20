# 开发工作流与本地 CI 门禁规范

本规范定义 `macos_on_mipad6spro` 工作区的标准开发、验证与提 PR 流程。**硬规则：所有拟提交上游的改动，必须先在独立 PR 工作树通过本地 CI 门禁（[`scripts/pr-ci-gate.sh`](../scripts/pr-ci-gate.sh)），经用户当次确认后再推送与开 PR。**

与 [CLAUDE.md](../CLAUDE.md) 的冲突裁决顺序：**用户当前指令 > 项目 `CLAUDE.md` > 本文件 > 通用工作流**。

---

## 一、流程总览

```text
0. 查重与同步主线
   └─ git fetch --all → 查上游/社区 PR 与代码 → rebase 本地 main
1. 本地开发（main）
   └─ 单一主题提交（type(scope): subject，零 AI 署名，禁触私密/策略文件）
2. 切独立 PR 工作树
   └─ <仓库>-pr-<主题>（从最新 upstream/main 切出，仅含该项改动）
   └─ 带 porting.toml 的设备仓：另起 docs(porting): 填入 40 位小写 commit SHA
   └─ GPU/显示改动：同步准备 LLM-Docs-pr-<主题>
3. 提 PR 前强制过本地 CI（硬门禁）
   └─ ./scripts/pr-ci-gate.sh <仓库> <PR工作树> --fetch
      ├─ [1/6] 工作区干净与分支核验（零未提交/未跟踪文件，ahead >= 1）
      ├─ [2/6] diff --check / 私密文件 / 策略文件 / AI 署名检查
      ├─ [3/6] porting-record.py check（严格 exit 0）
      ├─ [4/6] macOS 专属单测（如 music-bridge 变动自动跑 test_music_bridge.py）
      ├─ [5/6] WSL Docker CI（ssh wsl 上按仓库跑对应隔离套件，结束后自动还原镜像）
      └─ [6/6] 输出汇总与 PR 检查清单
4. 用户确认后推送与开 PR
   └─ git push（禁 --force / --amend）→ gh pr create → gh pr checks 复核远端 CI
   └─ GPU/显示 PR 与 LLM-Docs PR 双向互链
5. 镜像构建与上机验证（独立记录）
   └─ 主机测试 / 单独编译 / 反汇编 / 实机现象分开表述；未上机标注 Not run on hardware
```

---

## 二、仓库与 CI 套件映射

WSL2 自建 CI 服务器运行在 `ssh wsl` 的回环地址 `http://127.0.0.1:18765`（本机查看 Dashboard：`ssh -L 18765:127.0.0.1:18765 wsl`）。

| 仓库 | `pr-ci-gate.sh` 自动执行的 WSL Docker CI 套件 | Mac 侧附加必跑项 | 特别门禁 |
| --- | --- | --- | --- |
| `UniXNU` | `hygiene`、`unixnu-core-host` | 改动 `scripts/music-bridge/` 或 `tests/macos/test_music_bridge.py` 时自动跑 `test_music_bridge.py` | 不得混入本机 12 GiB / 9 GiB 窗口设置 |
| `UniXNU-sheng` | `hygiene`、`unixnu-sheng-porting-record`、`unixnu-sheng-host`（17/17） | `porting-record.py check`（本地严格 exit 0） | 命中 `porting.toml` `area.paths` 须另起 `docs(porting):` 填 40 位 SHA |
| `GopFramebuffer` | `hygiene`、`gopframebuffer-host`（4/4，ASan/UBSan） | 无需额外脚本 | GPU/显示改动须同步 `LLM-Docs` PR |
| `uefi-sheng` | `hygiene`、`uefi-sheng-host`（8/12/16 GiB 内存图） | 无需额外脚本 | 仅上游适用改动提 PR，12 GiB 私有改动留本地 |
| `NativeMetal` | `hygiene`、`nativemetal-rust`（schema + `cargo test --offline`） | 若改动 `objc/`、`src/`、`tools/`，需补跑对应 macOS Metal/ObjC 单测 | 须同步 `LLM-Docs` PR 并先检查 `upstream/main` 最新进展 |
| `LLM-Docs` | `hygiene` | 核对引用 PR 编号、结论与实测边界 | 与对应代码 PR 双向互链 |
| `UniXNU-sm8550-common` | `hygiene` | 按实际改动补跑关联设备测试 | — |

> **说明**：`xnu-toolchain-smoke`（`Allenwdk/xnu-linux-toolchain`）用于确认 Linux 侧 XNU 交叉工具链可用，在 `wsl-ci.sh sync-and-run all` 全量回归时执行。ObjC / Metal / `MusicBridge` / `codesign` 无法在 Linux Docker 运行，仍须在 macOS 本机验证。

---

## 三、分步操作规范

### 阶段 0：开工前查重与同步
1. 在动手写代码前先查是否已有实现：`git fetch --all` 后 `git log --all -S '<关键词>'`，并用 `gh search prs --owner UniXNU '<关键词>'`（图形相关同步查 `UniXNU/NativeMetal`、`UniXNU/LLM-Docs` 与 `steelbrain/metal2vulkan`）。
2. GPU 相关开发前，同步检查 `UniXNU/NativeMetal`（`feat/a740-bringup` 与 `main`）和 `UniXNU/LLM-Docs`（`main`）。
3. 日常主分支（`UniXNU` / `UniXNU-sheng` / `UniXNU-sm8550-common` / `LLM-Docs` 为 `main`，`uefi-sheng` 为 `sheng`）通过 `git rebase --autostash upstream/main`（`uefi-sheng` 用 `upstream/sheng`）追齐上游。已合入上游的本地提交丢弃。

### 阶段 1：日常开发与提交纪律
- 一个提交只做一件事，提交说明用英文：`type(scope): subject`（`feat` / `fix` / `docs` / `build` / `chore`）。
- **严禁任何 AI 署名**（不加 `Co-Authored-By:` 指向 AI，不加 `Generated with Claude Code`）。
- 逐个列出要提交的文件，禁用 `git add .` / `-A`；禁用 `--amend` 与 force push。
- **严禁入库或上传到 WSL CI**：`unixnu.local.toml`（含芯片号）、平板 SSH 私钥/地址、局域网 IP、SSID、fastboot 序列号、`UniXNU-sheng/scripts/policies/macos-27.3-26C5035r/` 下 9 个本地策略文件、录屏、平板日志、苹果系统文件与厂商固件。

### 阶段 2：切独立 PR 工作树
- 不直接从混合了本地 12 GiB 定制的主检出提 PR。
- 从最新上游主分支创建独立工作树：
  ```bash
  git -C <仓库> worktree add ../<仓库>-pr-<主题> -b fix/<主题> upstream/main
  ```
- 带 `porting.toml` 的设备仓（如 `UniXNU-sheng`）：
  1. 先提交代码变更并取得其 40 位小写十六进制 commit SHA；
  2. 另起 `docs(porting): ...` 追加提交，在 `porting.toml` 对应区域的 `findings` / `[[area.evidence]]` 填入该 40 位 `revision`（禁止 `--amend`）。
- GPU/显示 PR 同步在 `LLM-Docs-pr-<主题>` 准备进度与文档分支（`LLM-Docs/` 主检出保持零本地提交）。

### 阶段 3：强制本地 CI 门禁（提 PR 前必跑）
```bash
# 示例 1：UniXNU-sheng PR 工作树
./scripts/pr-ci-gate.sh UniXNU-sheng UniXNU-sheng-pr-dpworker-wait-awake --fetch

# 示例 2：GopFramebuffer PR 工作树
./scripts/pr-ci-gate.sh GopFramebuffer GopFramebuffer-pr-wait-awake-sleep-guard --fetch

# 示例 3：要求 PR 必须已基于最新 upstream/main（无 behind 提交）
./scripts/pr-ci-gate.sh UniXNU-sheng UniXNU-sheng-pr-<主题> --fetch --strict-base

# 示例 4：全量同步并跑主开发树全部 7 个 WSL CI 套件
bash scripts/wsl-ci/wsl-ci.sh sync-and-run all
```
- **判定标准**：`./scripts/pr-ci-gate.sh` 退出码必须为 **`0`**，且输出中 `STATUS: PASS`。
- **已知边界**：
  - WSL CI 对 PR 工作树验证完成后，会默认自动把 `~/ci-server/repos/` 还原回本地主开发检出，避免 Dashboard 停留在 PR 分支（如确需保留现场，传 `--no-restore`）。
  - `unixnu-sheng-host` 内使用容器级 `/tmp/clangwrap`（`cc/c++ -> clang/clang++`）、`ASAN_OPTIONS=detect_leaks=0`（匹配 macOS Clang；Linux LSan 会报 `ThermalLevel.cpp:315` mock attach 8 字节泄漏），以及仅作用于 `check-boot-watchdog-policy.py` 的 `/tmp/darwincompat` 最小类型垫片，均不修改上游源码。
  - 若 `ssh wsl` 不可达，**停下来告知用户**，不要跳过门禁悄悄提 PR；若用户明确同意临时只跑 Mac 侧检查（`--skip-wsl`），必须在 PR 描述与汇报中如实标注。

### 阶段 4：人工授权后推送与开 PR
1. 推送分支、开 PR、在 PR/issue 留言均须先取得用户当次确认。
2. PR 描述不得包含 AI 署名、私密信息、本地分支名或镜像名（如 `cd17` 等）。
3. 明确区分三类验证证据：
   - **Host CI**：粘贴 `./scripts/pr-ci-gate.sh` 通过的 suite 与检查计数（如 `pass=17 fail=0 skip=0`）；
   - **Build**：如需声明编译通过，写清目标（`RELEASE`/`DEBUG`）、架构、页大小与关键构建参数；
   - **Hardware**：未上机一律写 `Not run on hardware`。
4. 开 PR 后立即运行 `gh pr checks` 复核远端 CI 状态；GPU/显示 PR 确认已与 `UniXNU/LLM-Docs` 对应 PR 双向互链。

### 阶段 5：上机前验证边界
- 往平板发送任何文件（含 `fastboot boot`）前必须取得用户当次同意。
- 不把槽位 b 设为活动槽位；`slot-retry-count:a <= 4` 时用 `fastboot set_active a` 补回；插电不关机。

---

## 四、WSL CI 运维常用命令

```bash
# 本机打开 CI Dashboard（仅回环监听）
ssh -L 18765:127.0.0.1:18765 wsl

# 仅同步服务端脚本与仓库（不跑测试）
bash scripts/wsl-ci/wsl-ci.sh sync-all

# 同步主开发树并跑全量 7 个套件
bash scripts/wsl-ci/wsl-ci.sh sync-and-run all

# 查看服务健康与历史运行
ssh wsl 'systemctl --user status unixnu-ci.service --no-pager && curl -sf http://127.0.0.1:18765/api/health'
```
