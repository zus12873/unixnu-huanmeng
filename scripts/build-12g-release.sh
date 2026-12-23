#!/bin/zsh
# Builds the 12 GiB RELEASE image for the local tablet with every local input named in one place.
#
# usage: scripts/build-12g-release.sh <name>
#   <name>  log suffix; the log goes to $OUT/release-build-<name>.log
#
# ./unixnu release resets submodules to the pinned commits, so drivers that are ahead of their pin are passed as local modules.
# Overrides: OUT, DEPS, DATA_SEED, STOCK_AUDIO, KERNEL_ARGS (space separated).
set -eu
ROOT=${0:A:h:h}
NAME=${1:?usage: build-12g-release.sh <name>}

BUILD=/Volumes/UniXNUBuild
OUT=${OUT:-$BUILD/sheng-macos27-usbhostfix-12g-20261221}
DEPS=${DEPS:-$BUILD/fulltest-deps-20261221}
DATA_SEED=${DATA_SEED:-$BUILD/unixnu-out/sheng/macos-27.3-26C5035r/sheng_macos/runtime/data.daily-39f9ad3f.dbr}
STOCK_AUDIO=${STOCK_AUDIO:-$BUILD/stock-audio-sheng/manifest-switch.json}
COREFP=$ROOT/UniXNU/.cache/corefp
# aks-keybag=0: with 1 the keychain wraps new items in a format that images before 2026-12-22 cannot read, so there is no way back.
KERNEL_ARGS=${KERNEL_ARGS:-dp=3 gpu-acd=1 gpu-ifpc=1 aks-keybag=0}

# A missing input would build an image without that feature, so stop instead.
mount | grep -q " on $BUILD " || { print -u2 "not mounted: $BUILD (hdiutil attach /Volumes/12873/UniXNU-build.sparsebundle)"; exit 1; }
for path_ in $OUT $DATA_SEED $STOCK_AUDIO $COREFP/libCoreFP.so $DEPS/{ArmDTPlatform,QcomDwc3,GopFramebuffer,Ath12kWifi,QcomIris} $ROOT/UniXNU-sm8550-common/kits/Sm8550Platform; do
    [[ -e $path_ ]] || { print -u2 "missing input: $path_"; exit 1; }
done

export QCOM_DWC3_DIR=$DEPS/QcomDwc3
export ATH12K_WIFI_DIR=$DEPS/Ath12kWifi
export UNIXNU_COREFP_LOCAL_DIR=$COREFP
export SHENG_STOCK_AUDIO_MANIFEST=$STOCK_AUDIO
export UNIXNU_FIRMWARE_DEFINES=SHENG_RAM_GB=12
export UNIXNU_BOOT_MENU_THEME=oc-like

args=(release --os macos-27 --out $OUT --no-deps --target RELEASE --data-ramdisk $DATA_SEED
      --local-module ArmDTPlatform=$DEPS/ArmDTPlatform
      --local-module QcomDwc3=$DEPS/QcomDwc3
      --local-module GopFramebuffer=$DEPS/GopFramebuffer
      --local-module Ath12kWifi=$DEPS/Ath12kWifi
      --local-module QcomIris=$DEPS/QcomIris
      --local-module kit:Sm8550Platform=$ROOT/UniXNU-sm8550-common/kits/Sm8550Platform)
for arg in ${=KERNEL_ARGS}; do args+=(--kernel-arg $arg); done

cd $ROOT/UniXNU
LOG=$OUT/release-build-$NAME.log
[[ -e $LOG ]] && { print -u2 "log exists, choose another name: $LOG"; exit 1; }
set +e
./unixnu $args > $LOG 2>&1
rc=$?
print "BUILD_EXIT=$rc" >> $LOG
print "BUILD_EXIT=$rc log=$LOG"
exit $rc
