import shutil
import subprocess
from pathlib import Path


def run_demucs(input_file: Path, output_dir: Path, quality_mode: str = "high"):
    """
    Demucs를 실행해 vocals / no_vocals를 분리한다.

    quality_mode:
    - fast   : htdemucs, shifts 0
    - normal : htdemucs, shifts 1
    - high   : htdemucs_ft, shifts 5

    안정성 기준:
    - python -m demucs 방식 대신 venv의 demucs CLI를 직접 실행한다.
    - CPU-only 환경 기준으로 --device cpu를 명시한다.
    """

    input_file = Path(input_file).expanduser().resolve()
    output_dir = Path(output_dir).expanduser().resolve()

    if not input_file.exists():
        return 2, f"입력 파일이 존재하지 않습니다: {input_file}"

    demucs_bin = shutil.which("demucs")

    if demucs_bin is None:
        return 127, (
            "demucs 실행파일을 찾지 못했습니다.\n"
            "아래 명령으로 가상환경을 활성화한 뒤 다시 실행하세요.\n\n"
            "cd ~/AR2MR_Converter\n"
            "source venv/bin/activate\n"
            "python3 main.py\n"
        )

    model_name = "htdemucs"
    shifts = "1"

    if quality_mode == "high":
        model_name = "htdemucs_ft"
        shifts = "5"
    elif quality_mode == "normal":
        model_name = "htdemucs"
        shifts = "1"
    elif quality_mode == "fast":
        model_name = "htdemucs"
        shifts = "0"

    cmd = [
        demucs_bin,
        "-n",
        model_name,
        "--two-stems=vocals",
        "--shifts",
        shifts,
        "--device",
        "cpu",
        "-o",
        str(output_dir),
        str(input_file),
    ]

    try:
        process = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
    except KeyboardInterrupt:
        return 130, "사용자 Ctrl+C 입력으로 Demucs 실행이 중단되었습니다."
    except Exception as e:
        return 1, f"Demucs 실행 중 예외 발생: {type(e).__name__}: {e}"

    full_log = "\n".join(
        [
            "==== Demucs command ====",
            " ".join(cmd),
            "",
            "==== Demucs output ====",
            process.stdout,
        ]
    )

    return process.returncode, full_log
