# AR2MR Converter

PyQt5와 Demucs로 여러 AR 음원을 MR로 변환하는 데스크톱 앱입니다. 화면의 작업 목록 순서를 고정한 뒤, 파일마다 별도 CPU-only Demucs 프로세스를 **한 번에 하나씩만** 실행합니다.

## 주요 동작

- MP3, WAV, FLAC, M4A 다중 선택과 중복 경로 차단
- 버튼 및 드래그 앤드 드롭 목록 재정렬
- 실패/취소 여부와 무관하게 다음 파일로 진행하는 직렬 작업 큐
- Demucs 4 callback의 모델, 시프트, 오디오 offset 기반 실제 진행률
- 작업별 `temp/jobs/<uuid>/` 격리 및 종료 보장 정리
- `.<name>.<job_id>.part` 저장 후 `os.replace()`를 사용하는 원자적 최종 저장
- 기존 출력과 충돌할 때 `_2`, `_3` 접미사 사용
- 스크롤 가능한 작업 실패 및 배치 실패 대화상자
- 단일 인스턴스 잠금과 시작 시 소유 형식의 잔여 작업만 정리

## CPU-only 설치

```bash
cd ~/AR2MR_Converter
bash scripts/setup_cpu_venv.sh
```

실행 중 Demucs API에는 `device="cpu"`를 명시하며 자식 환경의 `CUDA_VISIBLE_DEVICES`도 비웁니다. CUDA/NVIDIA 패키지를 추가하지 않습니다.

## 실행

```bash
cd ~/AR2MR_Converter
source venv/bin/activate
python3 main.py
```

또는:

```bash
bash scripts/run.sh
```

결과는 `~/Downloads/AR2MR_Output`에 저장됩니다.

## 테스트

```bash
cd ~/AR2MR_Converter
QT_QPA_PLATFORM=offscreen venv/bin/python -m unittest discover -s tests -v
```

실제 음원 E2E 검증은 테스트용 음원을 작업 목록에 넣어 수행합니다. 변환 중 프로세스 수는 별도 터미널에서 다음과 같이 확인할 수 있습니다.

```bash
pgrep -af demucs
```
