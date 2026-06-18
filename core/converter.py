import shutil
from pathlib import Path

from core.paths import TEMP_DIR, OUTPUT_DIR, ensure_dirs
from core.demucs_runner import run_demucs


def find_no_vocals_file(search_root: Path):
    candidates = list(search_root.rglob("no_vocals.wav"))

    if not candidates:
        return None

    return candidates[0]


def convert_ar_to_mr(input_file: str, quality_mode: str = "high", save_vocals: bool = False):
    """
    AR 파일을 받아 Demucs로 보컬 제거 후 MR 파일을 OUTPUT_DIR에 저장한다.
    """

    ensure_dirs()

    input_path = Path(input_file).expanduser().resolve()

    if not input_path.exists():
        raise FileNotFoundError(f"입력 파일이 존재하지 않습니다: {input_path}")

    demucs_output_dir = TEMP_DIR / "demucs_output"

    if demucs_output_dir.exists():
        shutil.rmtree(demucs_output_dir)

    demucs_output_dir.mkdir(parents=True, exist_ok=True)

    returncode, log_text = run_demucs(
        input_file=input_path,
        output_dir=demucs_output_dir,
        quality_mode=quality_mode,
    )

    if returncode != 0:
        raise RuntimeError(f"Demucs 실행 실패\n\n{log_text}")

    no_vocals = find_no_vocals_file(demucs_output_dir)

    if no_vocals is None:
        raise RuntimeError("no_vocals.wav 파일을 찾지 못했습니다.")

    output_name = f"{input_path.stem}_MR.wav"
    output_path = OUTPUT_DIR / output_name

    shutil.copy2(no_vocals, output_path)

    vocals_output_path = None

    if save_vocals:
        vocals_candidates = list(demucs_output_dir.rglob("vocals.wav"))

        if vocals_candidates:
            vocals_output_path = OUTPUT_DIR / f"{input_path.stem}_VOCALS.wav"
            shutil.copy2(vocals_candidates[0], vocals_output_path)

    return {
        "mr_path": output_path,
        "vocals_path": vocals_output_path,
        "log": log_text,
    }
