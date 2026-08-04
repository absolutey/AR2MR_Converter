import json
import re
import shutil
from pathlib import Path

from core.paths import JOBS_DIR, OUTPUT_DIR, ensure_dirs
from core.progress import ConversionStage, stage_event


JOB_ID = re.compile(r"^[0-9a-f]{32}$")
PART_FILE = re.compile(r"^\..+_(?:MR|VOCALS)(?:_\d+)?\.(?:wav|mp3)\.[0-9a-f]{32}\.part$", re.IGNORECASE)


def cleanup_stale_jobs(log=lambda message: None, event=lambda value: None):
    ensure_dirs()
    event(stage_event(ConversionStage.STARTUP_CLEANUP, "started", 0, 0))
    log("이전 미완료 작업 확인 중")
    stale_dirs = []
    for directory in JOBS_DIR.iterdir():
        if not directory.is_dir() or not JOB_ID.fullmatch(directory.name):
            continue
        state_path = directory / "job_state.json"
        if not state_path.is_file():
            continue
        try:
            state = json.loads(state_path.read_text(encoding="utf-8")).get("state")
        except (OSError, ValueError):
            state = None
        if state != "COMPLETED":
            stale_dirs.append(directory)

    stale_parts = [
        path for path in OUTPUT_DIR.iterdir()
        if path.is_file() and PART_FILE.fullmatch(path.name)
    ]
    log(f"잔여 임시 작업 {len(stale_dirs)}개 발견")
    if stale_dirs or stale_parts:
        log("잔여 임시 파일 삭제 중")
    failures = []
    for directory in stale_dirs:
        try:
            shutil.rmtree(directory)
        except OSError:
            failures.append(str(directory))
    for path in stale_parts:
        try:
            path.unlink()
        except OSError:
            failures.append(str(path))
    log("잔여 파일 정리 완료" if not failures else "잔여 파일 정리 일부 실패")
    event(stage_event(
        ConversionStage.STARTUP_CLEANUP,
        "completed" if not failures else "failed",
        100 if not failures else 0, 0,
        {"stale_jobs": len(stale_dirs), "stale_parts": len(stale_parts), "failures": failures},
    ))
    return failures
