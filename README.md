# Clipboard History

Trình quản lý lịch sử clipboard cho Ubuntu (GNOME, Wayland & X11). Lưu **10 văn bản và 10 ảnh** copy gần nhất — và cho phép chọn lại để dán nhanh bằng một phím tắt.

## Tính năng

- Lưu tối đa **10 văn bản và 10 ảnh**, mỗi loại tính riêng (mới nhất lên đầu, tự khử trùng lặp). Mục thứ 11 của loại nào thì mục cũ nhất của chính loại đó bị bỏ; ảnh bị bỏ thì file ảnh cũng bị xoá.
- Hỗ trợ **văn bản và ảnh**. Ảnh hiển thị **thumbnail** ngay trong danh sách.
- Phím tắt toàn cục để mở danh sách (mặc định `Ctrl+Alt+V`), đổi được. Danh sách mở gần như tức thì vì phím tắt chỉ gửi tín hiệu cho app đang chạy ngầm.
- Tự **dán ngay** mục đã chọn vào cửa sổ đang focus (clipboard + Ctrl+V qua `ydotool`/`xdotool`).
- Tự chạy ẩn khi đăng nhập (autostart) nên luôn ghi lịch sử; chỉ một bản chạy cùng lúc. Mở cửa sổ từ app grid "Clipboard History" hoặc `clipboard-history app` (nếu đã chạy ẩn thì hiện cửa sổ lên).
- Tự giải phóng ổ đĩa: file ảnh của mục bị bỏ được xoá ngay, kèm quét file ảnh mồ côi; thư mục ảnh không bao giờ giữ quá 10 file.

## Yêu cầu

Cài tự động qua `install.sh`, gồm:

- `wl-clipboard` (`wl-copy`/`wl-paste`) — clipboard trên Wayland.
- `zenity` — danh sách dạng popup, chỉ dùng khi app chưa chạy ngầm và lịch sử toàn text (khi app đang chạy, danh sách luôn là giao diện GTK).
- `libnotify-bin` (`notify-send`) — thông báo.
- `python3-gi` + GTK 3 + GdkPixbuf (`gir1.2-gtk-3.0`, `gir1.2-gdkpixbuf-2.0`) — giao diện GTK và thumbnail ảnh. Thường đã có sẵn trên Ubuntu GNOME.

Auto-paste (bước 2, tuỳ chọn) qua `setup-paste.sh`: `ydotool` + `ydotoold` + `xdotool` và quyền `uinput`.

## Cài đặt

```bash
git clone https://github.com/huongmt0909/clipboard-history.git
cd clipboard-history

# Bước 1: cài app + phím tắt + autostart
bash install.sh

# Bước 2 (tuỳ chọn): bật auto-paste (ydotool/uinput)
bash setup-paste.sh
# Nếu được yêu cầu, ĐĂNG XUẤT + ĐĂNG NHẬP lại rồi chạy:
systemctl --user enable --now ydotoold

# Mở cửa sổ app (tuỳ chọn; install.sh đã khởi động app chạy ẩn sẵn)
clipboard-history app
```

`install.sh` cài file vào `~/.local/share/clipboard-history/`, tạo lệnh `~/.local/bin/clipboard-history`, đăng ký phím tắt GNOME, launcher trong app grid và autostart (`app --hidden`). Trên X11 không cần `xclip`/`xsel`: app đọc và ghi clipboard bằng GTK (nếu có `xclip`/`xsel` thì ưu tiên dùng chúng).

## Sử dụng

- Copy như bình thường — app tự lưu vào lịch sử.
- Nhấn phím tắt (mặc định `Ctrl+Alt+V`) để mở danh sách, chọn mục → tự dán. Double-click hoặc Enter để dán ngay.
- Đóng cửa sổ app (nút X) chỉ ẩn nó xuống nền; app vẫn ghi lịch sử.
- Lệnh CLI:

```bash
clipboard-history app            # chạy app (cửa sổ + lắng nghe copy)
clipboard-history app --hidden   # chạy ẩn (dùng cho autostart)
clipboard-history show           # mở danh sách chọn-để-dán (nhờ app đang chạy ngầm mở)
clipboard-history status         # xem backend/phím tắt/các mục đã lưu
clipboard-history save           # lưu thủ công clipboard hiện tại
clipboard-history check-paste    # kiểm tra điều kiện auto-paste
clipboard-history shortcut set Ctrl+Shift+V   # đổi phím tắt
```

## Dữ liệu

- Lịch sử: `~/.local/share/clipboard-history/history.json`
- Ảnh (tối đa 10, ảnh cũ nhất tự bị xoá khi có ảnh mới vượt hạn mức): `~/.local/share/clipboard-history/images/<hash>.png`
- Cấu hình (phím tắt): `~/.local/share/clipboard-history/config.json`

## Ghi chú

- **Bản chạy thật** là bản cài ở `~/.local/share/clipboard-history/clipboard_history.py`. Sau khi sửa source, chạy lại `bash install.sh`: script tự khởi động lại app chạy ngầm để dùng bản mới.
- **Chỉ một bản chạy**: app giữ khoá `$XDG_RUNTIME_DIR/clipboard-history.lock` (ghi PID). Mở thêm bản thứ hai không tạo bản mới; mở không kèm `--hidden` thì hiện cửa sổ của bản đang chạy (`SIGUSR1`). Phím tắt mở danh sách gửi `SIGUSR2` tới PID đó.
- **X11**: không cần `xclip`/`xsel`, app đọc/ghi clipboard bằng GTK. **Wayland**: dùng `wl-clipboard`; chế độ chạy ẩn trên Wayland chưa được kiểm thử (compositor có thể không báo thay đổi clipboard cho cửa sổ không có focus).
- Trên Wayland, tự-dán cần `ydotoold` đang chạy và user thuộc nhóm `input` (xem `setup-paste.sh`).
- Ảnh lớn hơn 20MB sẽ bị bỏ qua để tránh phình ổ đĩa (tối đa 10 ảnh nên thư mục ảnh có thể lên tới khoảng 200MB trong trường hợp xấu nhất).

## Chạy test

Chỉ dùng thư viện chuẩn của Python, không cần cài thêm:

```bash
python3 -m unittest discover -s tests -v
```

- Các test mặc định (lịch sử, hạn mức 10 text + 10 ảnh, khoá một bản chạy, đường nhanh mở danh sách) dùng thư mục dữ liệu tạm, không đụng lịch sử thật và không cần màn hình.
- `tests/test_gui.py` cần phiên X11 thật và đặt nội dung lên clipboard thật, nên mặc định bị bỏ qua. Bật bằng `CLIPBOARD_HISTORY_GUI_TESTS=1` (app đang chạy của bạn cũng sẽ ghi vài mục thử vào lịch sử).
- Dán vào ứng dụng khác (Cursor, trình duyệt) chưa có test tự động; kiểm tra tay.

## Gỡ cài đặt

```bash
pkill -f "clipboard_history.py app"
rm -f ~/.config/autostart/clipboard-history.desktop \
      ~/.local/share/applications/clipboard-history.desktop \
      ~/.local/bin/clipboard-history ~/.local/bin/clipboard-history-wrapper
rm -rf ~/.local/share/clipboard-history   # xoá luôn lịch sử và ảnh đã lưu
```

Phím tắt GNOME gỡ trong Cài đặt, Bàn phím, Phím tắt tuỳ chỉnh.
