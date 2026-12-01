"""설치 점검 — 아무것도 움직이지 않는다. 옮긴 뒤 · 설치 뒤에 먼저 실행.

python scripts/00_check_setup.py
"""

import importlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402

ok = True


def check(name, good, hint=""):
    global ok
    ok &= bool(good)
    print(f"  [{'OK' if good else '!!'}] {name}" + ("" if good else f"  → {hint}"))


print(f"폴더: {config.ROOT}\n컴퓨터: {'라즈베리파이(리눅스)' if config.IS_PI else sys.platform}")
check(f"파이썬 {sys.version.split()[0]}", sys.version_info >= (3, 10), "3.10 이상 필요")
from vision.detector import hailo_ready  # noqa: E402

for mod in ["serial", "cv2", "numpy"]:
    try:
        importlib.import_module(mod)
        check(f"라이브러리 {mod}", True)
    except ImportError:
        check(f"라이브러리 {mod}", False, "pip install -r requirements(-pi / -hailo).txt")
hailo_ok, hailo_why = hailo_ready()
print(f"  [..] 인식기 설정 DETECTOR={config.DETECTOR}  |  Hailo: {hailo_why}")
if config.DETECTOR == "hailo" or (config.DETECTOR == "auto" and hailo_ok):
    check("Hailo-8 사용 가능", hailo_ok, hailo_why)
else:  # CPU(YOLO) 로 돌 때만 ultralytics · .pt 가 필요
    try:
        importlib.import_module("ultralytics")
        check("라이브러리 ultralytics", True)
    except ImportError:
        check("라이브러리 ultralytics", False, "pip install -r requirements(-pi).txt")
    check(
        "AI 모델 " + Path(config.MODEL).name,
        Path(config.MODEL).exists(),
        "models/ 폴더에 모델 파일 넣기",
    )
cal = config.DATA_DIR / "calibration.json"
check(
    "관절 범위 data/calibration.json",
    cal.exists() and json.loads(cal.read_text(encoding="utf-8")).get("joints"),
    "팔 보정 파일 복사",
)
poses = config.DATA_DIR / "poses.json"
print(
    f"  [..] 실물 자세 data/poses.json: {'있음' if poses.exists() else '없음 (04_teach_poses.py 로 저장)'}"
)
if config.IS_PI:
    from arm_port import ARM_SERIAL, DEFAULT_PORT

    check(
        f"팔 포트 {DEFAULT_PORT}",
        DEFAULT_PORT and Path(DEFAULT_PORT).exists(),
        f"팔 USB · 12V 확인 (일련번호 {ARM_SERIAL})",
    )
try:
    from vision.camera import open_capture

    cap = open_capture(config.CAMERA, config.CAMERA_SIZE)
    good, _ = cap.read()
    cap.release()
    check(f"카메라 {config.CAMERA}", good, "카메라 번호 확인 (MOBILE_ARM_CAMERA)")
except Exception as e:
    check(f"카메라 {config.CAMERA}", False, str(e))
print("\n모두 정상" if ok else "\n!! 표시를 먼저 해결하세요")
sys.exit(0 if ok else 1)
