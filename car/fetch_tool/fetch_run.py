"""가져오기 전체 실물 시험 (#136, FetchFlow 지휘자). 차 컨테이너 /home/ubuntu/shared/watchout 에서:

    python3 fetch_run.py teddy --call-node --wait-signal --return-to-spot --turn-away 180
    --throw-wait 5
                                                     인형 물어와: 주인 앞이면 바로, 아니면 차 노드
                                                     이리 와
                                                     뒤

    python3 fetch_run.py remote                      1 찾기 → 2 물건 앞에 가기 → (3 잡기 건너뜀)
                                                     → 4 주인한테 가기 → (5 건네기 건너뜀)
    python3 fetch_run.py remote --grab arm           3 잡기를 팔 서비스 grab으로 정말 한다 (성완님
    코드)
    python3 fetch_run.py remote --release arm        5 건네기를 팔 서비스 release로 정말 한다
    python3 fetch_run.py remote --stop-after search  1단계만 하고 끝 (search·approach·grab·owner)
    python3 fetch_run.py remote --no-drive           차 바퀴는 안 움직임 (팔·카메라만)
    python3 fetch_run.py remote --dry                팔·차·카메라 없이 순서만 출력

준비: 팔 서비스 + 차 노드, floor_map.json(바닥 보정, 없으면 2단계로 못 넘어감), beacon.py.
워치는 4단계 전에 개발자 모드 "빛 신호 테스트"(60초)를 켠다.

2단계는 간이판이다: 찾은 위치(차 중심 기준)로 제자리에서 돌고, 물건이 팔 받침 앞 24cm에
오도록 차 노드 move로 간다 (한 번에 최대 1m, 보지 않고 감). 깊이 카메라로 보며 맞추는
ObjectApproach(#117)는 차 노드에 아직 연결하지 않았다.
차 노드 장애물 규칙은 그대로라, 높이 3cm 넘는 물건(컵)은 0.40m 앞에서 멈출 수 있다.

부저: 시작 한 번, 단계 성공 두 번(찾기·빛), 끝에 성공 세 번 / 실패 길게 한 번.
Ctrl+C: 팔·차에 stop. 사진은 저장하지 않는다.
"""

import argparse
import dataclasses
import json
import math
import os
import threading
import time

import cv2
import mqtt_tool
import numpy as np
import paho.mqtt.client as mqtt
import rclpy
from geometry_msgs.msg import Twist
from rclpy.qos import DurabilityPolicy, QoSProfile
from ros_robot_controller_msgs.msg import BuzzerState
from sensor_msgs.msg import Imu
from std_msgs.msg import Bool

from car.candidate_check import (
    DEFAULT_LOOK_FROM_M,
    DEFAULT_MAX_CHECKS,
    FloorCandidate,
    is_verified,
    look_goal,
    merge_candidates,
    to_car,
    to_floor,
)
from car.fetch_flow import FetchFlow, FetchState, StepKind, StepResult
from car.floor_map import FloorMaps
from car.gyro_yaw import GyroYaw
from car.object_memory import OdomPose, RememberedObject
from car.object_search import FETCH_SEARCH, SearchConfig

try:  # --front-check에서만 씀 (2026-12-11 실물: 틀려서 안 씀). 차 노드 판에 없으면 끔
    from car.owner_call import owner_in_front as front_check
except ImportError:
    front_check = None
import search_run
from arm_model import ArmModelDetector
from beacon import find_beacon, pixel_to_angle
from obj_wrist import ObjectDetector
from owner_run import (
    APPROACH_TIMEOUT_S,
    APPROACH_TRIES,
    BEACON_CFG,
    LOOKS_PER_VIEW,
    WRIST_HFOV_DEG,
    collect_frames,
    run_owner,
)
from search_run import (
    ARM_CMD,
    ARM_TIMEOUT_S,
    CAR_CMD,
    CAR_TIMEOUT_S,
    COCO_NAMES,
    FLOOR_MAP,
    QUIET,
    Detection,
    Eyes,
    Link,
    beep,
    log,
    run_search,
)

from car.grab_align import AlignKind, GrabAligner, GripMeasure
from car.owner_find import OwnerFindConfig, config_for_place

TEAM_TARGETS = (
    "remote",
    "phone",
    "cup",
    "glasses",
)  # 팀 grab 이름 중 성완님 모델이 아는 것 (안경은 COCO 없음)
# 성완님 모델(my_best) 이름 = 팀 이름 그대로 (COCO처럼 리모컨을 cell phone으로 보지 않음)
ARM_MODEL_NAMES = {
    "remote": ("remote",),
    "phone": ("phone",),
    "cup": ("cup",),
    "glasses": ("glasses",),
    "teddy": ("teddy",),
}
# 시연용 인형: 팀 grab 이름(demo/protocol.py)에는 없어서, 지휘자에게는 remote로 넘기고 찾기만
# teddy로
# 한다.
# 잡기를 건너뛸 때만 쓴다 (팔 grab에 teddy를 보내지 않게).
DEMO_TARGETS = ("teddy",)
DEMO_FLOW_TARGET = "remote"
THROW_BEEP_EVERY_S = 1.0
TURN_HEAD_START_S = 0.3  # 차 노드가 회전을 받아 시작한 뒤 팔을 편다
# 물건이 팔 받침 앞 24cm (성완님 값), 받침은 차 중심 뒤 3cm (floor_map) → 차 중심 앞 21cm.
STOP_FROM_CENTER_M = 0.27 - 0.03  # car/object_approach.py DEFAULT_TARGET_FROM_BASE_M, 받침 -3cm
MAX_MOVE_M = 1.0  # 차 노드 move 상한 (car/motion.py)
MIN_TURN_DEG = 3.0
OBJECT_APPROACH_IN_NODE = True  # #169 차 노드 approach target=object
OBJECT_APPROACH_TIMEOUT_S = 50.0  # 차 노드 최대 40초 + 여유
MIN_MOVE_M = 0.02
GRAB_TIMEOUT_S = 120.0
# 팔 release 시간 제한 60초 + 여유 (#304 뻗고 4초 뒤 놓기는 약 31초, 30초면 답 전에 포기했음)
RELEASE_TIMEOUT_S = 70.0


def car_ok(answer):
    """차 노드가 받아서 끝냈는가 (거절해도 같은 id로 답한다: "…받지 않아요", "못 하는 명령")."""
    if answer is None:
        return False
    msg = answer.get("msg", "")
    return "받" not in msg and "못" not in msg


def approach_object(link, xy, no_drive, dry, odom=None):
    """간이 2단계: 돌고 → 받침 앞 24cm까지 직진."""
    x, y = xy
    bearing = math.degrees(math.atan2(y, x))
    dist = math.hypot(x, y) - STOP_FROM_CENTER_M
    log(
        f"2단계: 물건 앞 {x * 100:.0f}cm 왼쪽 {y * 100:.0f}cm → 회전 {bearing:+.0f}°, 직진"
        f" {dist * 100:.0f}cm"
    )
    if dist < -0.05:
        log("  물건이 이미 너무 가깝다 (뒤로 가기는 하지 않음)")
        return StepResult(False, "too_close")
    if no_drive or dry:
        return StepResult(True)
    if OBJECT_APPROACH_IN_NODE:
        cmd = {
            "cmd": "approach",
            "target": "object",
            "x_cm": round(x * 100, 1),
            "y_cm": round(y * 100, 1),
            "source": "fetch",
        }
        before = odom.now() if odom is not None else None
        answer = link.ask(CAR_CMD, cmd, OBJECT_APPROACH_TIMEOUT_S)
        log(f"  차 노드 물건 앞에 가기 → {answer}")
        if odom is not None:
            log(f"  /odom: {fmt_pose(before)} → {fmt_pose(odom.now())}")
        if answer is None or answer.get("state") != "arrived":
            return StepResult(False, "approach_failed")
        return StepResult(True)
    if odom is not None:
        start = odom.now()
        if abs(bearing) >= MIN_TURN_DEG and not turn_to(link, odom, wrap_deg(start[2] + bearing)):
            return StepResult(False, "turn_failed")
        moved = move_by(link, odom, dist)
        if moved in ("failed", "stuck"):
            return StepResult(False, moved)
        log(f"  인형 앞 도착: {fmt_pose(odom.now())}")
        return StepResult(True)
    if abs(bearing) >= MIN_TURN_DEG:
        answer = link.ask(
            CAR_CMD,
            {"cmd": "turn", "angle_deg": round(bearing, 1), "source": "fetch"},
            CAR_TIMEOUT_S,
        )
        if not car_ok(answer):
            log(f"  ✗ 회전 실패: {answer}")
            return StepResult(False, "turn_failed")
    while dist >= MIN_MOVE_M:
        step = min(dist, MAX_MOVE_M)
        answer = link.ask(
            CAR_CMD, {"cmd": "move", "dist_cm": round(step * 100), "source": "fetch"}, CAR_TIMEOUT_S
        )
        log(f"  move {step * 100:.0f}cm → {answer}")
        if not car_ok(answer):
            return StepResult(False, "move_failed")
        if answer.get("state") == "stopped":
            log("  ⚠ 막혀서 멈춤 (물건 자체를 장애물로 봤을 수 있다) → 팔이 안 닿을 수 있음")
            break
        dist -= step
    return StepResult(True)


