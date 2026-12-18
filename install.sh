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

install -m 755 "$SOURCE_DIR/clipboard_history.py" "$APP_DIR/clipboard_history.py"
install -m 755 "$SOURCE_DIR/clipboard-history-wrapper.sh" "$BIN_DIR/clipboard-history-wrapper"

cat > "$BIN_DIR/clipboard-history" <<EOF
#!/usr/bin/env bash
exec "$BIN_DIR/clipboard-history-wrapper" "\$@"
EOF
chmod +x "$BIN_DIR/clipboard-history"

# Launcher trong app grid để mở cửa sổ (nếu app đang chạy ẩn thì hiện cửa sổ lên)
cat > "$APPLICATIONS_DIR/clipboard-history.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Clipboard History
Comment=Lịch sử copy (text + ảnh)
Exec=$BIN_DIR/clipboard-history-wrapper app
Terminal=false
Categories=Utility;
StartupNotify=false
EOF
# Tự chạy ẩn khi đăng nhập để luôn ghi lịch sử (mở danh sách bằng phím tắt)
AUTOSTART_DIR="$HOME/.config/autostart"
mkdir -p "$AUTOSTART_DIR"
cat > "$AUTOSTART_DIR/clipboard-history.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Clipboard History
Comment=Ghi lịch sử copy (chạy ẩn)
Exec=$BIN_DIR/clipboard-history-wrapper app --hidden
Terminal=false
X-GNOME-Autostart-enabled=true
EOF

update-desktop-database "$APPLICATIONS_DIR" 2>/dev/null || true

systemctl --user disable --now clipboard-history.service 2>/dev/null || true

python3 "$APP_DIR/clipboard_history.py" setup

# Khởi động lại app chạy ngầm để dùng bản mới (bản cũ không hiểu tín hiệu mở danh sách)
pkill -f "clipboard_history.py app" 2>/dev/null || true
sleep 0.5
setsid nohup "$BIN_DIR/clipboard-history-wrapper" app --hidden >/dev/null 2>&1 &

echo
echo "Cài đặt xong!"
echo "- Tự chạy ẩn khi đăng nhập (autostart); lần này chạy ngay: clipboard-history app --hidden"
echo "- Mở cửa sổ: tìm 'Clipboard History' trong app grid, hoặc chạy: clipboard-history app"
echo "- Xem lịch sử: Ctrl+Alt+V (đổi bằng: clipboard-history shortcut set)"
echo "- Auto-paste (bước 2): bash $SOURCE_DIR/setup-paste.sh rồi đăng nhập lại"
echo "- Kiểm tra auto-paste: clipboard-history check-paste"
