#!/usr/bin/env bash
# Sync public repos directly from GitHub on ssh wsl and overlay tiny incremental git bundles
# for local commits (zero secrets, zero local policy files, zero Apple blobs, fast over SSH).
set -euo pipefail

HOST="${UNIXNU_CI_SSH_HOST:-wsl}"
PORT="${UNIXNU_CI_PORT:-18765}"
TMP_DIR="$(mktemp -d -t unixnu-ci-sync.XXXXXX)"
trap 'rm -rf "$TMP_DIR"' EXIT

WS_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# Format: local_dir_name|ws_rel_path|github_url|upstream_ref|fallback_branch
REPOS=(
  "UniXNU|UniXNU|https://github.com/UniXNU/UniXNU.git|upstream/main|main"
  "UniXNU-sheng|UniXNU-sheng|https://github.com/UniXNU/UniXNU-sheng.git|upstream/main|main"
  "GopFramebuffer|UniXNU/drivers/GopFramebuffer|https://github.com/UniXNU/GopFramebuffer.git|origin/main|main"
  "NativeMetal|NativeMetal|https://github.com/UniXNU/NativeMetal.git|upstream/main|main"
  "uefi-sheng|uefi-sheng|https://github.com/UniXNU/uefi-sheng.git|upstream/sheng|sheng"
  "LLM-Docs|LLM-Docs|https://github.com/UniXNU/LLM-Docs.git|upstream/main|main"
)

REF_LABEL="local-sync"
OVERRIDE_SPECS=""

while [ $# -gt 0 ]; do
  case "$1" in
    --override)
      [ $# -ge 2 ] || { echo "error: --override requires <repo>=<path>" >&2; exit 2; }
      OVERRIDE_SPECS="${OVERRIDE_SPECS}${2}"$'\n'
      shift 2
      ;;
    --ref)
      [ $# -ge 2 ] || { echo "error: --ref requires <label>" >&2; exit 2; }
      REF_LABEL="$2"
      shift 2
      ;;
    --)
      shift
      break
      ;;
    -*)
      echo "error: unknown flag: $1" >&2
      exit 2
      ;;
    *)
      break
      ;;
  esac
done

cmd="${1:-sync-and-run}"
suite="${2:-all}"

lookup_override() {
  local want="$1" line key val
  while IFS= read -r line; do
    [ -z "$line" ] && continue
    key="${line%%=*}"
    val="${line#*=}"
    if [ "$key" = "$want" ]; then
      printf '%s\n' "$val"
      return 0
    fi
  done <<< "$OVERRIDE_SPECS"
  return 1
}

resolve_upstream_ref() {
  local repo_dir="$1" preferred="$2" cand
  for cand in "$preferred" upstream/main upstream/sheng origin/main origin/sheng; do
    [ -z "$cand" ] && continue
    if git -C "$repo_dir" rev-parse --verify "$cand" >/dev/null 2>&1; then
      printf '%s\n' "$cand"
      return 0
    fi
  done
  return 1
}

sync_server() {
  echo "== Syncing CI server code to $HOST:~/ci-server/ =="
  ssh "$HOST" "mkdir -p ~/ci-server/app ~/ci-server/docker ~/ci-server/repos ~/ci-server/data/logs ~/ci-server/.bundles"
  scp -q \
    "$WS_ROOT/scripts/wsl-ci/ci_server.py" \
    "$HOST:~/ci-server/app/ci_server.py"
  scp -q \
    "$WS_ROOT/scripts/wsl-ci/docker/Dockerfile.base" \
    "$WS_ROOT/scripts/wsl-ci/docker/Dockerfile.xnu" \
    "$HOST:~/ci-server/docker/"
  scp -q \
    "$WS_ROOT/scripts/wsl-ci/unixnu-ci.service" \
    "$HOST:~/.config/systemd/user/unixnu-ci.service"
  ssh "$HOST" "chmod +x ~/ci-server/app/ci_server.py"
}

