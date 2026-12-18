"""Cần màn hình X11 thật: app chạy ẩn có ghi lịch sử khi bạn copy không.

Mặc định bị bỏ qua vì test đặt nội dung lên clipboard thật của phiên đăng nhập (và app đang
chạy của bạn cũng sẽ ghi các mục thử vào lịch sử của nó). Bật bằng:

    CLIPBOARD_HISTORY_GUI_TESTS=1 python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from support import ROOT

ENABLED = bool(os.environ.get("CLIPBOARD_HISTORY_GUI_TESTS")) and bool(os.environ.get("DISPLAY"))

SET_CLIPBOARD = r"""
import sys, gi
gi.require_version("Gtk", "3.0"); gi.require_version("Gdk", "3.0"); gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gtk, Gdk, GLib, GdkPixbuf
clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
if sys.argv[1] == "image":
    pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 40, 30)
    pixbuf.fill(0xFF0000FF)
    clip.set_image(pixbuf)
else:
    clip.set_text(sys.argv[2], -1)
clip.store()
GLib.timeout_add(1500, Gtk.main_quit)
Gtk.main()
"""


@unittest.skipUnless(ENABLED, "đặt CLIPBOARD_HISTORY_GUI_TESTS=1 và chạy trong phiên có DISPLAY để bật")
class HiddenAppRecordsCopiesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        (root / "run").mkdir(mode=0o700)
        self.home = root / "home"
        self.home.mkdir()
        self.env = {**os.environ, "HOME": str(self.home), "XDG_RUNTIME_DIR": str(root / "run")}
        self.history = self.home / ".local/share/clipboard-history/history.json"
        self.app = subprocess.Popen(
            [sys.executable, str(ROOT / "clipboard_history.py"), "app", "--hidden"],
            env=self.env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.addCleanup(self.app.wait)
        self.addCleanup(self.app.terminate)
        time.sleep(2.5)  # chờ app khởi động và bắt đầu lắng nghe

    def copy(self, kind: str, text: str = "") -> None:
        subprocess.run([sys.executable, "-c", SET_CLIPBOARD, kind, text], env=self.env, timeout=20, check=True)

    def wait_for(self, predicate, timeout: float = 6.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.history.exists():
                data = json.loads(self.history.read_text(encoding="utf-8"))
                if predicate(data):
                    return data
            time.sleep(0.2)
        self.fail("lịch sử không có mục mong đợi sau %.0fs" % timeout)

    def test_text_copied_while_the_window_is_hidden_is_recorded(self) -> None:
        self.copy("text", "gui-test-text-1")
        data = self.wait_for(lambda d: any(e.get("text") == "gui-test-text-1" for e in d))
        self.assertEqual(data[0]["text"], "gui-test-text-1")

    def test_image_copied_while_the_window_is_hidden_is_recorded(self) -> None:
        self.copy("image")
        data = self.wait_for(lambda d: any(e.get("type") == "image" for e in d))
        image = next(e for e in data if e["type"] == "image")
        self.assertEqual((image["w"], image["h"]), (40, 30))
        self.assertTrue((self.history.parent / image["path"]).exists())

    def test_second_app_is_refused_while_the_first_is_running(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "clipboard_history.py"), "app", "--hidden"],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("đang chạy", result.stdout)
        self.assertIsNone(self.app.poll())  # bản đầu vẫn sống


if __name__ == "__main__":
    unittest.main()
