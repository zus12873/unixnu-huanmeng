#!/usr/bin/env bash
# Mandatory local pre-PR CI gate for macos_on_mipad6spro.
# Validates hygiene, secrets, AI signatures, porting-record, macOS-only checks
# (when touched), and WSL Docker CI suites on the exact committed PR worktree.
set -euo pipefail

WS_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WSL_CI="$WS_ROOT/scripts/wsl-ci/wsl-ci.sh"

usage() {
  cat >&2 <<'EOF'
Usage:
  ./scripts/pr-ci-gate.sh <repo-name> [worktree-path] [options]

Repos with mapped WSL CI suites:
  UniXNU, UniXNU-sheng, GopFramebuffer, uefi-sheng, NativeMetal,
  LLM-Docs, UniXNU-sm8550-common

Options:
  --base <ref>          Explicit upstream base ref (auto: upstream/main|upstream/sheng|origin/main|origin/sheng)
  --suites <s1,s2,...>  Override WSL CI suites (comma-separated, e.g. hygiene,unixnu-sheng-host)
  --fetch               Fetch upstream remote before checking divergence
  --strict-base         Fail if HEAD is behind the resolved upstream base ref
  --skip-wsl            Skip WSL Docker CI suites (local checks only; NOT sufficient for PR unless WSL unavailable and stated)
  --skip-macos          Skip macOS-only host checks (e.g. test_music_bridge.py)
  --no-restore          Leave WSL ~/ci-server/repos/ at the overridden PR worktree after exit
  -h, --help            Show this help
EOF
}

if [ $# -lt 1 ]; then
  usage
  exit 2
fi

REPO=""
WT_ARG=""
EXPLICIT_BASE=""
SUITES_OVERRIDE=""
DO_FETCH=0
STRICT_BASE=0
SKIP_WSL=0
SKIP_MACOS=0
RESTORE_WSL=1

while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --base)
      [ $# -ge 2 ] || { echo "error: --base requires <ref>" >&2; exit 2; }
      EXPLICIT_BASE="$2"
      shift 2
      ;;
    --suites)
      [ $# -ge 2 ] || { echo "error: --suites requires <s1,s2,...>" >&2; exit 2; }
      SUITES_OVERRIDE="$2"
      shift 2
      ;;
    --fetch)
      DO_FETCH=1
      shift
      ;;
    --strict-base)
      STRICT_BASE=1
      shift
      ;;
    --skip-wsl)
      SKIP_WSL=1
      shift
      ;;
    --skip-macos)
      SKIP_MACOS=1
      shift
      ;;
    --no-restore)
      RESTORE_WSL=0
      shift
      ;;
    -*)
      echo "error: unknown flag: $1" >&2
      usage
      exit 2
      ;;
    *)
      if [ -z "$REPO" ]; then
        REPO="$1"
      elif [ -z "$WT_ARG" ]; then
        WT_ARG="$1"
      else
        echo "error: unexpected argument: $1" >&2
        usage
        exit 2
      fi
      shift
      ;;
  esac
done

if [ -z "$REPO" ]; then
  usage
  exit 2
fi

if [ -z "$WT_ARG" ]; then
  WT="$WS_ROOT/$REPO"