sync_repos() {
  echo "== Step 1: Ensure upstream mirrors exist on $HOST (cloned directly from GitHub) =="
  ssh "$HOST" '
    set -euo pipefail
    mkdir -p ~/ci-server/repos ~/ci-server/.bundles
    sync_one() {
      local name="$1" url="$2" branch="$3"
      local dst="$HOME/ci-server/repos/$name"
      if [ ! -d "$dst/.git" ]; then
        echo "  cloning $name ($branch) from $url..."
        git clone --quiet --depth 200 --branch "$branch" --origin upstream "$url" "$dst"
      else
        git -C "$dst" remote set-url upstream "$url" 2>/dev/null || git -C "$dst" remote add upstream "$url"
        git -C "$dst" fetch --quiet upstream "$branch"
      fi
      echo "  ready $name upstream/$branch @ $(git -C "$dst" rev-parse --short=12 upstream/$branch)"
    }
    sync_one UniXNU         https://github.com/UniXNU/UniXNU.git         main
    sync_one UniXNU-sheng   https://github.com/UniXNU/UniXNU-sheng.git   main
    sync_one GopFramebuffer https://github.com/UniXNU/GopFramebuffer.git main
    sync_one NativeMetal    https://github.com/UniXNU/NativeMetal.git    main
    sync_one uefi-sheng     https://github.com/UniXNU/uefi-sheng.git     sheng
    sync_one LLM-Docs       https://github.com/UniXNU/LLM-Docs.git       main
  '

  echo "== Step 2: Create tiny incremental git bundles for local commits (if ahead) =="
  uploaded=0
  for entry in "${REPOS[@]}"; do
    IFS='|' read -r name rel _url up_ref branch <<<"$entry"
    if override_path="$(lookup_override "$name")"; then
      case "$override_path" in
        /*) src="$override_path" ;;
        *) src="$WS_ROOT/$override_path" ;;
      esac
      echo "  [override] $name -> $src"
    else
      src="$WS_ROOT/$rel"
    fi
    if [ ! -d "$src/.git" ] && [ ! -f "$src/.git" ]; then
      echo "  SKIP $name (missing $src)"
      continue
    fi
    if ! resolved_ref="$(resolve_upstream_ref "$src" "$up_ref")"; then
      echo "  FAIL $name: cannot resolve upstream ref ($up_ref) in $src" >&2
      exit 1
    fi
    ahead="$(git -C "$src" rev-list --count "$resolved_ref..HEAD" 2>/dev/null || echo 0)"
    if [ "$ahead" -eq 0 ]; then
      echo "  $name: clean (0 ahead of $resolved_ref), will checkout upstream/$branch"
      continue
    fi
    # Check prerequisite commit exists on WSL; if shallow clone lacks it, deepen in step 3.
    base_sha="$(git -C "$src" merge-base "$resolved_ref" HEAD)"
    bundle="$TMP_DIR/$name.bundle"
    git -C "$src" bundle create "$bundle" "$base_sha..HEAD" >/dev/null 2>&1
    printf '%s\n' "$base_sha" > "$TMP_DIR/$name.base"
    echo "  bundle $name ($ahead commit(s) over ${base_sha:0:12}, $(du -h "$bundle" | awk '{print $1}'))"
    uploaded=$((uploaded + 1))
  done

  if [ "$uploaded" -gt 0 ]; then
    echo "== Step 3: Upload incremental bundles to $HOST =="
    scp -q "$TMP_DIR/"*.bundle "$TMP_DIR/"*.base "$HOST:~/ci-server/.bundles/"
  fi

  echo "== Step 4: Apply bundles and detach HEAD on $HOST =="
  ssh "$HOST" '
    set -euo pipefail
    for spec in "UniXNU:main" "UniXNU-sheng:main" "GopFramebuffer:main" "NativeMetal:main" "uefi-sheng:sheng" "LLM-Docs:main"; do
      name="${spec%:*}"
      branch="${spec#*:}"
      dst="$HOME/ci-server/repos/$name"
      b="$HOME/ci-server/.bundles/$name.bundle"
      bf="$HOME/ci-server/.bundles/$name.base"
      if [ -f "$b" ] && [ -f "$bf" ]; then
        base="$(cat "$bf")"
        if ! git -C "$dst" cat-file -e "$base^{commit}" 2>/dev/null; then
          echo "  unshallowing $name to reach $base..."
          git -C "$dst" fetch --quiet --unshallow upstream "$branch" 2>/dev/null || git -C "$dst" fetch --quiet upstream "$base"
        fi
        git -C "$dst" fetch --quiet --force "$b" "HEAD:refs/ci/head"
        git -C "$dst" checkout --quiet --force --detach refs/ci/head
      else
        git -C "$dst" checkout --quiet --force --detach "upstream/$branch"
      fi
      git -C "$dst" clean -fdq
      echo "  HEAD $name @ $(git -C "$dst" rev-parse --short=12 HEAD) (ahead $(git -C "$dst" rev-list --count upstream/$branch..HEAD))"
    done
    rm -rf ~/ci-server/.bundles
    # Sync public Adreno740 submodule inside UniXNU (needed by UniXNU-sheng check-gpu-power-host.py).
    a740_dst="$HOME/ci-server/repos/UniXNU/drivers/Adreno740"
    a740_url="https://github.com/UniXNU/Adreno740.git"
    a740_pin="$(git -C "$HOME/ci-server/repos/UniXNU" ls-tree HEAD drivers/Adreno740 | awk "{print \$3}" || true)"
    if [ ! -d "$a740_dst/.git" ]; then
      echo "  cloning Adreno740 into UniXNU/drivers/Adreno740..."
      mkdir -p "$(dirname "$a740_dst")"
      git clone --quiet --depth 50 --branch main --origin upstream "$a740_url" "$a740_dst"
    else
      git -C "$a740_dst" remote set-url upstream "$a740_url" 2>/dev/null || git -C "$a740_dst" remote add upstream "$a740_url"
      git -C "$a740_dst" fetch --quiet upstream main
    fi
    if [ -n "$a740_pin" ]; then
      if ! git -C "$a740_dst" cat-file -e "$a740_pin^{commit}" 2>/dev/null; then
        git -C "$a740_dst" fetch --quiet upstream "$a740_pin" || git -C "$a740_dst" fetch --quiet --unshallow upstream main || true
      fi
      git -C "$a740_dst" checkout --quiet --force --detach "$a740_pin" 2>/dev/null || git -C "$a740_dst" checkout --quiet --force --detach upstream/main
    else
      git -C "$a740_dst" checkout --quiet --force --detach upstream/main
    fi
    echo "  HEAD Adreno740 @ $(git -C "$a740_dst" rev-parse --short=12 HEAD)"
  '
}

trigger_and_wait() {
  local want_suite="$1" payload
  echo "== Triggering CI suite '$want_suite' on $HOST (ref=$REF_LABEL) =="
  payload="$(python3 -c 'import json,sys; print(json.dumps({"suite": sys.argv[1], "ref_label": sys.argv[2], "trigger_src": "cli"}))' "$want_suite" "$REF_LABEL")"
  run_id="$(printf '%s' "$payload" | ssh "$HOST" "curl -sf -X POST http://127.0.0.1:$PORT/api/trigger -H 'Content-Type: application/json' --data-binary @- | python3 -c 'import sys,json; print(json.load(sys.stdin)[\"run_id\"])'")"
  echo "  run_id=$run_id"
  while true; do
    out="$(ssh "$HOST" "curl -sf http://127.0.0.1:$PORT/api/runs/$run_id")"
    st="$(echo "$out" | python3 -c 'import sys,json; print(json.load(sys.stdin)["status"])')"
    if [ "$st" != "queued" ] && [ "$st" != "running" ]; then
      echo "$out" | python3 -c '
import sys, json
d = json.load(sys.stdin)
print("RUN #%s suite=%s status=%s duration=%ss" % (d["id"], d["suite"], d["status"], d["duration_s"]))
for s in d["steps"]:
    print("  [%-7s] %-22s rc=%s %ss" % (s["status"].upper(), s["name"], s["exit_code"], s["duration_s"]))
'
      [ "$st" = "passed" ]
      return $?
    fi
    sleep 4
  done
}

case "$cmd" in
  sync-server) sync_server ;;
  sync-repos) sync_repos ;;
  sync-all) sync_server; sync_repos ;;
  run) trigger_and_wait "$suite" ;;
  sync-and-run) sync_server; sync_repos; trigger_and_wait "$suite" ;;
  *)
    echo "usage: $0 {sync-server|sync-repos|sync-all|run [suite]|sync-and-run [suite]}" >&2
    exit 2
    ;;
esac
