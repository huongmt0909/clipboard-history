"""Lịch sử: hạn mức riêng 10 text + 10 ảnh, khử trùng lặp, lưu/nạp, dọn file ảnh."""
from __future__ import annotations

import json
import unittest

from support import IsolatedDataTestCase, ch


class TextLimitTests(IsolatedDataTestCase):
    def test_keeps_only_the_newest_10_texts(self) -> None:
        for i in range(12):
            self.add_text(f"t{i}")
        self.assertEqual(self.texts(), [f"t{i}" for i in range(11, 1, -1)])  # t11 ... t2

    def test_one_new_text_drops_exactly_the_oldest_text(self) -> None:
        for i in range(10):
            self.add_text(f"t{i}")
        self.add_text("moi")
        self.assertEqual(self.texts(), ["moi"] + [f"t{i}" for i in range(9, 0, -1)])

    def test_blank_text_is_ignored(self) -> None:
        self.add_text("   \n ")
        self.assertEqual(ch.load_history(), [])


class ImageLimitTests(IsolatedDataTestCase):
    def test_keeps_only_the_newest_10_images_and_deletes_evicted_files(self) -> None:
        entries = [self.add_image(i) for i in range(12)]
        kept = self.images()
        self.assertEqual(len(kept), 10)
        self.assertEqual(kept, [e["path"] for e in reversed(entries[2:])])
        # Thư mục ảnh khớp đúng với lịch sử: ảnh bị bỏ đã bị xoá file.
        self.assertEqual(self.image_files(), {p.split("/")[-1] for p in kept})
        for evicted in entries[:2]:
            self.assertFalse((ch.DATA_DIR / evicted["path"]).exists())

    def test_same_image_twice_is_one_entry_and_one_file(self) -> None:
        self.add_image(1)
        self.add_image(1)
        self.assertEqual(len(self.images()), 1)
        self.assertEqual(len(self.image_files()), 1)


class IndependentQuotaTests(IsolatedDataTestCase):
    def setUp(self) -> None:
        super().setUp()
        for i in range(10):
            self.add_text(f"t{i}")
        for i in range(10):
            self.add_image(i)

    def test_history_can_hold_10_texts_and_10_images(self) -> None:
        self.assertEqual((len(self.texts()), len(self.images())), (10, 10))
        self.assertEqual(len(ch.load_history()), 20)

    def test_new_text_never_evicts_an_image(self) -> None:
        before = self.images()
        self.add_text("moi")
        self.assertEqual(self.images(), before)
        self.assertEqual(len(self.texts()), 10)

    def test_new_image_never_evicts_a_text(self) -> None:
        before = self.texts()
        self.add_image(99)
        self.assertEqual(self.texts(), before)
        self.assertEqual(len(self.images()), 10)
        self.assertEqual(len(self.image_files()), 10)


class DedupeTests(IsolatedDataTestCase):
    def test_copying_an_old_text_again_moves_it_to_the_top_without_growing(self) -> None:
        for i in range(5):
            self.add_text(f"t{i}")
        self.add_text("t1")
        self.assertEqual(self.texts(), ["t1", "t4", "t3", "t2", "t0"])

    def test_copying_the_top_text_again_changes_nothing(self) -> None:
        self.add_text("a")
        self.add_text("b")
        self.add_text("b")
        self.assertEqual(self.texts(), ["b", "a"])


class PersistenceTests(IsolatedDataTestCase):
    def test_save_then_load_keeps_all_20_in_order(self) -> None:
        # Hồi quy: save_history từng giữ items[-MAX:] (cuối danh sách) trong khi
        # danh sách xếp mới nhất lên đầu, nên cắt nhầm mục mới nhất khi vượt hạn mức.
        items = [{"type": "text", "text": f"x{i}"} for i in range(ch.MAX_ITEMS)]
        ch.save_history(items)
        self.assertEqual(ch.load_history(), items)

    def test_save_trims_to_the_total_limit_keeping_the_newest(self) -> None:
        items = [{"type": "text", "text": f"x{i}"} for i in range(ch.MAX_ITEMS + 5)]
        ch.save_history(items)
        self.assertEqual(ch.load_history(), items[: ch.MAX_ITEMS])

    def test_old_format_history_with_10_mixed_items_still_loads(self) -> None:
        ch.ensure_data_dir()
        old = [{"type": "text", "text": f"c{i}"} for i in range(9)]
        old.append({"type": "image", "path": "images/abc.png", "w": 1, "h": 1})
        ch.HISTORY_FILE.write_text(json.dumps(old), encoding="utf-8")
        self.assertEqual(len(ch.load_history()), 10)

    def test_corrupt_history_file_gives_empty_history(self) -> None:
        ch.ensure_data_dir()
        ch.HISTORY_FILE.write_text("{khong phai json", encoding="utf-8")
        self.assertEqual(ch.load_history(), [])


class OrphanCleanupTests(IsolatedDataTestCase):
    def test_removes_image_files_no_entry_refers_to(self) -> None:
        kept = self.add_image(1)
        ch.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
        (ch.IMAGES_DIR / "mo-coi.png").write_bytes(b"x")
        ch.cleanup_orphan_images(ch.load_history())
        self.assertEqual(self.image_files(), {kept["path"].split("/")[-1]})


class CountTextTests(unittest.TestCase):
    def test_count_text_per_type(self) -> None:
        history = [{"type": "text"}] * 9 + [{"type": "image"}]
        self.assertEqual(ch.history_count_text(history), "9/10 text, 1/10 ảnh")


if __name__ == "__main__":
    unittest.main()
