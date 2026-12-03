"""손목 카메라 보정 파일 이름 고르기 (vision.grip_align.calib_file) 시험 — 팔·카메라 없이"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from vision.grip_align import CALIB_FILE, calib_file  # noqa: E402


def test_color_and_any_use_old_file():
    # 색으로 찾는 막대 · '가장 큰 물체' 보정은 예전 이름 그대로 (이미 저장된 보정이 계속 쓰이게)
    assert calib_file("color") == CALIB_FILE
    assert calib_file("any") == CALIB_FILE


def test_our_objects_get_their_own_file():
    # 물체 높이에 따라 보이는 자리가 달라서 물건마다 따로 저장
    assert calib_file("remote") == config.DATA_DIR / "grip_cam_remote.json"
    assert calib_file("cup") != calib_file("remote")
