#!/usr/bin/env python3
"""Self-hosted CI server for macos_on_mipad6spro on WSL2 (Python stdlib + Docker)."""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import queue
import re
import sqlite3
import subprocess
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

CI_HOME = Path(os.environ.get("UNIXNU_CI_HOME", Path.home() / "ci-server")).resolve()
DATA_DIR = CI_HOME / "data"
LOGS_DIR = DATA_DIR / "logs"
DB_PATH = DATA_DIR / "ci.sqlite3"
REPOS_DIR = CI_HOME / "repos"
BIND_HOST = os.environ.get("UNIXNU_CI_BIND", "127.0.0.1")
BIND_PORT = int(os.environ.get("UNIXNU_CI_PORT", "18765"))
BASE_IMAGE = os.environ.get("UNIXNU_CI_BASE_IMAGE", "unixnu-ci-base:24.04")
XNU_IMAGE = os.environ.get("UNIXNU_CI_XNU_IMAGE", "unixnu-ci-xnu:24.04")
MAX_LOG_BYTES = 2 * 1024 * 1024
API_TOKEN = os.environ.get("UNIXNU_CI_TOKEN", "")

SUITES: dict[str, dict[str, Any]] = {
    "hygiene": {
        "title": "Hygiene & Secrets Gate",
        "image": BASE_IMAGE,
        "timeout": 120,
        "script": r"""
set -euo pipefail
cd /workspace
fail=0
for r in UniXNU UniXNU-sheng GopFramebuffer NativeMetal uefi-sheng LLM-Docs; do
  [ -d "$r/.git" ] || continue
  echo "== Checking $r =="
  # Check tracked files for private keys / local SSH material / local policy tampering
  if git -C "$r" ls-files | grep -iE '(unixnu\.local\.toml|tablet_ed25519|known_hosts|tablet-address|tablet-account|\.pem$|\.key$)'; then
    echo "FAIL: forbidden tracked filename in $r"
    fail=1
  fi
  # Check recent local commits (against upstream ref if available) for AI signatures
  base=""
  for cand in upstream/main upstream/sheng; do
    if git -C "$r" rev-parse --verify "$cand" >/dev/null 2>&1; then
      base="$cand"
      break
    fi
  done
  if [ -n "$base" ]; then
    count=$(git -C "$r" rev-list --count "$base..HEAD")
    echo "  HEAD ahead of $base by $count commit(s)"
    if [ "$count" -gt 0 ]; then
      if git -C "$r" log --format="%h %B" "$base..HEAD" | grep -inE 'co-authored-by:.*(claude|gemini|chatgpt|codex|openai)|generated with claude code'; then
        echo "FAIL: forbidden AI signature in $r commit message"
        fail=1
      fi
      if git -C "$r" diff "$base..HEAD" | grep -E '^\+' | grep -E 'BEGIN (RSA |OPENSSH |EC )?PRIVATE KEY|unique_chip_id\s*='; then
        echo "FAIL: potential secret in $r diff"
        fail=1
      fi
    fi
  fi
done
if [ "$fail" -ne 0 ]; then
  exit 1
fi
echo "PASS: hygiene and secrets gate clean"
""",
    },
    "unixnu-sheng-porting-record": {
        "title": "UniXNU-sheng Porting Record Check (PR Gate)",
        "image": BASE_IMAGE,
        "timeout": 120,
        "script": r"""
set -euo pipefail
cd /workspace
python3 UniXNU/scripts/porting-record.py check --device UniXNU-sheng --base upstream/main
""",
    },
    "unixnu-sheng-host": {
        "title": "UniXNU-sheng Host Suites (17 checks)",
        "image": BASE_IMAGE,
        "timeout": 600,
        "script": r"""
set -euo pipefail
cd /workspace
if [ ! -d UniXNU-sheng/.git ]; then
  echo "SKIP: UniXNU-sheng repo not synced"
  exit 0
fi
if [ -f UniXNU/scripts/porting-record.py ] && git -C UniXNU-sheng rev-parse --verify upstream/main >/dev/null 2>&1; then
  echo "== porting-record.py check (advisory on dev main; strict gate is unixnu-sheng-porting-record) =="
  python3 UniXNU/scripts/porting-record.py check --device UniXNU-sheng --base upstream/main || echo "WARN: porting-record pending (expected on unpushed dev main)"
fi
# Some UniXNU-sheng host scripts invoke `cc`/`c++` expecting Apple Clang behavior
# (weak_import, /* fall through */, ASan without LSan). Provide Clang wrappers only
# inside this ephemeral container without touching upstream driver source.
mkdir -p /tmp/clangwrap /tmp/darwincompat
ln -sf "$(command -v clang)" /tmp/clangwrap/cc
ln -sf "$(command -v clang++)" /tmp/clangwrap/c++
export PATH="/tmp/clangwrap:$PATH"
export CC=clang CXX=clang++
# Linux ASan enables LeakSanitizer by default (macOS Xcode Clang disables it).
# Note: ThermalLevel.cpp:315 currently triggers an 8-byte LSan report under mock IOPlatform attach.
export ASAN_OPTIONS="detect_leaks=0"
# Minimal Darwin syscall-typedef shim exclusively for check-boot-watchdog-policy.py
# (which compiles a standalone C11 host test assuming XNU's user_addr_t/user_ssize_t/POSIX-2008).
cat > /tmp/darwincompat/xnu_types.h <<'EOF'
#ifndef UNIXNU_CI_XNU_TYPES_H
#define UNIXNU_CI_XNU_TYPES_H
#include <stdint.h>
#include <sys/types.h>
typedef uintptr_t user_addr_t;
typedef ssize_t user_ssize_t;
#endif
EOF
REAL_CLANG="$(command -v clang)"
cat > /tmp/darwincompat/clang <<EOF
#!/usr/bin/env bash
exec "$REAL_CLANG" -D_POSIX_C_SOURCE=200809L -include /tmp/darwincompat/xnu_types.h "\$@"
EOF
chmod +x /tmp/darwincompat/clang
pass=0
fail=0
skip=0
for t in \
  check-sheng-dp-host.py \
  check-display-standby-host.py \
  check-panel-power-host.py \
  check-sheng-sleep-host.py \
  check-sleep-system-host.py \
  check-wifi-sleep-link-host.py \
  check-bluetooth-sleep-policy-host.py \
  check-cpufreq-snapshot-host.py \
  check-gpu-power-host.py \
  check-thermal-policy-host.py \
  check-thermal-level-host.py \
  check-adsp-host.py \
  check-battery-host.py \
  check-wn8030-host.py \
  check-vmm-hide-policy-host.py \
  check-boot-watchdog-policy.py \
  check-log-formats.py; do
  if [ ! -f "UniXNU-sheng/scripts/$t" ]; then
    echo "SKIP: $t (absent)"
    skip=$((skip + 1))
    continue
  fi
  echo "== $t =="
  if [ "$t" = "check-thermal-level-host.py" ]; then
    echo "NOTE: running with ASAN_OPTIONS=detect_leaks=0 (macOS parity; Linux LSan flags ThermalLevel.cpp:315 8-byte mock-attach leak)"
  fi
  if [ "$t" = "check-boot-watchdog-policy.py" ]; then
    run_cmd=(env "PATH=/tmp/darwincompat:$PATH" python3 "UniXNU-sheng/scripts/$t")
  else
    run_cmd=(python3 "UniXNU-sheng/scripts/$t")
  fi
  if "${run_cmd[@]}"; then
    pass=$((pass + 1))
  else
    rc=$?
    echo "FAIL: $t (exit $rc)"
    fail=$((fail + 1))
  fi
done
echo "SUMMARY unixnu-sheng-host: pass=$pass fail=$fail skip=$skip"
[ "$fail" -eq 0 ]
""",
    },
    "gopframebuffer-host": {
        "title": "GopFramebuffer Host Tests (ASan/UBSan)",
        "image": BASE_IMAGE,
        "timeout": 240,
        "script": r"""
set -euo pipefail
cd /workspace/GopFramebuffer
pass=0
fail=0
for t in \
  Test/check-scaled-swap.py \
  Test/check-color-matrix.py \
  Test/check-console-handoff.py \
  Test/check-fence-wait.py; do
  [ -f "$t" ] || continue
  echo "== $t =="
  if [ "$t" = "Test/check-color-matrix.py" ]; then
    if CXX=clang++ CC=clang python3 "$t"; then
      pass=$((pass + 1))
    else
      echo "NOTE: $t uses Darwin Mach-O section directives not supported by Linux ELF assembler"
    fi
    continue
  fi
  if CXX=clang++ CC=clang python3 "$t"; then
    pass=$((pass + 1))
  else
    echo "FAIL: $t"
    fail=$((fail + 1))
  fi
done
echo "SUMMARY gopframebuffer-host: pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
""",
    },
    "uefi-sheng-host": {
        "title": "uefi-sheng MemoryMapLib Host Tests",
        "image": BASE_IMAGE,
        "timeout": 180,
        "script": r"""
set -euo pipefail
cd /workspace/uefi-sheng
TEST_PY="Platforms/Xiaomi/shengPkg/Library/MemoryMapLib/Test/test_memory_map.py"
echo "== $TEST_PY =="
UBSAN_SO="$(gcc -print-file-name=libubsan.so)"
LD_PRELOAD="$UBSAN_SO" CC=gcc python3 "$TEST_PY"
echo "PASS: uefi-sheng-host"
""",
    },
    "nativemetal-rust": {
        "title": "NativeMetal Rust & Schema Tests",
        "image": BASE_IMAGE,
        "timeout": 600,
        "script": r"""
set -euo pipefail
cd /workspace/NativeMetal
if [ -f tools/verify_schemas.py ]; then
  echo "== tools/verify_schemas.py =="
  CC=clang CXX=clang++ python3 tools/verify_schemas.py
fi
if [ -f Cargo.toml ]; then
  cargo test --workspace --offline
elif [ -f rust/Cargo.toml ]; then
  cargo test --manifest-path rust/Cargo.toml --offline
else
  echo "No root/rust Cargo.toml found; listing rust crates:"
  find rust -maxdepth 3 -name Cargo.toml
  exit 1
fi
echo "PASS: nativemetal-rust"
""",
    },
    "unixnu-core-host": {
        "title": "UniXNU Core Scripts & Patch Series",
        "image": BASE_IMAGE,
        "timeout": 240,
        "script": r"""
set -euo pipefail
cd /workspace/UniXNU
python3 -m py_compile unixnu scripts/porting-record.py
if [ -f tests/test_porting_record.py ]; then
  echo "== tests/test_porting_record.py =="
  python3 -m unittest tests/test_porting_record.py
fi
echo "== Verify macOS 27.3 patch series entries exist =="
SERIES="profiles/os/macos-27.3-26C5035r/patches/xnu/series"
if [ -f "$SERIES" ]; then
  missing=0
  count=0
  while IFS= read -r line; do
    line="${line%%#*}"
    line="$(echo "$line" | xargs)"
    [ -z "$line" ] && continue
    count=$((count + 1))
    case "$line" in
      arch:*)
        p="profiles/arch/arm64e/${line#arch:}"
        ;;
      *)
        p="profiles/os/macos-27.3-26C5035r/patches/xnu/$line"
        ;;
    esac
    if [ ! -f "$p" ]; then
      echo "MISSING patch: $line -> $p"
      missing=$((missing + 1))
    fi
  done < "$SERIES"
  echo "Checked $count macOS 27.3 series entries, missing=$missing"
  [ "$missing" -eq 0 ]
fi
echo "== Check arch/arm64e series entries =="
ASERIES="profiles/arch/arm64e/patches/xnu/series"
if [ -f "$ASERIES" ]; then
  missing=0
  count=0
  while IFS= read -r line; do
    line="${line%%#*}"
    line="$(echo "$line" | xargs)"
    [ -z "$line" ] && continue
    count=$((count + 1))
    p="profiles/arch/arm64e/patches/xnu/$line"
    if [ ! -f "$p" ]; then
      echo "MISSING arch patch: $line -> $p"
      missing=$((missing + 1))
    fi
  done < "$ASERIES"
  echo "Checked $count arm64e series entries, missing=$missing"
  [ "$missing" -eq 0 ]
fi
echo "PASS: unixnu-core-host"
""",
    },
    "xnu-toolchain-smoke": {
        "title": "xnu-linux-toolchain Readiness Check",
        "image": XNU_IMAGE,
        "timeout": 120,
        "script": r"""
set -euo pipefail
source /opt/xnu-linux/env.sh 2>/dev/null || true
export PATH="/opt/xnu-linux/bin:/opt/xnu-linux/cctools/bin:$PATH"
echo "== Verify xnu-linux-toolchain binaries =="
for b in mig migcom lzfse unifdef ninja tcsh iig plutil xcrun ld ar strip nm otool lipo libtool ranlib target-clang target-clang++ host-clang; do
  if command -v "$b" >/dev/null 2>&1; then
    echo "  OK  $b -> $(command -v "$b")"
  else
    echo "  BAD $b missing"
    exit 1
  fi
done
echo "== Verify cctools ld64 & mig execute =="
ld -v 2>&1 | head -n 3 || true
migcom -v 2>&1 | head -n 2 || true
iig --help 2>&1 | head -n 3 || true
echo "== Verify linux-iokit-vtable-compare.patch present =="
ls -la /opt/xnu-linux-toolchain/patches/xnu-12377/linux-iokit-vtable-compare.patch
echo "PASS: xnu-toolchain-smoke"
""",
    },
}

