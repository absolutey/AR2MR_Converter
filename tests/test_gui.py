import os
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QEventLoop, QTimer, Qt
from PyQt5.QtTest import QSignalSpy
from PyQt5.QtWidgets import QApplication

from gui.main_window import MainWindow
from core.job import ConversionJob
from worker.convert_worker import ConvertWorker, SequentialJobManager


class QueueGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = MainWindow()

    def tearDown(self):
        self.window.close()

    def _add(self, name):
        self.window.job_list.addItem(name)
        item = self.window.job_list.item(self.window.job_list.count() - 1)
        item.setData(Qt.UserRole, str(Path("/tmp") / name))

    def test_visible_order_is_snapshot_order(self):
        for name in ("셋.mp3", "하나.mp3", "둘.mp3"):
            self._add(name)
        self.window.job_list.setCurrentRow(1)
        self.window.move_up()
        paths = [self.window.job_list.item(i).data(Qt.UserRole) for i in range(3)]
        self.assertEqual([Path(path).name for path in paths], ["하나.mp3", "셋.mp3", "둘.mp3"])

    def test_smoothing_never_exceeds_callback_target(self):
        self.window.progress_bar.setValue(10)
        self.window.set_progress_target(13)
        for _ in range(10):
            self.window._tick_progress()
        self.assertEqual(self.window.progress_bar.value(), 13)

    def test_success_sets_job_and_window_targets_to_100(self):
        job = ConversionJob("/tmp/성공.mp3", 1, 1)
        self.window.on_job_succeeded(job, {"mr_path": Path("/tmp/성공_MR.mp3")})
        self.assertEqual(job.target_progress, 100)
        self.assertEqual(self.window.target_progress, 100)
        self.assertEqual(self.window.progress_target, 100)

    def test_manager_does_not_advance_success_before_gui_ack(self):
        manager = SequentialJobManager()
        job = ConversionJob("/tmp/첫째.mp3", 1, 2)
        with patch.object(manager, "_advance") as advance:
            manager._succeeded(job, {"mr_path": Path("/tmp/첫째_MR.mp3")})
            advance.assert_not_called()
            self.assertTrue(manager.awaiting_success_display)
            self.assertEqual(job.target_progress, 100)
            manager.complete_success_display()
            advance.assert_called_once_with()

    def test_structured_progress_is_emitted_by_worker(self):
        job = ConversionJob("/tmp/worker.mp3", 1, 1)
        worker = ConvertWorker(job)
        spy = QSignalSpy(worker.progress)
        with patch.object(job, "record"):
            worker.converter.emit("INPUT_VALIDATE", "started")
            worker.converter.emit("INPUT_VALIDATE", "completed", 100)
        self.assertEqual(event_count := len(spy), 2)
        self.assertGreaterEqual(spy[-1][0], spy[0][0])

    def test_success_smoothing_advances_from_92_to_100(self):
        job = ConversionJob("/tmp/성공.mp3", 1, 1)
        self.window.progress_bar.setValue(92)
        self.window.on_job_succeeded(job, {"mr_path": Path("/tmp/성공_MR.mp3")})
        observed = []
        for _ in range(8):
            self.window._tick_progress()
            observed.append(self.window.progress_bar.value())
        self.assertEqual(observed, list(range(93, 101)))

    def test_batch_finish_does_not_stop_smoothing_before_target(self):
        self.window.progress_bar.setValue(92)
        self.window.target_progress = 100
        self.window.progress_target = 100
        self.window.progress_timer.start()
        summary = {"total": 1, "success": [], "failed": [], "cancelled": [], "elapsed": 1}
        self.window.on_batch_finished(summary)
        self.assertTrue(self.window.progress_timer.isActive())

    def test_last_success_finishes_with_progress_bar_at_100(self):
        job = ConversionJob("/tmp/마지막.mp3", 1, 1)
        self.window.manager.jobs = [job]
        self.window.manager.current_position = 0
        self.window.manager.awaiting_success_display = True
        self.window.manager.started_monotonic = 0
        self.window.progress_bar.setValue(92)
        self.window.on_job_succeeded(job, {"mr_path": Path("/tmp/마지막_MR.mp3")})
        for _ in range(8):
            self.window._tick_progress()
        self.assertEqual(self.window.progress_bar.value(), 100)
        self.assertFalse(self.window.progress_timer.isActive())

    def test_failed_job_keeps_failure_progress(self):
        job = ConversionJob("/tmp/실패.mp3", 1, 1)
        job.progress_percent = 57
        job.current_stage = "AI 보컬 추정"
        self.window.progress_bar.setValue(57)
        self.window.target_progress = 57
        with patch("gui.main_window.ConversionFailureDialog") as dialog_class:
            dialog_class.return_value = MagicMock()
            self.window.on_job_failed(job)
        self.assertEqual(self.window.progress_bar.value(), 57)
        self.assertEqual(self.window.target_progress, 57)

    def test_failed_job_does_not_stop_next_job(self):
        manager = SequentialJobManager()
        loop = QEventLoop()
        captured = []
        manager.batch_finished.connect(lambda summary: (captured.append(summary), loop.quit()))
        manager.start(["/tmp/없는 파일 1.mp3", "/tmp/없는 파일 [2].mp3"], "fast", False)
        QTimer.singleShot(5000, loop.quit)
        loop.exec_()
        self.assertEqual(len(captured), 1)
        self.assertEqual(len(captured[0]["failed"]), 2)


if __name__ == "__main__":
    unittest.main()
