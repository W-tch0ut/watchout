#!/usr/bin/env bash
# 라즈베리파이에 mobile_arm 설치 (압축 푼 폴더 안에서 실행)
#
#   tar xzf mobile_arm_*.tar.gz && cd mobile_arm
#   bash install_pi.sh
#
# 하는 일: ① 가상환경(.venv) 만들기 ② 라이브러리 설치 ③ 시리얼 포트 권한(dialout) 확인
#          ④ 팔 고정 이름(/dev/so_arm) 규칙 안내 ⑤ 설치 점검
# sudo(관리자 권한)가 필요한 일은 물어본 뒤에만 한다.
set -euo pipefail                      # 중간에 오류가 나면 바로 멈춤
cd "$(dirname "$0")"                   # 이 스크립트가 있는 폴더로 이동

echo "① 가상환경 만들기 (.venv)"
python3 -m venv .venv                  # 이 폴더 전용 설치 공간 (시스템 파이썬을 건드리지 않음)
. .venv/bin/activate

echo "② 라이브러리 설치 (몇 분 걸림)"
pip install --upgrade pip
# Pi 에는 NVIDIA 그래픽카드가 없다 → PyTorch 공식 'CPU 전용' 저장소에서 받기
# (그냥 받으면 쓰지도 않는 NVIDIA 부품을 몇 GB 받음)
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-pi.txt

echo "③ 시리얼 포트 권한"
if id -nG "$USER" | grep -qw dialout; then
  echo "   이미 dialout 그룹입니다"
else
  read -r -p "   $USER 를 dialout 그룹에 넣을까요? (팔 USB 사용에 필요, sudo) [y/N] " a
  if [ "${a:-N}" = "y" ]; then sudo usermod -aG dialout "$USER"; echo "   → 로그아웃 후 다시 로그인해야 적용"; fi
fi

echo "④ 팔 고정 이름 /dev/so_arm"
if [ -e /dev/so_arm ]; then
  echo "   있음: $(readlink -f /dev/so_arm)"
else
  echo "   아직 없음 → python scripts/01_find_usb.py 로 일련번호 확인 후"
  echo "     udev/99-mobile-arm.rules 의 <...> 를 채우고:"
  echo "     sudo cp udev/99-mobile-arm.rules /etc/udev/rules.d/ && sudo udevadm control --reload-rules && sudo udevadm trigger"
fi

echo "⑤ 설치 점검"
python scripts/00_check_setup.py || true

echo
echo "끝. 사용할 때마다:  cd $(pwd) && . .venv/bin/activate"
echo "Pi 에서 AI 를 빠르게: python scripts/09_export_for_pi.py  (한 번)"
