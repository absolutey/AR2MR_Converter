from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEMP_DIR = PROJECT_ROOT / "temp"
JOBS_DIR = TEMP_DIR / "jobs"
UPLOAD_DIR = PROJECT_ROOT / "uploads"
OUTPUT_DIR = Path.home() / "Downloads" / "AR2MR_Output"


def ensure_dirs():
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
