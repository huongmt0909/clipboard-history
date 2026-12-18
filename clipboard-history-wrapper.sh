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

# Đường nhanh: nếu app chạy ngầm đang giữ khoá thì chỉ cần gửi tín hiệu để nó mở danh sách,
# không phải khởi động Python + GTK mới. (flock -n thành công nghĩa là không có app nào.)
if [[ "${1:-}" == "show" ]]; then
  LOCK="${XDG_RUNTIME_DIR}/clipboard-history.lock"
  if [[ -s "${LOCK}" ]] && ! flock -n "${LOCK}" true 2>/dev/null; then
    APP_PID="$(<"${LOCK}")"
    if [[ "${APP_PID}" =~ ^[0-9]+$ ]] && kill -USR2 "${APP_PID}" 2>/dev/null; then
      exit 0
    fi
  fi
fi

exec python3 "${HOME}/.local/share/clipboard-history/clipboard_history.py" "$@"
