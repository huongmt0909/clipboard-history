#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$HOME/.local/share/clipboard-history"
BIN_DIR="$HOME/.local/bin"
APPLICATIONS_DIR="$HOME/.local/share/applications"
SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> Cài Clipboard History cho Ubuntu"

if ! command -v wl-copy >/dev/null 2>&1 || ! command -v wl-paste >/dev/null 2>&1; then
  echo "==> Cài wl-clipboard (Wayland clipboard)..."
  sudo apt update
  sudo apt install -y wl-clipboard
fi

if ! command -v zenity >/dev/null 2>&1; then
  echo "==> Cài zenity (popup chọn clipboard)..."
  sudo apt install -y zenity
fi

if ! command -v notify-send >/dev/null 2>&1; then
  echo "==> Cài libnotify-bin..."
  sudo apt install -y libnotify-bin
fi

mkdir -p "$APP_DIR" "$BIN_DIR" "$APPLICATIONS_DIR"

# Gỡ autostart cũ nếu có (không chạy nền nữa)
rm -f "$HOME/.config/autostart/clipboard-history.desktop"

install -m 755 "$SOURCE_DIR/clipboard_history.py" "$APP_DIR/clipboard_history.py"
install -m 755 "$SOURCE_DIR/clipboard-history-wrapper.sh" "$BIN_DIR/clipboard-history-wrapper"

cat > "$BIN_DIR/clipboard-history" <<EOF
#!/usr/bin/env bash
exec "$BIN_DIR/clipboard-history-wrapper" "\$@"
EOF
chmod +x "$BIN_DIR/clipboard-history"

# Launcher trong app grid để mở tay (KHÔNG tự chạy nền lúc đăng nhập)
cat > "$APPLICATIONS_DIR/clipboard-history.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Clipboard History
Comment=Lịch sử copy (text + ảnh) - chỉ chạy khi mở app
Exec=$BIN_DIR/clipboard-history-wrapper app
Terminal=false
Categories=Utility;
StartupNotify=false
EOF
update-desktop-database "$APPLICATIONS_DIR" 2>/dev/null || true

systemctl --user disable --now clipboard-history.service 2>/dev/null || true

python3 "$APP_DIR/clipboard_history.py" setup

echo
echo "Cài đặt xong!"
echo "- KHÔNG chạy nền: chỉ ghi lịch sử khi bạn mở app"
echo "- Mở app: tìm 'Clipboard History' trong app grid, hoặc chạy: clipboard-history app"
echo "- Xem lịch sử: Ctrl+Alt+V (đổi bằng: clipboard-history shortcut set)"
echo "- Auto-paste (bước 2): bash $SOURCE_DIR/setup-paste.sh rồi đăng nhập lại"
echo "- Kiểm tra auto-paste: clipboard-history check-paste"