FETCH_SIGNAL_TIMEOUT_S = 180.0
# ---- 물어와 시작: 이미 주인 앞인지 보고, 아니면 차 노드 이리 와(#208)를 그대로 쓴다 ----
# 주인 앞에서 시작하면 다가가기는 뺀다. 차가 움직인 양만으로는 주인이 자리를 옮긴 걸 모르니 눈으로
# 본다.
# 워치 빛은 이리 와로 도착하면 꺼지므로 빛 없이, 정면 가까이 큰 사람으로만 본다 (2026-12-11 사용자
# 결정)
FRONT_ARM = (
    {"cmd": "pose", "name": "high_wide"},
    {"cmd": "pan", "pan_deg": 0.0},
    {"cmd": "tilt", "deg": 15.0},
)
FRONT_LOOK_S = 2.5  # 기준(정면 ±20°, 화면 높이 절반, 3장·30%)은 car/owner_call.py owner_in_front
CALL_NODE_TIMEOUT_S = 240.0  # 차 노드 이리 와: 둘러보기 + 다가가기 최대 60초 + 여유
# ---- 후보를 가까이 가서 다시 보기 (car/candidate_check.py) ----
LOOK_TILT_DEG = -30.0  # 손목 30° 숙임: 바닥 약 0.6~1.2m
LOOK_SETTLE_S = 0.5
LOOK_OBSERVE_S = 2.0
MAX_LOOK_PAN_DEG = 60.0


def odom_pose(odom):
    x, y, yaw_deg = odom.now()
    return OdomPose(x, y, math.radians(yaw_deg), 0.0)


def remember_candidate(c, maps, odom, floor):
    """찾기 후보 → 바닥 좌표 (차는 서서 보고 있으니 지금 /odom이 그때 자리)."""
    if maps is None or odom is None or odom.pose is None:
        return
    xy = maps.locate(c.box, c.view.pan_deg, c.view.tilt_deg)
    if xy is None:
        log("    (바닥 위치를 못 셈)")
        return
    x, y, yaw_deg = odom.pose
    fx, fy = to_floor(xy[0], xy[1], OdomPose(x, y, math.radians(yaw_deg), 0.0))
    floor.append(FloorCandidate(fx, fy, c.score))
    log(
        f"    차 기준 앞 {xy[0] * 100:.0f}cm 왼쪽 {xy[1] * 100:.0f}cm → 바닥 ({fx:+.2f}, {fy:+.2f})"
    )


def look_closely(eyes, detector, coco, seconds):
    """멈춰서 seconds 동안 본 (점수들, 가장 높은 검출). 사진은 저장하지 않는다."""
    time.sleep(LOOK_SETTLE_S)
    scores, best, last = [], None, eyes.stamp
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if eyes.jpeg is None or eyes.stamp <= last:
            time.sleep(0.03)
            continue
        last = eyes.stamp
        bgr = cv2.imdecode(np.frombuffer(eyes.jpeg, np.uint8), cv2.IMREAD_COLOR)
        mine = [Detection(n, s, b) for n, s, b in detector.detect_objects(bgr) if n in coco]
        top = max(mine, key=lambda d: d.score) if mine else None
        scores.append(0.0 if top is None else top.score)
        if top is not None and (best is None or top.score > best.score):
            best = top
    return scores, best


def check_candidates(link, eyes, detector, target, maps, odom, floor):
    """후보마다 가까이 가서 팔 카메라로 다시 본다. 진짜면 지금 차 기준 위치, 없으면 None."""
    coco = frozenset(COCO_NAMES[target])
    merged = merge_candidates(floor)
    log(f"=== 후보 {len(floor)}개 → 합쳐서 {len(merged)}개, 점수 높은 것부터 가까이 가서 확인 ===")
    for k, c in enumerate(merged[:DEFAULT_MAX_CHECKS]):
        x, y = to_car(c.x_m, c.y_m, odom_pose(odom))
        log(
            f"후보 {k + 1}: 점수 {c.score:.2f} ({c.views}곳에서 봄), 지금 차 기준 앞"
            f" {x * 100:.0f}cm 왼쪽"
            f" {y * 100:.0f}cm"
        )
        goal = look_goal(x, y, DEFAULT_LOOK_FROM_M, STOP_FROM_CENTER_M)
        if goal is not None:
            cmd = {
                "cmd": "approach",
                "target": "object",
                "x_cm": round(goal[0] * 100, 1),
                "y_cm": round(goal[1] * 100, 1),
                "source": "fetch",
            }
            answer = link.ask(CAR_CMD, cmd, OBJECT_APPROACH_TIMEOUT_S)
            log(f"  {DEFAULT_LOOK_FROM_M * 100:.0f}cm 앞까지 → {answer}")
            if answer is None:
                return None
        x, y = to_car(c.x_m, c.y_m, odom_pose(odom))
        pan = max(-MAX_LOOK_PAN_DEG, min(MAX_LOOK_PAN_DEG, math.degrees(math.atan2(y, x))))
        log(f"  가까이 보기: 앞 {x * 100:.0f}cm 왼쪽 {y * 100:.0f}cm, 받침 {pan:+.0f}°")
        link.ask(ARM_CMD, {"cmd": "pose", "name": "high_wide"}, ARM_TIMEOUT_S)
        link.ask(ARM_CMD, {"cmd": "tilt", "deg": LOOK_TILT_DEG}, ARM_TIMEOUT_S)
        if abs(pan) >= 1.0:
            link.ask(ARM_CMD, {"cmd": "pan", "pan_deg": round(pan, 1)}, ARM_TIMEOUT_S)
        scores, best = look_closely(eyes, detector, coco, LOOK_OBSERVE_S)
        log(f"  점수 {len(scores)}장: {' '.join(f'{s:.2f}' for s in scores)}")
        xy = None
        if is_verified(scores) and best is not None:
            xy = maps.locate(best.box, pan, LOOK_TILT_DEG)
        link.ask(ARM_CMD, {"cmd": "pose", "name": "fold"}, ARM_TIMEOUT_S)
        if xy is not None:
            log(f"  ✓ 진짜! 지금 차 기준 앞 {xy[0] * 100:.0f}cm 왼쪽 {xy[1] * 100:.0f}cm")
            return xy
        log("  ✗ 가까이서 보니 아니다 → 다음 후보")
    log("확인된 후보 없음")
    return None


# 기억한 자리로 돌아가기 (/odom: 바퀴 + 자이로)
SPOT_REACHED_M = 0.10
SPOT_TRIES = 3
HEADING_OK_DEG = 4.0
HEADING_TRIES = 3
ODOM_SETTLE_S = 0.5


