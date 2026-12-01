"""로봇팔 포트를 '안전하게' 고르는 곳.

자동차 Pi 한 대에 자동차 확장보드와 로봇팔 보드가 같이 꽂힌다.
두 보드가 같은 종류의 USB 칩(1a86)을 써서, 포트를 '자동으로' 고르면
팔 명령이 자동차 보드로 가는 사고가 날 수 있다.
그래서 여기서는 자동으로 고르지 않고, 정해 둔 이름만 쓴다.

    from arm_port import arm_port
    bot = Robot(arm_port())
"""

import glob
import os
import sys

# 이 로봇팔 서보 보드의 일련번호 (scripts/01_find_usb.py 로 확인). 팔을 바꾸면 여기만 고치기
ARM_SERIAL = os.environ.get("MOBILE_ARM_SERIAL", "5AAF218605")


def _default_port() -> str | None:
    """리눅스(Pi): ① udev 고정 이름 /dev/so_arm ② 일련번호로 만든 고정 이름 (sudo 없이 자동 생성됨)
    ttyACM0 · ttyACM1 같은 번호는 꽂는 순서 · 전기 잡음으로 다시 연결될 때 바뀌므로 쓰지 않는다.
    윈도우: 직접 정한 COM 번호를 쓴다 (None)."""
    if not sys.platform.startswith("linux"):
        return None
    if os.path.exists("/dev/so_arm"):
        return "/dev/so_arm"
    found = glob.glob(f"/dev/serial/by-id/*_{ARM_SERIAL}-if*")  # 일련번호가 정확히 같은 보드만
    return found[0] if len(found) == 1 else "/dev/so_arm"  # 못 찾으면 아래에서 '없음' 안내


DEFAULT_PORT = _default_port()

# 절대로 팔 포트로 쓰면 안 되는 자동차 장치 이름 (pi_backup 의 udev 규칙에서 확인)
CAR_DEVICES = ["/dev/rrc", "/dev/ldlidar"]  # rrc = 자동차 확장보드, ldlidar = 라이다


def _same_device(a: str, b: str) -> bool:
    """두 이름이 실제로 같은 장치를 가리키는지 (/dev/so_arm → /dev/ttyACM1 처럼 따라가서 비교)"""
    try:
        return os.path.realpath(a) == os.path.realpath(b) and os.path.exists(b)
    except OSError:
        return False


def arm_port(port: str | None = None) -> str:
    """팔 포트 이름을 돌려준다. 위험하면 멈추고 이유를 알려 준다."""
    port = (
        port or os.environ.get("MOBILE_ARM_PORT") or DEFAULT_PORT
    )  # 순서: 직접 적은 값 → 환경변수 → 기본값
    if port is None:
        sys.exit(
            "팔 포트를 정해 주세요.\n"
            "  방법 1) 명령 끝에 포트를 붙이기 (스크립트마다 자리가 다름, 파일 맨 위 설명 참고)\n"
            '  방법 2) PowerShell 에서 한 번:  $env:MOBILE_ARM_PORT = "COM5"   (창을 닫기 전까지 유지)\n'
            "  가상 팔로 시험: fake"
        )
    if port.lower() == "fake":
        return port  # 가상 팔: 실제 장치를 안 건드림
    for car in CAR_DEVICES:
        if _same_device(port, car):  # 팔 포트가 자동차 장치와 같은 것이면
            sys.exit(f"위험: {port} 은(는) 자동차 장치({car})입니다. 팔 포트가 아닙니다. 멈춥니다.")
    if not port.upper().startswith("COM") and not os.path.exists(port):
        seen = sorted(glob.glob("/dev/serial/by-id/*")) or ["(없음)"]
        sys.exit(
            f"{port} 이(가) 없습니다. 팔 USB · 12V 전원을 확인하세요.\n"
            f"  지금 보이는 보드: {', '.join(os.path.basename(s) for s in seen)}\n"
            f"  찾는 일련번호: {ARM_SERIAL}  (다르면 MOBILE_ARM_SERIAL 로 지정)\n"
            f"  포트를 안 적으면 일련번호로 자동으로 찾습니다"
        )
    return port