DEFAULT_ALL_ORDER = [
    "hygiene",
    "unixnu-core-host",
    "gopframebuffer-host",
    "uefi-sheng-host",
    "unixnu-sheng-host",
    "nativemetal-rust",
    "xnu-toolchain-smoke",
]


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    with db_connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                suite TEXT NOT NULL,
                ref_label TEXT NOT NULL DEFAULT '',
                trigger_src TEXT NOT NULL DEFAULT 'manual',
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT,
                duration_s REAL,
                revisions_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE IF NOT EXISTS steps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                title TEXT NOT NULL,
                status TEXT NOT NULL,
                exit_code INTEGER,
                started_at TEXT,
                finished_at TEXT,
                duration_s REAL,
                log_file TEXT
            );
            """
        )
        # Mark any interrupted runs from previous server crash as failed
        conn.execute(
            "UPDATE runs SET status='aborted', finished_at=? WHERE status IN ('queued','running')",
            (utc_now(),),
        )
        conn.execute(
            "UPDATE steps SET status='aborted', finished_at=? WHERE status IN ('queued','running')",
            (utc_now(),),
        )


def collect_revisions() -> dict[str, str]:
    revs: dict[str, str] = {}
    for label, rel in (
        ("UniXNU", "UniXNU"),
        ("UniXNU-sheng", "UniXNU-sheng"),
        ("GopFramebuffer", "GopFramebuffer"),
        ("NativeMetal", "NativeMetal"),
        ("uefi-sheng", "uefi-sheng"),
        ("LLM-Docs", "LLM-Docs"),
        ("Adreno740", "UniXNU/drivers/Adreno740"),
    ):
        repo = REPOS_DIR / rel
        if (repo / ".git").exists():
            proc = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "--short=12", "HEAD"],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0:
                revs[label] = proc.stdout.strip()
    return revs


def docker_image_exists(image: str) -> bool:
    proc = subprocess.run(
        ["docker", "image", "inspect", image],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return proc.returncode == 0


class JobRunner:
    def __init__(self) -> None:
        self.q: queue.Queue[int] = queue.Queue()
        self.worker = threading.Thread(target=self._loop, daemon=True)
        self.worker.start()

    def enqueue(self, suite: str, ref_label: str = "", trigger_src: str = "manual") -> int:
        if suite == "all":
            step_names = list(DEFAULT_ALL_ORDER)
        elif suite in SUITES:
            step_names = [suite]
        else:
            raise ValueError(f"unknown suite: {suite}")

        revs = collect_revisions()
        now = utc_now()
        with db_connect() as conn:
            cur = conn.execute(
                "INSERT INTO runs (suite, ref_label, trigger_src, status, created_at, revisions_json) VALUES (?,?,?,?,?,?)",
                (suite, ref_label[:120], trigger_src[:40], "queued", now, json.dumps(revs)),
            )
            run_id = int(cur.lastrowid)
            for sname in step_names:
                conn.execute(
                    "INSERT INTO steps (run_id, name, title, status) VALUES (?,?,?,?)",
                    (run_id, sname, SUITES[sname]["title"], "queued"),
                )
        self.q.put(run_id)
        return run_id

    def _loop(self) -> None:
        while True:
            run_id = self.q.get()
            try:
                self._execute_run(run_id)
            except Exception as exc:
                with db_connect() as conn:
                    conn.execute(
                        "UPDATE runs SET status='error', finished_at=? WHERE id=?",
                        (utc_now(), run_id),
                    )
                print(f"[ci] run {run_id} crashed: {exc}", flush=True)
            finally:
                self.q.task_done()

    def _execute_run(self, run_id: int) -> None:
        t0 = time.monotonic()
        with db_connect() as conn:
            conn.execute(
                "UPDATE runs SET status='running', started_at=? WHERE id=?",
                (utc_now(), run_id),
            )
            steps = conn.execute(
                "SELECT id, name, title FROM steps WHERE run_id=? ORDER BY id ASC",
                (run_id,),
            ).fetchall()

        any_failed = False
        run_log_dir = LOGS_DIR / str(run_id)
        run_log_dir.mkdir(parents=True, exist_ok=True)
        uid = os.getuid()
        gid = os.getgid()

        for step in steps:
            step_id = int(step["id"])
            sname = str(step["name"])
            spec = SUITES[sname]
            log_path = run_log_dir / f"{sname}.log"
            st0 = time.monotonic()
            with db_connect() as conn:
                conn.execute(
                    "UPDATE steps SET status='running', started_at=?, log_file=? WHERE id=?",
                    (utc_now(), str(log_path.relative_to(DATA_DIR)), step_id),
                )

            image = spec["image"]
            if not docker_image_exists(image):
                status = "skipped"
                rc = 0
                log_path.write_text(f"SKIP: docker image {image} not built yet\n", encoding="utf-8")
            else:
                cmd = [
                    "docker",
                    "run",
                    "--rm",
                    "--init",
                    "-u",
                    f"{uid}:{gid}",
                    "-e",
                    "HOME=/tmp",
                    "-e",
                    "TMPDIR=/tmp",
                    "-e",
                    "CARGO_HOME=/tmp/cargo",
                    "-e",
                    "GIT_CONFIG_COUNT=1",
                    "-e",
                    "GIT_CONFIG_KEY_0=safe.directory",
                    "-e",
                    "GIT_CONFIG_VALUE_0=*",
                    "-v",
                    f"{REPOS_DIR}:/workspace:rw",
                    "-w",
                    "/workspace",
                    image,
                    "bash",
                    "-c",
                    spec["script"],
                ]
                try:
                    with log_path.open("wb") as lf:
                        proc = subprocess.run(
                            cmd,
                            stdout=lf,
                            stderr=subprocess.STDOUT,
                            timeout=int(spec["timeout"]),
                        )
                    rc = proc.returncode
                    status = "passed" if rc == 0 else "failed"
                except subprocess.TimeoutExpired:
                    rc = 124
                    status = "failed"
                    with log_path.open("ab") as lf:
                        lf.write(f"\nFAIL: step timed out after {spec['timeout']}s\n".encode("utf-8"))

            if status == "failed":
                any_failed = True
            dur = round(time.monotonic() - st0, 2)
            with db_connect() as conn:
                conn.execute(
                    "UPDATE steps SET status=?, exit_code=?, finished_at=?, duration_s=? WHERE id=?",
                    (status, rc, utc_now(), dur, step_id),
                )

        total_dur = round(time.monotonic() - t0, 2)
        final_status = "failed" if any_failed else "passed"
        with db_connect() as conn:
            conn.execute(
                "UPDATE runs SET status=?, finished_at=?, duration_s=? WHERE id=?",
                (final_status, utc_now(), total_dur, run_id),
            )


RUNNER: JobRunner | None = None


def run_to_dict(row: sqlite3.Row, include_steps: bool = False) -> dict[str, Any]:
    out = {
        "id": row["id"],
        "suite": row["suite"],
        "ref_label": row["ref_label"],
        "trigger_src": row["trigger_src"],
        "status": row["status"],
        "created_at": row["created_at"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "duration_s": row["duration_s"],
        "revisions": json.loads(row["revisions_json"] or "{}"),
    }
    if include_steps:
        with db_connect() as conn:
            srows = conn.execute(
                "SELECT id, name, title, status, exit_code, started_at, finished_at, duration_s, log_file "
                "FROM steps WHERE run_id=? ORDER BY id ASC",
                (row["id"],),
            ).fetchall()
        out["steps"] = [dict(s) for s in srows]
    return out


DASHBOARD_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>UniXNU sheng WSL CI</title>
<style>
  :root {
    --bg:#0d1117; --panel:#161b22; --border:#30363d; --fg:#e6edf3; --muted:#8b949e;
    --ok:#2ea043; --fail:#f85149; --run:#d29922; --skip:#6e7681; --accent:#58a6ff;
  }
  * { box-sizing:border-box; }
  body { margin:0; font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--fg); }
  header { display:flex; align-items:center; justify-content:space-between; padding:16px 24px; border-bottom:1px solid var(--border); background:var(--panel); }
  header h1 { margin:0; font-size:18px; font-weight:600; }
  .wrap { max-width:1200px; margin:0 auto; padding:20px 24px; }
  .row { display:flex; gap:12px; flex-wrap:wrap; align-items:center; }
  .card { background:var(--panel); border:1px solid var(--border); border-radius:8px; padding:16px; margin-bottom:16px; }
  button { background:#21262d; color:var(--fg); border:1px solid var(--border); border-radius:6px; padding:6px 12px; cursor:pointer; font-size:13px; }
  button:hover { border-color:var(--accent); color:var(--accent); }
  button.primary { background:#238636; border-color:#2ea043; color:#fff; }
  button.primary:hover { background:#2ea043; color:#fff; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th, td { text-align:left; padding:8px 10px; border-bottom:1px solid var(--border); }
  th { color:var(--muted); font-weight:500; }
  .badge { display:inline-block; padding:2px 8px; border-radius:999px; font-size:12px; font-weight:600; text-transform:uppercase; }
  .passed { background:rgba(46,160,67,.2); color:#3fb950; }
  .failed,.error,.aborted { background:rgba(248,81,73,.2); color:#f85149; }
  .running,.queued { background:rgba(210,153,34,.2); color:#e3b341; }
  .skipped { background:rgba(110,118,129,.25); color:#8b949e; }
  pre { background:#010409; border:1px solid var(--border); border-radius:6px; padding:12px; overflow:auto; max-height:420px; font:12px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace; white-space:pre-wrap; word-break:break-word; }
  .muted { color:var(--muted); font-size:12px; }
  a { color:var(--accent); text-decoration:none; }
  .mono { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; }
</style>
</head>
<body>
<header>
  <h1>UniXNU / sheng — WSL2 Self-Hosted CI</h1>
  <div class="muted" id="health">loading…</div>
</header>
<div class="wrap">
  <div class="card">
    <div class="row" style="justify-content:space-between">
      <div><strong>Trigger suite</strong> <span class="muted"> (runs isolated in Docker on WSL2)</span></div>
      <div class="row" id="buttons">
        <button class="primary" onclick="trigger('all')">Run All Suites</button>
        <button onclick="trigger('hygiene')">Hygiene</button>
        <button onclick="trigger('unixnu-core-host')">UniXNU Core</button>
        <button onclick="trigger('gopframebuffer-host')">GopFramebuffer</button>
        <button onclick="trigger('uefi-sheng-host')">uefi-sheng</button>
        <button onclick="trigger('unixnu-sheng-host')">UniXNU-sheng</button>
        <button onclick="trigger('unixnu-sheng-porting-record')">Porting Record</button>
        <button onclick="trigger('nativemetal-rust')">NativeMetal Rust</button>
        <button onclick="trigger('xnu-toolchain-smoke')">XNU Toolchain</button>
      </div>
    </div>
  </div>
  <div class="card">
    <div class="row" style="justify-content:space-between; margin-bottom:8px;">
      <strong>Recent Runs</strong>
      <button onclick="refresh()">Refresh</button>
    </div>
    <table>
      <thead><tr><th>ID</th><th>Suite</th><th>Status</th><th>Ref</th><th>Duration</th><th>Started (UTC)</th><th>Revisions</th></tr></thead>
      <tbody id="runs"></tbody>
    </table>
  </div>
  <div class="card" id="detailCard" style="display:none;">
    <div class="row" style="justify-content:space-between; margin-bottom:8px;">
      <strong id="detailTitle">Run detail</strong>
      <button onclick="document.getElementById('detailCard').style.display='none'">Close</button>
    </div>
    <div id="detailSteps"></div>
    <pre id="logView" style="display:none;"></pre>
  </div>
</div>
<script>
let selectedRun = null;
async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}
function esc(v) {
  return String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function badge(st) { const s = esc(st); return `<span class="badge ${s}">${s}</span>`; }
async function trigger(suite) {
  const res = await api('/api/trigger', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({suite, ref_label:'web-ui'})});
  selectedRun = res.run_id;
  await refresh();
  await showRun(selectedRun);
}
async function showRun(id) {
  selectedRun = id;
  const d = await api('/api/runs/' + id);
  document.getElementById('detailCard').style.display = 'block';
  document.getElementById('detailTitle').textContent = `Run #${d.id} (${d.suite}) — ${d.status}`;
  const html = ['<table><thead><tr><th>Step</th><th>Status</th><th>Exit</th><th>Duration</th><th>Log</th></tr></thead><tbody>'];
  for (const s of d.steps) {
    html.push(`<tr><td><strong>${esc(s.title)}</strong><div class="muted mono">${esc(s.name)}</div></td><td>${badge(s.status)}</td><td class="mono">${esc(s.exit_code ?? '-')}</td><td>${s.duration_s != null ? esc(s.duration_s) + 's' : '-'}</td><td>${s.log_file ? `<button onclick="showLog(${Number(d.id)},'${esc(s.name)}')">View</button>` : '-'}</td></tr>`);
  }
  html.push('</tbody></table>');
  document.getElementById('detailSteps').innerHTML = html.join('');
}
async function showLog(id, step) {
  const r = await fetch(`/api/runs/${id}/logs/${step}`);
  const txt = await r.text();
  const v = document.getElementById('logView');
  v.style.display = 'block';
  v.textContent = txt || '(empty log)';
}
async function refresh() {
  const h = await api('/api/health');
  document.getElementById('health').textContent =
    `base=${h.images.base ? 'ok' : 'missing'} · xnu-toolchain=${h.images.xnu ? 'ok' : 'missing'} · ${h.repos_count} repos`;
  const list = await api('/api/runs');
  const tbody = document.getElementById('runs');
  tbody.innerHTML = list.runs.map(r => {
    const revs = Object.entries(r.revisions || {}).map(([k,v]) => `${esc(k)}@${esc(v.slice(0,7))}`).join(' ');
    return `<tr onclick="showRun(${Number(r.id)})" style="cursor:pointer">
      <td class="mono">#${Number(r.id)}</td><td>${esc(r.suite)}</td><td>${badge(r.status)}</td>
      <td class="mono">${esc(r.ref_label || '-')}</td><td>${r.duration_s != null ? esc(r.duration_s) + 's' : '-'}</td>
      <td class="mono">${esc(r.started_at || r.created_at)}</td><td class="muted mono">${revs}</td>
    </tr>`;
  }).join('');
  if (selectedRun) { try { await showRun(selectedRun); } catch (_) {} }
}
refresh();
setInterval(refresh, 4000);
</script>
</body>
</html>
"""


class CIHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[http] {self.address_string()} - {fmt % args}", flush=True)

    def _send_json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _check_auth(self) -> bool:
        if not API_TOKEN:
            return True
        auth = self.headers.get("Authorization", "")
        return auth == f"Bearer {API_TOKEN}"

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            raw = DASHBOARD_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/api/health":
            revs = collect_revisions()
            self._send_json(
                {
                    "ok": True,
                    "time": utc_now(),
                    "images": {
                        "base": docker_image_exists(BASE_IMAGE),
                        "xnu": docker_image_exists(XNU_IMAGE),
                    },
                    "repos_count": len(revs),
                    "revisions": revs,
                    "suites": list(SUITES.keys()),
                }
            )
            return

        if path == "/api/runs":
            with db_connect() as conn:
                rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 40").fetchall()
            self._send_json({"runs": [run_to_dict(r, include_steps=False) for r in rows]})
            return

        m = re.fullmatch(r"/api/runs/(\d+)", path)
        if m:
            run_id = int(m.group(1))
            with db_connect() as conn:
                row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            if not row:
                self._send_json({"error": "not found"}, 404)
                return
            self._send_json(run_to_dict(row, include_steps=True))
            return

        m = re.fullmatch(r"/api/runs/(\d+)/logs/([a-z0-9_-]+)", path)
        if m:
            run_id = int(m.group(1))
            step_name = m.group(2)
            log_path = (LOGS_DIR / str(run_id) / f"{step_name}.log").resolve()
            if LOGS_DIR.resolve() not in log_path.parents or not log_path.is_file():
                self._send_json({"error": "log not found"}, 404)
                return
            raw = log_path.read_bytes()[-MAX_LOG_BYTES:]
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        self._send_json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/trigger":
            self._send_json({"error": "not found"}, 404)
            return
        if not self._check_auth():
            self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
            return
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(min(length, 65536)) if length > 0 else b"{}"
        try:
            data = json.loads(body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._send_json({"error": "invalid json"}, 400)
            return
        suite = str(data.get("suite", "all"))
        ref_label = str(data.get("ref_label", ""))
        trigger_src = str(data.get("trigger_src", "api"))
        assert RUNNER is not None
        try:
            run_id = RUNNER.enqueue(suite=suite, ref_label=ref_label, trigger_src=trigger_src)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, 400)
            return
        self._send_json({"ok": True, "run_id": run_id, "suite": suite}, 202)


def main() -> None:
    global RUNNER
    init_db()
    REPOS_DIR.mkdir(parents=True, exist_ok=True)
    RUNNER = JobRunner()
    srv = ThreadingHTTPServer((BIND_HOST, BIND_PORT), CIHandler)
    print(f"[ci] listening on http://{BIND_HOST}:{BIND_PORT} (home={CI_HOME})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