def wrap_deg(a):
    return (a + 180.0) % 360.0 - 180.0


class Odom:
    """차 위치 어림 (x, y m · yaw 도). 시작한 자리가 0.

    /odom은 보낸 속도를 쌓은 값이라(Hiwonder odom_publisher) 바퀴가 미끄러지면 방향이 틀어진다.
    그래서 방향은 /imu 자이로(car/gyro_yaw.py, 멈춰 있을 때 치우침 빼기)로 쌓고, 앞·옆 거리만
    /odom의 속도(차 기준)를 그 방향으로 돌려 쌓는다 (2026-12-07). 자이로가 없으면 보낸 회전 속도.
    """

    def __init__(self, node):
        self.pose = None
        self._gyro = GyroYaw(sign=1.0)
        self._x = self._y = self._yaw = 0.0
        self._last = None
        node.create_subscription(Imu, "/imu", self._on_imu, 50)
        # /odom 대신 차 노드가 보내는 바퀴 명령을 쌓는다. /odom도 보낸 속도를 쌓은 값인데, 바퀴
        # 프로그램을
        # 다시 켠 뒤 속도가 0으로만 나와 회전을 못 쟀다 (2026-12-08: 차 노드 자이로 +65°, 여기 0°)
        node.create_subscription(Twist, "/controller/cmd_vel", self._on, 50)

    def _on_imu(self, m):
        self._gyro.on_imu(m.angular_velocity.z, time.monotonic())

    def _on(self, m):
        now = time.monotonic()
        vx, vy, wz = m.linear.x, m.linear.y, m.angular.z
        if self._last is not None:
            dt = min(now - self._last, 0.2)
            moving = bool(vx or vy or wz)
            rate = self._gyro.rate(now, moving, commanded=wz)
            self._yaw += (wz if rate is None else rate) * dt
            c, s = math.cos(self._yaw), math.sin(self._yaw)
            self._x += (c * vx - s * vy) * dt
            self._y += (s * vx + c * vy) * dt
        self._last = now
        self.pose = (self._x, self._y, math.degrees(self._yaw))

    def now(self):
        time.sleep(ODOM_SETTLE_S)  # 멈춘 뒤 값이 자리 잡게
        return self.pose


def pose_as_odom(pose):
    """Odom.pose (x m, y m, 방향 도) → OdomPose (지금 시각)."""
    return OdomPose(pose[0], pose[1], math.radians(pose[2]), time.monotonic())


def fmt_pose(pose):
    return "없음" if pose is None else f"x {pose[0]:+.2f}m y {pose[1]:+.2f}m 방향 {pose[2]:+.0f}°"


def turn_to(link, odom, target_yaw):
    """/odom 방향이 target_yaw가 될 때까지 돌기 (덜 돌면 다시)."""
    for _ in range(HEADING_TRIES):
        pose = odom.now()
        err = wrap_deg(target_yaw - pose[2])
        if abs(err) <= HEADING_OK_DEG:
            return True
        answer = link.ask(
            CAR_CMD, {"cmd": "turn", "angle_deg": round(err, 1), "source": "fetch"}, CAR_TIMEOUT_S
        )
        log(f"  회전 {err:+.0f}° → {answer}")
        if not car_ok(answer):
            return False
    pose = odom.now()
    return abs(wrap_deg(target_yaw - pose[2])) <= HEADING_OK_DEG * 2


MOVE_TRIES = 3
MOVE_DONE_M = 0.03
# 차 노드 move는 느려져도 간 거리로 끝낸다 (예상 시간 x 3.5 + 1초, 1m면 약 18.5초, 2026-12-16)
MOVE_TIMEOUT_S = 25.0
NO_PROGRESS_M = 0.02


def move_by(link, odom, dist_m):
    """앞으로 dist_m. 차 노드는 명령보다 덜 간다 (2026-12-04: 20cm → 11cm) → /odom으로 재고 남은
    만큼
    다시.

    돌려줌: "ok" · "blocked"(장애물로 멈춤) · "stuck"(명령을 보냈는데 안 움직임) · "failed"
    """
    left = dist_m
    for _ in range(MOVE_TRIES):
        if left < MOVE_DONE_M:
            return "ok"
        before = odom.now()
        step = min(left, MAX_MOVE_M)
        answer = link.ask(
            CAR_CMD,
            {"cmd": "move", "dist_cm": round(step * 100), "source": "fetch"},
            MOVE_TIMEOUT_S,
        )
        after = odom.now()
        moved = math.hypot(after[0] - before[0], after[1] - before[1])
        log(
            f"  move {step * 100:.0f}cm → 실제 {moved * 100:.0f}cm"
            f" ({answer.get('state') if answer else None})"
        )
        if not car_ok(answer):
            return "failed"
        if moved < NO_PROGRESS_M:
            if left < dist_m - NO_PROGRESS_M:
                # 앞 장애물 0.70m 안에서 차 노드가 감속 → 같은 시간에 거의 못 간다 (2026-12-04:
                # 56→14→1cm)
                log("  → 앞에 가까이 왔다 (장애물 감속), 여기서 멈춤")
                return "blocked"
            log(
                "  ⚠ 바퀴가 안 움직임 (/odom 그대로) → 앞이 바로 막혔거나 바퀴 멈춤,"
                " 상황판 바퀴 시험·전원 확인"
            )
            return "stuck"
        if answer.get("state") == "stopped":
            log("  ⚠ 막혀서 멈춤")
            return "blocked"
        left -= moved
    return "ok"


# 차 노드 approach는 앞이 막혀 1초 넘게 서 있어도 arrived로 답한다. 2026-12-07 실물: 출발하자마자
# 막혀
# 한 칸도 안 갔는데 "사용자 앞에 왔어요"가 왔다 → 실제로 간 거리(보낸 속도 기준)를 보고 판단한다.
# /odom은 보낸 속도를 쌓은 값이라 "막혀서 안 보냄"은 잡지만 바퀴가 헛도는 것은 못 잡는다.
MOVED_MIN_M = 0.05


# 빛 대신 손목 카메라로 사람 찾기 (2026-12-07: 시연 장소의 창문·전등 깜빡임을 워치로 착각해 다른
# 쪽으로
# 감).
# 주인을 가르지 못한다: 한 사진에서 가장 크게(가깝게) 보이는 사람을 고른다.
PERSON_MIN_SCORE = 0.5
PERSON_MIN_FRAMES = 3  # 1.2초(약 10장) 중 이만큼 보여야 사람으로 본다 (한두 장 착각 거르기)


# 사람 안의 빛만 워치로 본다 (2026-12-07). 초록 빛은 손목 카메라에서 하얗게 날아가 색으로는 못
# 가렸다
# (켜진 색 B·G·R 모두 약 250). 창문·전등 깜빡임은 사람 몸에 붙어 있지 않다.
# 사람 "근처": 상자를 양옆으로 폭만큼, 위아래로 높이의 30%씩 넓혀 본다 (팔을 벌리거나 사람 옆에 든
# 손목)
BEACON_PERSON_SIDE = 1.0
BEACON_PERSON_MARGIN = 0.3
BEACON_PERSON_FRAMES = 3  # 사람은 모은 사진 중 이만큼(고르게 뽑아)에서 찾는다


def beacon_on_person(detector, frames, x_px, y_px):
    """깜빡이는 점이 사람 근처(넓힌 상자 안)에 있나. (안에 있나?, 본 사람 수)"""
    picks = np.linspace(0, len(frames) - 1, BEACON_PERSON_FRAMES).round().astype(int)
    people = 0
    for i in sorted(set(picks.tolist())):
        for name, score, (x0, y0, x1, y1) in detector.detect_objects(frames[i]):
            if name != "person" or score < PERSON_MIN_SCORE:
                continue
            people += 1
            mx, my = (x1 - x0) * BEACON_PERSON_SIDE, (y1 - y0) * BEACON_PERSON_MARGIN
            if x0 - mx <= x_px <= x1 + mx and y0 - my <= y_px <= y1 + my:
                return True, people
    return False, people


