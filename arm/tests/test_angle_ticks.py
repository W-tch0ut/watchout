"""각도 ↔ 서보값 변환이 한 바퀴 = 4096 칸으로 맞는지 (#219).

예전에는 곳곳에서 4095 로 나눠 각도가 조금씩(최대 0.05°) 어긋났다.
"""

import sys
from pathlib import Path

ARM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ARM))

from arm_ik import TICKS_PER_DEG  # noqa: E402
from soarm import deg_to_pos, pos_to_deg  # noqa: E402
from soarm.driver_sdk import POS_CENTER, POS_RANGE  # noqa: E402


def test_one_turn_is_4096_ticks():
    assert POS_RANGE == 4096
    assert TICKS_PER_DEG * 360 == POS_RANGE  # 두 곳이 같은 값


def test_quarter_turn_is_exactly_1024_ticks():
    # 90° = 한 바퀴의 1/4 = 1024 칸 (4095 로 나누면 1023.75 → 1023 이 됐다)
    assert deg_to_pos(90) == POS_CENTER + 1024
    assert deg_to_pos(-90) == POS_CENTER - 1024
    assert pos_to_deg(POS_CENTER + 1024) == 90.0
    assert pos_to_deg(POS_CENTER) == 0.0


def test_round_trip_stays_within_one_tick():
    for deg in (-150, -60, -12.5, 0, 7, 45, 120, 179):
        assert abs(pos_to_deg(deg_to_pos(deg)) - deg) <= 360 / POS_RANGE
