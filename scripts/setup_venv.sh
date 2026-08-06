#!/usr/bin/env bash
set -euo pipefail

# v1은 CPU-only 제품이다. 일반 설치 경로도 CUDA 패키지를 끌어오지 않도록
# 검증된 CPU 설치 스크립트 하나로 통일한다.
exec bash "$(dirname "$0")/setup_cpu_venv.sh"
