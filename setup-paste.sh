#!/usr/bin/env bash
set -euo pipefail

SERVICE_DIR="$HOME/.config/systemd/user"
SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> Cài auto-paste cho Clipboard History (ydotoold + uinput)"

sudo apt install -y ydotool ydotoold xdotool

echo "==> Cấu hình quyền uinput..."
sudo modprobe uinput
if [[ ! -f /etc/udev/rules.d/80-uinput.rules ]]; then
  echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' | sudo tee /etc/udev/rules.d/80-uinput.rules
  sudo udevadm control --reload-rules
  sudo udevadm trigger
fi

if id -nG "$USER" | tr ' ' '\n' | grep -qx input; then
  echo "==> User đã có trong nhóm input."
else
  echo "==> Thêm user vào nhóm input..."
  sudo usermod -aG input "$USER"
  NEED_RELOGIN=1
fi

mkdir -p "$SERVICE_DIR"
cat > "$SERVICE_DIR/ydotoold.service" <<'EOF'
[Unit]
Description=ydotool input daemon
After=graphical-session.target

[Service]
Type=simple
ExecStart=/usr/bin/ydotoold
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
EOF

if [[ "${NEED_RELOGIN:-0}" == "1" ]]; then
  echo
  echo "QUAN TRỌNG: Đăng xuất và đăng nhập lại trước khi bật ydotoold."
  echo "Sau khi đăng nhập lại, chạy: systemctl --user enable --now ydotoold"
else
  systemctl --user daemon-reload
  systemctl --user enable --now ydotoold.service
  sleep 1
  if systemctl --user is-active --quiet ydotoold; then
    echo "==> ydotoold đang chạy."
  else
    echo "==> ydotoold chưa chạy. Kiểm tra: journalctl --user -u ydotoold -n 20"
  fi
fi

if ! grep -q 'YDOTOOL_SOCKET' "$HOME/.profile" 2>/dev/null; then
  echo 'export YDOTOOL_SOCKET="/tmp/.ydotool_socket"' >> "$HOME/.profile"
fi

install -m 755 "$SOURCE_DIR/clipboard_history.py" "$HOME/.local/share/clipboard-history/clipboard_history.py"

echo
echo "Cài xong!"
echo "- Kiểm tra: clipboard-history check-paste"
echo "- Test: mở app, đặt con trỏ vào ô text, chạy: ydotool key ctrl+v"
if [[ "${NEED_RELOGIN:-0}" == "1" ]]; then
  echo "- BẮT BUỘC: Đăng xuất và đăng nhập lại, rồi chạy: systemctl --user enable --now ydotoold"
fi
