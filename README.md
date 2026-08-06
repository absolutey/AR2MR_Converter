# AR2MR Converter 1.0.0

PyQt5와 HTDemucs로 AR 음원을 MR로 변환하는 CPU-only 데스크톱 앱입니다. 작업 목록 순서대로 한 파일씩 직렬 처리하며 GPU, SCNet, RoFormer, 외부 서버를 사용하지 않습니다.

파일 선택창 또는 운영체제 파일 탐색기에서 드래그앤드롭으로 MP3, WAV, FLAC, M4A 파일을 추가할 수 있습니다. 폴더 재귀 탐색은 지원하지 않습니다. 원본 파일은 읽기만 하며 수정하거나 덮어쓰지 않습니다.

## 출력과 품질

최종 결과는 44.1 kHz 스테레오 MP3 320 kbps이며 `~/Downloads/AR2MR_Output`에 `<원본명>_MR.mp3`로 저장됩니다. “vocals 파일도 함께 저장”을 선택하면 `<원본명>_VOCALS.mp3`도 함께 게시됩니다. 기존 파일은 덮어쓰지 않고 `_2`, `_3`처럼 번호를 붙입니다. MR/VOCALS 두 출력은 모두 검증된 경우에만 함께 게시됩니다.

| 품질 모드 | HTDemucs 모델 | shifts |
|---|---|---:|
| 빠름 | `htdemucs` | 0 |
| 기본 | `htdemucs` | 1 |
| 고품질 | `htdemucs_ft` | 5 |

- **빠름:** 빠른 확인용이며 잔류 음성과 분리 아티팩트가 더 많을 수 있습니다.
- **기본 · 권장:** 처리시간과 분리 품질의 균형을 위한 기본 선택값입니다.
- **고품질:** 더 많은 반복 추론을 수행하지만 모든 음원에서 기본 모드보다 좋은 결과를 보장하지 않으며 CPU 처리시간이 크게 증가합니다.

## 설치와 실행

시스템에 Python 3, `ffmpeg`, `ffprobe`가 필요합니다. 설치 스크립트는 기존 `venv`를 `--clear`로 재구성하고 torch 2.11.0 CPU, torchaudio 2.11.0 CPU, demucs 4.1.0, PyQt5 5.15.11, numpy 2.2.6을 설치·검증합니다. ROS가 source된 셸에서도 `PYTHONPATH`와 사용자 site-packages를 격리해 제품 가상환경에 ROS 패키지가 섞이지 않도록 합니다.

```bash
cd ~/AR2MR_Converter
bash scripts/setup_cpu_venv.sh
bash scripts/run.sh
```

## 진행, 취소와 복구

화면의 “전체 작업 완료도”는 관측 가능한 단계의 가중 진행률이며 시간 기반 ETA가 아닙니다. 체크리스트는 입력 검사, 음원 분석, 모델 확인·로드, 오디오 준비, 보컬 추정, MR 재구성, WAV 기록, MP3 인코딩, 출력 검증, 최종 저장, 임시 정리를 표시합니다.

취소 시 Demucs와 FFmpeg의 프로세스 그룹에 SIGTERM을 보내고 최대 5초 후에도 남아 있으면 SIGKILL한 뒤 회수합니다. 실패나 취소 후에도 다음 대기 파일은 진행합니다. 앱 시작 시 단일 인스턴스 잠금을 얻은 뒤 이전 UUID 작업 폴더와 앱 소유 형식의 WAV/MP3 part만 정리합니다. 일반 오디오와 임의 파일은 건드리지 않습니다. 최종 MP3 게시 뒤 임시 정리만 실패하면 출력은 유지되고 `COMPLETED_WITH_WARNING`으로 기록됩니다. 영구 로그는 `logs/jobs/<job-id>.log`에 남습니다.

## 알려진 한계

- CPU 추론만 지원하므로 긴 음원과 고품질 모드는 오래 걸리고 메모리를 많이 사용할 수 있습니다.
- 지원 입력은 MP3, WAV, FLAC, M4A이며 FFmpeg가 디코딩할 수 있어야 합니다.
- 보컬 분리 품질은 원본 믹스와 HTDemucs 모델 특성에 좌우됩니다.
- 보컬이 완전히 제거되지 않을 수 있으며 리버브, 입소리, 속삭임, 합창 또는 보코더 성분이 남을 수 있습니다.
- 기타나 신시사이저 일부가 보컬로 분류되어 배경음이 손상될 수 있습니다.
- 무반주 노래는 보컬 제거 후 유효한 MR이 거의 남지 않을 수 있습니다.
- 배경음 위 설명·대화 음성은 일반적인 음악 보컬보다 분리 성능이 낮을 수 있습니다.
- 단일 혼합 음원에서 배경음의 원형 보존과 완전한 음성 제거를 동시에 보장하지 않습니다.
- 입력 원본은 변경하지 않고 중간 WAV도 재압축하지 않지만, 손실 압축된 입력을 복원할 수 없으며 최종 결과는 MP3 320 kbps로 인코딩됩니다.
- 중단된 작업을 이어서 추론하지 않고 잔여 임시 데이터를 정리한 뒤 새로 시작합니다.

## 버전 범위

v1.0.0은 HTDemucs CPU-only 기준선입니다. 다중 파일 직렬 처리, MR/VOCALS MP3 저장, 진행률, 취소, 오류 처리와 복구 안정성에 범위를 한정합니다.

입력 유형별 모델 선택, Mel-RoFormer, dialogue/music 전용 모델, 무반주 감지, 잔류 음성 검출과 균형/강한 제거 모드는 v2 검토 범위이며 v1에는 포함하지 않습니다.

## 테스트

```bash
cd ~/AR2MR_Converter
QT_QPA_PLATFORM=offscreen venv/bin/python -m unittest discover -s tests -v
venv/bin/python -m compileall -q core gui worker main.py
git diff --check
```

실제 음원 E2E는 테스트 음원을 GUI 목록에 넣어 수행합니다. 별도 터미널에서 `pgrep -af 'demucs|demucs_api_runner|ffmpeg'`로 취소 후 자식 프로세스 잔류 여부를 확인할 수 있습니다. 수동으로 `source venv/bin/activate`한 ROS 셸보다는 환경 격리를 적용하는 `bash scripts/run.sh` 실행을 권장합니다.

## 라이선스

이 프로젝트는 [Apache License 2.0](LICENSE)으로 배포됩니다.