else
  case "$WT_ARG" in
    /*) WT="$WT_ARG" ;;
    *) WT="$WS_ROOT/$WT_ARG" ;;
  esac
fi

if [ ! -e "$WT/.git" ]; then
  echo "FAIL: not a git checkout/worktree: $WT" >&2
  exit 1
fi
WT="$(cd "$WT" && pwd -P)"

MAIN_CHECKOUT=""
if [ -e "$WS_ROOT/$REPO/.git" ]; then
  MAIN_CHECKOUT="$(cd "$WS_ROOT/$REPO" && pwd -P)"
fi
IS_OVERRIDE=0
if [ -z "$MAIN_CHECKOUT" ] || [ "$WT" != "$MAIN_CHECKOUT" ]; then
  IS_OVERRIDE=1
fi

echo "== [1/6] Worktree cleanliness & branch identity =="
echo "  repo=$REPO"
echo "  worktree=$WT"
BRANCH="$(git -C "$WT" rev-parse --abbrev-ref HEAD)"
HEAD_SHA="$(git -C "$WT" rev-parse HEAD)"
echo "  branch=$BRANCH head=${HEAD_SHA:0:12}"

DIRTY="$(git -C "$WT" status --porcelain)"
if [ -n "$DIRTY" ]; then
  echo "FAIL: worktree has uncommitted or untracked changes:" >&2
  echo "$DIRTY" >&2
  echo "Commit or remove them before running the pre-PR CI gate." >&2
  exit 1
fi

if [ "$DO_FETCH" -eq 1 ]; then
  echo "== Fetching upstream remote =="
  if git -C "$WT" remote get-url upstream >/dev/null 2>&1; then
    git -C "$WT" fetch --quiet upstream
  elif git -C "$WT" remote get-url origin >/dev/null 2>&1; then
    git -C "$WT" fetch --quiet origin
  fi
fi

BASE=""
if [ -n "$EXPLICIT_BASE" ]; then
  BASE="$EXPLICIT_BASE"
  git -C "$WT" rev-parse --verify "$BASE" >/dev/null 2>&1 || { echo "FAIL: base ref not found: $BASE" >&2; exit 1; }
else
  for cand in upstream/main upstream/sheng origin/main origin/sheng; do
    if git -C "$WT" rev-parse --verify "$cand" >/dev/null 2>&1; then
      BASE="$cand"
      break
    fi
  done
fi
if [ -z "$BASE" ]; then
  echo "FAIL: could not resolve upstream base ref (pass --base <ref>)" >&2
  exit 1
fi

BASE_SHA="$(git -C "$WT" rev-parse "$BASE")"
MB="$(git -C "$WT" merge-base "$BASE" HEAD)"
AHEAD="$(git -C "$WT" rev-list --count "$MB..HEAD")"
BEHIND="$(git -C "$WT" rev-list --count "HEAD..$BASE")"
echo "  base=$BASE (${BASE_SHA:0:12}) merge-base=${MB:0:12} ahead=$AHEAD behind=$BEHIND"

if [ "$AHEAD" -eq 0 ]; then
  echo "FAIL: branch has 0 commits ahead of $BASE" >&2
  exit 1
fi
if [ "$BEHIND" -gt 0 ]; then
  if [ "$STRICT_BASE" -eq 1 ]; then
    echo "FAIL: branch is behind $BASE by $BEHIND commit(s) (--strict-base)" >&2
    exit 1
  else
    echo "  WARN: branch is behind $BASE by $BEHIND commit(s); consider rebasing onto latest $BASE before opening PR"
  fi
fi

echo "== [2/6] Local diff, secrets, policy & commit-message hygiene =="
git -C "$WT" diff --check "$MB..HEAD" || { echo "FAIL: git diff --check reported whitespace/conflict marker errors" >&2; exit 1; }

if git -C "$WT" ls-files | grep -iE '(unixnu\.local\.toml|tablet_ed25519|known_hosts|tablet-address|tablet-account|\.pem$|\.key$)'; then
  echo "FAIL: forbidden tracked filename found in index" >&2
  exit 1
fi

CHANGED_FILES="$(git -C "$WT" diff --name-only "$MB..HEAD")"
if printf '%s\n' "$CHANGED_FILES" | grep -q '^scripts/policies/macos-27\.3-26C5035r/'; then
  echo "FAIL: local root-volume policy files must not be modified in PR" >&2
  exit 1
fi

if git -C "$WT" log --format="%h %B" "$MB..HEAD" | grep -inE 'co-authored-by:.*(claude|gemini|chatgpt|codex|openai)|generated with claude code'; then
  echo "FAIL: forbidden AI signature found in commit messages" >&2
  exit 1
fi

if git -C "$WT" diff "$MB..HEAD" | grep -E '^\+[^+]' | grep -E 'BEGIN (RSA |OPENSSH |EC )?PRIVATE KEY|unique_chip_id\s*=|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}'; then
  echo "FAIL: potential secret found in PR diff" >&2
  exit 1
fi

# Soft check: warn on subjects that do not follow Conventional Commits style.
while IFS= read -r subj; do
  [ -z "$subj" ] && continue
  if ! printf '%s\n' "$subj" | grep -qE '^(feat|fix|docs|build|chore|refactor|test|perf)(\([a-z0-9_.-]+\))?: '; then
    echo "  WARN: commit subject does not match type(scope): subject -> $subj"
  fi
done <<< "$(git -C "$WT" log --format='%s' "$MB..HEAD")"
echo "  PASS: local hygiene checks clean ($AHEAD commit(s))"

echo "== [3/6] Device porting-record check =="
if [ -f "$WT/porting.toml" ]; then
  if [ ! -f "$WS_ROOT/UniXNU/scripts/porting-record.py" ]; then
    echo "FAIL: missing UniXNU/scripts/porting-record.py" >&2
    exit 1
  fi
  python3 "$WS_ROOT/UniXNU/scripts/porting-record.py" check --device "$WT" --base "$BASE"
  echo "  PASS: porting-record.py check exit 0"
else
  echo "  SKIP: no porting.toml in $REPO"
fi

echo "== [4/6] macOS-only host checks =="
if [ "$SKIP_MACOS" -eq 1 ]; then
  echo "  SKIP: --skip-macos specified"
elif [ "$REPO" = "UniXNU" ]; then
  if printf '%s\n' "$CHANGED_FILES" | grep -qE '^(scripts/music-bridge/|tests/macos/test_music_bridge\.py)'; then
    echo "  Running tests/macos/test_music_bridge.py (arm64e ObjC/AVFoundation)..."
    python3 "$WT/tests/macos/test_music_bridge.py"
    echo "  PASS: test_music_bridge.py"
  else
    echo "  SKIP: scripts/music-bridge/ untouched"
  fi
elif [ "$REPO" = "NativeMetal" ]; then
  if printf '%s\n' "$CHANGED_FILES" | grep -qE '^(objc/|src/|tools/)'; then
    echo "  NOTE: NativeMetal C++/ObjC/Metal files changed; Linux CI covers rust/schemas only."
    echo "        Run affected macOS Metal/ObjC host tests locally before opening a GPU PR."
  else
    echo "  SKIP: NativeMetal non-Rust host paths untouched"
  fi
else
  echo "  SKIP: no extra macOS-only gate registered for $REPO"
fi

echo "== [5/6] WSL Docker CI gate =="
WSL_RESTORE_NEEDED=0
restore_wsl() {
  if [ "$WSL_RESTORE_NEEDED" -eq 1 ]; then
    echo "== Restoring WSL ~/ci-server/repos/ to local dev checkouts =="
    bash "$WSL_CI" sync-repos || echo "WARN: failed to restore WSL ~/ci-server/repos/; run 'bash scripts/wsl-ci/wsl-ci.sh sync-repos' manually" >&2
  fi
}
trap restore_wsl EXIT

PASSED_SUITES=""
if [ "$SKIP_WSL" -eq 1 ]; then
  echo "  SKIP: --skip-wsl specified (local-only run; record this explicitly if opening PR)"
else
  if [ -n "$SUITES_OVERRIDE" ]; then
    SUITE_LIST="$(printf '%s' "$SUITES_OVERRIDE" | tr ',' ' ')"
  else
    case "$REPO" in
      UniXNU)               SUITE_LIST="hygiene unixnu-core-host" ;;
      UniXNU-sheng)         SUITE_LIST="hygiene unixnu-sheng-porting-record unixnu-sheng-host" ;;
      GopFramebuffer)       SUITE_LIST="hygiene gopframebuffer-host" ;;
      uefi-sheng)           SUITE_LIST="hygiene uefi-sheng-host" ;;
      NativeMetal)          SUITE_LIST="hygiene nativemetal-rust" ;;
      LLM-Docs)             SUITE_LIST="hygiene" ;;
      UniXNU-sm8550-common) SUITE_LIST="hygiene" ;;
      *)
        echo "  WARN: repo '$REPO' has no dedicated WSL CI suite; running hygiene only"
        SUITE_LIST="hygiene"
        ;;
    esac
  fi

  REF_TAG="pr:${REPO}:${BRANCH}"
  if [ "$IS_OVERRIDE" -eq 1 ]; then
    case "$REPO" in
      UniXNU|UniXNU-sheng|GopFramebuffer|NativeMetal|uefi-sheng|LLM-Docs)
        echo "  Syncing WSL with override $REPO=$WT (ref=$REF_TAG)"
        if [ "$RESTORE_WSL" -eq 1 ]; then
          WSL_RESTORE_NEEDED=1
        fi
        bash "$WSL_CI" --override "$REPO=$WT" --ref "$REF_TAG" sync-repos
        ;;
      *)
        echo "  NOTE: $REPO is not mirrored on WSL; running hygiene against synced main repos"
        ;;
    esac
  else
    echo "  Syncing WSL main checkouts (ref=$REF_TAG)"
    bash "$WSL_CI" --ref "$REF_TAG" sync-repos
  fi

  for s in $SUITE_LIST; do
    bash "$WSL_CI" --ref "$REF_TAG" run "$s"
    PASSED_SUITES="${PASSED_SUITES} $s"
  done
  echo "  PASS: WSL CI suites passed:$PASSED_SUITES"
fi

echo "== [6/6] Pre-PR Gate Summary =="
echo "  STATUS:   PASS"
echo "  REPO:     $REPO ($WT)"
echo "  BRANCH:   $BRANCH @ ${HEAD_SHA:0:12} (base $BASE @ ${BASE_SHA:0:12}, ahead=$AHEAD, behind=$BEHIND)"
echo "  WSL_CI:   ${PASSED_SUITES:-skipped}"
echo ""
echo "Remaining checklist before pushing / opening PR:"
STEP=1
echo "  ${STEP}. Confirm explicit user approval before git push, gh pr create, or PR comments."
STEP=$((STEP + 1))
if [ "$REPO" = "NativeMetal" ] || [ "$REPO" = "GopFramebuffer" ] || [ "$REPO" = "AdrenoMetal" ] || [ "$REPO" = "Adreno740" ]; then
  echo "  ${STEP}. GPU/display PR: prepare matching UniXNU/LLM-Docs PR (LLM-Docs-pr-<topic>) and cross-link both PRs."
  STEP=$((STEP + 1))
fi
echo "  ${STEP}. Keep PR body free of AI signatures, secrets, local branch names, or image names."
STEP=$((STEP + 1))
echo "  ${STEP}. Separate host test results, compile results, and hardware results ('Not run on hardware' if untested)."
STEP=$((STEP + 1))
echo "  ${STEP}. After pushing and opening the PR, run 'gh pr checks' to confirm remote CI status."