SLIDE_STEP_S = 0.2  # 빛 창을 미는 간격
CHUNK_S = 0.4  # 사진을 이만큼씩 더 모으며 새 창을 본다 (빨리 찾으면 바로 끝)


def look_beacon_sliding(eyes, start, window_s, total_s):
    """total_s까지 사진을 모으며 window_s 창을 SLIDE_STEP_S씩 밀어 find_beacon. (결과, 그 창 사진,
    모은 사진
    수)

    카메라(약 9장/초)와 워치 깜빡임(2Hz)의 박자가 어긋나는 구간에서는 판정이 떨어진다. 같은 사진에서
    창을 밀면 박자가 맞는 구간을 고른다 (2026-12-08 정면 2.5m: 3.6초 한 곳에서 첫 1.2초 5/12 →
    밀어보기
    11/12, 기준은 그대로라 엉뚱한 깜빡임이 더 잡히지 않음).
    """
    frames, times = collect_frames(eyes, start, window_s, color=True)
    next_from = times[0] if times else start
    last = None
    while True:
        while times and next_from + window_s <= times[-1] + 1e-6:
            idx = [i for i, t in enumerate(times) if next_from <= t < next_from + window_s]
            res = find_beacon(
                [frames[i] for i in idx],
                [times[i] for i in idx],
                hfov_deg=WRIST_HFOV_DEG,
                cfg=BEACON_CFG,
            )
            last = res
            if res.found:
                return res, [frames[i] for i in idx], len(frames)
            next_from += SLIDE_STEP_S
        if not times or times[-1] - times[0] >= total_s - 1e-6:
            return last, frames, len(frames)
        more, more_t = collect_frames(eyes, time.monotonic(), CHUNK_S, color=True)
        # 새로 모을 때 직전 마지막 사진이 한 번 더 들어올 수 있다 (같은 시각은 버림)
        fresh = [i for i, t in enumerate(more_t) if t > times[-1]]
        frames += [more[i] for i in fresh]
        times += [more_t[i] for i in fresh]
        if not more:
            return last, frames, len(frames)


def make_beacon_person_look(detector):
    """OwnerFind의 눈: 워치 빛 + 그 빛이 사람 안에 있는지. (찾음?, 화면 각도, 설명)"""

    def look(eyes, start, seconds):
        count, total, off_person = 0, seconds * LOOKS_PER_VIEW, None
        while total > 0:
            t0 = time.monotonic()
            res, frames, n = look_beacon_sliding(eyes, start, seconds, total)
            count += n
            if res is None or not res.found:
                break
            inside, people = beacon_on_person(detector, frames, res.x_px, res.y_px)
            if inside:
                return True, res.angle_deg, f"사람 안의 빛 {res.hz:.1f}Hz, {count}장"
            off_person = off_person or (res, people)
            total -= time.monotonic() - max(t0, start)
            start = time.monotonic()
        if off_person is not None:
            # 앉은 사람은 팔 카메라에 사람으로 잘 안 잡혀 진짜 빛도 버려졌다 (2026-12-08). 돈 뒤
            # 다시
            # 보기가
            # 빛을 한 번 더 확인하고, 없으면 착각으로 보고 남은 곳을 둘러보니 그쪽을 믿는다
            res, people = off_person
            return (
                True,
                res.angle_deg,
                f"빛 {res.hz:.1f}Hz (사람 근처 아님, 사람 {people}명 봄) → 돌아서 다시 확인",
            )
        return False, 0.0, f"빛 없음 ({count}장)"

    return look


def make_person_look(detector):
    """OwnerFind의 눈을 사람 찾기로. (찾음?, 화면 각도, 설명)"""

    def look(eyes, start, seconds):
        while time.monotonic() < start:
            time.sleep(0.02)
        xs, scores, width, frames, last = [], [], None, 0, 0.0
        end = start + seconds
        while time.monotonic() < end:
            if eyes.jpeg is None or eyes.stamp <= last:
                time.sleep(0.02)
                continue
            last = eyes.stamp
            bgr = cv2.imdecode(np.frombuffer(eyes.jpeg, np.uint8), cv2.IMREAD_COLOR)
            if bgr is None:
                continue
            frames += 1
            width = bgr.shape[1]
            people = [
                (s, b)
                for n, s, b in detector.detect_objects(bgr)
                if n == "person" and s >= PERSON_MIN_SCORE
            ]
            if people:
                score, box = max(people, key=lambda p: (p[1][2] - p[1][0]) * (p[1][3] - p[1][1]))
                xs.append((box[0] + box[2]) / 2)
                scores.append(score)
        if len(xs) < PERSON_MIN_FRAMES:
            return False, 0.0, f"사람 없음 ({len(xs)}/{frames}장)"
        angle = pixel_to_angle(float(np.median(xs)), width, WRIST_HFOV_DEG)
        return True, angle, f"사람 {len(xs)}/{frames}장, 점수 최고 {max(scores):.2f}"

    return look


def person_boxes(detector, bgr):
    """사진 한 장에서 사람 상자들 [(x0, y0, x1, y1)]."""
    return [
        b for n, s, b in detector.detect_objects(bgr) if n == "person" and s >= PERSON_MIN_SCORE
    ]


def pick_owner(boxes, ref_x):
    """사람 상자 중 가로 위치 ref_x(빛 또는 화면 가운데)에 가장 가까운 사람. 없으면 None.

    상자 안에 ref_x가 들어 있으면 거리 0이고, 그런 사람이 여럿이면 상자 가운데가 더 가까운 쪽.
    """
    if not boxes:
        return None
    return min(
        boxes, key=lambda b: (max(b[0] - ref_x, 0.0, ref_x - b[2]), abs((b[0] + b[2]) / 2 - ref_x))
    )


def near_beacon(box, beacon_x):
    """빛이 사람 "근처"인가: 상자를 양옆으로 폭만큼 넓혀 본다 (beacon_on_person과 같은 기준,
    가로만)."""
    x0, _, x1, _ = box
    side = (x1 - x0) * BEACON_PERSON_SIDE
    return x0 - side <= beacon_x <= x1 + side


def make_owner_verify_look(detector):
    """돈 뒤 다시 보기: 빛을 다시 찾아 빛에 가장 가까운 사람 쪽 각도. (찾음?, 화면 각도, 설명)

    사람이 여럿이면 가장 큰(가까운) 사람이 아니라 워치 빛을 가진 사람을 고른다 (2026-12-07 실물:
    가장
    큰
    사람을 골라 다른 사람에게 감). 빛은 1.2초에 약 25~57%만 잡혀서, 끝내 못 보면 방금 빛 쪽으로
    돌았으니
    화면 가운데에 가장 가까운 사람으로 본다. 빛은 보이는데 근처에 사람이 안 잡히면 빛 방향을 쓴다.
    """

    def look(eyes, start, seconds):
        res, frames, _ = look_beacon_sliding(eyes, start, seconds, seconds * LOOKS_PER_VIEW)
        beacon = res if res is not None and res.found else None
        if not frames:
            return False, 0.0, "사진 없음"
        width = frames[0].shape[1]
        ref_x = beacon.x_px if beacon is not None else width / 2
        xs, seen = [], []
        for bgr in frames:
            boxes = person_boxes(detector, bgr)
            seen.append(len(boxes))
            box = pick_owner(boxes, ref_x)
            if box is not None and (beacon is None or near_beacon(box, beacon.x_px)):
                xs.append((box[0] + box[2]) / 2)
        if len(xs) >= PERSON_MIN_FRAMES:
            angle = pixel_to_angle(float(np.median(xs)), width, WRIST_HFOV_DEG)
            how = (
                f"빛({beacon.angle_deg:+.0f}°) 가진 사람"
                if beacon is not None
                else "빛 못 봄 → 가운데 사람"
            )
            return True, angle, f"{how} {len(xs)}/{len(frames)}장"
        if beacon is not None:
            return True, beacon.angle_deg, f"빛 {beacon.hz:.1f}Hz, 근처 사람 안 잡힘 → 빛 방향"
        bright = float(np.mean([f.mean() for f in frames]))
        return (
            False,
            0.0,
            (
                f"빛·사람 없음 ({len(xs)}/{len(frames)}장, 사람 최대 {max(seen)}명, "
                f"크기 {frames[0].shape}, 밝기 {bright:.0f}, 빛 판정 {res.reason if res else '-'})"
            ),
        )

    return look


