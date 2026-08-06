import time
import traceback

from PyQt5.QtCore import QObject, QThread, pyqtSignal

from core.converter import JobConverter
from core.demucs_runner import DemucsCancelled
from core.job import ConversionJob, JobState


class _Callbacks:
    def __init__(self, worker):
        self.worker = worker

    def progress(self, value):
        self.worker.progress.emit(value)

    def stage(self, text, completed=False):
        self.worker.stage.emit(text)

    def log(self, text):
        self.worker.log.emit(text)

    def event(self, event):
        self.worker.stage_event.emit(event)


class ConvertWorker(QThread):
    progress = pyqtSignal(int)
    stage = pyqtSignal(str)
    log = pyqtSignal(str)
    stage_event = pyqtSignal(object)
    succeeded = pyqtSignal(object, object)
    failed = pyqtSignal(object)
    cancelled = pyqtSignal(object)

    def __init__(self, job: ConversionJob, parent=None):
        super().__init__(parent)
        self.job = job
        self.converter = JobConverter(job, _Callbacks(self))

    def request_cancel(self):
        self.converter.cancel()

    def run(self):
        try:
            result = self.converter.run()
        except DemucsCancelled:
            self.cancelled.emit(self.job)
        except BaseException:
            if not self.job.technical_error:
                self.job.technical_error = traceback.format_exc()
            self.failed.emit(self.job)
        else:
            self.succeeded.emit(self.job, result)


class SequentialJobManager(QObject):
    batch_started = pyqtSignal(int)
    job_started = pyqtSignal(object)
    job_progress = pyqtSignal(object, int)
    job_stage = pyqtSignal(object, str)
    job_log = pyqtSignal(object, str)
    job_stage_event = pyqtSignal(object, object)
    job_succeeded = pyqtSignal(object, object)
    job_failed = pyqtSignal(object)
    job_cancelled = pyqtSignal(object)
    next_job = pyqtSignal(int, int)
    batch_finished = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.jobs = []
        self.current_position = -1
        self.worker = None
        self.started_monotonic = None
        self.results = {"success": [], "warning": [], "failed": [], "cancelled": []}
        self.closing = False
        self.awaiting_success_display = False

    @property
    def running(self):
        return self.awaiting_success_display or (
            self.worker is not None and self.worker.isRunning()
        )

    def start(self, input_files, quality_mode, save_vocals):
        if self.running:
            return False
        snapshot = list(input_files)
        self.jobs = [
            ConversionJob(str(path), index + 1, len(snapshot), quality_mode, save_vocals)
            for index, path in enumerate(snapshot)
        ]
        self.results = {"success": [], "warning": [], "failed": [], "cancelled": []}
        self.current_position = -1
        self.started_monotonic = time.monotonic()
        self.closing = False
        self.awaiting_success_display = False
        self.batch_started.emit(len(self.jobs))
        self._start_next()
        return True

    def _start_next(self):
        self.worker = None
        if self.closing:
            return
        self.current_position += 1
        if self.current_position >= len(self.jobs):
            summary = dict(self.results)
            summary["total"] = len(self.jobs)
            summary["elapsed"] = time.monotonic() - self.started_monotonic
            self.batch_finished.emit(summary)
            return
        job = self.jobs[self.current_position]
        self.job_started.emit(job)
        worker = ConvertWorker(job, self)
        worker.progress.connect(lambda value, j=job: self.job_progress.emit(j, value))
        worker.stage.connect(lambda text, j=job: self.job_stage.emit(j, text))
        worker.log.connect(lambda text, j=job: self.job_log.emit(j, text))
        worker.stage_event.connect(lambda event, j=job: self.job_stage_event.emit(j, event))
        worker.succeeded.connect(self._succeeded)
        worker.failed.connect(self._failed)
        worker.cancelled.connect(self._cancelled)
        worker.finished.connect(self._worker_finished)
        self.worker = worker
        worker.start()


    def _worker_finished(self, worker=None):
        """Drop stale QThread references in the manager's thread before deletion."""
        worker = worker or self.sender()
        if worker is None:
            return
        if self.worker is worker:
            self.worker = None
        worker.deleteLater()

    def _advance(self):
        if self.current_position + 1 < len(self.jobs):
            self.next_job.emit(self.current_position + 2, len(self.jobs))
        self._start_next()

    def _succeeded(self, job, result):
        bucket = "warning" if job.state == JobState.COMPLETED_WITH_WARNING.value else "success"
        self.results[bucket].append(job)
        job.target_progress = 100
        self.awaiting_success_display = True
        self.job_succeeded.emit(job, result)

    def complete_success_display(self):
        """Continue only after the GUI has rendered and held this job at 100%."""
        if not self.awaiting_success_display or self.closing:
            return False
        self.awaiting_success_display = False
        self._advance()
        return True

    def _failed(self, job):
        self.results["failed"].append(job)
        self.job_failed.emit(job)
        self._advance()

    def _cancelled(self, job):
        self.results["cancelled"].append(job)
        self.job_cancelled.emit(job)
        self._advance()

    def cancel_current(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.request_cancel()

    def shutdown(self, timeout_ms=8000):
        self.closing = True
        worker = self.worker
        if worker is None:
            return True
        try:
            running = worker.isRunning()
        except RuntimeError:
            self.worker = None
            return True
        if running:
            worker.request_cancel()
            return worker.wait(timeout_ms)
        return True
