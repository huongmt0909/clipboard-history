#!/usr/bin/env bash
set -euo pipefail

UID_NUM="$(id -u)"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/${UID_NUM}}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=${XDG_RUNTIME_DIR}/bus}"
export YDOTOOL_SOCKET="${YDOTOOL_SOCKET:-/tmp/.ydotool_socket}"
export DISPLAY="${DISPLAY:-:0}"

if [[ -z "${WAYLAND_DISPLAY:-}" ]]; then
  for socket in "${XDG_RUNTIME_DIR}"/wayland-*; do
    if [[ -S "${socket}" ]]; then
      WAYLAND_DISPLAY="$(basename "${socket}")"
      export WAYLAND_DISPLAY
      break
    fi
  done
fi

if [[ -n "${WAYLAND_DISPLAY:-}" ]]; then
  export XDG_SESSION_TYPE="${XDG_SESSION_TYPE:-wayland}"
fi

exec python3 "${HOME}/.local/share/clipboard-history/clipboard_history.py" "$@"