def approach_person(link, odom, no_drive, dry, detector=None):
    """빛 없이 차 카메라로 가장 가까운 사람에게 다가가기. 실제로 움직였을 때만 성공."""
    log("차: 빛 없이 가장 가까운 사람에게 다가가기 (차 노드 approach)")
    if no_drive or dry:
        log("  (다가가기 건너뜀)")
        return True
    # 칩은 한 프로그램만 연다: 차 노드가 사람을 보며 다가가도록 잠깐 내려놓는다
    if detector is not None:
        detector.close()
    try:
        return _approach_steps(link, odom)
    finally:
        if detector is not None:
            detector.open()


def _approach_steps(link, odom):
    start = odom.now()
    for k in range(APPROACH_TRIES):
        before = odom.now()
        answer = link.ask(
            CAR_CMD, {"cmd": "approach", "target": "user", "source": "fetch"}, APPROACH_TIMEOUT_S
        )
        after = odom.now()
        step_m = math.hypot(after[0] - before[0], after[1] - before[1])
        log(f"  답 {k + 1}: {answer} / 이번에 {step_m * 100:.0f}cm 감")
        if answer is None:
            return False
        if answer.get("state") in ("arrived", "stopped"):
            break
    total = math.hypot(after[0] - start[0], after[1] - start[1])
    if total < MOVED_MIN_M:
        log(
            f"  ✗ '도착'이라는데 {total * 100:.0f}cm밖에 안 감 → 출발하자마자 막힘(또는 이미 사람"
            f" 앞)"
        )
        return False
    log(f"  ✓ 모두 {total * 100:.0f}cm 가서 멈춤")
    return True


def return_to_spot(link, odom, spot, no_drive):
    """시연 4단계 대신: 이리 와로 섰던 자리로 돌아가 주인 쪽을 본다 (워치 빛 없이)."""
    log(f"기억한 자리로: {fmt_pose(spot)} / 지금 {fmt_pose(odom.pose)}")
    if no_drive:
        return StepResult(True)
    for _ in range(SPOT_TRIES):
        x, y, _yaw = odom.now()
        dx, dy = spot[0] - x, spot[1] - y
        dist = math.hypot(dx, dy)
        log(f"  남은 거리 {dist * 100:.0f}cm")
        if dist < SPOT_REACHED_M:
            break
        if not turn_to(link, odom, math.degrees(math.atan2(dy, dx))):
            return StepResult(False, "turn_failed")
        moved = move_by(link, odom, dist)
        if moved in ("failed", "stuck"):
            return StepResult(False, moved)
        if moved == "blocked":
            log("  → 여기서 주인 쪽을 본다")
            break
    log("주인 쪽 바라보기")
    ok = turn_to(link, odom, spot[2])
    log(f"  도착: {fmt_pose(odom.now())} (목표 {fmt_pose(spot)})")
    return StepResult(ok, "" if ok else "turn_failed")


def raise_arm_front(link):
    """이리 와 둘러보기 첫 자리와 같은 자세: 팔 high_wide, 받침 가운데, 손목 15° 위."""
    link.ask(
        ARM_CMD, {"cmd": "camera", "on": True, "exposure": "auto"}, 10
    )  # 사람 찾기는 자동 밝기
    for cmd in FRONT_ARM:
        answer = link.ask(ARM_CMD, cmd, ARM_TIMEOUT_S)
        if not answer or answer.get("result") != "pose_ok":
            log(f"  팔 {cmd} 답: {answer}")
            return False
    return True


def owner_in_front(eyes, detector):
    """손목 사진을 FRONT_LOOK_S 동안 모아 정면 가까이 사람이 자주 보이면 주인 앞이다."""
    frames, _ = collect_frames(eyes, time.monotonic(), FRONT_LOOK_S, color=True)
    check = front_check(frames, lambda bgr: person_boxes(detector, bgr))
    log(
        f"  정면 가까이 사람 {check.hits}/{check.frames}장 →"
        f" {'주인 앞' if check.in_front else '주인 앞 아님'}"
    )
    return check.in_front


def call_by_node(link, buzzer):
    """차 노드에 이리 와(approach user)를 보내고 끝날 때까지 기다린다. 도착하면 True."""
    beacon_cue(buzzer, "이리 와")
    answer = link.ask(
        CAR_CMD,
        {"cmd": "approach", "target": "user", "source": "fetch", "keep_arm": True},
        CALL_NODE_TIMEOUT_S,
    )
    log(f"  차 노드 이리 와 답: {answer}")
    # 차 노드는 끝나면 팔을 접고 손목 카메라도 끌 수 있다 → 찾기를 위해 다시 켠다
    link.ask(ARM_CMD, {"cmd": "camera", "on": True, "exposure": "auto"}, 10)
    return answer is not None and answer.get("state") == "arrived"


def start_at_owner(link, eyes, detector, buzzer, dry, front_check=False):
    """물어와 시작: 주인 앞이면 그대로, 아니면 차 노드 이리 와. 주인 앞에 섰으면 True."""
    if dry:
        log("주인 앞 확인: 건너뜀 (--dry)")
        return True
    log("=== 주인 앞인지 보기 ===" if front_check else "주인 앞 확인 건너뜀: 늘 이리 와부터")
    if (
        front_check
        and globals()["front_check"] is not None
        and raise_arm_front(link)
        and owner_in_front(eyes, detector)
    ):
        log("→ 이미 주인 앞: 이리 와 건너뜀")
        return True
    log("=== 이리 와 (차 노드): 빛을 찾아 주인 앞으로 ===")
    # Hailo 칩은 한 프로그램만 열 수 있다: 차 노드가 쓰는 동안 놓고, 끝나면(차 노드도 놓음) 다시
    # 연다
    detector.close()
    try:
        return call_by_node(link, buzzer)
    finally:
        reopen_detector(detector)


CHIP_REOPEN_TRIES = 20
CHIP_REOPEN_WAIT_S = 0.5


def reopen_detector(detector):
    """차 노드가 칩을 놓은 직후에는 아직 안 풀려 있을 수 있다 (HAILO_OUT_OF_PHYSICAL_DEVICES,
    2026-12-11)."""
    for attempt in range(1, CHIP_REOPEN_TRIES + 1):
        try:
            detector.open()
            return
        except Exception as err:  # 칩이 아직 차 노드에 잡혀 있음
            if attempt == CHIP_REOPEN_TRIES:
                raise
            log(
                f"  칩 다시 열기 {attempt}번 실패 ({type(err).__name__}), {CHIP_REOPEN_WAIT_S}초 뒤"
                f" 다시"
            )
            time.sleep(CHIP_REOPEN_WAIT_S)


PING_TOPIC = f"watchout/cars/{search_run.CAR}/ping/fetch-run"
PING_EVERY_S = 1.0


def keep_link_alive(link):
    """시험: 폰 대신 이 도구가 1초마다 확인 편지를 보낸다 (폰 없이 워치만으로 시험).

    차 노드는 편지가 3초 끊기면 스스로 멈춘다. 이 도구가 죽으면 편지도 끊겨 차가 멈춘다.
    """
    while True:
        payload = json.dumps({"ts": int(time.time() * 1000), "every_ms": int(PING_EVERY_S * 1000)})
        link.client.publish(PING_TOPIC, payload, qos=0)
        time.sleep(PING_EVERY_S)


