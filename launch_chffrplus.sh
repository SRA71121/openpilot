#!/usr/bin/bash

if [ -z "$BASEDIR" ]; then
  BASEDIR="/data/openpilot"
fi

source "$BASEDIR/launch_env.sh"

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null && pwd )"

function agnos_init {
  # TODO: move this to agnos
  sudo rm -f /data/etc/NetworkManager/system-connections/*.nmmeta

  # set success flag for current boot slot
  sudo abctl --set_success

  # TODO: do this without udev in AGNOS
  # udev does this, but sometimes we startup faster
  sudo chgrp gpu /dev/adsprpc-smd /dev/ion /dev/kgsl-3d0
  sudo chmod 660 /dev/adsprpc-smd /dev/ion /dev/kgsl-3d0

  # Check if AGNOS update is required
  if [ $(< /VERSION) != "$AGNOS_VERSION" ]; then
    AGNOS_PY="$DIR/system/hardware/tici/agnos.py"
    MANIFEST="$DIR/system/hardware/tici/agnos.json"
    if $AGNOS_PY --verify $MANIFEST; then
      sudo reboot
    fi
    $DIR/system/hardware/tici/updater $AGNOS_PY $MANIFEST
  fi
}

# Smart Eco fork: update safety net (Dec 25 2026). When an update is swapped in, the version that was running is kept in
# $STAGING_ROOT/old_openpilot until the new one's updater starts. If the new one fails to compile twice (with a reboot in
# between), put the old one back, so a bad update never needs a hard reset. No old version kept = same as stock.
OLD_DIR="$STAGING_ROOT/old_openpilot"
BUILD_FAILS="$STAGING_ROOT/build_failures"   # goes away with the staging area once the updater runs
BAD_UPDATE="/data/bad_update"                # commit that failed to compile: don't install that one again
[ -n "$BAD_UPDATE_FILE" ] && BAD_UPDATE="$BAD_UPDATE_FILE"   # tests only

function commit_of {
  git -c safe.directory='*' -C "$1" rev-parse HEAD 2> /dev/null
}

function is_bad_update {
  [ -f "$BAD_UPDATE" ] || return 1
  local commit
  commit="$(commit_of "$1")"
  [ -n "$commit" ] && [ "$commit" == "$(cat "$BAD_UPDATE")" ]
}

function can_go_back {
  [ -x "$OLD_DIR/launch_openpilot.sh" ] && [ -f "$OLD_DIR/launch_chffrplus.sh" ] && [ -f "$OLD_DIR/selfdrive/manager/manager.py" ]
}

function build_fails {
  local n
  n="$(cat "$BUILD_FAILS" 2> /dev/null)"
  [[ "$n" =~ ^[0-9]+$ ]] && echo "$n" || echo 0
}

# Only called after a failed compile with an old version to go back to
function handle_failed_build {
  if [ "$(build_fails)" -lt 2 ]; then
    echo "update failed to compile, rebooting to try once more"
    sync
    sudo reboot
    return
  fi

  echo "update failed to compile twice, going back to the last working version"
  commit_of "$BASEDIR" > "$BAD_UPDATE"
  cp "$BASEDIR/launch_chffrplus.sh" "$OLD_DIR/launch_chffrplus.sh.new"   # so it knows to skip the bad one from here on
  chmod +x "$OLD_DIR/launch_chffrplus.sh.new"
  mv -f "$OLD_DIR/launch_chffrplus.sh.new" "$OLD_DIR/launch_chffrplus.sh"
  rm -f "$BUILD_FAILS"
  rm -rf "$STAGING_ROOT/failed_openpilot"
  sync
  if mv "$BASEDIR" "$STAGING_ROOT/failed_openpilot"; then
    mv "$OLD_DIR" "$BASEDIR" || mv "$STAGING_ROOT/failed_openpilot" "$BASEDIR"
  fi
  sync
  sudo reboot
}

function launch {
  # Remove orphaned git lock if it exists on boot
  [ -f "$DIR/.git/index.lock" ] && rm -f $DIR/.git/index.lock

  # Check to see if there's a valid overlay-based update available. Conditions
  # are as follows:
  #
  # 1. The BASEDIR init file has to exist, with a newer modtime than anything in
  #    the BASEDIR Git repo. This checks for local development work or the user
  #    switching branches/forks, which should not be overwritten.
  # 2. The FINALIZED consistent file has to exist, indicating there's an update
  #    that completed successfully and synced to disk.

  if [ -f "${BASEDIR}/.overlay_init" ]; then
    find ${BASEDIR}/.git -newer ${BASEDIR}/.overlay_init | grep -q '.' 2> /dev/null
    if [ $? -eq 0 ]; then
      echo "${BASEDIR} has been modified, skipping overlay update installation"
    else
      if [ -f "${STAGING_ROOT}/finalized/.overlay_consistent" ]; then
        if is_bad_update "${STAGING_ROOT}/finalized"; then
          echo "this update already failed to compile, not installing it"
        elif [ ! -d /data/safe_staging/old_openpilot ]; then
          echo "Valid overlay update found, installing"
          LAUNCHER_LOCATION="${BASH_SOURCE[0]}"

          mv $BASEDIR /data/safe_staging/old_openpilot
          mv "${STAGING_ROOT}/finalized" $BASEDIR
          cd $BASEDIR

          echo "Restarting launch script ${LAUNCHER_LOCATION}"
          unset AGNOS_VERSION
          exec "${LAUNCHER_LOCATION}"
        else
          echo "openpilot backup found, not updating"
          # TODO: restore backup? This means the updater didn't start after swapping
        fi
      fi
    fi
  fi

  # handle pythonpath
  ln -sfn $(pwd) /data/pythonpath
  export PYTHONPATH="$PWD"

  # hardware specific init
  if [ -f /AGNOS ]; then
    agnos_init
  fi

  # write tmux scrollback to a file
  tmux capture-pane -pq -S-1000 > /tmp/launch_log

  # start manager
  cd selfdrive/manager
  if [ ! -f $DIR/prebuilt ]; then
    if can_go_back && [ "$(build_fails)" -ge 2 ]; then
      handle_failed_build   # power was pulled or Reboot was tapped before it could go back
      while true; do sleep 1; done
    fi
    if can_go_back; then
      fails_before="$(build_fails)"
      if BUILD_FAILS_FILE="$BUILD_FAILS" ./build.py; then
        rm -f "$BUILD_FAILS"
      else
        # build.py counts a failed compile itself; count it here if build.py broke before it could
        [ "$(build_fails)" == "$fails_before" ] && echo $((fails_before + 1)) > "$BUILD_FAILS"
        handle_failed_build
        while true; do sleep 1; done
      fi
    else
      ./build.py
    fi
  fi
  ./manager.py

  # if broken, keep on screen error
  while true; do sleep 1; done
}

launch
