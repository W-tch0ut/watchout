"""하우스(집)로 돌아가 후면주차하는 주행 판단 (#142).

방법 C "기억 + 마커" + 후면주차:
1. 기억 (HomeTracker): 보낸 속도로 움직인 만큼 위치를 더한다.
   회전은 /imu 자이로가 있으면 그것을 쓴다.
2. 마커: 벽에 붙인 ArUco 마커가 보일 때마다 그 값으로 위치를 고친다 (오차가 쌓이지 않게).
3. 주행 (HomeReturn):
   입구 지점(벽 앞)까지 가서 벽을 본다 → 서서 마커로 다시 잰다 → 마커를 보며 돌기 지점까지 다가간다
   → 자이로로 180° 돈다 → 뒤로 back_m(≤30cm) 들어가 선다. 마커가 안 보이면 제자리에서 돌며 찾는다.
쉬는 동안 차 앞(카메라)은 방을 본다. 나갈 때는 그냥 앞으로 가면 된다.

집 기준 좌표: 주차한 차의 중심 = 원점, 차 앞(방 쪽) = +x, 왼쪽 = +y, 회전 왼쪽 +.
마커는 차 뒤 벽에 있다: (−dock_gap_m, 0), 마커를 정면으로 보는 방향 = π (−x 쪽).

모터·카메라에 접근하지 않는다. 위치(Pose)·마커를 본 시각·장애물 거리를 받아
"앞 속도, 옆 속도, 회전 속도, 이유"만 돌려준다. 그래서 차 없이 테스트한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from car.home_marker import MarkerSighting
from car.motion import MAX_BACKWARD_CM
from car.obstacle_sensor import ObstacleReading
from car.overhead_memory import Pose
from car.sidestep import Side, Sidestep, SidestepConfig

# 주차했을 때 차 중심 → 벽(마커) 거리. 차 뒤 끝이 벽에서 몇 cm 떨어지게 둔다.
DEFAULT_DOCK_GAP_M = 0.20
# 입구 지점: 주차 자리에서 방 쪽으로 이만큼 (벽에서 0.70m).
# 마커가 잘 보이고 앞 장애물 판단과 안 부딪힌다.
DEFAULT_ENTRY_M = 0.50
# 돌기 지점: 주차 자리에서 이만큼 앞. 여기서 180° 돌고 이만큼 뒤로 간다 (뒤 상한 30cm 안).
DEFAULT_BACK_M = 0.30
DEFAULT_DRIVE_MPS = 0.15  # 입구까지 (사람 다가가기 0.2보다 느리게)
DEFAULT_APPROACH_MPS = 0.06  # 마커를 보며 돌기 지점까지
DEFAULT_BACK_MPS = 0.05  # 보지 않고 뒤로 (느릴수록 "시간 × 속도"가 정확)
DEFAULT_SIDE_MPS = 0.05  # 좌우 맞추는 옆걸음 상한 (옆은 카메라가 못 본다)
# 좌우가 남았는데 옆걸음이 이보다 느리면 바퀴가 거의 안 돈다 → 이 속도로는 간다
DEFAULT_MIN_SIDE_MPS = 0.03
DEFAULT_MAX_ANGULAR_RADPS = 0.4
DEFAULT_TURN_GAIN = 1.5
DEFAULT_SIDE_GAIN = 1.0
DEFAULT_TURN_IN_PLACE_RAD = math.radians(15)
# 제자리 회전은 이보다 느리면 바퀴가 거의 안 돈다 (car_driver turn과 같은 값, 2026-12-07 실물).
# 목표를 지나치면 그 자리에서 멈춘다 (되돌아 돌지 않는다)
DEFAULT_MIN_TURN_RADPS = 0.6
# 입구 지점에서 이만큼 안이면 더 돌아다니지 않고, 벽을 본 채 옆걸음·앞뒤로 맞춘다.
# (2026-12-09 실물: 몇 cm를 "입구 쪽으로 돌기 → 가기 → 벽 보기"로 3번 맞추다 좌우로 돌기만 함)
DEFAULT_ENTRY_REACH_M = 0.15
DEFAULT_ALIGNED_RAD = math.radians(4)
# 180° 돌기는 더 정확히 맞춘다 (30cm 뒤로 가면 2°는 옆 1cm)
DEFAULT_TURN_DONE_RAD = math.radians(2)
DEFAULT_POSITION_TOLERANCE_M = 0.05
DEFAULT_LATERAL_TOLERANCE_M = 0.04
DEFAULT_MAX_ALIGN_ROUNDS = 3
DEFAULT_FORWARD_TOLERANCE_M = 0.01
# 주차 자리에서 이만큼 안으로만 움직였으면 아직 집에 있다고 본다. 바퀴 확인처럼 살짝 돌았다 돌아와도
# 몇 도씩 남는데, 조금만 움직여도 집이 아니라고 보면 이리 와가 뒤(벽)까지 둘러봤다 (2026-12-09 실물)
DOCKED_POSITION_TOLERANCE_M = 0.05
DOCKED_HEADING_TOLERANCE_RAD = math.radians(15)  # 바퀴 확인은 10° 남짓 돎
DEFAULT_SETTLE_S = 0.5
# 흔들림이 멎은 뒤 이만큼 서서 마커 값을 모아 평균 낸 위치로 판단한다
# (한 장만 보면 각도가 몇 도씩 흔들려 좌우가 몇 cm씩 틀린다)
DEFAULT_MEASURE_S = 1.0
DEFAULT_FIX_WAIT_S = 1.0  # 멈춘 뒤 이만큼 기다려도 마커가 안 보이면 돌며 찾는다
DEFAULT_FIX_MAX_AGE_S = 0.5
DEFAULT_LOST_TIMEOUT_S = 1.5
DEFAULT_SEARCH_RADPS = 0.4
# 찾기는 "조금 돌고 → 서서 보기"를 되풀이한다. 도는 동안 찍힌 사진은 흐려서 멀리 있는 작은 마커를
# 못 읽는다 (2026-12-04 실제 차: 멀면 못 봄). 서 있는 동안은 또렷하다.
DEFAULT_SEARCH_STEP_RAD = math.radians(30)  # 카메라 화면 폭(약 60°)의 절반씩 → 빈틈 없이 겹침
DEFAULT_SEARCH_LOOK_S = 0.8  # 서서 보는 시간 (카메라 약 5장/초 → 4장쯤)
# 출발 전에 이 안에 본 마커가 없으면, 기억을 믿기 전에 먼저 둘러본다 (손으로 옮겼거나 바퀴가
# 미끄러져 기억이 틀렸을 수 있다). 한 바퀴 돌아도 못 찾을 때만 기억으로 간다.
DEFAULT_FRESH_FIX_S = 3.0
# 둘러봐도 안 보이고 기억도 없으면, 둘러보며 잰 앞 거리 중 가장 넓게 빈 쪽으로 이만큼 가서 다시
# 둘러본다 (4m × 4m 방 구석에서도 방 가운데 쪽으로 나오면 마커가 보인다). 최대 몇 번까지.
DEFAULT_EXPLORE_M = 1.0
DEFAULT_MAX_EXPLORES = 2
DEFAULT_EXPLORE_MIN_OPEN_M = 0.9  # 이만큼도 안 비었으면 가지 않는다 (멈춤 거리 0.40m + 0.5m)
# 앞에서 장애물을 못 찾았고(None) 모름 비율도 낮으면 "이만큼은 비었다"고 본다 (깊이 카메라 범위)
_OPEN_FAR_M = 2.0
_MAX_UNKNOWN_FOR_OPEN = 0.5
DEFAULT_OBSTACLE_MAX_AGE_S = 0.5
DEFAULT_OBSTACLE_STOP_M = 0.40
# 목표 지점 너머 장애물은 무시한다: 도착했을 때 렌즈 앞에 이만큼은 남아야 한다
DEFAULT_MIN_CLEARANCE_M = 0.15
# 하우스 안·바로 앞(주차 자리 ~ 입구, 좌우 이만큼 안)에서 나올 때는 이보다 가까운 앞 장애물을
# 하우스 자체(바닥 틀·옆 아래쪽)로 보고 무시하고 천천히 나온다. 2026-12-09 실물: 주차한 차의
# 거리 카메라가 앞 20~28cm, 좌우 ±10cm, 높이 2~4cm에 늘 점을 봐서 "앞이 막힘"으로 못 나갔다.
DEFAULT_HOUSE_HALF_WIDTH_M = 0.25
DEFAULT_HOUSE_IGNORE_M = 0.30
# 입구로 가는 길이 막히면 옆걸음으로 비켜 간다 (#94 Sidestep 그대로, 2026-12-16 사용자 결정).
# 한 번 집 가는 동안 최대 몇 번 (이리 와 다가가기와 같은 2번)
DEFAULT_MAX_SIDESTEPS = 2
# 비켜 가지도 못하면 입구 지점을 고집하지 않고 그 자리에서 벽(마커)을 보고 서서 잰 뒤
# 마커를 보며 다가가 맞춘다 ("가까이" 맞추기, 2026-12-16 사용자 결정: 조금 틀어져도 됨).
# 이때는 좌우가 이만큼 안이면 앞으로 가면서 좌우를 같이 맞춘다 (멀리서 옆걸음만 오래 하지 않게).
DEFAULT_NEAR_LATERAL_M = 0.15
# 둘러보기(한 번 약 25초) × 최대 4번(처음·넓은 쪽 2번·입구) + 가는 길
DEFAULT_MAX_RUN_S = 180.0
# 마커로 잰 위치를 이 비율만큼 믿는다 (한 장의 흔들림을 줄인다, 0.1초마다)
DEFAULT_FIX_GAIN = 0.4
# 어디인지 모르고 켰을 때(--home-start unknown) 첫 방향은 마커 각도로 정할 수밖에 없다.
# 한 장은 ±8° 틀릴 수 있으니, 서서 이만큼(0.1초마다 → 약 1초) 본 각도를 평균 낸 뒤에야
# "방향을 안다"고 보고 그 뒤로는 자이로만 믿는다.
HEADING_ANCHOR_FIXES = 10
# 마커 방향(각도)을 믿는 비율. 8cm 마커는 각도 답이 둘로 갈라져 한 장마다 ±8°씩 튄다
# (2026-12-04 실제 차: 70cm에서 -169°와 +173°를 오감). 각도가 틀리면 좌우가 수십 cm 틀리므로
# 자이로가 있으면 방향은 자이로만 믿고(0), 마커로는 위치만 고친다. 자이로가 없으면 조금만 믿는다.
DEFAULT_HEADING_GAIN = 0.0
NO_GYRO_HEADING_GAIN = 0.1
# 남은 거리가 이 안이면 속도를 줄이기 시작한다
_SLOW_DOWN_M = 0.5


def wrap_angle(rad: float) -> float:
    """-π ~ π 로 맞춘다."""
    return math.atan2(math.sin(rad), math.cos(rad))


@dataclass(frozen=True)
class HomeConfig:
    entry_m: float = DEFAULT_ENTRY_M
    back_m: float = DEFAULT_BACK_M
    drive_mps: float = DEFAULT_DRIVE_MPS
    approach_mps: float = DEFAULT_APPROACH_MPS
    back_mps: float = DEFAULT_BACK_MPS
    side_mps: float = DEFAULT_SIDE_MPS
    min_side_mps: float = DEFAULT_MIN_SIDE_MPS
    max_angular_radps: float = DEFAULT_MAX_ANGULAR_RADPS
    turn_gain: float = DEFAULT_TURN_GAIN
    side_gain: float = DEFAULT_SIDE_GAIN
    turn_in_place_rad: float = DEFAULT_TURN_IN_PLACE_RAD
    min_turn_radps: float = DEFAULT_MIN_TURN_RADPS
    entry_reach_m: float = DEFAULT_ENTRY_REACH_M
    aligned_rad: float = DEFAULT_ALIGNED_RAD
    turn_done_rad: float = DEFAULT_TURN_DONE_RAD
    position_tolerance_m: float = DEFAULT_POSITION_TOLERANCE_M
    lateral_tolerance_m: float = DEFAULT_LATERAL_TOLERANCE_M
    max_align_rounds: int = DEFAULT_MAX_ALIGN_ROUNDS
    # 주차 자리 좌우 보정 (m). 늘 한쪽으로 치우쳐 서면 그만큼 반대로 준다.
    # + = 벽(마커)을 바라볼 때 오른쪽 (= 집 기준 +y, 주차한 차의 왼쪽)
    side_offset_m: float = 0.0
    # 주차한 뒤 차 앞이 늘 한쪽으로 기울면 그만큼 반대로 돈다 (rad, + = 오른쪽(시계 방향)으로 더).
    # 차마다 다르니 차 노드 --home-heading-trim-deg로 준다 (2026-12-09 실물: 왼쪽으로 살짝 기움)
    heading_trim_rad: float = 0.0
    # 입구에서 벽을 보고 섰을 때 마커 각도를 다시 평균 내 방향을 고친다 (가까워서 각도가 잘 맞음).
    # 멀리서 처음 맞춘 방향이 몇 도 틀리면 좌우가 cm 단위로 틀린다
    reanchor_at_entry: bool = True
    forward_tolerance_m: float = DEFAULT_FORWARD_TOLERANCE_M
    settle_s: float = DEFAULT_SETTLE_S
    measure_s: float = DEFAULT_MEASURE_S
    fix_wait_s: float = DEFAULT_FIX_WAIT_S
    fix_max_age_s: float = DEFAULT_FIX_MAX_AGE_S
    lost_timeout_s: float = DEFAULT_LOST_TIMEOUT_S
    search_radps: float = DEFAULT_SEARCH_RADPS
    search_step_rad: float = DEFAULT_SEARCH_STEP_RAD
    search_look_s: float = DEFAULT_SEARCH_LOOK_S
    fresh_fix_s: float = DEFAULT_FRESH_FIX_S
    explore_m: float = DEFAULT_EXPLORE_M
    max_explores: int = DEFAULT_MAX_EXPLORES
    explore_min_open_m: float = DEFAULT_EXPLORE_MIN_OPEN_M
    obstacle_max_age_s: float = DEFAULT_OBSTACLE_MAX_AGE_S
    obstacle_stop_m: float = DEFAULT_OBSTACLE_STOP_M
    min_clearance_m: float = DEFAULT_MIN_CLEARANCE_M
    house_half_width_m: float = DEFAULT_HOUSE_HALF_WIDTH_M
    house_ignore_m: float = DEFAULT_HOUSE_IGNORE_M
    max_sidesteps: int = DEFAULT_MAX_SIDESTEPS
    near_lateral_m: float = DEFAULT_NEAR_LATERAL_M
    max_run_s: float = DEFAULT_MAX_RUN_S

    def __post_init__(self) -> None:
        positives = (
            self.entry_m,
            self.back_m,
            self.drive_mps,
            self.approach_mps,
            self.back_mps,
            self.side_mps,
            self.min_side_mps,
            self.max_angular_radps,
            self.min_turn_radps,
            self.entry_reach_m,
            self.turn_gain,
            self.side_gain,
            self.turn_done_rad,
            self.position_tolerance_m,
            self.lateral_tolerance_m,
            self.forward_tolerance_m,
            self.settle_s,
            self.measure_s,
            self.fix_wait_s,
            self.fix_max_age_s,
            self.lost_timeout_s,
            self.search_radps,
            self.search_step_rad,
            self.search_look_s,
            self.fresh_fix_s,
            self.explore_m,
            self.explore_min_open_m,
            self.obstacle_max_age_s,
            self.obstacle_stop_m,
            self.max_run_s,
        )
        if any(v <= 0 for v in positives):
            raise ValueError("speeds, distances, gains and times must be positive")
        if not 0 <= self.aligned_rad < self.turn_in_place_rad:
            raise ValueError("need 0 <= aligned_rad < turn_in_place_rad")
        if self.max_explores < 0:
            raise ValueError("max_explores must not be negative")
        if self.explore_min_open_m <= self.obstacle_stop_m:
            raise ValueError("explore_min_open_m must be larger than obstacle_stop_m")
        if self.max_align_rounds < 1:
            raise ValueError("max_align_rounds must be at least 1")
        if self.back_m * 100 > MAX_BACKWARD_CM:
            raise ValueError(f"back_m must be at most {MAX_BACKWARD_CM / 100} m (no rear camera)")
        if self.back_m >= self.entry_m:
            raise ValueError("back_m must be smaller than entry_m")
        if self.min_side_mps > self.side_mps:
            raise ValueError("min_side_mps must not exceed side_mps")
        if self.entry_reach_m < self.position_tolerance_m:
            raise ValueError("entry_reach_m must be at least position_tolerance_m")
        if self.min_clearance_m < 0:
            raise ValueError("min_clearance_m must not be negative")
        if self.max_sidesteps < 0:
            raise ValueError("max_sidesteps must not be negative")
        if self.near_lateral_m < self.lateral_tolerance_m:
            raise ValueError("near_lateral_m must be at least lateral_tolerance_m")


# ---------- 위치 기억 ----------


class HomeTracker:
    """집 기준 차 위치를 기억한다. 스레드 안전하지 않다 (노드에서 lock으로 감싼다).

    - advance(): 0.1초마다 보낸 속도로 위치를 옮긴다.
      yaw_rate(자이로)가 있으면 회전은 그것을 쓴다.
    - observe(): 마커가 보이면 그 값 쪽으로 위치를 당긴다 (fix_gain 비율).
    - start_docked: 주차 자리에서 켰다고 보고 원점에서 시작한다.
      (쉬는 동안 마커는 등 뒤라 안 보인다)
    """

    def __init__(
        self,
        dock_gap_m: float = DEFAULT_DOCK_GAP_M,
        fix_gain: float = DEFAULT_FIX_GAIN,
        start_docked: bool = True,
        heading_gain: float = DEFAULT_HEADING_GAIN,
    ) -> None:
        if dock_gap_m <= 0:
            raise ValueError("dock_gap_m must be positive")
        if not 0 < fix_gain <= 1:
            raise ValueError("fix_gain must be in (0, 1]")
        if not 0 <= heading_gain <= 1:
            raise ValueError("heading_gain must be in [0, 1]")
        self._fix_gain = fix_gain
        self._heading_gain = heading_gain
        # 집 기준 마커 자리: 차 뒤 벽, 마커를 정면으로 보는 방향은 −x(π)
        self._dock_marker = Pose(-dock_gap_m, 0.0, math.pi)
        self._pose = Pose()
        self._pose_known = start_docked
        self._docked = start_docked
        self._started_docked = start_docked
        self._ever_seen = False
        self._last_fix_at = -math.inf
        self._still_fixes = 0  # 멈춘 뒤 본 마커 수 (움직이면 0)
        # 방향을 아나: 주차 자리에서 켰거나, 서서 마커 각도를 평균 냈거나, 주차를 마침
        self._heading_anchored = start_docked
        self._still_sum = (0.0, 0.0)  # 서서 본 마커의 차 기준 위치 합 (방향을 모를 때만 씀)

    @property
    def pose(self) -> Pose:
        return self._pose

    @property
    def pose_known(self) -> bool:
        """주차 자리에서 켰거나 마커를 본 적이 있으면 True."""
        return self._pose_known

    @property
    def docked(self) -> bool:
        """주차 자리에 서 있다."""
        return self._docked

    @property
    def home_known(self) -> bool:
        """집이 있는 곳이라고 믿을 만하다 (주차 자리에서 켰거나 마커를 봤다). 자동 복귀 조건."""
        return self._started_docked or self._ever_seen

    @property
    def heading_anchored(self) -> bool:
        """방향을 안다 → 마커 각도는 heading_gain만큼만 쓴다. 아직 모르면 마커 각도를 평균 낸다."""
        return self._heading_anchored

    @property
    def last_fix_at(self) -> float:
        return self._last_fix_at

    @property
    def dock_marker(self) -> Pose:
        return self._dock_marker

    def advance(
        self,
        linear_mps: float,
        side_mps: float,
        angular_radps: float,
        dt: float,
        yaw_rate: float | None = None,
    ) -> None:
        """dt초 동안 보낸 속도로 움직였다. yaw_rate가 있으면 회전은 자이로 값을 쓴다."""
        if dt <= 0:
            return
        turn = angular_radps if yaw_rate is None else yaw_rate
        if linear_mps or side_mps or angular_radps:
            self._still_fixes = 0
        mid = self._pose.theta + turn * dt / 2
        c, s = math.cos(mid), math.sin(mid)
        self._pose = Pose(
            x=self._pose.x + (linear_mps * c - side_mps * s) * dt,
            y=self._pose.y + (linear_mps * s + side_mps * c) * dt,
            theta=wrap_angle(self._pose.theta + turn * dt),
        )
        # 한 번 벗어나면 돌아와도 집으로 보지 않는다 (쌓인 오차를 모름).
        # 다시 집은 주차(set_docked)로만
        if self._docked and not self._near_dock():
            self._docked = False

    def _near_dock(self) -> bool:
        return (
            math.hypot(self._pose.x, self._pose.y) <= DOCKED_POSITION_TOLERANCE_M
            and abs(self._pose.theta) <= DOCKED_HEADING_TOLERANCE_RAD
        )

    def set_docked(self) -> None:
        """주차했다 → 위치를 원점으로 (쌓인 오차를 지운다)."""
        self._pose = Pose()
        self._pose_known = True
        self._docked = True
        self._heading_anchored = True

    def relocalize(self) -> None:
        """기억을 믿지 않고 마커로 다시 잡는다 (손으로 옮겼거나 오래 마커를 못 봄).

        다음에 본 마커로 위치·방향을 새로 정하고, 서서 평균 내 방향을 다시 안다.
        그전까지는 기억 속 위치(숫자)를 그대로 둔다 (못 찾으면 기억으로 가야 하니까).
        """
        self._pose_known = False
        self._heading_anchored = False
        self._still_fixes = 0

    def reanchor_heading(self) -> None:
        """서서 보는 마커 각도로 방향을 다시 평균 낸다 (위치 기억은 그대로).

        입구(마커 약 0.7m 앞)에서 벽을 보고 섰을 때 부른다. 멀리서 처음 맞춘 방향이 몇 도
        틀리면 마커로 잰 좌우가 그만큼(0.7m × 각도) 틀려, 바로 서 있는데도 10cm 벗어났다고 본다
        (2026-12-09 실물). 가까이서는 17cm 마커 각도가 잘 맞는다.
        """
        self._heading_anchored = False
        self._still_fixes = 0
        self._still_sum = (0.0, 0.0)

    def pose_from_marker(self, sighting: MarkerSighting) -> Pose:
        """마커 한 장 → 집 기준 차 위치. 집 기준 마커 자세 ∘ (차 기준 마커 자세)⁻¹."""
        m = self._dock_marker
        theta = wrap_angle(m.theta - sighting.heading_rad)
        c, s = math.cos(theta), math.sin(theta)
        x = m.x - (sighting.x_m * c - sighting.y_m * s)
        y = m.y - (sighting.x_m * s + sighting.y_m * c)
        return Pose(x, y, theta)

    def position_from_marker(self, sighting: MarkerSighting, theta: float) -> Pose:
        """마커 한 장 + 이미 아는 차 방향(theta) → 집 기준 차 위치.

        마커 각도는 쓰지 않고, 차에서 마커까지의 거리·방향(잘 맞음)만 쓴다.
        """
        m = self._dock_marker
        c, s = math.cos(theta), math.sin(theta)
        x = m.x - (sighting.x_m * c - sighting.y_m * s)
        y = m.y - (sighting.x_m * s + sighting.y_m * c)
        return Pose(x, y, theta)

    def observe(self, sighting: MarkerSighting) -> None:
        """마커를 봤다 → 위치를 고친다.

        위치를 모르던 때(처음)는 마커 각도까지 써서 그대로 믿는다. 그 뒤로는 그 방향으로 마커까지의
        거리·방향에서 위치만 구해 당긴다. 방향은
        - 이미 알면(heading_anchored): 기억(자이로)을 믿고 heading_gain만큼만 마커 각도 쪽으로.
        - 아직 모르면(아무 데서나 켬): 위치와 같은 비율로 마커 각도를 평균 낸다. 서서
          HEADING_ANCHOR_FIXES장을 평균 내면 그때부터 방향을 안다고 본다.
        """
        self._ever_seen = True
        if not self._pose_known:
            self._pose = self.pose_from_marker(sighting)
            self._still_fixes = 1
            self._still_sum = (sighting.x_m, sighting.y_m)
        else:
            p = self._pose
            # 서 있는 동안은 본 값을 고르게 평균 낸다 (n번째 값은 1/n만큼). 움직이는 중엔 fix_gain.
            self._still_fixes += 1
            g = min(self._fix_gain, 1.0 / self._still_fixes)
            heading_gain = self._heading_gain if self._heading_anchored else g
            theta = p.theta
            if heading_gain:
                marker_theta = self.pose_from_marker(sighting).theta
                theta = wrap_angle(theta + heading_gain * wrap_angle(marker_theta - theta))
            measured = self.position_from_marker(sighting, theta)
            self._pose = Pose(
                x=p.x + g * (measured.x - p.x),
                y=p.y + g * (measured.y - p.y),
                theta=theta,
            )
            if not self._heading_anchored:
                # 방향을 아직 평균 내는 중: 앞서 본 위치들은 덜 맞은 방향으로 계산됐다.
                # 서 있는 동안은 차 기준 마커 위치를 평균 내 두었다가 새 방향으로 다시 계산한다.
                sx, sy = self._still_sum if self._still_fixes > 1 else (0.0, 0.0)
                self._still_sum = (sx + sighting.x_m, sy + sighting.y_m)
                if self._still_fixes > 1:
                    n = self._still_fixes
                    mean = MarkerSighting(
                        self._still_sum[0] / n, self._still_sum[1] / n, 0.0, sighting.stamp
                    )
                    self._pose = self.position_from_marker(mean, theta)
        if self._still_fixes >= HEADING_ANCHOR_FIXES:
            self._heading_anchored = True
        self._pose_known = True
        self._last_fix_at = sighting.stamp


# ---------- 돌아가기 판단 ----------


class HomeState(Enum):
    IDLE = "idle"
    TO_ENTRY = "to_entry"
    SIDESTEP = "sidestep"
    FACE_WALL = "face_wall"
    SETTLE = "settle"
    SEARCH = "search"
    EXPLORE = "explore"
    APPROACH = "approach"
    TURN = "turn"
    BACK = "back"
    DOCKED = "docked"
    LOST = "lost"
    BLOCKED = "blocked"
    TIME_LIMIT = "time_limit"


_FINISHED = (
    HomeState.IDLE,
    HomeState.DOCKED,
    HomeState.LOST,
    HomeState.BLOCKED,
    HomeState.TIME_LIMIT,
)

# 벽을 바라보는 방향 (집 기준)
_FACING_WALL = math.pi


@dataclass(frozen=True)
class HomeCommand:
    """ROS Twist와 같은 뜻: linear_mps 앞 +, side_mps 왼쪽 +, angular_radps 왼쪽 +."""

    linear_mps: float
    side_mps: float
    angular_radps: float
    reason: str

    @property
    def is_stop(self) -> bool:
        return self.linear_mps == 0.0 and self.side_mps == 0.0 and self.angular_radps == 0.0


def _stop(reason: str) -> HomeCommand:
    return HomeCommand(0.0, 0.0, 0.0, reason)


def _clip(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


def _to_car(pose: Pose, wx: float, wy: float) -> tuple[float, float]:
    """집 기준 방향(속도) → 차 기준 (앞, 왼쪽)."""
    c, s = math.cos(pose.theta), math.sin(pose.theta)
    return wx * c + wy * s, -wx * s + wy * c


class HomeReturn:
    """집으로 돌아가 후면주차하는 판단. update()를 0.1초마다 부른다. 스레드 안전하지 않다."""

    def __init__(
        self, config: HomeConfig | None = None, sidestep: SidestepConfig | None = None
    ) -> None:
        self._cfg = config or HomeConfig()
        self._sidestep = Sidestep(sidestep)
        self._sidesteps = 0  # 이번 집 가기에서 비켜 간 횟수
        # 입구까지 못 가서 그 자리에서 마커를 보고 다가가 맞추는 중 (입구 지점을 고집하지 않음)
        self._near = False
        self._blocked_at: float | None = None  # 마지막으로 막힌 앞 장애물 거리 (m, 로그용)
        self._state = HomeState.IDLE
        self._started_at = 0.0
        self._phase_from = 0.0
        self._rounds = 0
        self._search_sign = 1.0
        self._search_fallback = False  # 둘러봐도 못 찾으면 기억으로 입구에 간다
        self._relocalize = False  # 이번 집 가기는 기억을 믿지 않고 마커로 다시 잡는다
        self._explores = 0  # 넓은 쪽으로 가 본 횟수
        self._openness: dict[int, tuple[float, float]] = {}  # 서서 본 칸 → (방향, 빈 거리)
        self._explore_heading = 0.0
        self._explore_from = (0.0, 0.0)
        self._explore_dist = 0.0
        self._settle_counts = True  # 이번 서서 재기를 "맞추기 시도"로 셀까 (찾은 직후는 안 셈)
        self._reanchor = False  # 노드가 HomeTracker.reanchor_heading()을 불러야 한다
        self._turn_sign = 0.0  # 제자리 회전을 시작한 쪽 (지나치면 멈추려고)
        self._finish_reason = "idle"
        self._align_error: tuple[float, float] | None = None

    @property
    def state(self) -> HomeState:
        return self._state

    @property
    def active(self) -> bool:
        return self._state not in _FINISHED

    @property
    def needs_marker(self) -> bool:
        """지금 마커를 찾아야 하는 단계 (돌고 뒤로 가는 동안은 마커가 등 뒤라 안 찾는다)."""
        return self.active and self._state not in (HomeState.TURN, HomeState.BACK)

    @property
    def relocalize(self) -> bool:
        """start()가 "기억을 믿지 말고 둘러보기"를 골랐다.

        노드는 이때 HomeTracker.relocalize()를 부른다.
        """
        return self._relocalize

    def take_reanchor(self) -> bool:
        """입구에서 벽을 보고 섰다 → 노드가 HomeTracker.reanchor_heading()을 부른다 (한 번만)."""
        wanted, self._reanchor = self._reanchor, False
        return wanted

    @property
    def finish_reason(self) -> str:
        """끝난 이유 (docked, not_found, marker_lost, cannot_align, obstacle, no_data,
        time_limit, stopped)."""
        return self._finish_reason

    @property
    def near_mode(self) -> bool:
        """입구까지 못 가서 마커 가까이에서 맞추는 중."""
        return self._near

    @property
    def blocked_at_m(self) -> float | None:
        """마지막으로 막힌 앞 장애물 거리 (m). 막힌 적 없으면 None."""
        return self._blocked_at

    @property
    def align_error(self) -> tuple[float, float] | None:
        """마지막으로 서서 잰 (좌우 어긋남 m, 각도 어긋남 rad). 못 맞춘 까닭을 알리는 데 쓴다."""
        return self._align_error

    def start(
        self,
        now: float,
        pose_known: bool,
        last_fix_at: float = -math.inf,
        pose: Pose | None = None,
        *,
        leave_dock: bool = False,
    ) -> None:
        """방금(fresh_fix_s 안) 마커를 봤으면 바로 입구로. 아니면 먼저 제자리에서 돌며 찾는다.

        leave_dock: 주차 자리에 있다고 믿는데 앱에서 집 가기를 눌렀다 (켠 뒤 손으로 옮겼을 수 있다,
        2026-12-09 실물: "이미 집에 있어요"로 안 움직임). 집 안에서 제자리로 돌면 벽에 닿으니
        먼저 앞으로 입구 지점까지 나와서(앞 장애물은 그대로 봄) 벽을 보고 마커로 다시 잡는다.
        기억은 믿지 않는다(relocalize): 정말 집이었으면 마커가 보이고, 아니면 둘러본다.

        위치를 안다고 믿어도 기억이 틀렸을 수 있다 (손으로 옮김, 바퀴 미끄러짐). 먼저 둘러보고,
        한 바퀴 돌아도 못 찾을 때만 기억(pose_known)으로 입구에 간다. 기억도 없으면 not_found.
        pose를 주면 벽이 있을 것 같은 쪽부터 돈다.
        """
        self._started_at = now
        self._rounds = 0
        self._finish_reason = ""
        self._align_error = None
        self._relocalize = False
        self._explores = 0
        self._reanchor = False
        self._turn_sign = 0.0
        self._sidestep.cancel()
        self._sidesteps = 0
        self._near = False
        self._blocked_at = None
        if leave_dock:
            self._relocalize = True
            self._settle_counts = True
            self._state = HomeState.TO_ENTRY
            return
        if pose_known and now - last_fix_at <= self._cfg.fresh_fix_s:
            self._state = HomeState.TO_ENTRY
            return
        self._relocalize = pose_known
        sign = 1.0
        if pose_known and pose is not None:
            _, left = pose.to_car(self._search_target().x, self._search_target().y)
            sign = 1.0 if left >= 0 else -1.0
        self._begin_search(now, sign, fallback=pose_known)

    def stop(self) -> None:
        """멈춤 명령. 다음 update()부터 바로 0을 낸다."""
        self._finish(HomeState.IDLE, "stopped")

    def update(
        self, pose: Pose, last_fix_at: float, obstacle: ObstacleReading | None, now: float
    ) -> HomeCommand:
        if not self.active:
            return _stop(self._state.value)
        if now - self._started_at >= self._cfg.max_run_s:
            return self._finish(HomeState.TIME_LIMIT, "time_limit")
        step = {
            HomeState.TO_ENTRY: lambda: self._to_entry(pose, obstacle, now),
            HomeState.SIDESTEP: lambda: self._sidestep_step(obstacle, now),
            HomeState.FACE_WALL: lambda: self._face_wall(pose, now),
            HomeState.SETTLE: lambda: self._settle(pose, last_fix_at, now),
            HomeState.SEARCH: lambda: self._search(pose, last_fix_at, obstacle, now),
            HomeState.EXPLORE: lambda: self._explore(pose, last_fix_at, obstacle, now),
            HomeState.APPROACH: lambda: self._approach(pose, last_fix_at, obstacle, now),
            HomeState.TURN: lambda: self._turn_around(pose),
            HomeState.BACK: lambda: self._back(pose),
        }
        return step[self._state]()

    # ---------- 단계별 ----------

    def _entry_offset(self, pose: Pose) -> tuple[float, float]:
        """입구 지점까지 (차 기준 앞, 왼쪽) 거리."""
        return pose.to_car(self._cfg.entry_m, self._cfg.side_offset_m)

    def _to_entry(self, pose: Pose, obstacle: ObstacleReading | None, now: float) -> HomeCommand:
        cfg = self._cfg
        forward, left = self._entry_offset(pose)
        distance = math.hypot(forward, left)
        # 입구 근처면 더 돌아다니지 않는다: 몇 cm를 돌아서 가면 입구 점을 두고 빙빙 돈다.
        # 남은 좌우·앞뒤는 벽을 본 채 옆걸음·앞뒤(APPROACH)로 맞춘다.
        reach = cfg.entry_reach_m if self._settle_counts else cfg.position_tolerance_m
        if distance <= reach:
            return self._begin_face_wall(pose, now)
        bearing = math.atan2(left, forward)
        if abs(bearing) > cfg.turn_in_place_rad:
            return HomeCommand(0.0, 0.0, self._spin(bearing), "turn_to_entry")
        if obstacle is None or obstacle.age(now) > cfg.obstacle_max_age_s:
            return _stop("no_data")  # 카메라가 끊겼으면 서서 기다린다
        center = obstacle.center_m
        in_house = self._in_house(pose)
        if in_house and center is not None and center < cfg.house_ignore_m:
            center = None  # 하우스 바닥 틀·옆 아래쪽 (차가 들어올 때 지나온 길)
        if (
            center is not None
            and center <= cfg.obstacle_stop_m
            and center - distance < cfg.min_clearance_m
        ):
            return self._on_entry_blocked(pose, obstacle, left, center, in_house, now)
        angular = 0.0 if abs(bearing) <= cfg.aligned_rad else self._turn(bearing)
        speed = min(cfg.drive_mps, max(distance, cfg.approach_mps))  # 다 와 가면 늦춘다
        if in_house:
            speed = cfg.approach_mps  # 하우스에서 나오는 동안은 천천히
        return HomeCommand(speed, 0.0, angular, "to_entry")

    def _on_entry_blocked(
        self,
        pose: Pose,
        obstacle: ObstacleReading,
        left: float,
        center: float,
        in_house: bool,
        now: float,
    ) -> HomeCommand:
        """입구로 가는 길이 막혔다 (2026-12-16 사용자 결정: 멈추지 말고 비켜 가거나 가까이서 맞춤).

        1. 옆걸음으로 비켜 간다 (입구 쪽 먼저, 최대 max_sidesteps번). 하우스 안에서는 옆이 하우스
           벽이라 비키지 않는다.
        2. 못 비키면
           - 하우스 안·바로 앞: 바로 뒤가 주차 자리다 → 그대로 뒤로 들어가 선다
             (안에서 돌면 벽에 닿음).
           - 그 밖: 입구 지점을 고집하지 않고 여기서 벽(마커)을 보고 서서 잰 뒤, 마커를 보며
             다가가 좌우를 맞춘다 (조금 틀어져도 됨).
        """
        cfg = self._cfg
        self._blocked_at = center
        if not in_house and self._sidesteps < cfg.max_sidesteps:
            prefer = Side.LEFT if left >= 0 else Side.RIGHT
            if self._sidestep.begin(obstacle, prefer, now):
                self._sidesteps += 1
                self._state = HomeState.SIDESTEP
                return self._sidestep_step(obstacle, now)
        if in_house:
            self._state = HomeState.BACK  # 입구 쪽이 막혔다 → 다시 주차 자리로
            return self._back(pose)
        self._near = True
        return self._begin_face_wall(pose, now)

    def _sidestep_step(self, obstacle: ObstacleReading | None, now: float) -> HomeCommand:
        """옆걸음 중. 앞이 뚫리면 다시 입구로, 더 못 비키면 가까이서 맞추기로."""
        cfg = self._cfg
        if obstacle is None or obstacle.age(now) > cfg.obstacle_max_age_s:
            self._sidestep.pause(now)  # 서 있는 동안은 비킨 거리에 넣지 않는다
            return _stop("no_data")
        side = self._sidestep.update(obstacle, now)
        if side is not None:
            return HomeCommand(0.0, side, 0.0, "sidestep")
        if self._sidestep.blocked:
            # 비켜도 앞이 안 뚫렸다 → 남은 비키기 기회로 반대쪽을 다시 보거나 가까이서 맞춘다
            self._state = HomeState.TO_ENTRY
            return _stop("sidestep_blocked")
        self._state = HomeState.TO_ENTRY  # 뚫렸다 → 다시 입구 쪽으로
        return _stop("sidestep_done")

    def _in_house(self, pose: Pose) -> bool:
        """하우스 안이나 바로 앞(주차 자리 ~ 입구, 좌우 house_half_width_m 안)에서 방 쪽을 본다."""
        cfg = self._cfg
        return (
            pose.x <= cfg.entry_m
            and abs(pose.y) <= cfg.house_half_width_m
            and abs(wrap_angle(pose.theta)) < math.pi / 2
        )

    def _begin_face_wall(self, pose: Pose, now: float) -> HomeCommand:
        self._state = HomeState.FACE_WALL
        self._turn_sign = 0.0
        return self._face_wall(pose, now)

    def _face_wall(self, pose: Pose, now: float) -> HomeCommand:
        error = wrap_angle(_FACING_WALL - pose.theta)
        if self._turn_reached(error, self._cfg.aligned_rad):
            self._state = HomeState.SETTLE
            self._phase_from = now
            # 마커 약 0.7m 앞에서 벽을 보고 섰다 → 서 있는 동안 마커 각도로 방향을 다시 잡는다
            self._reanchor = self._cfg.reanchor_at_entry
            return _stop("settle")
        return HomeCommand(0.0, 0.0, self._spin(error), "face_wall")

    def _settle(self, pose: Pose, last_fix_at: float, now: float) -> HomeCommand:
        # 멈추고 settle_s가 지난 뒤에 본 마커만 믿는다 (흔들리는 동안의 값은 버린다)
        cfg = self._cfg
        waited = now - self._phase_from
        if waited < cfg.settle_s:
            return _stop("settle")
        if last_fix_at < self._phase_from + cfg.settle_s:
            if waited >= cfg.settle_s + cfg.fix_wait_s:
                # 벽 쪽을 보는데 마커가 안 보인다 → 기억이 틀렸다.
                # 벽이 있을 것 같은 쪽부터 돌며 찾는다.
                marker = self._search_target()
                _, left = pose.to_car(marker.x, marker.y)
                self._begin_search(now, 1.0 if left >= 0 else -1.0, fallback=False)
                return _stop("search")
            return _stop("wait_marker")
        if waited < cfg.settle_s + cfg.measure_s:
            return _stop("measure")  # 서서 마커 값을 더 모은다
        heading_error = abs(wrap_angle(pose.theta - _FACING_WALL))
        lateral = pose.y - cfg.side_offset_m
        self._align_error = (lateral, heading_error)
        forward, left = self._entry_offset(pose)
        near_entry = math.hypot(forward, left) <= cfg.entry_reach_m
        if self._near:
            # 입구까지 못 간다 → 여기서 마커를 보며 다가가 맞춘다
            self._state = HomeState.APPROACH
            return _stop("approach")
        if not self._settle_counts:
            # 찾은 자리에서 잰 것 → 입구가 멀면 입구로, 가까우면 바로 맞추며 다가간다
            self._settle_counts = True
            if near_entry:
                self._state = HomeState.APPROACH
                return _stop("approach")
            self._state = HomeState.TO_ENTRY
            return _stop("to_entry")
        if near_entry or self._rounds + 1 >= cfg.max_align_rounds:
            # 입구 근처: 남은 좌우·각도는 마커를 보며 옆걸음·돌기로 맞춘다 (멈추지 않는다)
            self._state = HomeState.APPROACH
            return _stop("approach")
        self._rounds += 1
        self._state = HomeState.TO_ENTRY  # 입구에서 많이 벗어났다 → 고친 위치로 다시 간다
        return _stop("realign")

    def _found(self, now: float) -> HomeCommand:
        self._state = HomeState.SETTLE  # 찾았다 → 서서 다시 잰다
        self._phase_from = now
        self._settle_counts = False  # 입구가 아닌 데서 잰 것이라 맞추기 시도로 세지 않는다
        return _stop("found")

    def _search(
        self, pose: Pose, last_fix_at: float, obstacle: ObstacleReading | None, now: float
    ) -> HomeCommand:
        cfg = self._cfg
        if last_fix_at >= self._phase_from:
            return self._found(now)
        # 조금 돌고(step) → 서서 보기(look)를 되풀이. 한 바퀴 + 한 칸(바퀴가 덜 돌 수 있어 여유)
        turn_s = cfg.search_step_rad / cfg.search_radps
        cycle = turn_s + cfg.search_look_s
        steps = math.ceil(2 * math.pi / cfg.search_step_rad) + 1
        elapsed = now - self._phase_from
        if elapsed >= steps * cycle:
            if self._search_fallback:
                # 둘러봐도 안 보인다 (너무 멀다) → 기억으로 입구 쪽으로 간다. 가까워지면 보인다.
                self._search_fallback = False
                self._state = HomeState.TO_ENTRY
                return _stop("search_done")
            return self._try_explore(pose, now)
        if elapsed % cycle < turn_s:
            return HomeCommand(0.0, 0.0, self._search_sign * cfg.search_radps, "search")
        # 서서 보는 동안 앞이 얼마나 비었는지도 적어 둔다 (못 찾으면 넓은 쪽으로 가 보려고)
        open_m = _openness(obstacle, now, cfg.obstacle_max_age_s)
        if open_m is not None:
            self._openness[int(elapsed // cycle)] = (pose.theta, open_m)
        return _stop("look")

    def _try_explore(self, pose: Pose, now: float) -> HomeCommand:
        """둘러봐도 없고 기억도 없다 → 가장 넓게 빈 쪽으로 explore_m 가서 다시 둘러본다."""
        cfg = self._cfg
        if self._explores >= cfg.max_explores or not self._openness:
            return self._finish(HomeState.LOST, "not_found")
        heading, open_m = _widest_heading(list(self._openness.values()))
        if open_m < cfg.explore_min_open_m:
            return self._finish(HomeState.LOST, "not_found")  # 사방이 막혔다
        self._explores += 1
        self._state = HomeState.EXPLORE
        self._phase_from = now
        self._explore_heading = heading
        self._explore_from = (pose.x, pose.y)
        self._explore_dist = min(cfg.explore_m, open_m - cfg.obstacle_stop_m)
        return _stop("explore")

    def _explore(
        self, pose: Pose, last_fix_at: float, obstacle: ObstacleReading | None, now: float
    ) -> HomeCommand:
        cfg = self._cfg
        if last_fix_at >= self._phase_from:
            return self._found(now)  # 가는 길에 보였다
        moved = self._explore_moved(pose)
        error = wrap_angle(self._explore_heading - pose.theta)
        if moved == 0.0 and abs(error) > cfg.aligned_rad:
            return HomeCommand(0.0, 0.0, self._turn(error), "explore_turn")
        if moved >= self._explore_dist:
            self._begin_search(now, 1.0, fallback=False)
            return _stop("explore_done")
        if obstacle is None or obstacle.age(now) > cfg.obstacle_max_age_s:
            return _stop("no_data")  # 카메라가 끊겼으면 서서 기다린다
        if obstacle.center_m is not None and obstacle.center_m <= cfg.obstacle_stop_m:
            self._begin_search(now, 1.0, fallback=False)  # 막혔다 → 여기서 둘러본다
            return _stop("explore_blocked")
        angular = 0.0 if abs(error) <= cfg.aligned_rad / 2 else self._turn(error)
        return HomeCommand(cfg.drive_mps, 0.0, angular, "explore")

    def _explore_moved(self, pose: Pose) -> float:
        moved = math.hypot(pose.x - self._explore_from[0], pose.y - self._explore_from[1])
        return 0.0 if moved < 0.005 else moved

    def _approach(
        self,
        pose: Pose,
        last_fix_at: float,
        obstacle: ObstacleReading | None,
        now: float,
    ) -> HomeCommand:
        """벽(마커)을 보며 돌기 지점까지. 좌우·각도가 맞기 전에는 앞으로 가지 않는다.

        벽을 향해 가므로 장애물 판단 대신 마커를 보면서 아주 천천히 간다.
        좌우는 옆걸음, 각도는 천천히 돌기로 고치고, 좌우가 lateral_tolerance 안일 때만 앞으로 간다
        (똑바로 서지 못해도 멈추지 않고 맞추며 들어간다, 2026-12-09 사용자 결정).

        가까이서 맞추기(입구까지 못 감, near_mode): 입구 지점이 아니라 막힌 자리에서 시작하므로
        - 좌우가 near_lateral_m 안이면 앞으로 가면서 좌우를 같이 맞춘다 (돌기는 4cm 안에서만).
        - 돌기 지점 앞에 장애물이 있으면(그 너머의 벽·하우스 틀은 빼고) 앞으로 가지 않고 끝낸다.
        """
        cfg = self._cfg
        fix_age = now - last_fix_at
        if fix_age > cfg.lost_timeout_s:
            return self._finish(HomeState.LOST, "marker_lost")
        if fix_age > cfg.fix_max_age_s:
            return _stop("wait_marker")
        lateral = pose.y - cfg.side_offset_m
        heading_error = wrap_angle(_FACING_WALL - pose.theta)
        straight = (
            abs(lateral) <= cfg.lateral_tolerance_m and abs(heading_error) <= cfg.turn_in_place_rad
        )
        remaining = pose.x - cfg.back_m
        if straight and remaining <= cfg.forward_tolerance_m:
            self._state = HomeState.TURN
            self._turn_sign = 0.0
            return self._turn_around(pose)
        may_go = straight
        if self._near:
            may_go = (
                abs(lateral) <= cfg.near_lateral_m and abs(heading_error) <= cfg.turn_in_place_rad
            )
        speed = 0.0
        if may_go and remaining > 0:
            speed = max(min(cfg.approach_mps, remaining / _SLOW_DOWN_M), cfg.forward_tolerance_m)
            if self._near and self._ahead_blocked(obstacle, remaining, now):
                return self._finish(HomeState.BLOCKED, "obstacle")
        forward, side = self._toward_line(pose, -speed, lateral)
        angular = _clip(cfg.turn_gain * heading_error, cfg.max_angular_radps)
        return HomeCommand(forward, side, angular, "approach" if speed else "align")

    def _ahead_blocked(
        self, obstacle: ObstacleReading | None, remaining: float, now: float
    ) -> bool:
        """돌기 지점까지 가는 길에 장애물이 있나 (그 너머의 벽·하우스 틀은 무시).

        거리 값이 없으면 막히지 않은 것으로 본다 (원래 다가가기처럼 마커만 보고 아주 천천히 간다).
        """
        cfg = self._cfg
        if obstacle is None or obstacle.age(now) > cfg.obstacle_max_age_s:
            return False
        center = obstacle.center_m
        if center is None or center > cfg.obstacle_stop_m:
            return False
        if center - remaining < cfg.min_clearance_m:
            self._blocked_at = center
            return True
        return False

    def _turn_around(self, pose: Pose) -> HomeCommand:
        # 자이로로 잰 각도로 방 쪽(0, 기울기 보정 heading_trim)을 볼 때까지 제자리에서 돈다
        error = wrap_angle(self._park_heading() - pose.theta)
        if self._turn_reached(error, self._cfg.turn_done_rad):
            self._state = HomeState.BACK
            return self._back(pose)
        return HomeCommand(0.0, 0.0, self._spin(error), "turn_around")

    def _back(self, pose: Pose) -> HomeCommand:
        # 뒤에는 카메라가 없다: 기억(보낸 속도 + 자이로)으로만 back_m 들어간다
        cfg = self._cfg
        remaining = pose.x
        if remaining <= cfg.forward_tolerance_m:
            return self._finish(HomeState.DOCKED, "docked")
        speed = max(min(cfg.back_mps, remaining / _SLOW_DOWN_M), cfg.forward_tolerance_m)
        lateral = pose.y - cfg.side_offset_m
        forward, side = _to_car(pose, -speed, -cfg.side_gain * lateral)
        angular = _clip(
            cfg.turn_gain * wrap_angle(self._park_heading() - pose.theta), cfg.max_angular_radps
        )
        return HomeCommand(forward, _clip(side, cfg.side_mps), angular, "back")

    def _park_heading(self) -> float:
        """주차했을 때 차가 볼 방향 (방 쪽 0에서 오른쪽 + 보정만큼 시계 방향)."""
        return -self._cfg.heading_trim_rad

    # ---------- 도움 함수 ----------

    def _search_target(self) -> Pose:
        """찾을 때 돌 방향을 정하는 기준점: 벽(마커)이 있을 자리 (집 기준 −x 쪽)."""
        return Pose(-1.0, 0.0, 0.0)

    def _begin_search(self, now: float, sign: float, *, fallback: bool) -> None:
        self._state = HomeState.SEARCH
        self._phase_from = now
        self._search_sign = sign
        self._search_fallback = fallback
        self._openness = {}

    def _turn(self, angle_rad: float) -> float:
        """가면서 방향 고치기 (느려도 됨: 앞뒤로 가는 바퀴가 같이 돈다)."""
        return _clip(self._cfg.turn_gain * angle_rad, self._cfg.max_angular_radps)

    def _spin(self, angle_rad: float) -> float:
        """제자리 회전. min_turn_radps보다 느리면 바퀴가 안 도니 그 속도로는 돈다."""
        cfg = self._cfg
        speed = max(cfg.min_turn_radps, min(cfg.turn_gain * abs(angle_rad), cfg.max_angular_radps))
        return math.copysign(speed, angle_rad)

    def _turn_reached(self, error: float, tolerance: float) -> bool:
        """남은 각도가 tolerance 안이거나, 처음 돌던 쪽을 지나쳤다 (되돌아 돌지 않는다)."""
        if abs(error) <= tolerance:
            return True
        sign = 1.0 if error > 0 else -1.0
        if self._turn_sign == 0.0:
            self._turn_sign = sign
            return False
        return sign != self._turn_sign and abs(error) < self._cfg.turn_in_place_rad

    def _toward_line(self, pose: Pose, forward_world: float, lateral: float) -> tuple[float, float]:
        """집 기준 (앞뒤 forward_world, 좌우는 lateral을 0으로) → 차 기준 (앞, 옆) 속도.

        좌우가 lateral_tolerance의 절반보다 많이 남았으면 옆걸음은 min_side_mps 이상.
        """
        cfg = self._cfg
        forward, side = _to_car(pose, forward_world, -cfg.side_gain * lateral)
        side = _clip(side, cfg.side_mps)
        if abs(lateral) > cfg.lateral_tolerance_m / 2 and 0 < abs(side) < cfg.min_side_mps:
            side = math.copysign(cfg.min_side_mps, side)
        return forward, side

    def _finish(self, state: HomeState, reason: str) -> HomeCommand:
        self._state = state
        self._finish_reason = reason
        return _stop(reason)


def _openness(obstacle: ObstacleReading | None, now: float, max_age_s: float) -> float | None:
    """앞이 몇 m 비었나. 모르면 None (카메라 값이 없거나 오래됨, 또는 앞을 거의 못 봄)."""
    if obstacle is None or obstacle.age(now) > max_age_s:
        return None
    if obstacle.center_m is not None:
        return obstacle.center_m
    if obstacle.unknown_ratio <= _MAX_UNKNOWN_FOR_OPEN:
        return _OPEN_FAR_M
    return None


def _widest_heading(samples: list[tuple[float, float]]) -> tuple[float, float]:
    """(방향, 빈 거리)들 → 갈 방향과 그 쪽 빈 거리.

    가장 많이 빈 거리와 비슷한(0.1m 안) 방향이 여럿이면 그 가운데(원 평균)로 간다.
    방 구석이면 방 가운데 쪽, 벽 가운데면 벽에서 곧장 멀어지는 쪽이 된다.
    """
    best = max(open_m for _, open_m in samples)
    near = [theta for theta, open_m in samples if open_m >= best - 0.1]
    heading = math.atan2(sum(math.sin(t) for t in near), sum(math.cos(t) for t in near))
    return heading, best


def stage_message(state: HomeState) -> str | None:
    """집에 가는 중 단계가 바뀌었을 때 폰에 보여 줄 말. 끝난 상태는 finish_message가 맡는다."""
    return {
        HomeState.TO_ENTRY: "집 앞으로 가는 중",
        HomeState.SIDESTEP: "장애물을 옆으로 비켜 가는 중",
        HomeState.FACE_WALL: "집 쪽으로 도는 중",
        HomeState.SETTLE: "집 마커를 보는 중",
        HomeState.SEARCH: "집 마커를 찾으며 도는 중",
        HomeState.EXPLORE: "마커가 안 보여 넓은 쪽으로 가 보는 중",
        HomeState.APPROACH: "마커를 보며 집에 다가가는 중",
        HomeState.TURN: "뒤돌아서는 중",
        HomeState.BACK: "뒤로 주차하는 중",
    }.get(state)


def align_detail(error: tuple[float, float] | None) -> str:
    """cannot_align 때 폰에 붙일 숫자. 좌우는 벽(마커)을 바라보는 사람 기준이다.

    집 기준 +y는 주차한 차의 왼쪽 = 벽을 바라볼 때 오른쪽.
    """
    if error is None:
        return ""
    lateral, heading = error
    side = "오른쪽" if lateral > 0 else "왼쪽"
    cm = abs(lateral) * 100
    return f"마커 앞에서 {side}으로 {cm:.0f}cm 벗어남, 각도 {math.degrees(heading):.0f}°"


def finish_state(reason: str) -> str:
    """돌아가기가 끝났을 때 폰에 보낼 status state.

    집에 들어가 서면 arrived(도착): 로봇카 소리 안내가 "도착" 펫 소리를 낸다(idle은 소리 없음,
    2026-12-09 실물에서 집 도착 때 소리가 안 났다). 막히면 stopped, 그 밖(못 찾음 등)은 idle.
    """
    if reason == "docked":
        return "arrived"
    return "stopped" if reason == "obstacle" else "idle"


def finish_message(reason: str) -> str:
    """돌아가기가 끝났을 때 폰에 보여 줄 말."""
    return {
        "docked": "집에 도착했어요",
        "not_found": "집을 못 찾았어요. 집 마커가 보이는지 확인해 주세요",
        "marker_lost": "집 마커를 놓쳐서 멈췄어요",
        "cannot_align": "집 앞에 똑바로 못 섰어요",
        "obstacle": "앞이 막혀 집에 못 갔어요",
        "time_limit": "집에 가는 데 너무 오래 걸려 멈췄어요",
        "stopped": "멈췄어요",
    }.get(reason, f"집에 못 갔어요 ({reason})")