def wait_fetch_signal(timeout_s):
    """시연: 폰 앱 🎮 가져오기 버튼(grab 명령)을 "물어와" 신호로 기다린다.

    앱에 물어와가 아직 없어서 대신 쓴다. 차 노드는 grab을 "못 하는 명령"으로 답만 하고 움직이지
    않는다.
    """
    got = threading.Event()

    def on_message(client, userdata, msg):
        try:
            data = json.loads(msg.payload)
        except ValueError:
            return
        if isinstance(data, dict) and data.get("cmd") == "grab":
            log(f"  물어와 신호 받음: {data.get('target')} 버튼 ({data.get('source')})")
            got.set()

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="fetch-run-signal")
    client.on_message = on_message
    mqtt_tool.connect(client)
    client.subscribe(CAR_CMD, 1)
    client.loop_start()
    try:
        log(f"📱 폰 🎮 가져오기 버튼(아무 물건)을 누르면 물어와 시작 (최대 {timeout_s:.0f}초)")
        return got.wait(timeout_s)
    finally:
        client.loop_stop()
        client.disconnect()


def beacon_cue(buzzer, why):
    """워치 빛 신호를 켤 때라고 알린다 (높은 삐 세 번). 시험 화면은 60초 뒤 꺼져서 지금 켜야
    한다."""
    log(f"📣 워치 빛 신호를 켜세요 ({why})")
    if QUIET:
        return
    m = BuzzerState()
    m.freq, m.on_time, m.off_time, m.repeat = 2400, 0.1, 0.1, 3
    buzzer.publish(m)


def turn_away_and_wait(link, buzzer, angle_deg, wait_s, no_drive, raise_arm=False, odom=None):
    """시연: 주인을 등지고 서서(물어와) 던질 시간을 준다. raise_arm이면 도는 동안 팔을 high_wide로
    편다."""
    # 팔이 움직이는 동안(working) 차 노드는 새 명령을 거절한다 (#122) → 회전을 먼저 보내고 팔은 바로
    # 뒤에.
    # 이미 시작한 회전은 끝까지 간다.
    arm = None
    if angle_deg:
        log(f"주인을 등지기: 제자리 회전 {angle_deg:+.0f}°")
        if not no_drive:
            start = odom.now() if odom is not None else None
            turn_cmd = {"cmd": "turn", "angle_deg": angle_deg, "source": "fetch"}
            turn = threading.Thread(
                target=lambda: log(f"  답: {link.ask(CAR_CMD, turn_cmd, CAR_TIMEOUT_S)}")
            )
            turn.start()
            time.sleep(TURN_HEAD_START_S)
    if raise_arm and not no_drive:
        log("팔 펴기 (high_wide) — 도는 동안 같이")
        arm = threading.Thread(
            target=lambda: log(
                f"  팔 답: {link.ask(ARM_CMD, {'cmd': 'pose', 'name': 'high_wide'}, 60)}"
            )
        )
        arm.start()
    if angle_deg and not no_drive:
        turn.join()
    if arm is not None:
        arm.join()
    if angle_deg and not no_drive and start is not None:
        # 차 노드가 자이로로 돈 각도를 맞춘다 (2026-12-07). /odom은 보낸 속도를 쌓은 값이라
        # 그걸로 "마저 돌기"를 하면 오히려 틀어진다 → 기록만 남긴다
        now = odom.now()
        log(f"  돈 뒤 (자이로 방향): {fmt_pose(now)}")
        turned = now[2] - start[2]
        if abs(turned) < search_run.STALL_RATIO * abs(angle_deg):
            log(f"  ✗ 바퀴 멈춤: {angle_deg:+.0f}° 돌라고 했는데 자이로로 {turned:+.1f}°")
            raise search_run.WheelStall(f"{angle_deg:+.0f}° → {turned:+.1f}°")
    if wait_s > 0:
        log(f"던지세요! {wait_s:.0f}초 기다림")
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            if QUIET:
                time.sleep(max(0.0, end - time.monotonic()))
                break
            m = BuzzerState()
            m.freq, m.on_time, m.off_time, m.repeat = 2400, 0.05, 0.05, 1
            buzzer.publish(m)
            time.sleep(min(THROW_BEEP_EVERY_S, max(0.0, end - time.monotonic())))
        log("찾기 시작")


def grab(link, target, mode, dry):
    if mode == "skip" or dry:
        log("3단계 잡기: 건너뜀 (잡았다고 침)")
        return StepResult(True)
    cmd = {"cmd": "grab", "target": target, "x_cm": round(STOP_FROM_CENTER_M * 100), "y_cm": 0}
    log(f"3단계 잡기: {cmd}")
    answer = link.ask(ARM_CMD, cmd, GRAB_TIMEOUT_S)
    log(f"  답: {answer}")
    if answer is not None and answer.get("result") == "picked":
        return StepResult(True)
    if answer is None:
        return StepResult(False, "timeout")
    return StepResult(False, str(answer.get("reason", "failed")), retry=bool(answer.get("retry")))


MEASURE_TIMEOUT_S = 70.0  # 팔 서비스 measure 시간 제한 60초 + 여유
ALIGN_CAR_TIMEOUT_S = 20.0  # 차가 맞추려고 한 번 움직일 때까지


def align_then_grab(link, target, mode, dry):
    """잡기 전에 팔이 잰 방향·어긋남으로 차를 한 번씩 맞추고 잡는다 (성완님 measure).

    팔이 measure를 모르면(옛 팔 서비스, bad_command) 예전처럼 바로 grab.
    """
    if mode == "skip" or dry:
        return grab(link, target, mode, dry)
    aligner = GrabAligner()
    while True:
        answer = link.ask(ARM_CMD, {"cmd": "measure", "target": target}, MEASURE_TIMEOUT_S)
        log(f"  재기: {answer}")
        if answer is not None and answer.get("reason") == "bad_command":
            log("  팔이 measure를 아직 몰라요 → 맞추지 않고 바로 잡기")
            return grab(link, target, mode, dry)
        step = aligner.next_step(GripMeasure.from_reply(answer))
        if step.kind is AlignKind.GRAB:
            log(f"  맞춤 끝 (차 {aligner.moves}번 움직임) → 잡기")
            return grab(link, target, mode, dry)
        if step.kind is AlignKind.GIVE_UP:
            log(f"  맞추기 그만: {step.reason} → 그래도 한 번 잡아 봄")
            return grab(link, target, mode, dry)
        field = "angle_deg" if step.kind is AlignKind.TURN else "dist_cm"
        cmd = {"cmd": step.kind.value, field: round(step.value, 1), "source": "fetch"}
        car_answer = link.ask(CAR_CMD, cmd, ALIGN_CAR_TIMEOUT_S)
        log(f"  맞추기 {cmd['cmd']} {cmd[field]:+.1f} → {car_answer}")
        if car_answer is None:  # 막혀 서도(stopped) 다시 재 보면 된다
            return StepResult(False, "align_failed")


def release(link, mode, dry):
    if mode == "skip" or dry:
        log("5단계 건네기: 건너뜀 (건넸다고 침)")
        return StepResult(True)
    log("5단계 건네기: release (물건을 당기면 놓는다)")
    answer = link.ask(ARM_CMD, {"cmd": "release"}, RELEASE_TIMEOUT_S)
    log(f"  답: {answer}")
    if answer is not None and answer.get("result") == "released":
        return StepResult(True)
    return StepResult(False, "holding")


class AtOwner:
    """차 노드가 알리는 "주인 앞(이리 와로 선 자리에서 안 움직임)". 못 들었으면 None."""

    def __init__(self, node):
        self.value = None
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        node.create_subscription(Bool, "/watchout/at_owner", self._on, latched)

    def _on(self, msg):
        self.value = bool(msg.data)


class HomeDocked:
    """차 노드가 알리는 "집(주차 자리)에 있음" (#208). 못 들었으면 None (집이 아닌 것으로 본다)."""

    def __init__(self, node):
        self.value = None
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        node.create_subscription(Bool, "/watchout/home_docked", self._on, latched)

    def _on(self, msg):
        self.value = bool(msg.data)


