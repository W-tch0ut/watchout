"""카메라 쓰러짐 판단 (#46): 사람 상자·관절로 "누워서 안 움직이는가"를 본다.

이중 확인의 두 번째 단계다. 워치가 이미 충격(낙상 의심)을 잡은 다음이라, 카메라는
"사람이 누워 있고, 그 상태가 이어지는가"만 확인한다. 병명이나 원인은 판단하지 않는다.

입력은 카메라와 상관없다. 팔 손목 카메라(높은 곳, 소파 위 사람)든 차 카메라(바닥 높이)든
자세 모델(YOLOv8-pose)이 낸 사람 하나의 상자와 관절 17개를 PoseObservation으로 넣는다.
모델·카메라에는 접근하지 않아서 가짜 좌표로 테스트할 수 있다. 사진은 받지 않는다.

누웠나 (한 장)
1. 어깨·엉덩이가 보이면 몸 기울기(어깨 가운데 → 엉덩이 가운데 선이 세로에서 몇 도)로 본다.
   60° 이상 누움, 30° 이하 서 있음/앉음, 그 사이는 모름.
2. 안 보이면 사람 상자 모양으로 본다. 가로/세로 2.0 이상 누움, 0.8 이하 서 있음, 그 사이는 모름.
   화면 위·아래 끝에 걸린 얇은 상자(보이는 높이 80px 미만)는 몸 일부라 모양을 믿지 않고
   모름으로 본다
   (image_height_px를 줄 때만. 2026-12-15 손목 카메라: 빈 곳 화면 맨 위 높이 44px 조각을 7초 동안
   사람으로 봄. 상자 모양만으로는 누움 4.0).

2026-12-02 손목 카메라 실물 시험(소파, high_wide): 앉으면 점수 0.93, 기울기 0~26°, 상자 1.1~1.3.
하늘 보고 누우면 점수 0.36~0.64(0.5 아래가 많음), 상자 3.6~7.2, 잡히면 기울기 65~83°.
옆으로 누우면 점수 0.48~0.86, 기울기 80~90°. 누운 동안에도 한 장씩 "서 있음"(상자 0.6)이 섞였다.

쓰러짐 확정 (여러 장)
- 누움이 3초 이어지면 쓰러짐. "모름"이나 사람을 잠깐 놓친 것(1초 안)은 이어진 것으로 본다.
- 서 있음/앉음이 1초 이어지거나 사람이 1초 넘게 안 보이면 처음부터 다시 센다
  (누운 동안 한 장씩 섞이는 "서 있음"에 초기화되지 않게).
- 움직임: 최근 2초 동안 상자 가운데가 상자 크기의 15% 넘게 움직였으면 움직이는 중.
  폰에 보내는 fall/result의 moving에 쓴다.

화면 좌표 기준이라 카메라 화면이 수평이어야 한다 (팔 서비스 high·high_wide는 수평을 맞춰 둠).
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from enum import Enum

import numpy as np

# 자세 모델(COCO 17점) 관절 번호
SHOULDERS = (5, 6)
HIPS = (11, 12)
KEYPOINT_COUNT = 17

# 누운 사람은 확신도가 낮게 나온다 (2026-12-01 차 카메라 0.56~0.61, 12-02 손목 카메라 0.36~0.64).
# 그래서 사람 다가가기(0.5)보다 낮게 둔다. 워치 충격 다음에만 보니 오알림 걱정이 적다.
DEFAULT_MIN_SCORE = 0.3
DEFAULT_MIN_KEYPOINT = 0.5
# 2026-12-01 실물: 소파에 누우면 89°, 앉으면 16~31°, 반쯤 기대면 70°.
DEFAULT_LYING_TILT_DEG = 60.0
DEFAULT_UPRIGHT_TILT_DEG = 30.0
# 어깨-엉덩이 선이 이보다 짧으면(픽셀) 기울기를 믿지 않는다 (너무 작거나 겹쳐 보임).
DEFAULT_MIN_TORSO_PX = 15.0
# 상자 가로/세로. 2026-12-02 손목 카메라: 앉으면 0.6~1.3, 하늘 보고 누우면 3.6~7.2.
DEFAULT_LYING_ASPECT = 2.0
DEFAULT_UPRIGHT_ASPECT = 0.8
DEFAULT_CONFIRM_S = 3.0
# 판단이 "모름"이거나 사람을 잠깐 놓쳐도 이 시간까지는 누움이 이어진 것으로 본다.
DEFAULT_GAP_S = 1.0
# "서 있음"이 이만큼 이어져야 누움을 처음부터 다시 센다.
DEFAULT_UPRIGHT_HOLD_S = 1.0
DEFAULT_MOVE_WINDOW_S = 2.0
# 화면 끝에 닿았다고 보는 거리(px)와, 끝에 닿은 상자의 모양을 믿는 최소 높이(px).
DEFAULT_EDGE_PX = 4.0
DEFAULT_EDGE_MIN_HEIGHT_PX = 80.0
DEFAULT_MOVE_RATIO = 0.15


class Posture(Enum):
    UPRIGHT = "upright"
    """서 있거나 앉아 있음."""
    LYING = "lying"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class PoseObservation:
    """자세 모델이 찾은 사람 한 명 (화면 픽셀 좌표)."""

    score: float
    box: tuple[float, float, float, float]
    """x0, y0, x1, y1"""
    keypoints: np.ndarray | None
    """(17, 3): x, y, 확신도. 관절을 못 받았으면 None."""
    stamp: float

    @property
    def width(self) -> float:
        return self.box[2] - self.box[0]

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]

    @property
    def center(self) -> tuple[float, float]:
        return (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2


@dataclass(frozen=True)
class FallJudgeConfig:
    min_score: float = DEFAULT_MIN_SCORE
    min_keypoint: float = DEFAULT_MIN_KEYPOINT
    lying_tilt_deg: float = DEFAULT_LYING_TILT_DEG
    upright_tilt_deg: float = DEFAULT_UPRIGHT_TILT_DEG
    min_torso_px: float = DEFAULT_MIN_TORSO_PX
    lying_aspect: float = DEFAULT_LYING_ASPECT
    upright_aspect: float = DEFAULT_UPRIGHT_ASPECT
    confirm_s: float = DEFAULT_CONFIRM_S
    gap_s: float = DEFAULT_GAP_S
    upright_hold_s: float = DEFAULT_UPRIGHT_HOLD_S
    move_window_s: float = DEFAULT_MOVE_WINDOW_S
    move_ratio: float = DEFAULT_MOVE_RATIO
    image_height_px: float | None = None
    """사진 높이. 주면 화면 위·아래 끝에 걸린 얇은 상자를 상자 모양으로 판단하지 않는다."""
    edge_px: float = DEFAULT_EDGE_PX
    edge_min_height_px: float = DEFAULT_EDGE_MIN_HEIGHT_PX

    def __post_init__(self) -> None:
        if not 0 <= self.upright_tilt_deg < self.lying_tilt_deg <= 90:
            raise ValueError("need 0 <= upright_tilt_deg < lying_tilt_deg <= 90")
        if not 0 < self.upright_aspect < self.lying_aspect:
            raise ValueError("need 0 < upright_aspect < lying_aspect")
        if not 0 <= self.min_score <= 1 or not 0 <= self.min_keypoint <= 1:
            raise ValueError("scores must be in [0, 1]")
        positives = (
            self.min_torso_px,
            self.confirm_s,
            self.gap_s,
            self.upright_hold_s,
            self.move_window_s,
        )
        if any(v <= 0 for v in positives) or self.move_ratio <= 0:
            raise ValueError("lengths, times and ratios must be positive")
        if self.image_height_px is not None and self.image_height_px <= 0:
            raise ValueError("image_height_px must be positive")
        if self.edge_px < 0 or self.edge_min_height_px < 0:
            raise ValueError("edge sizes must not be negative")


@dataclass(frozen=True)
class PostureReading:
    posture: Posture
    method: str
    """tilt(몸 기울기) · box(상자 모양) · edge(화면 끝 조각이라 모양을 안 믿음) · none"""
    value: float | None
    """기울기(도) 또는 가로/세로."""


def torso_tilt_deg(keypoints: np.ndarray, min_keypoint: float, min_torso_px: float) -> float | None:
    """어깨 가운데 → 엉덩이 가운데 선이 화면 세로에서 기운 각도 (0 = 서 있음, 90 = 누움).

    어깨·엉덩이가 한쪽씩이라도 보여야 잰다. 못 재면 None.
    """
    kp = np.asarray(keypoints, dtype=float)
    if kp.shape != (KEYPOINT_COUNT, 3):
        raise ValueError(f"keypoints must be ({KEYPOINT_COUNT}, 3), got {kp.shape}")

    def middle(ids: tuple[int, int]) -> np.ndarray | None:
        seen = [kp[i, :2] for i in ids if kp[i, 2] >= min_keypoint]
        return np.mean(seen, axis=0) if seen else None

    shoulder, hip = middle(SHOULDERS), middle(HIPS)
    if shoulder is None or hip is None:
        return None
    dx, dy = abs(hip[0] - shoulder[0]), abs(hip[1] - shoulder[1])
    if math.hypot(dx, dy) < min_torso_px:
        return None
    return math.degrees(math.atan2(dx, dy))


def clipped_sliver(obs: PoseObservation, config: FallJudgeConfig) -> bool:
    """화면 위·아래 끝에 걸린 얇은 상자인가 (사진 높이를 모르면 False)."""
    if config.image_height_px is None:
        return False
    x0, y0, x1, y1 = obs.box
    touches = y0 <= config.edge_px or y1 >= config.image_height_px - config.edge_px
    return touches and obs.height < config.edge_min_height_px


def read_posture(obs: PoseObservation, config: FallJudgeConfig) -> PostureReading:
    """사진 한 장에서 누웠나. 몸 기울기를 먼저 보고, 못 재면 상자 모양으로 본다."""
    if obs.keypoints is not None:
        tilt = torso_tilt_deg(obs.keypoints, config.min_keypoint, config.min_torso_px)
        if tilt is not None:
            if tilt >= config.lying_tilt_deg:
                return PostureReading(Posture.LYING, "tilt", tilt)
            if tilt <= config.upright_tilt_deg:
                return PostureReading(Posture.UPRIGHT, "tilt", tilt)
            return PostureReading(Posture.UNKNOWN, "tilt", tilt)
    if obs.height <= 0:
        return PostureReading(Posture.UNKNOWN, "none", None)
    aspect = obs.width / obs.height
    if aspect >= config.lying_aspect:
        if clipped_sliver(obs, config):
            return PostureReading(Posture.UNKNOWN, "edge", aspect)
        return PostureReading(Posture.LYING, "box", aspect)
    if aspect <= config.upright_aspect:
        return PostureReading(Posture.UPRIGHT, "box", aspect)
    return PostureReading(Posture.UNKNOWN, "box", aspect)


@dataclass(frozen=True)
class FallVerdict:
    fallen: bool
    """누운 상태가 confirm_s 넘게 이어짐."""
    lying_s: float
    """지금까지 누움이 이어진 시간 (누움이 아니면 0)."""
    moving: bool | None
    """최근 움직임. 사람이 안 보이거나 자료가 모자라면 None."""
    reading: PostureReading | None
    """이번 사진의 판단 (사람이 없으면 None)."""


class FallJudge:
    """여러 장을 이어 보며 쓰러짐을 확정한다. update()를 사진마다 부른다. 스레드 안전하지 않다."""

    def __init__(self, config: FallJudgeConfig | None = None) -> None:
        self._cfg = config or FallJudgeConfig()
        self._lying_since: float | None = None
        self._last_lying_or_gap: float | None = None
        self._last_seen: float | None = None
        self._upright_since: float | None = None
        self._track: deque[tuple[float, float, float, float]] = deque()  # (시각, 가운데 x, y, 크기)

    def reset(self) -> None:
        self._lying_since = self._last_lying_or_gap = self._last_seen = None
        self._upright_since = None
        self._track.clear()

    def update(self, obs: PoseObservation | None, now: float) -> FallVerdict:
        cfg = self._cfg
        if obs is None or obs.score < cfg.min_score:
            if self._last_seen is None or now - self._last_seen > cfg.gap_s:
                self.reset()
            return self._verdict(None, now, moving=None)

        self._last_seen = now
        self._remember(obs, now)
        reading = read_posture(obs, cfg)
        if reading.posture is not Posture.UPRIGHT:
            self._upright_since = None
        if reading.posture is Posture.LYING:
            if self._lying_since is None:
                self._lying_since = now
            self._last_lying_or_gap = now
        elif reading.posture is Posture.UPRIGHT:
            if self._upright_since is None:
                self._upright_since = now
            if now - self._upright_since >= cfg.upright_hold_s:
                self._lying_since = self._last_lying_or_gap = None
        elif self._lying_since is not None and now - self._last_lying_or_gap > cfg.gap_s:
            self._lying_since = self._last_lying_or_gap = None  # "모름"이 너무 길다
        return self._verdict(reading, now, moving=self._moving(now))

    def _verdict(
        self, reading: PostureReading | None, now: float, moving: bool | None
    ) -> FallVerdict:
        lying_s = 0.0 if self._lying_since is None else now - self._lying_since
        return FallVerdict(lying_s >= self._cfg.confirm_s, lying_s, moving, reading)

    def _remember(self, obs: PoseObservation, now: float) -> None:
        cx, cy = obs.center
        size = math.hypot(obs.width, obs.height)
        self._track.append((now, cx, cy, size))
        while self._track and now - self._track[0][0] > self._cfg.move_window_s:
            self._track.popleft()

    def _moving(self, now: float) -> bool | None:
        """최근 move_window_s 동안 상자 가운데가 상자 크기의 move_ratio 넘게 움직였나."""
        if len(self._track) < 2 or now - self._track[0][0] < self._cfg.move_window_s / 2:
            return None  # 아직 비교할 만큼 못 봤다
        _, x0, y0, size0 = self._track[0]
        size = max(size0, max(s for *_, s in self._track), 1e-9)
        far = max(math.hypot(x - x0, y - y0) for _, x, y, _ in self._track)
        return far / size > self._cfg.move_ratio
