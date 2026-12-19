# 16 GiB-class memory handoff: unresolved verification points

- Created: 2026-12-13
- Scope: Xiaomi Pad 6S Pro (`sheng`, SM8550) with a 16 GiB-class DRAM configuration
- Status: investigation record; no complete 16 GiB macOS memory recovery is claimed
- Privacy: this record contains only generic physical addresses and property values. Device identifiers, account data, network addresses, raw logs, and firmware are intentionally omitted.

## Observed facts

An Android bugreport from one 16 GiB-class unit reported `MemTotal: 15,826,780 kB`. This establishes the installed-DRAM class; it does not imply that Android or macOS can allocate every physical byte.

A macOS 27.3 session on the same unit reported `hw.memsize = 7,026,491,392` bytes (about 6.54 GiB). The same value was observed before and after an unrelated display/GPU diagnostic experiment. The active DarwinBoot configuration exposed a 6 GiB high-memory window through `darwinboot-memory-size = <0x180000000>`.

A later local build note reported about 15.03 GiB usable after changing XNU bootstrap capacity and patching a UEFI instruction. That result has not yet been reconciled with the earlier low-memory capture or independently reproduced with a final UEFI memory map and XNU adoption counters. It should therefore be treated as an unverified lead, not as the expected result of this document.

## There are separate memory limits

### 1. UEFI physical memory map

`uefi-sheng` parses ABL `/memory`, `/reserved-memory`, and the FDT reservation block to construct runtime memory descriptors. Incorrect or overlapping ranges can make the prepared-map validation fail and fall back to the static table. The static table and the ABL bank layout must not be assumed identical across 12 and 16 GiB units.

The current `UniXNU/uefi-sheng` implementation supports dynamic 8–16 GiB mapping and related carveout reclamation. PR `UniXNU/uefi-sheng#11` was merged after hardware verification on an 8 GiB unit; that verification should not be represented as a 16 GiB result. Earlier PR `#10` was closed after boot problems, including an overlapping `/memory/reg` case.

### 2. DarwinBoot managed window and outside adoption

`owned_memory_size` / `darwinboot-memory-size` selects the high-memory window. It is not the final `hw.memsize`. DarwinBoot can also expose outside ranges, but XNU probes, splits, reserves, and adopts them under its own limits.

The huanmeng 12 GiB configuration and its 9 GiB window, floor, and outside table are machine-specific. They must not be copied directly to a 16 GiB-class unit without a fresh memory map.

### 3. XNU early bootstrap page tables

The native 4 KiB bootstrap allocation must be large enough for the selected mapping window. `UniXNU/UniXNU#249` increases the budget from 16 to 22 pages for a window of up to about 9 GiB. The previous 16-page value was described as covering 6 GiB.

A local experiment used 48 pages. Under the simple two-root-plus-per-GiB-L2 model, 22 pages correspond to roughly 9 GiB and 36 pages to roughly 16 GiB; 48 pages include additional headroom. This makes 48 a conservative experimental value, not proof of the exact requirement or of a memory-recognition fix. Increasing this allocation does not restore missing UEFI ranges by itself.

## kShim `ddr_size` handoff gap

The kShim memory overlay previously preserved `/memory/reg` and optional `ddr_device_type`, but not `/memory/ddr_size`. Some firmware paths use `ddr_size` when deciding whether to accept the runtime FDT layout. Removing that property can therefore trigger a static-map fallback even when `reg` itself was copied correctly.

A focused upstream change preserves the optional 4-byte `ddr_size` property through capture and overlay, validates its length, and rejects conflicting values across enabled memory nodes:

- `KuriyamaMirai08/kShimC4sheng-3OS#1`: `fix(dt): preserve optional memory ddr_size across handoff`

This is a device-tree compatibility fix. It does not enlarge the DarwinBoot window or XNU's bootstrap mapping budget, and it does not by itself establish full 16 GiB availability. Host and hardware validation status should be read from that PR rather than assumed here.

The alternative local binary patch that skipped a UEFI `ddr_size` comparison is not suitable as a generic upstream change: its file offset and instruction bytes depend on a specific UEFI build, and bypassing validation does not prove that the supplied memory ranges are safe.

## Address ranges observed in one ABL/ADT capture

These values describe one boot and one firmware/device-tree version. They are not a universal 16 GiB memory map.

ABL log records included:

| Base | Size | Exclusive end |
| ---: | ---: | ---: |
| `0x880000000` | `0x038700000` | `0x8B8700000` |
| `0x8C0000000` | `0x140000000` | `0x0A00000000` |
| `0x0A00000000` | `0x200000000` | `0x0C00000000` |
| `0x8B8900000` | `0x001E00000` | `0x8BA700000` |

These are ABL handoff records, not the final UEFI `GetMemoryMap()` and not proof that every range is safe for XNU to adopt.

The same capture's DarwinBoot outside table contained nonzero entries in the following broad regions. Exact reservation splitting and adoption must be taken from a matching boot log, not inferred from this summary:

- Low DDR ranges from `0x082800000` through `0x0D8000000`, with firmware holes.
- A range at `0x0E671D000`–`0x0FF800000`.
- A retained audio DSP page at `0x0D0000000`–`0x0D0010000`.
- A small high-bank entry at `0x880000000`–`0x880004000`.

The two nonzero excluded ranges were `0x8B8700000`–`0x8C0000000` and `0x0A00000000`–`0x0A0004000`.

## Evidence still required before a 16 GiB config PR

Collect all of the following from the same boot, without publishing raw identifiers or personal logs:

1. Enabled `/memory` nodes, their `reg` cells, `ddr_size`, and `ddr_device_type` from the runtime source and from the final payload after kShim apply.
2. `/reserved-memory`, FDT memory-reservation entries, and the final UEFI memory descriptors immediately before `ExitBootServices`, especially ranges intersecting `0x880000000`–`0x0C00000000`.
3. DarwinBoot `owned_memory_size`, floor, excluded ranges, outside ranges, and XNU adopted/refused page counters.
4. `hw.memsize`, the XNU bootstrap-table patch level, and the exact `uefi-sheng`, `DarwinBoot`, and `UniXNU` source revisions.
5. A known-good RAM-boot fallback and one-variable-at-a-time tests. Do not change slots, erase user data, or flash a patched UEFI image merely to test memory recognition.

Only after those measurements agree should a 16 GiB board configuration or manifest lock update be proposed. Until then, this document intentionally leaves `manifest/repos-sync.json` unchanged and does not point it at an unmerged personal branch.

## References

- `UniXNU/uefi-sheng#10` (closed): earlier memory-map attempt and overlapping-range report.
- `UniXNU/uefi-sheng#11` (merged): dynamic 8–16 GiB mapping; 8 GiB hardware verification.
- `UniXNU/DarwinBoot#8` (merged): dynamic high-bank window, HOB migration, and outside reclaim.
- `UniXNU/UniXNU#249` (open): 22-page native 4 KiB bootstrap budget for up to a 9 GiB window.
- `KuriyamaMirai08/kShimC4sheng-3OS#1` (open): preserve optional `/memory/ddr_size`.