CAR_FALL = CAR_CMD.rsplit("/", 1)[0] + "/fall"  # watchout/cars/{id}/fall (폰 → 차 낙상 의심)
FALL_EXIT_CODE = 4


def watch_fall(link):
    """낙상 신호가 오면 물어와를 바로 그만둔다. 차 노드가 든 물건을 내려놓고 낙상을 확인한다.

    팔·바퀴에 아무것도 보내지 않는다: stop을 보내면 차 노드의 내려놓기까지 멈춘다.
    프로세스가 끝나면 헤일로 칩이 풀려 차 노드가 자세 모델을 연다 (차 노드는 6초까지 기다림).
    """

    def on_fall(client, userdata, msg):
        log("🚨 낙상 신호 → 물어와 그만 (차 노드가 물건을 내려놓고 낙상 확인)")
        os._exit(FALL_EXIT_CODE)

    link.client.message_callback_add(CAR_FALL, on_fall)
    link.client.subscribe(CAR_FALL, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", choices=TEAM_TARGETS + DEMO_TARGETS)
    ap.add_argument(
        "--turn-away",
        type=float,
        default=0.0,
        help="시작할 때 차를 이만큼 돌림 (주인을 등지기, 180)",
    )
    ap.add_argument(
        "--throw-wait", type=float, default=0.0, help="돈 뒤 던질 시간 (초, 1초마다 삐)"
    )
    ap.add_argument(
        "--call-first",
        action="store_true",
        help="시연: 먼저 이리 와(빛 보고 주인 앞으로) 한 뒤 물어와",
    )
    ap.add_argument(
        "--call-node",
        action="store_true",
        help="시연: 앞에 주인이 있으면 바로, 없으면 차 노드 이리 와(#208) 뒤 물어와 (--call-first"
        " 대신)",
    )
    ap.add_argument(
        "--beacon-person",
        action="store_true",
        help="워치 빛이 사람 안에 있을 때만 (창문·전등 거르기)",
    )
    ap.add_argument(
        "--no-beacon", action="store_true", help="이리 와를 빛 대신 손목 카메라로 사람 찾기로"
    )
    ap.add_argument(
        "--front-check",
        action="store_true",
        help="시작할 때 손목 카메라로 주인 앞인지 보기 (2026-12-11 실물: 2m 사람도 크게 보여 틀림)",
    )
    ap.add_argument(
        "--keep-link",
        action="store_true",
        help="시험: 폰 대신 확인 편지를 보냄 (폰 연결이 들쭉날쭉할 때)",
    )
    ap.add_argument(
        "--wait-signal",
        action="store_true",
        help="시연: 이리 와 뒤 폰 가져오기 버튼을 물어와 신호로 기다림",
    )
    ap.add_argument(
        "--return-to-spot",
        action="store_true",
        help="시연: 4단계를 빛 대신 이리 와로 섰던 자리로 돌아가기로",
    )
    ap.add_argument(
        "--model",
        choices=("arm", "coco"),
        default="arm",
        help="찾기·다시 보기 모델: arm 성완님 손목 학습 모델(기본, 2026-12-15) / coco 예전 일반"
        " 모델",
    )
    ap.add_argument("--grab", choices=("skip", "arm"), default="skip")
    ap.add_argument("--release", choices=("skip", "arm"), default="skip")
    ap.add_argument("--stop-after", choices=("search", "approach", "grab", "owner"))
    ap.add_argument("--no-car-turn", action="store_true")
    ap.add_argument("--all-around", action="store_true", help="찾기에서 차를 돌려 세 방향 다 보기")
    ap.add_argument("--no-drive", action="store_true")
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()
    if args.model == "arm":
        # search_run·fetch_run이 같은 표를 본다 → 그 자리에서 성완님 모델 이름으로 바꾼다
        COCO_NAMES.clear()
        COCO_NAMES.update(ARM_MODEL_NAMES)
    elif args.target == "glasses":
        raise SystemExit("안경은 성완님 모델(--model arm)로만 찾는다")
    if args.call_node:
        args.call_first = True  # 주인 앞 자리 기억·돌아가기·팔 펴기는 같이 쓴다

    # 기본은 차 방향 3곳(0°·120°·240°). 2곳이면 차 바로 옆·뒤를 놓친다 (2026-12-04 실물)
    # 다 둘러보며 후보를 모으고 가까이 가서 다시 본다 (점수만으로는 착각을 못 가름, 2026-12-04)
    # 물어와: 주인을 등지고 서니 앞쪽만 (FETCH_SEARCH). --all-around면 세 방향 다
    search_cfg = SearchConfig(collect_all=True) if args.all_around else FETCH_SEARCH
    owner_cfg = OwnerFindConfig(car_turns=0) if args.no_car_turn else OwnerFindConfig()
    if args.no_beacon or args.beacon_person:
        # 사람은 폭이 넓어 보는 자리마다 가운데가 ±10°쯤 흔들린다. 5°로 맞추며 다시 보면 세 번
        # 오락가락했고
        # (약 23초), 15° 안이면 그냥 가게 하니 사람이 -14.5°에 있는데 곧장 가서 2m 앞에서 옆으로
        # 빗나갔다
        # (2026-12-07 실물) → 돈 뒤 한 번 본 사람 쪽으로 마저 돌고, 다시 보지 않고 바로 다가간다
        owner_cfg = dataclasses.replace(owner_cfg, max_rechecks=0)
    maps = FloorMaps.load(FLOOR_MAP) if FLOOR_MAP.exists() else None
    log(f"가져오기: {args.target}, 바닥 보정 {'있음' if maps else '없음 (2단계로 못 넘어감)'}")
    stop_after = {
        "search": StepKind.SEARCH,
        "approach": StepKind.APPROACH_OBJECT,
        "grab": StepKind.GRAB,
        "owner": StepKind.GO_TO_OWNER,
    }.get(args.stop_after)

    rclpy.init()
    node = rclpy.create_node("fetch_run")
    buzzer = node.create_publisher(BuzzerState, "/ros_robot_controller/set_buzzer", 1)
    eyes = Eyes(node)
    odom = Odom(node)
    home = HomeDocked(node)
    at_owner = AtOwner(node)
    owner_here = node.create_publisher(Bool, "/watchout/owner_here", 10)
    search_run.TURN_CHECK = lambda: odom.now()[2]
    threading.Thread(target=rclpy.spin, args=(node,), daemon=True).start()
    link = Link()
    watch_fall(link)
    if args.keep_link:
        threading.Thread(target=keep_link_alive, args=(link,), daemon=True).start()
    time.sleep(1.0)
    # 집 위치는 차 노드가 남겨 둔 값이라 붙자마자 오지만, 가끔 1초를 넘긴다 → 최대 3초 더 기다림
    for _ in range(30):
        if home.value is not None:
            break
        time.sleep(0.1)
    # 집이면 뒤는 벽이라 주인 찾기에서 차를 돌리지 않고 앞만 본다 (#208). 집이 아니면 세 방향
    if not args.no_car_turn:
        owner_cfg = config_for_place(bool(home.value), base=owner_cfg)
    log(f"집에 있음: {home.value} → 주인 찾기 {owner_cfg.car_turns + 1}방향")
    if not args.dry:
        link.ask(ARM_CMD, {"cmd": "camera", "on": True}, 10)
    detector = None
    if not args.dry:
        detector = ArmModelDetector() if args.model == "arm" else ObjectDetector(min_score=0.25)
        log(
            f"찾기 모델: {'성완님 손목 학습 모델 (my_best.hef)' if args.model == 'arm' else 'COCO'}"
        )
        detector.open()

    flow = FetchFlow()
    done_ok = False  # FETCH_DONE_OK: 끝 번호 0 = 가져옴, 2 = 못 가져옴 (차 노드가 폰에 알림)
    remembered = None  # 찾은 물건 위치 (바닥 좌표)
    t_start = time.monotonic()
    try:
        beep(buzzer)
        time.sleep(1.5)
        if args.call_node:
            if at_owner.value:
                log("이미 주인 앞 (차 노드 기억, 그 뒤 안 움직임) → 이리 와 건너뜀")
                called_ok = True
            else:
                called_ok = start_at_owner(link, eyes, detector, buzzer, args.dry, args.front_check)
            spot = odom.now()
            log(f"📍 주인 앞 자리 기억: {fmt_pose(spot)}")
            if not called_ok:
                raise SystemExit("주인 앞에 못 섬 → 여기서 끝")
            if args.wait_signal and not args.dry and not wait_fetch_signal(FETCH_SIGNAL_TIMEOUT_S):
                raise SystemExit("물어와 신호가 안 와서 끝")
            log("=== 물어와 ===")
        elif args.call_first:
            if args.no_beacon:
                log("=== 이리 와: 빛 없이 손목 카메라로 사람을 찾아 다가가기 ===")
                called = run_owner(
                    link,
                    eyes,
                    buzzer,
                    owner_cfg,
                    args.no_drive,
                    args.dry,
                    look=None if args.dry else make_person_look(detector),
                    approach=lambda seen: (
                        seen and approach_person(link, odom, args.no_drive, args.dry, detector)
                    ),
                    carry_as="fold",
                )
                log(f"--- 이리 와 결과: {called}")
                called_ok = (
                    called is not None and called.found and called.reason != "nearest_person"
                )
            else:
                beacon_cue(buzzer, "이리 와")
                log("=== 이리 와: 빛을 찾아 주인 앞으로 ===")
                called = run_owner(
                    link,
                    eyes,
                    buzzer,
                    owner_cfg,
                    args.no_drive,
                    args.dry,
                    look=make_beacon_person_look(detector)
                    if args.beacon_person and not args.dry
                    else None,
                    # 돈 뒤에는 빛을 다시 찾아 빛을 가진 사람 쪽으로 맞춘다 (가장 큰 사람을 고르면
                    # 다른
                    # 사람에게
                    # 감, 2026-12-07). 빛을 못 보면(1.2초에 약 25~57%만 잡힘) 화면 가운데에 가장
                    # 가까운
                    # 사람
                    verify_look=make_owner_verify_look(detector)
                    if args.beacon_person and not args.dry
                    else None,
                    approach=lambda seen: (
                        seen and approach_person(link, odom, args.no_drive, args.dry, detector)
                    ),
                    carry_as="fold",
                )
                log(f"--- 이리 와 결과: {called}")
                called_ok = (
                    called is not None and called.found and called.reason != "nearest_person"
                )
            spot = odom.now()
            log(f"📍 주인 앞 자리 기억: {fmt_pose(spot)}")
            if not args.dry and not called_ok:
                raise SystemExit("이리 와 실패 → 여기서 끝")
            if args.wait_signal and not args.dry and not wait_fetch_signal(FETCH_SIGNAL_TIMEOUT_S):
                raise SystemExit("물어와 신호가 안 와서 끝")
            log("=== 물어와 ===")
        turn_away_and_wait(
            link,
            buzzer,
            args.turn_away,
            args.throw_wait,
            args.no_drive or args.dry,
            raise_arm=args.call_first,
            odom=odom,
        )
        if args.call_first:
            log(f"  물어와 뒤: {fmt_pose(odom.now())}")
        flow_target = DEMO_FLOW_TARGET if args.target in DEMO_TARGETS else args.target
        step = flow.start(flow_target)
        while step is not None:
            t = time.monotonic()
            log(f"=== {flow.status_msg()} ===")
            if step.kind is StepKind.SEARCH:
                floor = []
                search, xy = run_search(
                    link,
                    eyes,
                    buzzer,
                    detector,
                    args.target,
                    search_cfg,
                    maps,
                    args.dry,
                    on_candidate=lambda c, floor=floor: remember_candidate(c, maps, odom, floor),
                )
                if search.sure:
                    log("한 곳에서 확실하게 봤다 → 다시 보러 가지 않고 바로 다가간다")
                elif search.found is not None and not args.dry and not args.no_drive:
                    xy = check_candidates(link, eyes, detector, args.target, maps, odom, floor)
                if args.dry:
                    xy = (0.9, 0.2)  # 가짜 위치
                result = StepResult(xy is not None or args.dry, "not_found", object_xy_m=xy)
                found_pose = None if args.dry else odom.now()
                if xy is not None and found_pose is not None:
                    # 팔이 안 닿으면(out_of_reach) 다시 다가갈 때 쓴다 (찾기는 다시 하지 않음,
                    # 성완님
                    # 합의)
                    remembered = RememberedObject(xy[0], xy[1], pose_as_odom(found_pose))
            elif step.kind is StepKind.APPROACH_OBJECT and step.again:
                now_pose = None if args.dry else odom.now()
                if args.dry or remembered is None or now_pose is None:
                    result = StepResult(args.dry, "no_memory")
                else:
                    seen = remembered.sighting(pose_as_odom(now_pose), time.monotonic())
                    again_xy = (seen.x_m, seen.y_m)
                    log(
                        f"  팔이 안 닿음 → 기억한 물건 위치 (지금 차 기준) 앞 {again_xy[0]:+.2f}m"
                        f" 왼쪽"
                        f" {again_xy[1]:+.2f}m"
                    )
                    result = approach_object(link, again_xy, args.no_drive, args.dry, odom)
            elif step.kind is StepKind.APPROACH_OBJECT:
                result = approach_object(link, step.object_xy_m, args.no_drive, args.dry, odom)
            elif step.kind is StepKind.GRAB:
                # 팔도 같은 칩으로 물건을 본다 (혼자 쓰기) → 잡는 동안 칩을 내려놓았다가 다시 연다
                handover = detector is not None and args.grab == "arm"
                if handover:
                    detector.close()
                try:
                    result = align_then_grab(link, args.target, args.grab, args.dry)
                finally:
                    if handover:
                        reopen_detector(detector)
            elif step.kind is StepKind.GO_TO_OWNER:
                if args.return_to_spot and (args.call_first or args.call_node):
                    result = return_to_spot(link, odom, spot, args.no_drive or args.dry)
                    if result.ok and args.call_node:
                        owner_here.publish(Bool(data=True))  # 돌아온 자리를 주인 앞으로 본다
                        log("📍 돌아온 자리를 주인 앞으로 기억 (차 노드)")
                    log(
                        f"--- {step.kind.value}: {'성공' if result.ok else '실패 ' + result.reason}"
                        f" ({time.monotonic() - t:.0f}초)"
                    )
                    step = flow.step_done(result)
                    continue
                beacon_cue(buzzer, "가져다주러 주인 찾기")
                owner = run_owner(link, eyes, buzzer, owner_cfg, args.no_drive, args.dry)
                if args.dry:
                    result = StepResult(True)
                else:
                    result = StepResult(
                        owner is not None and owner.found, getattr(owner, "reason", "stopped")
                    )
            else:
                result = release(link, args.release, args.dry)
            log(
                f"--- {step.kind.value}: {'성공' if result.ok else '실패 ' + result.reason}"
                f" ({time.monotonic() - t:.0f}초)"
            )
            if step.kind is stop_after:
                log(f"--stop-after {args.stop_after} → 여기서 끝")
                flow.stop()
                break
            step = flow.step_done(result)
        done_ok = flow.state is FetchState.DONE
        log(f"결과: {flow.result}")
        log(f"총 {time.monotonic() - t_start:.0f}초")
        beep(buzzer, 3) if flow.state is FetchState.DONE else beep(buzzer, 1, on=0.8)
    except KeyboardInterrupt:
        log("Ctrl+C → stop")
        link.stop_all()
    except search_run.WheelStall as err:
        log(f"바퀴 멈춤 → 여기서 끝 ({err}). 바퀴 프로그램(controller)을 다시 켜야 한다")
        link.stop_all()
    finally:
        if detector is not None:
            detector.close()
        node.destroy_node()
        rclpy.try_shutdown()
        link.client.loop_stop()
        log("끝")
    return done_ok


if __name__ == "__main__":
    raise SystemExit(0 if main() else 2)
