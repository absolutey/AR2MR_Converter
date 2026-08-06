import json
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import List, Optional

from core.paths import JOBS_DIR


class JobState(str, Enum):
    QUEUED = "QUEUED"
    PREPARING = "PREPARING"
    LOADING_MODEL = "LOADING_MODEL"
    SEPARATING = "SEPARATING"
    POSTPROCESSING = "POSTPROCESSING"
    SAVING = "SAVING"
    CLEANING = "CLEANING"
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_WARNING = "COMPLETED_WITH_WARNING"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass
class ConversionJob:
    input_file: str
    queue_index: int
    queue_count: int
    quality_mode: str = "high"
    save_vocals: bool = False
    job_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    state: str = JobState.QUEUED.value
    last_completed_stage: str = "없음"
    current_stage: str = "대기 중"
    current_stage_code: str = ""
    current_stage_label: str = "대기 중"
    phase_percent: int = 0
    overall_percent: int = 0
    input_metadata: dict = field(default_factory=dict)
    model_name: str = ""
    output_format: str = "mp3"
    mp3_bitrate: str = "320k"
    last_verified_output: Optional[str] = None
    encode_progress: dict = field(default_factory=dict)
    model_index: int = 0
    model_count: int = 1
    shift_index: int = 0
    shift_count: int = 1
    segment_percent: int = 0
    progress_percent: int = 0
    target_progress: int = 0
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    output_file: Optional[str] = None
    technical_error: str = ""
    cleanup_failures: List[str] = field(default_factory=list)
    history: List[str] = field(default_factory=list)
    stage_events: List[dict] = field(default_factory=list)
    _last_progress_save: float = field(default=0.0, init=False, repr=False)

    @property
    def job_dir(self):
        return JOBS_DIR / self.job_id

    @property
    def demucs_output_dir(self):
        return self.job_dir / "demucs_output"

    @property
    def state_path(self):
        return self.job_dir / "job_state.json"

    @property
    def log_path(self):
        return self.job_dir / "job.log"

    def serializable(self):
        data = asdict(self)
        data.pop("history", None)
        data.pop("stage_events", None)
        data.pop("_last_progress_save", None)
        data["input_file"] = str(Path(self.input_file).expanduser().resolve())
        return data

    def save_state(self, force=True):
        now = time.monotonic()
        if not force and now - self._last_progress_save < 0.75:
            return False
        self.job_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_suffix(".json.tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(self.serializable(), handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.state_path)
        self._last_progress_save = now
        return True

    def add_history(self, message):
        """Append an in-memory history entry without recreating cleaned job files."""
        stamp = datetime.now().strftime("%H:%M:%S")
        entry = f"{stamp} {message}"
        self.history.append(entry)
        return entry

    def record(self, message):
        entry = self.add_history(message)
        self.job_dir.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(entry + "\n")
            handle.flush()
        self.save_state()
        return entry
