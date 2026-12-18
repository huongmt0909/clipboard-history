# Clipboard History

Trình quản lý lịch sử clipboard cho Ubuntu (GNOME, Wayland & X11). Lưu **10 mục copy gần nhất** — cả **văn bản lẫn ảnh** — và cho phép chọn lại để dán nhanh bằng một phím tắt.

## Tính năng

- Lưu tối đa 10 mục copy gần nhất (mới nhất lên đầu, tự khử trùng lặp).
- Hỗ trợ **văn bản và ảnh**. Ảnh hiển thị **thumbnail** ngay trong danh sách.
- Phím tắt toàn cục để mở danh sách (mặc định `Ctrl+Alt+V`), đổi được.
- Tự **dán ngay** mục đã chọn vào cửa sổ đang focus (clipboard + Ctrl+V qua `ydotool`/`xdotool`).
- Tự chạy ẩn khi đăng nhập (autostart) nên luôn ghi lịch sử; chỉ một bản chạy cùng lúc. Mở cửa sổ từ app grid "Clipboard History" hoặc `clipboard-history app` (nếu đã chạy ẩn thì hiện cửa sổ lên).
- Tự giải phóng ổ đĩa: text quá 10 mục không được giữ; file ảnh bị loại sẽ được xoá (kèm quét file ảnh mồ côi).

## Yêu cầu

Cài tự động qua `install.sh`, gồm:

- `wl-clipboard` (`wl-copy`/`wl-paste`) — clipboard trên Wayland.
- `zenity` — danh sách dạng popup (chỉ cho lịch sử toàn text; có ảnh sẽ tự dùng GTK).
- `libnotify-bin` (`notify-send`) — thông báo.
- `python3-gi` + GTK 3 + GdkPixbuf (`gir1.2-gtk-3.0`, `gir1.2-gdkpixbuf-2.0`) — giao diện GTK và thumbnail ảnh. Thường đã có sẵn trên Ubuntu GNOME.

Auto-paste (bước 2, tuỳ chọn) qua `setup-paste.sh`: `ydotool` + `ydotoold` + `xdotool` và quyền `uinput`.

## Cài đặt

```bash
git clone <repo-url> clipboard-history
cd clipboard-history

# Bước 1: cài app + phím tắt + autostart
bash install.sh

# Bước 2 (tuỳ chọn): bật auto-paste (ydotool/uinput)
bash setup-paste.sh
# Nếu được yêu cầu, ĐĂNG XUẤT + ĐĂNG NHẬP lại rồi chạy:
systemctl --user enable --now ydotoold

# Mở app ngay
clipboard-history app
```

`install.sh` cài file vào `~/.local/share/clipboard-history/`, tạo lệnh `~/.local/bin/clipboard-history`, đăng ký phím tắt GNOME, launcher trong app grid và autostart (`app --hidden`). Trên X11 không cần `xclip`/`xsel`: app đọc và ghi clipboard bằng GTK (nếu có `xclip`/`xsel` thì ưu tiên dùng chúng).

## Sử dụng

- Copy như bình thường — app tự lưu vào lịch sử.
- Nhấn phím tắt (mặc định `Ctrl+Alt+V`) để mở danh sách, chọn mục → tự dán. Double-click để dán ngay.
- Lệnh CLI:

```bash
clipboard-history app            # chạy app (cửa sổ + lắng nghe copy)
clipboard-history app --hidden   # chạy ẩn (dùng cho autostart)
clipboard-history show           # mở danh sách chọn-để-dán
clipboard-history status         # xem backend/phím tắt/các mục đã lưu
clipboard-history save           # lưu thủ công clipboard hiện tại
clipboard-history check-paste    # kiểm tra điều kiện auto-paste
clipboard-history shortcut set Ctrl+Shift+V   # đổi phím tắt
```

## Dữ liệu

- Lịch sử: `~/.local/share/clipboard-history/history.json`
- Ảnh: `~/.local/share/clipboard-history/images/<hash>.png`
- Cấu hình (phím tắt): `~/.local/share/clipboard-history/config.json`

## Ghi chú

- **Bản chạy thật** là bản cài ở `~/.local/share/clipboard-history/clipboard_history.py`. Sau khi sửa source, chạy lại `bash install.sh` (hoặc `setup-paste.sh`) rồi khởi động lại app để áp dụng.
- Trên Wayland, tự-dán cần `ydotoold` đang chạy và user thuộc nhóm `input` (xem `setup-paste.sh`).
- Ảnh lớn hơn 10MB sẽ bị bỏ qua để tránh phình ổ đĩa.
