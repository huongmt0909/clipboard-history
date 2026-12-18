#!/usr/bin/env python3
"""Clipboard history manager for Ubuntu (Wayland/X11)."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from collections import deque
from pathlib import Path
from typing import Deque, List, Optional

APP_NAME = "Clipboard History"
# Hạn mức riêng cho từng loại: tối đa 10 text và 10 ảnh. Mục thứ 11 của một loại
# làm mục cũ nhất của chính loại đó bị bỏ (ảnh bị bỏ thì xoá luôn file).
MAX_TEXT_ITEMS = 10
MAX_IMAGE_ITEMS = 10
MAX_ITEMS_BY_TYPE = {"text": MAX_TEXT_ITEMS, "image": MAX_IMAGE_ITEMS}
MAX_ITEMS = MAX_TEXT_ITEMS + MAX_IMAGE_ITEMS  # tổng tối đa trong lịch sử
# Chờ popup đóng và focus quay lại app trước khi gửi Ctrl+V
PASTE_FOCUS_DELAY = 0.1
_YDOTOOL_HEALTH_CACHE: tuple[bool, float] | None = None
_YDOTOOL_HEALTH_TTL = 30.0
DATA_DIR = Path.home() / ".local" / "share" / "clipboard-history"
HISTORY_FILE = DATA_DIR / "history.json"
CONFIG_FILE = DATA_DIR / "config.json"
LOCK_FILE = DATA_DIR / "daemon.lock"
HISTORY_LOCK_FILE = DATA_DIR / "history.lock"
IMAGES_DIR = DATA_DIR / "images"
# Bỏ qua ảnh quá lớn để không phình ổ đĩa (20MB)
MAX_IMAGE_BYTES = 20 * 1024 * 1024
DEFAULT_SHORTCUT_BINDING = "<Ctrl><Alt>v"


def log(message: str) -> None:
    print(f"[{APP_NAME}] {message}", flush=True)


def ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> dict:
    ensure_data_dir()
    if not CONFIG_FILE.exists():
        return {}
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return {}


def save_config(config: dict) -> None:
    ensure_data_dir()
    CONFIG_FILE.write_text(
        json.dumps(config, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def gnome_to_human_display(binding: str) -> str:
    import re

    mods = re.findall(r"<([^>]+)>", binding)
    key = re.sub(r"<[^>]+>", "", binding)
    if len(key) == 1:
        key = key.upper()
    return "+".join([*mods, key])


def human_to_gnome_binding(human: str) -> Optional[str]:
    modifier_map = {
        "ctrl": "Ctrl",
        "control": "Ctrl",
        "alt": "Alt",
        "shift": "Shift",
        "super": "Super",
        "win": "Super",
        "meta": "Super",
    }
    parts = [part.strip() for part in human.replace("-", "+").split("+") if part.strip()]
    if len(parts) < 2:
        return None

    mods: List[str] = []
    key = parts[-1]
    for part in parts[:-1]:
        mod = modifier_map.get(part.lower())
        if not mod:
            return None
        mods.append(mod)

    if len(key) == 1:
        key = key.lower()
    elif key.lower().startswith("f") and key[1:].isdigit():
        key = key.upper()
    else:
        key = key[0].upper() + key[1:].lower() if key else key

    return "".join(f"<{mod}>" for mod in mods) + key


def get_shortcut_binding() -> str:
    binding = load_config().get("shortcut_binding", DEFAULT_SHORTCUT_BINDING)
    return str(binding)


def get_shortcut_display() -> str:
    config = load_config()
    display = config.get("shortcut_display")
    if isinstance(display, str) and display.strip():
        return display
    return gnome_to_human_display(get_shortcut_binding())


CUSTOM_KEYBINDINGS_BASE = (
    "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings"
)
GNOME_MEDIA_KEYS_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"


def gsettings_get_list(schema: str, key: str) -> List[str]:
    import ast

    if not shutil_which("gsettings"):
        return []
    result = subprocess.run(
        ["gsettings", "get", schema, key], capture_output=True, text=True, check=False
    )
    text = result.stdout.strip()
    if text.startswith("@as"):
        text = text[len("@as"):].strip()
    try:
        value = ast.literal_eval(text)
        if isinstance(value, list):
            return [str(item) for item in value]
    except (ValueError, SyntaxError):
        pass
    return []


def dconf_read(path: str) -> str:
    if not shutil_which("dconf"):
        return ""
    result = subprocess.run(
        ["dconf", "read", path], capture_output=True, text=True, check=False
    )
    return result.stdout.strip()


def find_clipboard_slot(existing: List[str]) -> str:
    """Tìm slot custom-keybinding cho app.

    Ưu tiên tái dùng slot đang trỏ tới clipboard-history (idempotent);
    nếu chưa có thì lấy slot trống đầu tiên. KHÔNG đụng slot của app khác.
    """
    candidates = list(existing)
    for index in range(50):
        path = f"{CUSTOM_KEYBINDINGS_BASE}/custom{index}/"
        if path not in candidates:
            candidates.append(path)

    for path in candidates:
        if "clipboard-history" in dconf_read(f"{path}command"):
            return path

    for index in range(50):
        path = f"{CUSTOM_KEYBINDINGS_BASE}/custom{index}/"
        if path in existing:
            continue
        if not any(
            dconf_read(f"{path}{key}") for key in ("name", "command", "binding")
        ):
            return path

    return f"{CUSTOM_KEYBINDINGS_BASE}/custom0/"


def apply_gnome_shortcut(binding: str) -> bool:
    if not shutil_which("dconf"):
        return False

    command_path = str(Path.home() / ".local" / "bin" / "clipboard-history")
    existing = gsettings_get_list(GNOME_MEDIA_KEYS_SCHEMA, "custom-keybindings")
    slot = find_clipboard_slot(existing)

    subprocess.run(["dconf", "write", f"{slot}name", f"'{APP_NAME}'"], check=False)
    subprocess.run(
        ["dconf", "write", f"{slot}command", f"'{command_path} show'"], check=False
    )
    subprocess.run(["dconf", "write", f"{slot}binding", f"'{binding}'"], check=False)

    # Gộp vào danh sách hiện có, KHÔNG ghi đè (tránh xoá binding của app khác).
    if shutil_which("gsettings"):
        merged = list(existing)
        if slot not in merged:
            merged.append(slot)
        items = ", ".join(f"'{path}'" for path in merged)
        subprocess.run(
            ["gsettings", "set", GNOME_MEDIA_KEYS_SCHEMA, "custom-keybindings", f"[{items}]"],
            check=False,
        )
    return True


def save_shortcut(binding: str, display: Optional[str] = None) -> bool:
    if display is None:
        display = gnome_to_human_display(binding)
    config = load_config()
    config["shortcut_binding"] = binding
    config["shortcut_display"] = display
    save_config(config)
    return apply_gnome_shortcut(binding)


def gdk_event_to_gnome_binding(event: object) -> Optional[str]:
    from gi.repository import Gdk

    state = event.state & Gdk.ModifierType.MODIFIER_MASK
    mods: List[str] = []
    if state & Gdk.ModifierType.CONTROL_MASK:
        mods.append("Ctrl")
    if state & Gdk.ModifierType.MOD1_MASK:
        mods.append("Alt")
    if state & Gdk.ModifierType.MOD4_MASK:
        mods.append("Super")
    if state & Gdk.ModifierType.MOD_SHIFT_MASK:
        mods.append("Shift")
    if not mods:
        return None

    keyval = Gdk.keyval_to_lower(event.keyval)
    keyname = Gdk.keyval_name(keyval)
    if not keyname:
        return None

    ignored_keys = {
        "Control_L",
        "Control_R",
        "Alt_L",
        "Alt_R",
        "Shift_L",
        "Shift_R",
        "Super_L",
        "Super_R",
        "Meta_L",
        "Meta_R",
        "ISO_Level3_Shift",
    }
    if keyname in ignored_keys:
        return None

    if len(keyname) == 1:
        key = keyname.lower()
    elif keyname.startswith("F") and keyname[1:].isdigit():
        key = keyname
    else:
        key = keyname

    return "".join(f"<{mod}>" for mod in mods) + key


def show_shortcut_capture_dialog(parent: Optional[object] = None) -> Optional[str]:
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, Gtk

    captured: dict[str, Optional[str]] = {"binding": None}

    dialog = Gtk.Dialog(title="Đổi phím tắt")
    if parent is not None:
        dialog.set_transient_for(parent)
    dialog.set_modal(True)
    dialog.set_destroy_with_parent(True)
    dialog.set_default_size(420, 160)
    dialog.add_button("Hủy", Gtk.ResponseType.CANCEL)
    dialog.add_button("Lưu", Gtk.ResponseType.OK)
    content = dialog.get_content_area()
    content.set_border_width(12)

    label = Gtk.Label()
    label.set_markup(
        "<b>Nhấn tổ hợp phím mới</b>\n"
        f"Hiện tại: <b>{get_shortcut_display()}</b>\n"
        "Ví dụ: Ctrl+Alt+V, Ctrl+Shift+V, Super+V"
    )
    label.set_line_wrap(True)
    preview = Gtk.Label(label="...")
    preview.set_selectable(True)
    content.pack_start(label, False, False, 0)
    content.pack_start(preview, False, False, 8)
    content.show_all()

    def on_key_press(_widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        binding = gdk_event_to_gnome_binding(event)
        if binding:
            captured["binding"] = binding
            preview.set_text(gnome_to_human_display(binding))
        return True

    dialog.connect("key-press-event", on_key_press)

    response = dialog.run()
    dialog.destroy()
    if response != Gtk.ResponseType.OK:
        return None
    return captured["binding"]


def set_shortcut_command(binding_human: Optional[str] = None) -> int:
    binding = None
    display = None

    if binding_human:
        binding = human_to_gnome_binding(binding_human)
        if not binding:
            log("Phím tắt không hợp lệ. Ví dụ: Ctrl+Alt+V, Ctrl+Shift+Insert")
            return 1
        display = binding_human.replace("-", "+")
    else:
        zenity = shutil_which("zenity")
        if zenity:
            result = subprocess.run(
                [
                    zenity,
                    "--entry",
                    "--title=Đổi phím tắt Clipboard History",
                    f"--text=Nhập phím tắt mới (hiện tại: {get_shortcut_display()}):",
                    f"--entry-text={get_shortcut_display()}",
                ],
                capture_output=True,
                text=True,
            )
            if result.returncode != 0 or not result.stdout.strip():
                return 0
            display = result.stdout.strip()
            binding = human_to_gnome_binding(display)
            if not binding:
                notify(APP_NAME, f"Phím tắt không hợp lệ: {display}")
                return 1
        else:
            binding = show_shortcut_capture_dialog()
            if not binding:
                return 0

    if not save_shortcut(binding, display):
        log("Không thể ghi phím tắt vào GNOME (thiếu dconf/gsettings).")
        return 1

    shortcut_display = get_shortcut_display()
    log(f"Đã đổi phím tắt thành {shortcut_display}")
    notify(APP_NAME, f"Phím tắt mới: {shortcut_display}")
    return 0


def print_shortcut_status() -> int:
    print(f"Phím tắt: {get_shortcut_display()}")
    print(f"GNOME binding: {get_shortcut_binding()}")
    print("Đổi phím tắt: clipboard-history shortcut set")
    print("Hoặc: clipboard-history shortcut set Ctrl+Shift+V")
    return 0


def normalize_entry(item: object) -> Optional[dict]:
    """Chuẩn hoá 1 mục history về {type:text|image,...}.

    Tương thích ngược: string cũ -> entry text.
    """
    if isinstance(item, str):
        return {"type": "text", "text": item}
    if isinstance(item, dict):
        kind = item.get("type")
        if kind == "text" and isinstance(item.get("text"), str):
            return {"type": "text", "text": item["text"]}
        if kind == "image" and isinstance(item.get("path"), str):
            return {
                "type": "image",
                "path": item["path"],
                "w": int(item.get("w") or 0),
                "h": int(item.get("h") or 0),
            }
    return None


def load_history() -> List[dict]:
    ensure_data_dir()
    if not HISTORY_FILE.exists():
        return []
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            entries = [normalize_entry(item) for item in data[:MAX_ITEMS]]
            return [entry for entry in entries if entry is not None]
    except (json.JSONDecodeError, OSError):
        pass
    return []


def save_history(items: List[dict]) -> None:
    ensure_data_dir()
    HISTORY_FILE.write_text(
        json.dumps(items[:MAX_ITEMS], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def entry_image_path(entry: dict) -> Path:
    return DATA_DIR / entry["path"]


def entry_key(entry: dict) -> str:
    """Khoá so trùng: text theo nội dung chuẩn hoá, ảnh theo path (= hash)."""
    if entry.get("type") == "image":
        return "I:" + str(entry.get("path"))
    return "T:" + normalize_clipboard_text(entry.get("text", ""))


def entry_preview(entry: dict, limit: int = 200) -> str:
    if entry.get("type") == "image":
        if entry.get("w") and entry.get("h"):
            return f"🖼 Ảnh {entry['w']}×{entry['h']}"
        return "🖼 Ảnh"
    return truncate_preview(entry.get("text", ""), limit)


def session_type() -> str:
    explicit = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if explicit:
        return explicit
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    return "x11"


def clipboard_backend() -> str:
    if shutil_which("wl-paste") and (
        session_type() == "wayland" or os.environ.get("WAYLAND_DISPLAY")
    ):
        return "wayland"
    if shutil_which("xclip"):
        return "xclip"
    if shutil_which("xsel"):
        return "xsel"
    if session_type() != "wayland" and os.environ.get("DISPLAY"):
        # X11 không có xclip/xsel: đọc/ghi clipboard bằng chính GTK.
        return "gtk"
    return "none"


def shutil_which(cmd: str) -> Optional[str]:
    from shutil import which

    return which(cmd)


def _gtk_clipboard():
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, Gtk

    Gtk.init([])
    return Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)


def read_clipboard_gtk_text() -> Optional[str]:
    try:
        return _gtk_clipboard().wait_for_text()
    except Exception:
        return None


def read_clipboard_gtk_image_png() -> Optional[tuple[bytes, int, int]]:
    try:
        pixbuf = _gtk_clipboard().wait_for_image()
        if pixbuf is None:
            return None
        ok, buffer = pixbuf.save_to_bufferv("png", [], [])
        if not ok:
            return None
        return bytes(buffer), pixbuf.get_width(), pixbuf.get_height()
    except Exception:
        return None


def write_clipboard_gtk_image(png: bytes, store: bool = True) -> bool:
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        loader = GdkPixbuf.PixbufLoader()
        loader.write(png)
        loader.close()
        pixbuf = loader.get_pixbuf()
        if pixbuf is None:
            return False
        clipboard = _gtk_clipboard()
        clipboard.set_image(pixbuf)
        if store:
            clipboard.store()
        return True
    except Exception:
        return False


def read_clipboard() -> Optional[str]:
    backend = clipboard_backend()
    try:
        if backend == "gtk":
            return read_clipboard_gtk_text()
        if backend == "wayland":
            result = subprocess.run(
                ["wl-paste", "-n"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if result.returncode != 0:
                return None
            return result.stdout

        if backend == "xclip":
            result = subprocess.run(
                ["xclip", "-selection", "clipboard", "-o"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if result.returncode != 0:
                return None
            return result.stdout

        if backend == "xsel":
            result = subprocess.run(
                ["xsel", "--clipboard", "--output"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if result.returncode != 0:
                return None
            return result.stdout
    except (subprocess.SubprocessError, OSError):
        return None
    return None


def write_clipboard_gtk(text: str, store: bool = True) -> bool:
    try:
        import gi

        gi.require_version("Gdk", "3.0")
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gdk, Gtk

        Gtk.init([])
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(text, -1)
        if store:
            clipboard.store()
        return True
    except Exception:
        return False


def write_clipboard(text: str) -> bool:
    backend = clipboard_backend()
    try:
        if backend == "wayland":
            # Không dùng --foreground (block ở foreground) và không capture_output:
            # wl-copy fork một tiến trình nền giữ clipboard, nó kế thừa pipe stdout/stderr
            # nên communicate() đợi EOF -> luôn timeout 2s với nội dung dài. Đẩy ra DEVNULL.
            result = subprocess.run(
                ["wl-copy", "-n"],
                input=text,
                text=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2,
            )
            if result.returncode == 0:
                return True
            return write_clipboard_gtk(text)

        if backend == "xclip":
            result = subprocess.run(
                ["xclip", "-selection", "clipboard"],
                input=text,
                text=True,
                capture_output=True,
                timeout=2,
            )
            if result.returncode == 0:
                return True
            return write_clipboard_gtk(text)

        if backend == "xsel":
            result = subprocess.run(
                ["xsel", "--clipboard", "--input"],
                input=text,
                text=True,
                capture_output=True,
                timeout=2,
            )
            if result.returncode == 0:
                return True
            return write_clipboard_gtk(text)
    except (subprocess.SubprocessError, OSError):
        return write_clipboard_gtk(text)
    return write_clipboard_gtk(text)


def clipboard_matches(text: str, current: Optional[str]) -> bool:
    if current is None:
        return False

    # Chỉ là phép kiểm tra "clipboard đã được set chưa", nên bỏ qua sai khác
    # newline cuối: wl-copy/wl-paste với -n có thể cắt newline cuối, làm
    # normalize_clipboard_text (vốn chỉ cắt newline khi 1 dòng) so lệch với text nhiều dòng.
    def key(value: str) -> str:
        return value.replace("\x00", "").rstrip("\n")

    return key(current) == key(text)


def wait_clipboard_contains(text: str, timeout: float = 0.4) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if clipboard_matches(text, read_clipboard()):
            return True
        time.sleep(0.02)
    return False


def write_clipboard_sync(text: str) -> bool:
    if clipboard_backend() == "gtk":
        # Mình là bên giữ clipboard nên set_text có hiệu lực ngay, không cần đọc lại để xác nhận.
        # store() làm sau khi dán.
        return write_clipboard_gtk(text, store=False)
    if write_clipboard(text) and wait_clipboard_contains(text):
        return True
    if write_clipboard_gtk(text) and wait_clipboard_contains(text, timeout=0.3):
        return True
    return False


def list_clipboard_types() -> List[str]:
    backend = clipboard_backend()
    try:
        if backend == "gtk":
            return ["image/png"] if _gtk_clipboard().wait_is_image_available() else []
        if backend == "wayland":
            result = subprocess.run(
                ["wl-paste", "--list-types"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if result.returncode == 0:
                return [t.strip() for t in result.stdout.splitlines() if t.strip()]
        elif backend == "xclip":
            result = subprocess.run(
                ["xclip", "-selection", "clipboard", "-t", "TARGETS", "-o"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if result.returncode == 0:
                return [t.strip() for t in result.stdout.splitlines() if t.strip()]
    except (subprocess.SubprocessError, OSError):
        pass
    return []


def pick_image_mime(types: List[str]) -> Optional[str]:
    for candidate in types:
        if candidate.lower() == "image/png":
            return candidate
    for candidate in types:
        if candidate.lower().startswith("image/"):
            return candidate
    return None


def read_clipboard_image() -> Optional[tuple[str, bytes]]:
    """Đọc ảnh nhị phân từ clipboard nếu có. Trả về (mime, bytes)."""
    mime = pick_image_mime(list_clipboard_types())
    if not mime:
        return None
    backend = clipboard_backend()
    try:
        if backend == "wayland":
            result = subprocess.run(
                ["wl-paste", "-t", mime],
                capture_output=True,
                timeout=3,
            )
        elif backend == "xclip":
            result = subprocess.run(
                ["xclip", "-selection", "clipboard", "-t", mime, "-o"],
                capture_output=True,
                timeout=3,
            )
        else:
            return None
        if result.returncode == 0 and result.stdout:
            return mime, result.stdout
    except (subprocess.SubprocessError, OSError):
        pass
    return None


def decode_image(data: bytes, mime: Optional[str]) -> Optional[tuple[bytes, int, int]]:
    """Chuẩn hoá ảnh về PNG + lấy kích thước qua GdkPixbuf.

    Nếu không có pixbuf mà nguồn đã là png thì giữ nguyên bytes.
    """
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        loader = GdkPixbuf.PixbufLoader()
        loader.write(data)
        loader.close()
        pixbuf = loader.get_pixbuf()
        if pixbuf is not None:
            ok, buffer = pixbuf.save_to_bufferv("png", [], [])
            if ok:
                return bytes(buffer), pixbuf.get_width(), pixbuf.get_height()
    except Exception:
        pass
    if mime and mime.lower() == "image/png":
        return data, 0, 0
    return None


def store_image(png: bytes, width: int, height: int) -> dict:
    ensure_data_dir()
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(png).hexdigest()[:32]
    rel_path = f"images/{digest}.png"
    abs_path = DATA_DIR / rel_path
    if not abs_path.exists():
        abs_path.write_bytes(png)
    return {"type": "image", "path": rel_path, "w": width, "h": height}


def read_clipboard_entry() -> Optional[dict]:
    """Ưu tiên ảnh; nếu không có ảnh thì lấy text. Trả về entry hoặc None."""
    if clipboard_backend() == "gtk":
        gtk_image = read_clipboard_gtk_image_png()
        if gtk_image is not None and len(gtk_image[0]) <= MAX_IMAGE_BYTES:
            return store_image(*gtk_image)
        image = None
    else:
        image = read_clipboard_image()
    if image is not None:
        mime, data = image
        if len(data) <= MAX_IMAGE_BYTES:
            decoded = decode_image(data, mime)
            if decoded is not None:
                png, width, height = decoded
                return store_image(png, width, height)
    text = read_clipboard()
    if text is not None and text.strip():
        return {"type": "text", "text": text}
    return None


def wait_clipboard_has_image(timeout: float = 0.4) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pick_image_mime(list_clipboard_types()):
            return True
        time.sleep(0.03)
    return False


def copy_image_to_clipboard(entry: dict) -> bool:
    path = entry_image_path(entry)
    if not path.exists():
        return False
    data = path.read_bytes()
    backend = clipboard_backend()
    if backend == "gtk":
        # store() sau khi dán (xem finish_picker_selection) để không chặn đường dán.
        return write_clipboard_gtk_image(data, store=False)
    try:
        if backend == "wayland":
            result = subprocess.run(
                ["wl-copy", "-t", "image/png"],
                input=data,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            if result.returncode == 0:
                return wait_clipboard_has_image()
        elif backend == "xclip":
            result = subprocess.run(
                ["xclip", "-selection", "clipboard", "-t", "image/png"],
                input=data,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            return result.returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False
    return False


def parse_zenity_selection(selected_line: str, history: List[dict]) -> Optional[dict]:
    if "|" in selected_line:
        parts = [part.strip() for part in selected_line.split("|")]
    elif "\t" in selected_line:
        parts = [part.strip() for part in selected_line.split("\t")]
    else:
        parts = [selected_line.strip()]

    try:
        selected_index = int(parts[0]) - 1
    except ValueError:
        return None

    if selected_index < 0 or selected_index >= len(history):
        return None
    return history[selected_index]


def normalize_clipboard_text(text: str) -> str:
    cleaned = text.replace("\x00", "")
    if cleaned.endswith("\n") and "\n" not in cleaned[:-1]:
        return cleaned[:-1]
    return cleaned


def cleanup_entry_file(entry: dict, history: Deque[dict]) -> None:
    """Xoá file ảnh của entry bị đẩy khỏi history nếu không còn entry nào dùng."""
    if entry.get("type") != "image":
        return
    path = entry.get("path")
    if any(other.get("path") == path for other in history):
        return
    try:
        (DATA_DIR / path).unlink(missing_ok=True)
    except OSError:
        pass


def cleanup_orphan_images(history: List[dict]) -> None:
    """Xoá mọi file ảnh không còn entry nào tham chiếu (giải phóng ổ đĩa)."""
    if not IMAGES_DIR.exists():
        return
    referenced = {
        Path(entry["path"]).name
        for entry in history
        if entry.get("type") == "image" and entry.get("path")
    }
    try:
        for file in IMAGES_DIR.iterdir():
            if file.is_file() and file.name not in referenced:
                try:
                    file.unlink()
                except OSError:
                    pass
    except OSError:
        pass


def trim_history_by_type(history: Deque[dict]) -> None:
    """Giữ tối đa MAX_ITEMS_BY_TYPE mục mỗi loại; bỏ mục cũ nhất của loại bị vượt."""
    for kind, limit in MAX_ITEMS_BY_TYPE.items():
        count = sum(1 for item in history if item.get("type") == kind)
        # history xếp mới nhất ở đầu, nên mục cũ nhất của loại này nằm ở cuối.
        for item in reversed(list(history)):
            if count <= limit:
                break
            if item.get("type") != kind:
                continue
            history.remove(item)
            cleanup_entry_file(item, history)
            count -= 1


def history_count_text(history: List[dict]) -> str:
    texts = sum(1 for item in history if item.get("type") == "text")
    images = sum(1 for item in history if item.get("type") == "image")
    return f"{texts}/{MAX_TEXT_ITEMS} text, {images}/{MAX_IMAGE_ITEMS} ảnh"


def add_entry_to_history(entry: dict, history: Deque[dict]) -> None:
    if entry.get("type") == "text":
        cleaned = normalize_clipboard_text(entry.get("text", ""))
        if not cleaned.strip():
            return
        entry = {"type": "text", "text": cleaned}

    key = entry_key(entry)
    if history and entry_key(history[0]) == key:
        return
    for existing in list(history):
        if entry_key(existing) == key:
            history.remove(existing)
    history.appendleft(entry)
    trim_history_by_type(history)
    save_history(list(history))


def update_history_from_entry(entry: dict) -> None:
    ensure_data_dir()
    HISTORY_LOCK_FILE.touch(exist_ok=True)
    with HISTORY_LOCK_FILE.open("w", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle, fcntl.LOCK_EX)
        history: Deque[dict] = deque(load_history())
        add_entry_to_history(entry, history)
        cleanup_orphan_images(list(history))


def update_history_from_clipboard(text: str) -> None:
    update_history_from_entry({"type": "text", "text": text})


def on_copy_event() -> int:
    update_history_from_clipboard(sys.stdin.read())
    return 0


def truncate_preview(text: str, limit: int = 120) -> str:
    single_line = " ".join(text.split()).replace("\t", " ")
    if len(single_line) <= limit:
        return single_line
    return single_line[: limit - 3] + "..."


def notify(title: str, body: str) -> None:
    if shutil_which("notify-send"):
        subprocess.run(["notify-send", title, body], check=False)


def get_display_env() -> dict[str, str]:
    return {**os.environ, "DISPLAY": os.environ.get("DISPLAY", ":0")}


def get_active_window_id() -> Optional[str]:
    if session_type() == "wayland" and not os.environ.get("DISPLAY"):
        return None
    if not shutil_which("xdotool"):
        return None
    result = subprocess.run(
        ["xdotool", "getactivewindow"],
        capture_output=True,
        text=True,
        timeout=2,
        env=get_display_env(),
    )
    if result.returncode != 0:
        return None
    window_id = result.stdout.strip()
    if window_id.isdigit():
        return window_id
    return None


def user_in_input_group() -> bool:
    try:
        import grp

        input_gid = grp.getgrnam("input").gr_gid
        return input_gid in os.getgroups()
    except (KeyError, OSError):
        return False


def is_ydotoold_healthy(*, force_refresh: bool = False) -> bool:
    global _YDOTOOL_HEALTH_CACHE

    if not user_in_input_group():
        return False

    socket_path = os.environ.get("YDOTOOL_SOCKET", "/tmp/.ydotool_socket")
    if not os.path.exists(socket_path):
        _YDOTOOL_HEALTH_CACHE = (False, time.monotonic())
        return False

    now = time.monotonic()
    if (
        not force_refresh
        and _YDOTOOL_HEALTH_CACHE is not None
        and now - _YDOTOOL_HEALTH_CACHE[1] < _YDOTOOL_HEALTH_TTL
    ):
        return _YDOTOOL_HEALTH_CACHE[0]

    result = subprocess.run(
        ["systemctl", "--user", "is-active", "ydotoold"],
        capture_output=True,
        text=True,
        timeout=1,
    )
    healthy = result.stdout.strip() == "active"
    _YDOTOOL_HEALTH_CACHE = (healthy, now)
    return healthy


def activate_target_window(window_id: Optional[str]) -> None:
    if not window_id or not shutil_which("xdotool"):
        return
    # Không dùng --sync: với cửa sổ đã active, xdotool chờ mãi một sự kiện không tới.
    try:
        subprocess.run(
            ["xdotool", "windowactivate", window_id],
            capture_output=True,
            timeout=2,
            env=get_display_env(),
        )
    except (subprocess.SubprocessError, OSError):
        pass


def ydotool_env() -> dict[str, str]:
    socket_path = os.environ.get("YDOTOOL_SOCKET", "/tmp/.ydotool_socket")
    return {**os.environ, "YDOTOOL_SOCKET": socket_path}


def paste_with_xdotool(window_id: Optional[str], activate: bool = True) -> bool:
    if not shutil_which("xdotool"):
        return False

    env = get_display_env()
    if activate:
        activate_target_window(window_id)

    result = subprocess.run(
        ["xdotool", "key", "--clearmodifiers", "ctrl+v"],
        capture_output=True,
        timeout=3,
        env=env,
    )
    return result.returncode == 0


def prepare_paste_focus(active_window: Optional[str]) -> None:
    if not active_window or not shutil_which("xdotool"):
        time.sleep(PASTE_FOCUS_DELAY)
        return
    activate_target_window(active_window)
    # Chờ đúng lúc cửa sổ đích nhận focus (thường vài chục ms) thay vì ngủ cố định.
    deadline = time.monotonic() + 0.4
    while time.monotonic() < deadline:
        if get_active_window_id() == active_window:
            return
        time.sleep(0.01)


def paste_with_ydotool() -> bool:
    if not shutil_which("ydotool") or not is_ydotoold_healthy():
        return False

    paste_env = ydotool_env()
    key_combos = [
        ["ctrl+v"],
        ["29:1", "47:1", "47:0", "29:0"],
        ["shift+insert"],
        ["42:1", "110:1", "110:0", "42:0"],
    ]
    for key_args in key_combos:
        result = subprocess.run(
            ["ydotool", "key", *key_args],
            capture_output=True,
            text=True,
            timeout=3,
            env=paste_env,
        )
        if result.returncode == 0 and "failed" not in (result.stderr or "").lower():
            return True
    return False


def paste_with_xdotool_type(text: str, window_id: Optional[str]) -> bool:
    if not shutil_which("xdotool"):
        return False

    env = get_display_env()
    activate_target_window(window_id)
    result = subprocess.run(
        ["xdotool", "type", "--clearmodifiers", "--", text],
        capture_output=True,
        timeout=max(10, len(text) // 40 + 5),
        env=env,
    )
    return result.returncode == 0


def paste_with_ydotool_type(text: str) -> bool:
    if not shutil_which("ydotool") or not is_ydotoold_healthy():
        return False

    result = subprocess.run(
        ["ydotool", "type", "--", text],
        capture_output=True,
        text=True,
        timeout=max(10, len(text) // 40 + 5),
        env=ydotool_env(),
    )
    if result.returncode != 0:
        return False
    return "failed" not in (result.stderr or "").lower()


def paste_text_direct(text: str, window_id: Optional[str]) -> bool:
    if session_type() != "wayland" and paste_with_xdotool_type(text, window_id):
        return True
    return paste_with_ydotool_type(text)


def paste_selected_text(text: str, window_id: Optional[str]) -> bool:
    return paste_text_direct(text, window_id)


def paste_setup_hint() -> str:
    setup_path = Path.home() / "clipboard-history" / "setup-paste.sh"
    if not setup_path.exists():
        setup_path = Path("/home/huongmt/clipboard-history/setup-paste.sh")
    return (
        "Auto-paste cần quyền uinput.\n"
        f"Chạy: bash {setup_path}\n"
        "Sau đó đăng xuất và đăng nhập lại."
    )


def simulate_paste() -> bool:
    return paste_with_ydotool()


def save_current_clipboard() -> None:
    entry = read_clipboard_entry()
    if entry is not None:
        update_history_from_entry(entry)


def show_picker_zenity() -> int:
    history = load_history()
    if not history:
        notify(APP_NAME, "Chưa có dữ liệu copy nào được lưu.")
        return 0

    zenity = shutil_which("zenity")
    if not zenity:
        log("Cần cài zenity để hiển thị danh sách.")
        return 1

    active_window = get_active_window_id()

    result = subprocess.run(
        [
            zenity,
            "--list",
            f"--title=Clipboard History ({get_shortcut_display()})",
            "--text=Chọn nội dung để dán:",
            "--column=No.",
            "--column=Data",
            "--column=Nội dung",
            "--hide-column=2",
            "--width=700",
            "--height=420",
            *sum(
                [
                    [str(i + 1), entry_preview(history[i], 200), entry_preview(history[i], 200)]
                    for i in range(len(history))
                ],
                [],
            ),
        ],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        return 0

    selected_line = result.stdout.strip()
    if not selected_line:
        return 0

    selected_entry = parse_zenity_selection(selected_line, history)
    if selected_entry is None:
        return 1

    return finish_picker_selection(selected_entry, active_window)


def build_picker_row(index: int, entry: dict) -> object:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, Gtk

    row = Gtk.ListBoxRow()
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    box.set_margin_start(8)
    box.set_margin_end(8)
    box.set_margin_top(4)
    box.set_margin_bottom(4)

    num = Gtk.Label(label=f"{index + 1}.", xalign=0)
    box.pack_start(num, False, False, 0)

    thumb = None
    if entry.get("type") == "image":
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                str(entry_image_path(entry)), 240, 140, True
            )
            thumb = Gtk.Image.new_from_pixbuf(pixbuf)
        except Exception:
            thumb = None
    if thumb is not None:
        box.pack_start(thumb, False, False, 0)

    label = Gtk.Label(label=entry_preview(entry, 200), xalign=0)
    label.set_line_wrap(True)
    box.pack_start(label, True, True, 0)

    row.add(box)
    row.item_index = index  # type: ignore[attr-defined]
    return row


def show_picker_gtk() -> int:
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    Gtk.init([])

    history = load_history()
    if not history:
        notify(APP_NAME, "Chưa có dữ liệu copy nào được lưu.")
        return 0

    active_window = get_active_window_id()
    selected_entry: Optional[dict] = None

    dialog = Gtk.Dialog(
        title=f"Clipboard History ({get_shortcut_display()})",
        default_width=700,
        default_height=420,
    )
    dialog.set_position(Gtk.WindowPosition.CENTER)
    dialog.add_button("Đóng", Gtk.ResponseType.CANCEL)
    dialog.add_button("Dán", Gtk.ResponseType.OK)

    scrolled = Gtk.ScrolledWindow()
    scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    listbox = Gtk.ListBox()
    listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
    rows: List[Gtk.ListBoxRow] = []

    for index, item in enumerate(history):
        row = build_picker_row(index, item)
        listbox.add(row)
        rows.append(row)

    if rows:
        listbox.select_row(rows[0])

    def on_row_activated(_listbox: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        nonlocal selected_entry
        selected_entry = history[row.item_index]  # type: ignore[attr-defined]
        dialog.response(Gtk.ResponseType.OK)

    listbox.connect("row-activated", on_row_activated)

    content = dialog.get_content_area()
    content.set_border_width(8)
    hint = Gtk.Label(label="Chọn nội dung để dán (double-click để dán ngay):", xalign=0)
    content.pack_start(hint, False, False, 0)
    scrolled.add(listbox)
    content.pack_start(scrolled, True, True, 0)
    content.show_all()

    response = dialog.run()
    if response == Gtk.ResponseType.OK and selected_entry is None:
        selected_row = listbox.get_selected_row()
        if selected_row is not None:
            selected_entry = history[selected_row.item_index]  # type: ignore[attr-defined]

    if selected_entry is None:
        dialog.destroy()
        return 0

    dialog.hide()
    while Gtk.events_pending():
        Gtk.main_iteration_do(False)
    dialog.destroy()

    return finish_picker_selection(selected_entry, active_window)


def pump_gtk_events(seconds: float) -> None:
    """Chạy vòng lặp sự kiện GTK một lúc để bên giữ clipboard trả lời được yêu cầu.

    Trên X11, tiến trình vừa ghi clipboard bằng GTK chỉ phục vụ được người xin dữ liệu
    (ứng dụng nhận Ctrl+V) khi vòng lặp chạy. Nếu thoát ngay hoặc chỉ sleep, ứng dụng
    đích (Electron/Chromium như Cursor) chặn UI chờ câu trả lời.
    """
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk

        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            time.sleep(0.01)
    except Exception:
        time.sleep(seconds)


def finish_picker_selection(entry: dict, active_window: Optional[str]) -> int:
    code = _finish_picker_selection(entry, active_window)
    if clipboard_backend() == "gtk":
        # Đã dán xong: giờ mới giao clipboard cho trình quản lý clipboard của GNOME,
        # rồi giữ vòng lặp để trả lời yêu cầu lấy dữ liệu từ ứng dụng đích.
        try:
            _gtk_clipboard().store()
        except Exception:
            pass
        if not RUNNING_IN_APP:
            pump_gtk_events(1.5)
    return code


def _finish_picker_selection(entry: dict, active_window: Optional[str]) -> int:
    is_image = entry.get("type") == "image"

    # Đường nhanh: đưa nội dung lên clipboard (tức thì) rồi gửi Ctrl+V.
    if is_image:
        copied = copy_image_to_clipboard(entry)
    else:
        copied = write_clipboard_sync(entry.get("text", ""))

    prepare_paste_focus(active_window)

    # Trên X11, xdotool nhanh hơn ydotool (~100ms so với ~200ms) và không cần uinput;
    # cửa sổ đích đã được kích hoạt ở prepare_paste_focus nên không kích hoạt lại.
    if copied and (
        (session_type() != "wayland" and paste_with_xdotool(active_window, activate=False))
        or simulate_paste()
    ):
        return 0

    # Fallback gõ-từng-ký-tự chỉ áp dụng cho text.
    if not is_image and paste_text_direct(entry.get("text", ""), active_window):
        return 0

    if copied:
        what = "ảnh" if is_image else "nội dung"
        notify(
            APP_NAME,
            f"Không tự dán được. Đã copy {what} vào clipboard, nhấn Ctrl+V.\n\n{paste_setup_hint()}",
        )
        return 0

    notify(APP_NAME, f"Không thể dán nội dung đã chọn.\n\n{paste_setup_hint()}")
    return 1


def show_picker() -> int:
    save_current_clipboard()
    history = load_history()
    has_image = any(entry.get("type") == "image" for entry in history)
    # zenity không hiển thị được thumbnail -> có ảnh thì chuyển sang GTK.
    if not has_image and shutil_which("zenity"):
        return show_picker_zenity()
    try:
        return show_picker_gtk()
    except Exception:
        log("Không thể mở danh sách clipboard.")
        return 1


def save_clipboard_command() -> int:
    save_current_clipboard()
    history = load_history()
    if history:
        log(f"Đã lưu. Mục mới nhất: {entry_preview(history[0])}")
    else:
        log("Clipboard trống, chưa lưu được gì.")
    return 0


# True khi code chạy bên trong app chạy ngầm (vòng lặp GTK luôn chạy, không cần giữ thêm).
RUNNING_IN_APP = False


def lock_path() -> Path:
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime_dir) / "clipboard-history.lock"


def show_via_running_app() -> bool:
    """Nếu app đang chạy ngầm thì nhờ nó mở danh sách (SIGUSR2) và trả True.

    Nhanh hơn nhiều so với khởi động một tiến trình Python + GTK mới mỗi lần bấm phím tắt.
    Khoá file còn bị giữ nghĩa là app còn sống nên không có nguy cơ gửi tín hiệu nhầm tiến trình.
    """
    try:
        with open(lock_path(), "a+") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                handle.seek(0)
                pid = int(handle.read().strip() or "0")
                if pid > 0:
                    os.kill(pid, signal.SIGUSR2)
                    return True
                return False
            fcntl.flock(handle, fcntl.LOCK_UN)
    except (OSError, ValueError):
        pass
    return False


def acquire_single_instance():
    """Giữ khoá để chỉ một bản app chạy. Trả về file đang giữ khoá, hoặc None nếu đã có bản khác."""
    handle = open(lock_path(), "a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.seek(0)
        try:
            other_pid = int(handle.read().strip() or "0")
        except ValueError:
            other_pid = 0
        handle.close()
        return None, other_pid
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    return handle, 0


def run_app(hidden: bool = False) -> int:
    global RUNNING_IN_APP
    lock_handle, other_pid = acquire_single_instance()
    if lock_handle is not None:
        RUNNING_IN_APP = True
    if lock_handle is None:
        # Đã có bản đang chạy: không mở thêm (tránh ghi trùng lịch sử).
        # Mở tay (không --hidden) thì báo bản đang chạy hiện cửa sổ lên.
        if other_pid and not hidden:
            try:
                os.kill(other_pid, signal.SIGUSR1)
            except OSError:
                pass
        log("App đã đang chạy, không mở thêm bản thứ hai.")
        return 0

    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    class ClipboardApp(Gtk.Window):
        def __init__(self) -> None:
            super().__init__(title=APP_NAME)
            self.set_default_size(380, 180)
            self.set_border_width(12)
            self.set_position(Gtk.WindowPosition.CENTER)

            self.intro_label = Gtk.Label()
            self.intro_label.set_line_wrap(True)

            status = Gtk.Label(label="Đã lưu: ...")
            self.status_label = status

            self.open_button = Gtk.Button()
            self.open_button.connect("clicked", lambda *_: os.kill(os.getpid(), signal.SIGUSR2))

            shortcut_button = Gtk.Button(label="Đổi phím tắt...")
            shortcut_button.connect("clicked", self.on_change_shortcut)

            hide_button = Gtk.Button(label="Thu nhỏ xuống dock")
            hide_button.connect("clicked", lambda *_: self.hide_to_background())

            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.pack_start(self.intro_label, False, False, 0)
            box.pack_start(status, False, False, 0)
            box.pack_start(self.open_button, False, False, 0)
            box.pack_start(shortcut_button, False, False, 0)
            box.pack_start(hide_button, False, False, 0)
            self.add(box)

            self.connect("delete-event", self.on_delete_event)
            self.clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            self.clipboard.connect("owner-change", self.on_owner_change)
            self.refresh_shortcut_labels()
            self.refresh_status()

        def refresh_shortcut_labels(self) -> None:
            shortcut = get_shortcut_display()
            self.intro_label.set_markup(
                "<b>Clipboard History</b>\n"
                "Đang lắng nghe copy (tối đa 10 text và 10 ảnh).\n"
                f"Nhấn <b>{shortcut}</b> để chọn và dán."
            )
            self.open_button.set_label(f"Mở danh sách ({shortcut})")

        def on_change_shortcut(self, _button: Gtk.Button) -> None:
            binding = show_shortcut_capture_dialog(self)
            if not binding:
                return
            if save_shortcut(binding):
                self.refresh_shortcut_labels()
                notify(APP_NAME, f"Phím tắt mới: {get_shortcut_display()}")
            else:
                notify(APP_NAME, "Không thể lưu phím tắt vào GNOME.")

        def hide_to_background(self) -> None:
            # hide() ổn định trên Wayland; iconify()/minimize hay gây lỗi với GTK3.
            self.hide()
            notify(
                APP_NAME,
                f"App vẫn chạy nền. Mở lại từ dock hoặc dùng {get_shortcut_display()}.",
            )

        def on_delete_event(self, _widget: Gtk.Widget, _event: Gdk.Event) -> bool:
            self.hide_to_background()
            return True

        def on_owner_change(self, clipboard: Gtk.Clipboard, *_args: object) -> None:
            def delayed_fetch() -> bool:
                entry = read_clipboard_entry()
                if entry is not None:
                    update_history_from_entry(entry)
                    self.refresh_status()
                return False

            GLib.timeout_add(200, delayed_fetch)

        def refresh_status(self) -> None:
            self.status_label.set_text(f"Đã lưu: {history_count_text(load_history())}")

    Gtk.init([])
    app = ClipboardApp()
    # Bản mở thứ hai gửi SIGUSR1 để hiện lại cửa sổ của bản đang chạy.
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda: (app.show_all(), app.present(), True)[-1])
    picker_open = False

    def open_picker_in_app() -> bool:
        nonlocal picker_open
        if picker_open:
            return True
        picker_open = True
        try:
            # Luôn dùng danh sách GTK: zenity chạy kiểu chặn sẽ làm đứng vòng lặp của app
            # (không trả lời được yêu cầu lấy clipboard từ ứng dụng khác).
            save_current_clipboard()
            show_picker_gtk()
        except Exception:
            log("Không thể mở danh sách clipboard.")
        finally:
            picker_open = False
        return True

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, open_picker_in_app)
    if hidden:
        log("App chạy ẩn trong session GNOME. Mở danh sách bằng phím tắt.")
    else:
        app.show_all()
        log("App đang chạy trong session GNOME (không dùng systemd nền).")
    Gtk.main()
    lock_handle.close()
    return 0


def daemon_loop() -> int:
    log("Chế độ daemon nền đã tắt. Dùng: clipboard-history app")
    return 0


def setup_shortcut() -> None:
    binding = get_shortcut_binding()
    if apply_gnome_shortcut(binding):
        log(f"Đã đăng ký phím tắt {get_shortcut_display()} trong GNOME.")
        return

    log("Không tìm thấy dconf/gsettings. Hãy gán phím tắt thủ công.")


def print_status() -> int:
    history = load_history()
    backend = clipboard_backend()
    print(f"Backend: {backend}")
    print(f"Session: {session_type()}")
    print(f"Phím tắt: {get_shortcut_display()}")
    print(f"Đã lưu: {history_count_text(history)}")
    for index, item in enumerate(history, start=1):
        print(f"{index}. {entry_preview(item)}")
    return 0


def check_paste_setup() -> int:
    print("=== Kiểm tra auto-paste ===")
    print(f"Session: {session_type()}")
    print(f"ydotool: {'có' if shutil_which('ydotool') else 'KHÔNG'}")
    print(f"xdotool: {'có' if shutil_which('xdotool') else 'KHÔNG'}")
    print(f"Nhóm input: {'OK' if user_in_input_group() else 'THIẾU (cần setup-paste.sh + đăng nhập lại)'}")
    print(f"/dev/uinput: {'đọc/ghi được' if os.access('/dev/uinput', os.R_OK | os.W_OK) else 'KHÔNG có quyền'}")
    print(f"ydotoold: {'chạy ổn' if is_ydotoold_healthy() else 'CHƯA chạy hoặc crash'}")

    if is_ydotoold_healthy():
        print("\nAuto-paste: SẴN SÀNG")
        return 0

    print("\nAuto-paste: CHƯA SẴN SÀNG")
    print(paste_setup_hint())
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument(
        "command",
        nargs="?",
        default="app",
        choices=[
            "app",
            "daemon",
            "show",
            "setup",
            "status",
            "save",
            "on-copy",
            "check-paste",
            "shortcut",
        ],
    )
    parser.add_argument(
        "shortcut_action",
        nargs="?",
        choices=["set"],
        help="Dùng với lệnh shortcut: set [PhímTắt]",
    )
    parser.add_argument(
        "shortcut_binding",
        nargs="?",
        help="Ví dụ: Ctrl+Shift+V",
    )
    parser.add_argument(
        "--hidden",
        action="store_true",
        help="Dùng với lệnh app: chạy ẩn, không hiện cửa sổ (dùng cho autostart)",
    )
    args = parser.parse_args()

    if args.command == "show":
        if show_via_running_app():
            return 0
        return show_picker()
    if args.command == "setup":
        setup_shortcut()
        return 0
    if args.command == "status":
        return print_status()
    if args.command == "check-paste":
        return check_paste_setup()
    if args.command == "save":
        return save_clipboard_command()
    if args.command == "on-copy":
        return on_copy_event()
    if args.command == "shortcut":
        if args.shortcut_action == "set":
            return set_shortcut_command(args.shortcut_binding)
        return print_shortcut_status()
    if args.command == "app":
        return run_app(hidden=args.hidden)
    return daemon_loop()


if __name__ == "__main__":
    sys.exit(main())
