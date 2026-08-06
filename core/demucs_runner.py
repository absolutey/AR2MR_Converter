import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path


QUALITY = {
    "fast": ("htdemucs", 0),
    "normal": ("htdemucs", 1),
    "high": ("htdemucs_ft", 5),
}


class DemucsCancelled(RuntimeError):
    pass


class DemucsProcessRunner:
    """Owns exactly one CPU-only Demucs child process for one conversion job."""

    def __init__(self):
        self._process = None
        self._lock = threading.Lock()
        self._cancel_requested = threading.Event()

    @property
    def process(self):
        with self._lock:
            return self._process

    def run(self, input_file: Path, output_dir: Path, quality_mode: str, event_callback):
        model, shifts = QUALITY.get(quality_mode, QUALITY["high"])
        helper = Path(__file__).with_name("demucs_api_runner.py")
        cmd = [
            sys.executable,
            "-u",
            str(helper),
            "--input",
            str(input_file),
            "--output",
            str(output_dir),
            "--model",
            model,
            "--shifts",
            str(shifts),
            "--device",
            "cpu",
        ]
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)
        env["PYTHONNOUSERSITE"] = "1"
        env["CUDA_VISIBLE_DEVICES"] = ""
        env["PYTHONUNBUFFERED"] = "1"
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            start_new_session=True,
            env=env,
        )
        with self._lock:
            self._process = process

        raw_output = deque(maxlen=100)
        try:
            assert process.stdout is not None
            for line in process.stdout:
                line = line.rstrip("\n")
                raw_output.append(line)
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    event_callback({"type": "output", "message": line})
                else:
                    event_callback(event)
                if self._cancel_requested.is_set() and process.poll() is None:
                    self._stop_process(process)
            returncode = process.wait()
            if self._cancel_requested.is_set():
                raise DemucsCancelled("사용자가 현재 변환을 취소했습니다.")
            if returncode != 0:
                raise RuntimeError("Demucs 프로세스가 비정상 종료되었습니다.\n" + "\n".join(raw_output))
            return shifts
        finally:
            if process.poll() is None:
                self._stop_process(process)
            with self._lock:
                self._process = None

    def cancel(self):
        self._cancel_requested.set()
        process = self.process
        if process is not None and process.poll() is None:
            self._stop_process(process)

    @staticmethod
    def _stop_process(process, timeout=5.0):
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            return
        deadline = time.monotonic() + timeout
        while process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        group_alive = process.poll() is None
        if not group_alive:
            try:
                os.killpg(process.pid, 0)
                group_alive = True
            except (ProcessLookupError, PermissionError):
                pass
        if group_alive:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        else:
            process.wait()
