"""Hàm dùng chung cho các test: nạp module và trỏ dữ liệu sang thư mục tạm."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import clipboard_history as ch  # noqa: E402


class IsolatedDataTestCase(unittest.TestCase):
    """Mỗi test chạy với thư mục dữ liệu tạm, không đụng lịch sử thật của người dùng."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        data = Path(self._tmp.name) / "clipboard-history"
        self._saved = {
            name: getattr(ch, name)
            for name in ("DATA_DIR", "HISTORY_FILE", "HISTORY_LOCK_FILE", "IMAGES_DIR", "CONFIG_FILE")
        }
        ch.DATA_DIR = data
        ch.HISTORY_FILE = data / "history.json"
        ch.HISTORY_LOCK_FILE = data / "history.lock"
        ch.IMAGES_DIR = data / "images"
        ch.CONFIG_FILE = data / "config.json"
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        for name, value in self._saved.items():
            setattr(ch, name, value)

    # --- tiện ích ---
    def add_text(self, text: str) -> None:
        ch.update_history_from_entry({"type": "text", "text": text})

    def add_image(self, n: int) -> dict:
        # store_image chỉ ghi byte và đặt tên theo hash, không giải mã ảnh, nên byte bất kỳ đều được.
        entry = ch.store_image(f"png-bytes-{n}".encode() * 8, 16, 16)
        ch.update_history_from_entry(entry)
        return entry

    def texts(self) -> list[str]:
        return [e["text"] for e in ch.load_history() if e["type"] == "text"]

    def images(self) -> list[str]:
        return [e["path"] for e in ch.load_history() if e["type"] == "image"]

    def image_files(self) -> set[str]:
        return {p.name for p in ch.IMAGES_DIR.iterdir()} if ch.IMAGES_DIR.exists() else set()
