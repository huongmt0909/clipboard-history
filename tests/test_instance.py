"""Một bản chạy duy nhất và đường nhanh mở danh sách bằng tín hiệu."""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from support import ROOT, ch


class RuntimeDirTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.runtime = self._tmp.name
        patcher = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": self.runtime})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.handles: list = []
        self.addCleanup(lambda: [h.close() for h in self.handles])

    def hold_lock(self):
        handle, other = ch.acquire_single_instance()
        self.assertIsNotNone(handle)
        self.assertEqual(other, 0)
        self.handles.append(handle)
        return handle


class SingleInstanceTests(RuntimeDirTestCase):
    def test_first_instance_gets_the_lock_and_records_its_pid(self) -> None:
        self.hold_lock()
        self.assertEqual(ch.lock_path().read_text().strip(), str(os.getpid()))

    def test_second_instance_is_refused_and_told_the_holder_pid(self) -> None:
        self.hold_lock()
        handle, other_pid = ch.acquire_single_instance()
        self.assertIsNone(handle)
        self.assertEqual(other_pid, os.getpid())

    def test_lock_is_free_again_after_the_holder_closes_it(self) -> None:
        first = self.hold_lock()
        first.close()
        handle, _ = ch.acquire_single_instance()
        self.assertIsNotNone(handle)
        self.handles.append(handle)


class ShowViaRunningAppTests(RuntimeDirTestCase):
    def test_returns_false_and_sends_nothing_when_no_app_is_running(self) -> None:
        with mock.patch("os.kill") as kill:
            self.assertFalse(ch.show_via_running_app())
        kill.assert_not_called()

    def test_sends_sigusr2_to_the_holder_when_the_app_is_running(self) -> None:
        self.hold_lock()
        # Khoá bị giữ bởi một open-file-description khác trong cùng tiến trình, nên flock báo bận.
        with mock.patch("os.kill") as kill:
            self.assertTrue(ch.show_via_running_app())
        kill.assert_called_once_with(os.getpid(), signal.SIGUSR2)

    def test_garbage_in_the_lock_file_is_not_treated_as_a_pid(self) -> None:
        handle = self.hold_lock()
        handle.seek(0)
        handle.truncate()
        handle.write("khong-phai-pid")
        handle.flush()
        with mock.patch("os.kill") as kill:
            self.assertFalse(ch.show_via_running_app())
        kill.assert_not_called()


@unittest.skipUnless(shutil.which("flock") and shutil.which("bash"), "cần flock và bash")
class WrapperFastPathTests(RuntimeDirTestCase):
    HELPER = r"""
import os, signal, sys, time
sys.path.insert(0, {root!r})
import clipboard_history as ch
handle, _ = ch.acquire_single_instance()
assert handle is not None
got = []
signal.signal(signal.SIGUSR2, lambda *a: got.append(1))
print("ready", flush=True)
deadline = time.time() + 15
while not got and time.time() < deadline:
    time.sleep(0.02)
print("USR2" if got else "TIMEOUT", flush=True)
"""

    def test_show_sends_sigusr2_to_the_running_app_without_starting_python(self) -> None:
        env = {**os.environ, "XDG_RUNTIME_DIR": self.runtime}
        app = subprocess.Popen(
            [sys.executable, "-c", self.HELPER.format(root=str(ROOT))],
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )
        self.addCleanup(app.stdout.close)
        self.addCleanup(app.wait)
        self.addCleanup(app.kill)
        self.assertEqual(app.stdout.readline().strip(), "ready")

        started = time.monotonic()
        result = subprocess.run(
            ["bash", str(ROOT / "clipboard-history-wrapper.sh"), "show"],
            env=env,
            capture_output=True,
            timeout=10,
        )
        elapsed = time.monotonic() - started

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(app.stdout.readline().strip(), "USR2")
        # Đường nhanh chỉ chạy bash + flock + kill, không khởi động Python (vài chục ms).
        self.assertLess(elapsed, 1.0)


if __name__ == "__main__":
    unittest.main()
