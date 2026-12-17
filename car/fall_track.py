"""쓰러짐 확정 뒤 팔 든 채 사람 따라 보기 (#46).

확정되면 팔을 접지 않는다: 보호자 실시간 영상·출동 영상이 손목 카메라라서 사람이 계속 보여야 한다
(2026-12-15 사용자 결정). 사람이 멈춤이나 다른 명령을 줄 때까지 든 채로 두고, 그동안 손목 카메라로
사람을 화면 가운데에 둔다. 차 바퀴는 쓰지 않고 팔 받침(좌우)과 손목(위아래)만 조금씩 돌린다.
보호자가 조이스틱으로 조종하면 따라 보기를 끝내고 그 낙상 동안 다시 켜지 않는다
(2026-12-15 팀 합의).

한 번에: 최근 사진들의 사람 상자 가운데를 평균 내 화면 가운데에서 몇 도 떨어졌는지 보고,
4° 안이면 그대로, 넘으면 그쪽으로 한 번에 5°까지 돌린다. 받침은 ±60°, 손목은 확정 때 자세에서
위 35°·아래 20°까지만 (2026-12-15 실물: 위 20°에 자주 걸려 사람이 화면 위로 빠짐).

이 모듈은 계산만 한다. 팔에 명령을 보내는 일은 실행하는 쪽이 한다.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

DEFAULT_HFOV_DEG = 66.0
DEFAULT_DEADBAND_DEG = 4.0
DEFAULT_STEP_MAX_DEG = 5.0
DEFAULT_PAN_LIMIT_DEG = 60.0
DEFAULT_TILT_UP_LIMIT_DEG = 35.0
DEFAULT_TILT_DOWN_LIMIT_DEG = 20.0
DEFAULT_LOOK_S = 0.6
"""한 번 정할 때 모으는 사진 시간."""
DEFAULT_SETTLE_S = 1.0
"""팔을 돌린 뒤 흔들림이 멎기를 기다리는 시간."""
DEFAULT_MIN_FRAMES = 2


@dataclass(frozen=True)
class TrackConfig:
    hfov_deg: float = DEFAULT_HFOV_DEG
    deadband_deg: float = DEFAULT_DEADBAND_DEG
    step_max_deg: float = DEFAULT_STEP_MAX_DEG
    pan_limit_deg: float = DEFAULT_PAN_LIMIT_DEG
    tilt_up_limit_deg: float = DEFAULT_TILT_UP_LIMIT_DEG
    tilt_down_limit_deg: float = DEFAULT_TILT_DOWN_LIMIT_DEG
    look_s: float = DEFAULT_LOOK_S
    settle_s: float = DEFAULT_SETTLE_S
    min_frames: int = DEFAULT_MIN_FRAMES

    def __post_init__(self) -> None:
        if not 0 < self.hfov_deg < 180:
            raise ValueError("hfov_deg must be in (0, 180)")
        values = (
            self.deadband_deg,
            self.pan_limit_deg,
            self.tilt_up_limit_deg,
            self.tilt_down_limit_deg,
        )
        if any(v < 0 for v in values) or self.step_max_deg <= 0:
            raise ValueError("limits must not be negative and step_max_deg must be positive")
        if self.look_s <= 0 or self.settle_s < 0 or self.min_frames < 1:
            raise ValueError("look_s must be positive, settle_s >= 0, min_frames >= 1")


@dataclass(frozen=True)
class TrackStep:
    left_deg: float
    """사람이 화면 가운데에서 왼쪽으로 떨어진 각도."""
    up_deg: float
    """사람이 화면 가운데에서 위로 떨어진 각도."""
    pan_deg: float | None
    """보낼 받침 각도 (절대값, 왼쪽 +). 그대로면 None."""
    tilt_delta_deg: float | None
    """보낼 손목 숙임 변화 (위 +). 그대로면 None."""


def off_center_deg(pixel: float, size: float, hfov_deg: float, width: float) -> float:
    """화면 가운데에서 떨어진 각도 (+ = 0쪽 = 왼쪽·위). 가로 시야로 초점 거리를 정한다."""
    focal = (width / 2) / math.tan(math.radians(hfov_deg) / 2)
    return math.degrees(math.atan2(size / 2 - pixel, focal))


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _step(offset: float, cfg: TrackConfig) -> float:
    if abs(offset) <= cfg.deadband_deg:
        return 0.0
    return _clamp(offset, -cfg.step_max_deg, cfg.step_max_deg)


def track_step(
    centers: Sequence[tuple[float, float]],
    image_size: tuple[int, int],
    pan_deg: float,
    tilt_offset_deg: float,
    cfg: TrackConfig | None = None,
) -> TrackStep | None:
    """최근 사람 상자 가운데들 → 이번에 돌릴 만큼. 사진이 모자라면(사람 안 보임) None.

    pan_deg는 지금 받침 각도, tilt_offset_deg는 확정 때 자세에서 손목을 지금까지 돌린 양(위 +).
    """
    cfg = cfg or TrackConfig()
    if len(centers) < cfg.min_frames:
        return None
    width, height = image_size
    cx = sum(c[0] for c in centers) / len(centers)
    cy = sum(c[1] for c in centers) / len(centers)
    left = off_center_deg(cx, width, cfg.hfov_deg, width)
    up = off_center_deg(cy, height, cfg.hfov_deg, width)
    new_pan = _clamp(pan_deg + _step(left, cfg), -cfg.pan_limit_deg, cfg.pan_limit_deg)
    new_tilt = _clamp(
        tilt_offset_deg + _step(up, cfg), -cfg.tilt_down_limit_deg, cfg.tilt_up_limit_deg
    )
    pan = round(new_pan, 1) if abs(new_pan - pan_deg) > 1e-6 else None
    tilt = round(new_tilt - tilt_offset_deg, 1) if abs(new_tilt - tilt_offset_deg) > 1e-6 else None
    return TrackStep(left, up, pan, tilt)


# 확정 뒤 팔을 든 채(꼭대기 약 48cm) 보호자가 조종하면 넘어지지 않게 느리게만
# (낙상 다가가기 최대 0.20, 팔 든 채 옆걸음 0.10과 맞춤).
# 보호자 조종 규칙의 vx ±0.3·vy ±0.15·wz ±1.0보다 작다.
ARM_UP_DRIVE_MAX_VX = 0.15
ARM_UP_DRIVE_MAX_VY = 0.10
ARM_UP_DRIVE_MAX_WZ = 0.5


def cap_arm_up_drive(args: dict) -> dict:
    """drive 명령 값(vx·vy·wz)을 팔 든 채 상한으로 자른다. 숫자가 아닌 값은 그대로 둔다."""
    limits = {"vx": ARM_UP_DRIVE_MAX_VX, "vy": ARM_UP_DRIVE_MAX_VY, "wz": ARM_UP_DRIVE_MAX_WZ}
    capped = dict(args)
    for key, limit in limits.items():
        value = args.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            capped[key] = _clamp(float(value), -limit, limit)
    return capped
