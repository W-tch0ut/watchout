"""실제 로봇카(wo-pi)를 폰 앱에 연결하는 ROS2 노드 (#82).

PC 데모 로봇카(demo/car.py) 자리를 실제 차가 맡는다. 폰과 주고받는 메시지는 demo/protocol.py와 같다.

    폰 ──MQTT(cmd, fall)──▶ 이 노드 ──/controller/cmd_vel──▶ 바퀴
    폰 ◀─MQTT(status, fall/result)── 이 노드 ◀── 뎁스·컬러 카메라 토픽

- UDP 47474로 1초마다 "나 여기 있어요"를 방송한다 → 폰 앱 🚗 로봇카 찾기에 나타난다.
- MQTT 브로커는 차 본체의 mosquitto(포트 1883)를 쓴다.
  없으면 --embedded-broker로 이 노드 안에서 연다.
- 명령: car/motion.py → car/car_driver.py(+ #80 StopPolicy) → 0.1초마다 cmd_vel
- 낙상 의심: car/fall_check.py (다가가기 → 컬러 사진 → 판단 → 결과·사진은 확정일 때만)
  그동안 팔 손목 카메라를 켜서 녹화하고, 확정이면 처음 5분을 남긴다
  (car/dispatch_recorder.py, #199).
- 조이스틱 조종 (#205): drive(vx·vy·wz)를 받으면 그 속도로 0.5초만 간다.
  폰이 손가락이 닿아 있는 동안 계속 보내 이어 가고(CarDriver.renew), 손을 떼면 stop.
  앞이 막혀 서면 그 순간 "못 가요"를 알린다(CarDriver Tick.blocked, 조종은 끝내지 않음).
  같은 답은 2초에 한 번만, 멈춤보다 늦게 온 drive는 버린다 (car/drive_guard.py).
- 팔이 잡는 동안(arm/status working): 팔의 move·turn·strafe 부탁만 받는다
  (car/arm_handoff.py, #122).
  명령에 id가 있으면 끝났을 때 status에 같은 id를 넣는다.
- 사람에게 다가가기 ("이리 와", approach target user): 먼저 팔을 들고 둘러보며 워치·폰 빛을 찾아
  그쪽으로 돈다 (car/owner_call.py, #208). 빛을 못 찾으면 아무에게도 가지 않고 알린다.
  그다음 팔을 접고, 사람 찾기 칩(헤일로)으로 차 카메라에 보이는 정면 사람을 계속 보며
  사람 앞 0.5m까지 간다 (car/approach_policy.py PersonApproach).
  --no-owner-call이면 빛을 찾지 않고 바로 다가간다. 칩을 못 열면 예전처럼 앞으로 몇 초만 간다.
- 물건 앞에 가기 (#169): approach + target "object" + x_cm·y_cm(차 중심 기준 물건 위치)를 받으면
  그 위치를 /odom으로 기억하며 다가가 팔이 잡을 자리에 선다 (car/object_memory.py,
  car/object_approach.py). 물건보다 10cm 넘게 가까운 것만 장애물로 본다.
- 재롱잔치 (#252): show(name dance·dance2 = 재롱 1·2)를 받으면 car/show.py 순서표대로 제자리 돌기
  (실룩·도리도리)와 팔 흔들기를 한다. 하는 동안 state "show"(소리 신호), 끝나면 idle.
  멈춤만 받고, 멈춤·낙상 의심·연결 끊김이면 바로 끝낸다(팔이 들려 있었으면 팔에도 stop).
  팔 답 id가 "show-"면 가져오기 잡는 중(#122)으로 보지 않는다.
- 하우스(집): go_home이나 "일이 끝나고 조용하면"(car/auto_home.py) 집으로 간다.
  보낸 속도와 /imu 자이로로 위치를 기억하고 벽의 마커로 고친다 (car/home_return.py,
  car/home_marker.py, car/gyro_yaw.py). 마커 앞에서 180° 돌아 후면주차하므로
  쉬는 동안 카메라는 방을 본다.
  기본은 어디인지 모르고 켰다고 보고(켠 뒤 손으로 옮겨도 되게) 집에 갈 때 마커부터 찾는다.
  주차 자리에서 켰으면 --home-start docked (더 정확).

안전
- 멈춤 명령은 MQTT 메시지를 받은 그 자리에서 바로 0 속도를 보낸다 (0.1초 타이머를 기다리지 않는다).
  팔이 잡는 중이면 팔에도 stop을 넘긴다. 팔의 working이 5초 넘게 끊기면 스스로 멈춘다.
- 모든 움직임은 몇 초 안에 끝난다. 브로커와 연결이 끊기면 바로 멈춘다.
- Hiwonder controller는 마지막 속도를 유지하므로 0.1초마다 계속 보내고, 끝날 때 0을 여러 번 보낸다.
- 사진은 디스크에 저장하지 않는다. 로봇카는 문자를 보내지 않는다(폰이 보냄).

차 컨테이너(h1-car) 안에서, 카메라·controller 런치를 켠 뒤 실행한다 (docs/robot-car-connect.md).

    python3 -m car.watchout_car_node --vision ask   # 낙상 확인을 y/n (기본 none: 판단 못 함)
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import logging
import math
import os
import signal
import socket
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from pathlib import Path

import numpy as np
import paho.mqtt.client as mqtt
import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import CameraInfo, CompressedImage, Image, Imu
from std_msgs.msg import Bool

from arm.vision.beacon import BeaconConfig, find_beacon
from car.approach_policy import (
    CAR_NODE_LINEAR_MPS,
    ApproachConfig,
    ApproachState,
    OwnerLockSelector,
    PersonApproach,
)
from car.approach_policy import finish_status as person_finish_status
from car.arm_handoff import ARM_SOURCE, ArmHandoff, Gate, gate_message
from car.auto_home import DEFAULT_DELAY_S, AutoHome, departure_message
from car.camera_switch import CameraSwitch
from car.car_driver import CarDriver, Finish, Tick
from car.depth_obstacle import (
    DEFAULT_CAMERA_HEIGHT_M,
    DEFAULT_CAMERA_PITCH_DEG,
    CameraIntrinsics,
    DepthObstacleConfig,
    DepthObstacleSensor,
)
from car.depth_obstacle_node import (
    CAMERA_NS,
    DEPTH_TOPIC,
    INFO_TOPIC,
    QUEUE_DEPTH,
    image_to_depth_mm,
    intrinsics_from_info,
)
from car.dispatch_recorder import FRAME_INTERVAL_S, ClipOutcome, DispatchRecorder
from car.drive_guard import DriveGuard
from car.fall_approach import ARM_UP_MAX_OBSTACLE_HEIGHT_M
from car.fall_check import (
    MSG_FAILED,
    DemoJudge,
    FallCheckSteps,
    bgr_from_buffer,
    describe_result,
    encode_small_jpeg,
)
from car.fall_check import run_fall_check as run_check
from car.fall_flow import DEFAULT_SCAN, FallFlowConfig
from car.fall_putdown import put_down
from car.fall_runner import (
    FallPorts,
    FallRunResult,
    fall_message,
    run_fall_track,
    run_pose_fall,
)
from car.fall_track import cap_arm_up_drive
from car.fall_view import draw_fall_view, encode_fall_view_jpeg
from car.fetch_runner import (
    BUSY_MESSAGE as FETCH_BUSY_MESSAGE,
)
from car.fetch_runner import (
    FETCH_SOURCE,
    FETCH_TARGETS,
    GAME_TARGET,
    FetchRunner,
    is_fetch_game,
    keeps_fetch,
    unknown_target_message,
)
from car.fetch_runner import (
    finish_message as fetch_finish_message,
)
from car.fetch_runner import (
    start_message as fetch_start_message,
)
from car.front_solid import FrontSolid, front_solid
from car.gyro_yaw import GyroYaw
from car.home_marker import (
    DEFAULT_MARKER_ID,
    DEFAULT_MARKER_SIZE_M,
    MarkerDetector,
    MarkerLookStats,
)
from car.home_return import (
    DEFAULT_BACK_M,
    DEFAULT_DOCK_GAP_M,
    DEFAULT_ENTRY_M,
    DEFAULT_HEADING_GAIN,
    NO_GYRO_HEADING_GAIN,
    HomeConfig,
    HomeReturn,
    HomeState,
    HomeTracker,
    align_detail,
    finish_message,
    finish_state,
    stage_message,
)
from car.link_guard import (
    HOME_AFTER_LOST_S,
    LinkGuard,
    LinkHomeTimer,
    home_message,
    lost_message,
    read_wifi_up,
)
from car.motion import (
    DEFAULT_APPROACH_S,
    DEFAULT_LINEAR_SPEED_MPS,
    DEFAULT_TURN_SPEED_RAD_S,
    DRIVE_LABEL,
    Motion,
    MotionKind,
    MotionLimits,
    plan_motion,
    unsupported_message,
)
from car.object_approach import ObjectApproach, ObjectApproachConfig, finish_status
from car.object_memory import OdomPose, RememberedObject, parse_object_goal, yaw_from_quaternion
from car.owner_approach import DEFAULT_CLOSE_ARRIVE_M, OwnerApproach, OwnerApproachState, Sighting
from car.owner_approach import finish_status as owner_approach_status
from car.owner_call import (
    ARM_FIRST_REPLY_S,
    CALL_ROUNDS,
    WRIST_HFOV_DEG,
    OwnerCallPorts,
    OwnerSpot,
    call_config,
    look_again,
    run_owner_call,
    still_at_owner,
)
from car.owner_call import finish_message as owner_finish_message
from car.owner_find import OwnerFind
from car.owner_view import BeaconMark, draw_owner_view
from car.person_detector import DEFAULT_MODEL_PATH, HailoPersonDetector
from car.person_target import PersonTarget, make_targets
from car.pose_detector import DEFAULT_POSE_MODEL_PATH, HailoPoseDetector
from car.show import ARM_FRESH_S, ARM_ID_PREFIX, ShowRunner, ShowTick
from car.stop_gate import StopGate
from car.stop_policy import StopPolicy
from cloud.video_service import VideoService
from demo import protocol

CMD_VEL_TOPIC = "/controller/cmd_vel"
COLOR_TOPIC = f"{CAMERA_NS}/rgb0/image"
COLOR_INFO_TOPIC = f"{CAMERA_NS}/rgb0/camera_info"
ODOM_TOPIC = "/odom"  # nav_msgs/Odometry, 바퀴 + 자이로 (ekf, 약 68Hz)
WRIST_TOPIC = "/arm/wrist_cam/image/compressed"  # arm/scripts/30_arm_service.py와 같다
DEFAULT_CLIP_DIR = "/tmp/watchout_clips"  # 출동 영상 작업·보낼 칸 (#199)
# 차가 집(주차 자리)에 있는지 차 안에 알린다 (#208). 주인 찾기는 집이면 앞만 본다.
# 늦게 붙은 프로그램도 받게 마지막 값을 남겨 둔다 (TRANSIENT_LOCAL)
HOME_DOCKED_TOPIC = "/watchout/home_docked"
# 주인 앞(이리 와로 선 자리에서 안 움직임)을 알린다. 물어와가 듣고 이리 와를 건너뜀 (#271)
AT_OWNER_TOPIC = "/watchout/at_owner"
# 물어와가 주인 앞 자리로 돌아오면 True를 보낸다 → 지금 자리를 새 주인 앞으로 기억 (#271)
OWNER_HERE_TOPIC = "/watchout/owner_here"
IMU_TOPIC = "/imu"  # sensor_msgs/Imu (arm/config.py CAR_IMU_TOPIC와 같다)
CONTROL_PERIOD_S = 0.1
FINAL_STOP_REPEAT = 3
LINK_CHECK_PERIOD_S = 1.0  # 폰 연결·와이파이 확인 간격
# 끊긴 채 시간이 지나도 집에 가지 않는 경우: 응급 확정(곁에 남음)·강제 정지
LINK_HOME_NEVER = ("emergency", "emergency_stop")
# 강제 정지 뒤에는 이 출처의 명령을 사람이 새로 시킬 때까지 받지 않는다 (스스로 움직이는 것들)
GUARDIAN_SOURCE = "guardian"
# 사람이 직접 시킨 게 아닌 명령: 강제 정지 뒤 거절, 폰 연결 표시로 안 씀, 가져오기를 안 끊음
ESTOP_HELD_SOURCES = frozenset({ARM_SOURCE, GUARDIAN_SOURCE, FETCH_SOURCE})
# 차에만 있는 가져오기 도구 (리포 밖, 차 ~/shared/watchout/fetch_run.py)
FETCH_SCRIPT = Path(__file__).resolve().parent.parent / "fetch_run.py"
POSE_VISION = "pose"  # --vision pose: 팔 손목 카메라 + 헤일로 자세 모델 (#46)
FALL_STATUS_SCAN = "카메라로 둘러보며 찾는 중"
# 낙상 확인 칩 열기: 물어와 도구(차 쪽 시험 도구)는 낙상 신호를 받으면 끝나며 칩을 놓는다
POSE_CHIP_WAIT_S = 6.0
POSE_CHIP_RETRY_S = 0.5
TRACK_FOLD_WAIT_S = 40.0
# 브로커 접속을 다시 시도하는 간격 (초)
MQTT_RETRY_MIN_S = 1
MQTT_RETRY_MAX_S = 5
MAX_FRAME_AGE_S = 1.0  # 이보다 오래된 컬러 사진은 쓰지 않는다
TEAM_DOMAIN_ID = "2"  # CLAUDE.md ROS2 설정
MARKER_PERIOD_S = 0.1  # 집 마커는 0.1초에 한 번만, 필요할 때만 찾는다
# 차 중심 → 컬러 카메라 렌즈 앞쪽 거리. 2026-12-03 줄자로 8~10cm → 가운데 9cm.
# 다르면 --lens-x-m으로 바꾼다.
DEFAULT_LENS_X_M = 0.09
# 차 중심 → 팔 받침 축. 받침 축은 차 중심 뒤 3cm (#136 floor_map 실물 보정).
DEFAULT_ARM_BASE_X_M = -0.03
OBJECT_TARGET = "object"  # approach의 target: 사람(user) 대신 바닥 물건 (#169)
USER_TARGET = "user"
# 이리 와: 빛으로 주인 쪽을 보고 선 뒤라, 사람을 놓쳐도 이만큼은 곧장 간다 (0.5m/s면 2m)
PERSON_KEEP_GOING_S = 4.0
# 칩의 첫 장은 약 0.5초 걸려서 열 때 미리 한 번 돌려 둔다
WARMUP_FRAME = np.zeros((480, 640, 3), dtype=np.uint8)
# 이리 와 빛 찾기 (#208): 시험 도구 owner_run.py와 같은 값 (2026-12-07~08 실물)
BEACON_CFG = BeaconConfig(ring_allow=10_000, max_cells=300)
WRIST_BUFFER_FRAMES = 80  # 손목 사진 약 9장/초 → 8초 남짓 (한 곳에서 최대 3.6초 본다)
OWNER_POLL_S = 0.05
OWNER_SOURCE = "owner"  # 빛 찾기 중 차 노드가 스스로 하는 회전
# 집 가기 전 팔 접기 (#275, 2026-12-16 사용자 결정: 모든 집 가기).
# 접기는 높은 자세에서도 약 3초(서보 700)라 넉넉히
FOLD_BEFORE_HOME_S = 20.0
FOLD_HOME_MESSAGE = "팔을 접고 집으로 가요"
# 못 접어도 서 있지 않고 그 자세로 집에 간다 (2026-12-17 사용자 결정)
FOLD_FAILED_MESSAGE = "팔을 다 접지 못했지만 집으로 가요"
OWNER_ARM_OK = "pose_ok"  # 팔 pose·pan·tilt 성공 답 (arm/arm_service.py)
# 빛 찾기 화면 (car/owner_view.py): 상황판 "주인 찾기" 칸이 보는 토픽. 보는 사람이 있을 때만 그린다
OWNER_VIEW_TOPIC = "/watchout/owner_view/image"
OWNER_VIEW_PERIOD_S = 0.2
# 낙상 확인 화면 (car/fall_view.py): 관절·자세를 그린 손목 사진(JPEG). 보는 사람이 있을 때만 그린다
# 상황판·녹화는 영상 서버에 topic=/watchout/fall_view/image&type=ros_compressed 로 받는다
FALL_VIEW_TOPIC = "/watchout/fall_view/image/compressed"
FALL_VIEW_PERIOD_S = 0.05  # 손목 사진(약 9장/초)을 한 장도 빠뜨리지 않게
OWNER_VEL_MAX_AGE_S = 0.3  # 팔 든 채 다가가기 속도가 이보다 오래되면 0을 보낸다
BEACON_MARK_HOLD_S = 3.0  # 찾은 빛 원을 이만큼 화면에 남긴다
GO_HOME = protocol.Command(cmd="go_home", source="", gesture=None, ts=0)


def log(node: Node, msg: str) -> None:
    node.get_logger().info(msg)


def local_ip() -> str:
    """같은 Wi-Fi에서 보이는 차 주소. (실제로 패킷을 보내지는 않는다)"""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]


def announce_forever(car_id: str, name: str, host: str, port: int, stop: threading.Event) -> None:
    """폰 앱이 찾을 수 있게 1초마다 방송한다 (demo/car.py와 같은 방식)."""
    packet = protocol.discovery(car_id, name, host, port).encode("utf-8")
    subnet = ".".join(host.split(".")[:3]) + ".255"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        while not stop.is_set():
            for target in ("255.255.255.255", subnet):
                try:
                    s.sendto(packet, (target, protocol.DISCOVERY_PORT))
                except OSError:
                    pass
            stop.wait(1.0)


def start_embedded_broker(port: int) -> None:
    """차 본체에 mosquitto가 없을 때: 이 노드 안에서 amqtt 브로커를 연다 (별도 스레드)."""
    from amqtt.broker import Broker

    ready = threading.Event()

    def run() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        broker = Broker(
            {
                "listeners": {"default": {"type": "tcp", "bind": f"0.0.0.0:{port}"}},
                "plugins": {
                    "amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}
                },
            }
        )
        loop.run_until_complete(broker.start())
        ready.set()
        loop.run_forever()

    threading.Thread(target=run, daemon=True, name="mqtt-broker").start()
    if not ready.wait(10):
        raise RuntimeError("embedded MQTT broker did not start")


class WatchOutCarNode(Node):
    def __init__(self, args: argparse.Namespace) -> None:
        super().__init__("watchout_car")
        self.args = args
        self.car_id = args.id
        self._lock = threading.Lock()  # driver·sensor는 MQTT 스레드와 ROS 스레드가 함께 쓴다
        self._sensor = DepthObstacleSensor(
            DepthObstacleConfig(
                camera_height_m=args.camera_height_m, camera_pitch_deg=args.camera_pitch_deg
            )
        )
        # 이리 와에서 팔을 든 채 다가가는 동안만 쓴다: 팔 꼭대기가 약 48cm라 55cm까지 본다
        self._arm_up_sensor = DepthObstacleSensor(
            DepthObstacleConfig(
                camera_height_m=args.camera_height_m,
                camera_pitch_deg=args.camera_pitch_deg,
                max_obstacle_height_m=ARM_UP_MAX_OBSTACLE_HEIGHT_M,
            )
        )
        # 팔 든 채 다가가기(빛 찾기 스레드)가 정한 속도 (앞, 옆, 회전)와 정한 시각. 아니면 None
        self._owner_vel: tuple[float, float, float] | None = None
        self._owner_vel_at = 0.0
        self._driver = CarDriver(StopPolicy())
        self._limits = MotionLimits(
            linear_speed_mps=args.speed,
            turn_speed_rad_s=args.turn_speed,
            approach_s=args.approach_s,
        )
        # pose: 팔 손목 카메라 + 헤일로 자세 모델로 찾고 확인 (#46, car/fall_runner.py)
        self._judge = DemoJudge("none" if args.vision == POSE_VISION else args.vision)
        self._fall_busy = threading.Lock()
        self._fall_hold = threading.Event()  # 낙상 확인 중 멈춤: 차는 더 안 움직이고 보기만
        # 확정 뒤 팔 든 채 따라 보기 (#46): 명령이 오면 끝낸다
        self._track_busy = threading.Lock()
        self._track_end = threading.Event()
        self._track_fold = False  # 끝낼 때 팔을 접나 (보호자 조종·멈춤이면 든 채)
        self._arm_up_hold = False  # 낙상 확정 뒤 팔을 든 채로 두는 중 (보호자 조종을 느리게)
        self._cmd_gen = 0  # 멈춤마다 늘린다: 따라 보기 끝을 기다리던 명령은 멈춤 뒤 버린다
        self._pose_detector: HailoPoseDetector | None = None
        self._fold_lock = threading.Lock()
        self._pose_seen_at = 0.0
        # 폰 연결 끊김 감시: 끊기면 하던 동작을 스스로 멈춘다 (2026-12-10)
        self._link = LinkGuard()
        # 끊긴 채 10초 지나면 집으로 (2026-12-15). 응급 확정·강제 정지 뒤에는 가지 않는다
        self._link_home = LinkHomeTimer()
        self._link_reason = ""
        self._link_homing = False  # 팔 접고 집으로 출발하는 중
        # 폰·워치 가져와(grab) → 차의 가져오기 도구 (2026-12-15). 도구가 없으면 예전처럼 "못 함"
        self._fetch = FetchRunner(fetch_script(args), self._on_fetch_finished)
        self._fetch_cmd_id: str | None = None
        # 🛑 강제 정지 뒤: 사람이 새 명령을 줄 때까지 팔의 이동 부탁·보호자 조종을 받지 않는다
        self._estopped = False
        self._motion_done = threading.Event()
        self._color_msg: Image | None = None
        self._color_at = 0.0
        self._handoff = ArmHandoff()
        self._drive = DriveGuard()  # 조이스틱 조종: 같은 답 줄이기·늦게 온 drive 버리기 (#205)
        self._active_cmd: protocol.Command | None = None  # 지금 움직이는 명령 (끝난 뒤 id 답용)
        # 하우스(집)
        self._home_cfg = HomeConfig(
            entry_m=args.home_entry_m,
            back_m=args.home_back_m,
            side_offset_m=args.home_side_offset_cm / 100,
            heading_trim_rad=math.radians(args.home_heading_trim_deg),
        )
        self._gyro = GyroYaw(sign=args.imu_yaw_sign) if args.imu_yaw_sign else None
        # 자이로가 있으면 방향은 자이로만 믿는다 (마커 각도는 ±8°씩 튐)
        self._tracker = HomeTracker(
            dock_gap_m=args.home_dock_gap_m,
            start_docked=args.home_start == "docked",
            heading_gain=DEFAULT_HEADING_GAIN if self._gyro else NO_GYRO_HEADING_GAIN,
        )
        self._home = HomeReturn(self._home_cfg)
        # 폰에 마지막으로 알린 집 가기 단계 (바뀔 때만 status를 보낸다)
        self._home_stage: HomeState | None = None
        self._home_cmd: protocol.Command | None = None  # go_home 명령 (끝난 뒤 id 답용)
        self._auto_home = AutoHome(args.home_after_s)
        self._last_sent = (0.0, 0.0, 0.0)  # 마지막으로 보낸 속도 (위치 기억용)
        self._last_sent_at = time.monotonic()
        # 자이로로 잰 지난 tick의 회전 속도 (회전을 각도로 멈추는 데 씀, 모르면 None)
        self._yaw_rate: float | None = None
        self._color_info: CameraIntrinsics | None = None
        self._marker_at = 0.0
        self._marker_stats = MarkerLookStats()  # 집에 한 번 가는 동안
        self._marker = self._make_marker_detector(args)
        # 물건 앞에 가기 (#169)
        self._odom: OdomPose | None = None
        self._object = ObjectApproach(
            ObjectApproachConfig(lens_x_m=args.lens_x_m, arm_base_x_m=args.arm_base_x_m)
        )
        self._object_goal: RememberedObject | None = None
        self._object_cmd: protocol.Command | None = None
        self._object_reason = ""  # 마지막으로 로그에 남긴 판단 이유 (바뀔 때만 남긴다)
        # 사람에게 다가가기. 칩은 다가갈 때만 연다 (시험 도구 등 다른 프로그램도 칩을 쓴다)
        self._person = PersonApproach(
            ApproachConfig(
                max_linear_mps=args.person_speed,
                drive_without_distance=True,
                keep_going_s=PERSON_KEEP_GOING_S,
            ),
            # 정면(빛으로 맞춘 주인 쪽) 사람을 고른 뒤 그 사람만 따라간다. 가장 가까운 사람을 고르면
            # 지나가던 사람을 따라갔다 (2026-12-09 실물)
            selector=OwnerLockSelector(),
        )
        self._person_lock = threading.Lock()  # 칩: MQTT 스레드가 열고, ROS 스레드가 쓰고 닫는다
        self._person_detector: HailoPersonDetector | None = None
        self._person_cmd: protocol.Command | None = None
        self._person_reason = ""
        # 이리 와 빛 찾기 (#208): 따로 스레드에서 돈다. 멈춤은 _owner_cancel로 바로 그만둔다
        self._owner_busy = threading.Lock()
        self._owner_cancel = threading.Event()
        self._arm_reply = threading.Condition()
        self._arm_waiters: dict[str, dict] = {}  # 팔 명령 id → {"heard": 답 들음, "done": 끝 답}
        # 빛 찾기 화면: 마지막으로 본 사람 상자·빛 (그리기 스레드가 읽는다)
        self._view_lock = threading.Lock()
        self._view_people: list[tuple[float, float, float, float]] = []
        self._view_beacon: tuple[float, BeaconMark] | None = None
        self._view_status = ""
        self._owner_view_pub = (
            self.create_publisher(Image, OWNER_VIEW_TOPIC, 2) if args.owner_view else None
        )
        # 낙상 확인 화면 (#46): 자세 모델이 본 마지막 사진·사람들과 지금 단계 (그리기 스레드가 읽음)
        self._fall_view_pub = (
            self.create_publisher(CompressedImage, FALL_VIEW_TOPIC, 2) if args.fall_view else None
        )
        self._fall_view_shot: tuple[float, np.ndarray, list] | None = None
        self._fall_view_status = ""
        self._fall_view_running = threading.Lock()
        self._depth_mm: np.ndarray | None = None
        self._depth_info: CameraIntrinsics | None = None
        # 재롱잔치 (#252)
        self._show = ShowRunner()
        self._show_cmd: protocol.Command | None = None
        self._arm_heard_at = -math.inf  # 팔 서비스 소식(ready 등)을 마지막으로 들은 때

        self._cmd_pub = self.create_publisher(Twist, CMD_VEL_TOPIC, 1)
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self._docked_pub = self.create_publisher(Bool, HOME_DOCKED_TOPIC, latched)
        self._docked_sent: bool | None = None
        self._at_owner_pub = self.create_publisher(Bool, AT_OWNER_TOPIC, latched)
        self._at_owner_sent: bool | None = None
        self._owner_spot: OwnerSpot | None = None  # _lock 안에서만
        self.create_subscription(Bool, OWNER_HERE_TOPIC, self._on_owner_here, 10)
        # 타이머 속도와 멈춤이 서로 끼어들지 않게 모든 속도는 이 문으로 보낸다 (#182)
        self._gate = StopGate(self._send)
        self.create_subscription(CameraInfo, INFO_TOPIC, self._on_info, QUEUE_DEPTH)
        self.create_subscription(CameraInfo, COLOR_INFO_TOPIC, self._on_color_info, QUEUE_DEPTH)
        self.create_subscription(Image, DEPTH_TOPIC, self._on_depth, QUEUE_DEPTH)
        self.create_subscription(Image, COLOR_TOPIC, self._on_color, QUEUE_DEPTH)
        self.create_subscription(Odometry, ODOM_TOPIC, self._on_odom, QUEUE_DEPTH)
        if self._gyro is not None:
            self.create_subscription(Imu, IMU_TOPIC, self._on_imu, qos_profile_sensor_data)
        self.create_timer(CONTROL_PERIOD_S, self._on_timer)
        self.create_timer(LINK_CHECK_PERIOD_S, self._check_link)
        # 출동 영상 (#199): 낙상 신호부터 팔 손목 카메라를 녹화해, 확정이면 처음 5분을 남긴다
        self._recorder = DispatchRecorder(Path(args.clip_dir)) if args.record_dispatch else None
        self._wrist_lock = threading.Lock()
        self._wrist_jpeg: bytes | None = None
        # 보호자 응급 영상 (#200): 확정 영상 올리기 · 실시간 영상 · 보호자 조이스틱 (#205)
        # 손목 카메라는 녹화와 실시간이 같이 쓰니, 둘 다 끝났을 때만 끈다
        self._camera = CameraSwitch()
        self._live_watching = False
        self._video: VideoService | None = None
        if self._recorder is not None and args.guardian_video:
            self._video = VideoService(
                outbox_dir=self._recorder.outbox_dir, on_drive=self._on_guardian_drive
            )
        # 이리 와 빛 찾기 동안만 손목 사진을 모아 둔다 (메모리에서만, 저장하지 않음)
        self._wrist_frames: deque[tuple[float, bytes]] = deque(maxlen=WRIST_BUFFER_FRAMES)
        self._wrist_collect = False
        self._fall_wrist = False  # 낙상 확인·따라 보기가 손목 사진을 모으는 중 (#46)
        self.create_subscription(CompressedImage, WRIST_TOPIC, self._on_wrist, QUEUE_DEPTH)
        if self._recorder is not None:
            threading.Thread(target=self._record_loop, daemon=True, name="dispatch-video").start()

        self.mqtt = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"car-{self.car_id}")
        # 콜백 예외는 paho 받는 스레드를 끝내 그 뒤 stop·낙상 신호를 못 받는다 (#214, #262)
        guard = protocol.guard_callback
        self.mqtt.on_connect = guard(self._on_mqtt_connect, self._on_callback_error)
        self.mqtt.on_disconnect = guard(self._on_mqtt_disconnect, self._on_callback_error)
        self.mqtt.on_message = guard(self._on_mqtt_message, self._on_callback_error)

    def _on_callback_error(self, err: BaseException) -> None:
        # 메시지 내용은 남기지 않는다 (영상 토큰 등이 들어 있을 수 있음)
        self.get_logger().error(f"MQTT callback failed: {type(err).__name__}: {err}")

    def _make_marker_detector(self, args: argparse.Namespace) -> MarkerDetector | None:
        try:
            return MarkerDetector(
                marker_id=args.home_marker_id,
                marker_size_m=args.home_marker_size_m,
                lens_x_m=args.lens_x_m,
                camera_pitch_deg=args.camera_pitch_deg,
            )
        except (ImportError, RuntimeError, AttributeError) as err:
            self.get_logger().warn(f"home marker off ({err}) → go_home unavailable")
            return None

    # ---------- ROS ----------

    def _on_info(self, msg: CameraInfo) -> None:
        with self._lock:
            if not self._sensor.has_intrinsics:
                self._depth_info = intrinsics_from_info(msg)
                self._sensor.set_intrinsics(self._depth_info)
                self._arm_up_sensor.set_intrinsics(self._depth_info)

    def _on_depth(self, msg: Image) -> None:
        try:
            depth = image_to_depth_mm(msg)
        except ValueError as err:
            self.get_logger().error(f"depth frame skipped: {err}")
            return
        with self._lock:
            if self._sensor.has_intrinsics:
                now = time.monotonic()
                self._sensor.update(depth, now)
                self._depth_mm = depth
                if self._owner_vel is not None or self._fall_busy.locked():
                    self._arm_up_sensor.update(depth, now)  # 팔 든 채: 55cm까지

    def _on_imu(self, msg: Imu) -> None:
        with self._lock:
            self._gyro.on_imu(msg.angular_velocity.z, time.monotonic())

    def _on_odom(self, msg: Odometry) -> None:
        p, q = msg.pose.pose.position, msg.pose.pose.orientation
        pose = OdomPose(p.x, p.y, yaw_from_quaternion(q.x, q.y, q.z, q.w), time.monotonic())
        with self._lock:
            self._odom = pose

    def _on_color_info(self, msg: CameraInfo) -> None:
        if self._color_info is None:
            self._color_info = intrinsics_from_info(msg)

    def _on_color(self, msg: Image) -> None:
        # 변환은 사진이 필요할 때(낙상 확인, 집 마커 찾기)만 한다.
        # 평소에는 마지막 메시지만 들고 있다.
        now = time.monotonic()
        self._color_msg = msg
        self._color_at = now
        self._look_for_home(msg, now)

    def _look_for_home(self, msg: Image, now: float) -> None:
        """집에 가는 중(마커를 볼 단계)일 때만 마커를 찾는다 (사진은 저장하지 않는다)."""
        if self._marker is None:
            return
        if now - self._marker_at < MARKER_PERIOD_S:
            return
        with self._lock:
            needed = self._home.needs_marker
        if not needed:
            return
        self._marker_at = now
        stats = self._marker_stats
        if self._color_info is None:
            stats.no_info += 1
            return
        try:
            frame = bgr_from_buffer(bytes(msg.data), msg.width, msg.height, msg.step, msg.encoding)
            sighting = self._marker.detect(frame, self._color_info, now)
        except Exception as err:  # 마커 찾기가 실패해도 주행 노드는 계속 돈다
            if stats.errors == 0:
                self.get_logger().error(f"home marker skipped: {err}")
            stats.errors += 1
            stats.last_error = str(err)
            return
        stats.frames += 1
        stats.other_ids.update(i for i in self._marker.seen_ids if i != self._marker.marker_id)
        if self._marker.seen_mirrored:
            stats.mirrored += 1
        if sighting is None:
            return
        stats.found += 1
        with self._lock:
            self._tracker.observe(sighting)

    def _on_timer(self) -> None:
        now = time.monotonic()
        tick: Tick | None = None
        home_done: str | None = None
        object_done: str | None = None
        object_step: str | None = None
        drive_blocked = False  # 조이스틱이 앞이 막혀 섰다 (#205)
        drive_cmd: protocol.Command | None = None
        new_stage: HomeState | None = None
        person_done: ApproachState | None = None
        person_step: str | None = None
        # 사람 찾기는 시간이 걸려(약 30ms) 잠금 밖에서 한다
        driving = self._person.state is ApproachState.DRIVING
        people = self._find_people(now) if driving else []
        show_tick: ShowTick | None = None
        with self._lock:
            # 계산을 시작할 때의 멈춤 번호. 보내기 전에 멈춤이 끼어들면 이 속도는 버려진다 (#182)
            ticket = self._gate.ticket()
            reading = self._sensor.latest()
            docked = self._tracker.docked
            pose = self._tracker.pose
            at_owner = still_at_owner(self._owner_spot, pose.x, pose.y, pose.theta, now)
            if self._home.active:
                cmd = self._home.update(self._tracker.pose, self._tracker.last_fix_at, reading, now)
                out = (cmd.linear_mps, cmd.side_mps, cmd.angular_radps)
                if self._home.take_reanchor():
                    self._tracker.reanchor_heading()  # 입구에서 벽을 봄 → 방향을 마커로 다시
                if not self._home.active:
                    home_done = self._home.finish_reason
                    self._home_stage = None
                elif self._home.state is not self._home_stage:
                    self._home_stage = new_stage = self._home.state
            elif self._object.active:
                seen = self._object_goal.sighting(self._odom, now)
                cmd = self._object.update(seen, reading, now)
                out = (cmd.linear_mps, cmd.side_mps, cmd.angular_radps)
                if not self._object.active:
                    object_done = self._object.finish_reason
                elif cmd.reason != self._object_reason:
                    self._object_reason = cmd.reason
                    object_step = _describe_object_step(cmd.reason, seen, reading)
            elif driving and self._person.state is ApproachState.DRIVING:
                cmd = self._person.update(people, reading, now)
                out = (cmd.linear_mps, cmd.side_mps, cmd.angular_radps)
                if self._person.state is not ApproachState.DRIVING:
                    person_done = self._person.state
                elif cmd.reason != self._person_reason:
                    self._person_reason = cmd.reason
                    person_step = (
                        f"{cmd.reason} | {_describe_people(people)} | {_describe_depth(reading)}"
                    )
            elif self._owner_vel is not None:
                # 이리 와: 팔 든 채 다가가기가 장애물(55cm까지)을 보고 정한 속도
                fresh = now - self._owner_vel_at <= OWNER_VEL_MAX_AGE_S
                out = self._owner_vel if fresh else (0.0, 0.0, 0.0)
            elif self._show.active:
                # 재롱잔치: 제자리 돌기만
                # (앞뒤로 가지 않아 장애물 판단이 필요 없다, car/show.py)
                show_tick = self._show.update(now)
                out = show_tick.out
            else:
                tick = self._driver.tick(reading, now, yaw_rate=self._yaw_rate)
                out = (tick.linear_x, tick.linear_y, tick.angular_z)
                if tick.blocked and tick.finished is None and not self._fall_busy.locked():
                    active = self._driver.active
                    if active is not None and active.continuous:
                        drive_blocked, drive_cmd = True, self._active_cmd
            arm_lost = self._handoff.check(now)
            if not arm_lost:
                self._record_sent(out, now)
            busy = self._is_busy()
            if busy:
                self._auto_home.note_busy(now)
            if not self._tracker.docked:
                # 집 자리(5cm·15°)를 벗어났다. 바퀴 시험처럼 그 안에서만 움직이면 움직인 것으로
                # 보지 않는다 (2026-12-17 사용자 결정)
                self._auto_home.note_left_home()
            go_home = self._auto_home.should_go_home(
                now,
                idle=not busy,
                docked=self._tracker.docked,
                marker_on=self._marker is not None,
            )
        if arm_lost:
            self.stop_now()
            self.get_logger().warn("arm working signal lost → stopped, car takes control back")
            self._status("idle", "팔 응답이 없어 멈췄어요")
            return
        self._gate.send(ticket, out)
        if docked is not self._docked_sent:  # 바뀔 때만 알린다 (#208)
            self._docked_pub.publish(Bool(data=docked))
            self._docked_sent = docked
        if at_owner is not self._at_owner_sent:
            self._at_owner_pub.publish(Bool(data=at_owner))
            # 폰·워치도 안다: 주인 앞이면 가져와·물어와 때 빛 신호를 켜지 않는다 (#297)
            protocol.publish_at_owner(self.mqtt, self.car_id, at_owner)
            self._at_owner_sent = at_owner
            log(self, f"at owner: {at_owner}")
        if show_tick is not None:
            self._on_show_tick(show_tick)
        if new_stage is not None:
            self._on_home_stage(new_stage)
        if object_step is not None:
            log(self, f"approach object: {object_step}")
        if person_step is not None:
            log(self, f"approach user: {person_step}")
        if home_done is not None:
            self._on_home_finished(home_done)
        elif object_done is not None:
            self._on_object_finished(object_done)
        elif person_done is not None:
            self._on_person_finished(person_done)
        elif tick is not None and tick.finished is not None:
            self._on_motion_finished(tick)
        elif drive_blocked:
            # 조이스틱이 앞이 막혀 선 그 순간 알린다 (같은 말은 2초에 한 번, #205)
            self._drive_status("stopped", protocol.DRIVE_BLOCKED_MSG, _cmd_id(drive_cmd))
        if not driving:
            self._release_person_detector()
        if go_home:
            self._start_fold_then_home(None, auto=True)

    def _record_sent(self, out: tuple[float, float, float], now: float) -> None:
        """lock 안에서 부른다. 지난번 속도로 지난 시간만큼 위치를 옮기고, 새 속도를 적는다.

        회전은 자이로가 있으면 실제로 돈 속도를 쓴다 (180° 돌고 보지 않고 후진하므로).
        """
        vx, vy, wz = self._last_sent
        moving = bool(vx or vy or wz)
        yaw = None
        if self._gyro is not None:
            was_flipped = self._gyro.flipped
            yaw = self._gyro.rate(now, moving, commanded=wz)
            if self._gyro.flipped and not was_flipped:
                log(self, "imu yaw sign looked reversed → flipped (set --imu-yaw-sign -1)")
        self._tracker.advance(vx, vy, wz, now - self._last_sent_at, yaw_rate=yaw)
        self._yaw_rate = yaw
        self._last_sent = out
        self._last_sent_at = now

    def _is_busy(self) -> bool:
        """lock 안에서 부른다. 차가 무언가 하는 중이면 True (자동 복귀를 미룬다)."""
        return (
            self._driver.active is not None
            or self._home.active
            or self._object.active
            or self._person.state is ApproachState.DRIVING
            or self._handoff.active
            or self._show.active
            or self._fall_busy.locked()
            or self._owner_busy.locked()
            or self._fetch.running
        )

    def _on_motion_finished(self, tick: Tick) -> None:
        # 로그를 먼저 남긴다: set()하면 낙상 흐름이 바로 깨어나 y/n 질문을 띄우므로,
        # 순서가 바뀌면 질문 뒤에 이 줄이 끼어들어 터미널이 헷갈린다.
        turned = ""
        if tick.motion is not None and tick.motion.angle_rad:
            with self._lock:
                turned = f", turned {math.degrees(self._driver.turned_rad):+.1f}°"
        if tick.motion is not None and tick.motion.uses_obstacle_check:
            with self._lock:
                closest = self._driver.closest_m
            if closest is not None:
                turned += f", closest front {closest:.2f} m"  # 왜 느려졌나 (2026-12-16)
        log(self, f"motion finished: {tick.finished.value} ({tick.reason}{turned})")
        self._motion_done.set()
        if self._fall_busy.locked() or self._owner_busy.locked():
            # 낙상 확인·빛 찾기 중에는 상태를 그 흐름이 보낸다 (돌 때마다 "대기 중"이 가면
            # 워치 빛이 "로봇카가 섰다"로 보고 꺼진다)
            return
        with self._lock:
            cmd, self._active_cmd = self._active_cmd, None
        cmd_id = _cmd_id(cmd)
        if cmd is not None and cmd.source == ARM_SOURCE:
            # 팔은 같은 id의 idle을 "끝났다"로 본다.
            # 막혀서 멈췄어도 idle로 답하고 이유는 msg에 쓴다.
            blocked = tick.finished is Finish.BLOCKED
            self._status("idle", "앞이 막혀 멈췄어요" if blocked else "다 움직였어요", cmd_id)
            return
        if tick.motion is not None and tick.motion.continuous:
            # 조이스틱 조종 (#205): 막혔으면 알리고(같은 말은 2초에 한 번), 손을 떼서 끝났으면 대기
            if tick.finished is Finish.BLOCKED:
                self._drive_status("stopped", protocol.DRIVE_BLOCKED_MSG, cmd_id)
            else:
                self._status("idle", "대기 중", cmd_id)
            return
        if (
            tick.finished is Finish.BLOCKED
            and tick.motion
            and tick.motion.label.startswith("사용자")
        ):
            self._status("arrived", "사용자 앞에 왔어요", cmd_id)
        elif tick.finished is Finish.BLOCKED:
            self._status("stopped", "앞에 장애물이 있어 멈췄어요", cmd_id)
        else:
            self._status("idle", "대기 중", cmd_id)

    def _send(self, linear_x: float, linear_y: float, angular_z: float) -> None:
        twist = Twist()
        twist.linear.x = float(linear_x)
        twist.linear.y = float(linear_y)
        twist.angular.z = float(angular_z)
        self._cmd_pub.publish(twist)

    def stop_now(self) -> None:
        self._owner_cancel.set()  # 빛 찾기는 다음 할 일을 하지 않고 그만둔다
        self._fall_hold.set()  # 낙상 확인 중이면 차는 더 안 움직이고 그 자리에서 보기만 한다
        self._end_track(fold=False)  # 따라 보기는 끝내고 팔은 든 채 둔다
        self._cmd_gen += 1
        if self._owner_busy.locked():
            self._stop_arm()  # 둘러보던 팔도 그 자리에서 멈춘다
        with self._lock:
            self._driver.stop()
            self._home.stop()
            self._object.stop()
            self._person.stop()
            arm_up = self._show.stop()  # 재롱잔치도 그 자리에서 끝 (#252)
            self._active_cmd = None
            self._home_cmd = None
            self._object_cmd = None
            self._person_cmd = None
            self._owner_vel = None
            self._show_cmd = None
            self._record_sent((0.0, 0.0, 0.0), time.monotonic())
        self._motion_done.set()
        self._gate.stop(FINAL_STOP_REPEAT)
        if arm_up:
            self._stop_arm()  # 재롱으로 팔이 움직이던 중이면 팔도 그 자리에서 멈춘다

    # ---------- MQTT ----------

    def start_mqtt(self) -> None:
        # 노드가 갑자기 죽으면 mosquitto가 {"online": false}를 붙인다 (유언, #126)
        protocol.set_online_will(self.mqtt, self.car_id)
        # 아이디·비밀번호는 환경변수(~/shared/mqtt.env)에서만 읽는다 (#135). 없으면 비밀번호 없이.
        if protocol.use_mqtt_login(self.mqtt):
            log(self, f"MQTT login: {protocol.MQTT_USER_ENV} (password hidden)")
        # 브로커가 아직 안 떴어도 노드가 죽지 않고, 뜰 때까지 MQTT 스레드가 다시 접속한다 (#182).
        # 접속 전에는 명령이 안 오니 차는 서 있다.
        # 자동 실행 스크립트는 "MQTT connected" 줄로 준비를 안다
        self.mqtt.reconnect_delay_set(min_delay=MQTT_RETRY_MIN_S, max_delay=MQTT_RETRY_MAX_S)
        self.mqtt.connect_async(self.args.mqtt_host, self.args.mqtt_port, keepalive=15)
        self.mqtt.loop_start()
        if self._video is not None:
            self._video.start()  # 보호자 영상 요청 확인·올리기 스레드 (#200)

    def close_mqtt(self) -> None:
        # 정상 종료(Ctrl+C)에는 유언이 안 나가서 직접 "꺼져요"를 붙이고 나간다
        # 다음에 켤 때 남은 true를 믿지 않게 (#297)
        protocol.publish_at_owner(self.mqtt, self.car_id, False)
        protocol.announce_offline(self.mqtt, self.car_id)
        self.mqtt.loop_stop()
        self.mqtt.disconnect()

    def _on_mqtt_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if protocol.connect_failed(reason_code):
            # 거절당하면 "MQTT connected"를 찍지 않는다 (자동 실행 스크립트가 준비로 착각)
            refused = protocol.login_refused(reason_code)
            why = "아이디·비밀번호 확인 (~/shared/mqtt.env)" if refused else ""
            self.get_logger().error(f"MQTT refused ({reason_code}) {why}")
            return
        # 명령 토픽을 먼저 구독한다 (멈춤이 들어오는 길)
        client.subscribe(protocol.cmd_topic(self.car_id), qos=1)
        client.subscribe(protocol.ping_topic(self.car_id, "+"), qos=0)  # 폰 확인 편지 (끊김 감시)
        client.subscribe(protocol.fall_topic(self.car_id), qos=1)
        client.subscribe(protocol.arm_status_topic(self.car_id), qos=1)
        if self._video is not None:
            client.subscribe(protocol.video_auth_topic(self.car_id), qos=1)  # #200
        log(self, f"MQTT connected ({reason_code})")
        protocol.publish_online(client, self.car_id, True)  # 출생 신고 (retained, #126)
        # 주인 앞 여부도 다시 붙인다 (#297): 지난번 차 프로그램이 남긴 true(retained)를 지우고,
        # 접속 전에 바뀐 값도 알린다. 아직 계산 전이면 False (켤 때는 주인 앞을 기억하지 않는다)
        protocol.publish_at_owner(client, self.car_id, self._at_owner_sent is True)
        self._status("idle", "대기 중")

    def _on_mqtt_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        # 통신이 끊기면 스스로 멈춘다. (paho가 알아서 다시 접속한다)
        self.stop_now()
        self.get_logger().warn(f"MQTT disconnected ({reason_code}) → stopped")

    def _on_mqtt_message(self, client, userdata, message) -> None:
        if message.topic.startswith(protocol.ping_prefix(self.car_id)):
            with self._lock:
                self._link.on_alive(
                    time.monotonic(), protocol.parse_ping_every_s(message.payload)
                )  # 폰이 아직 붙어 있다 (편지 간격에 맞춰 기다린다)
            return
        if message.topic == protocol.cmd_topic(self.car_id):
            cmd = protocol.parse_command(message.payload)
            if cmd is not None:
                if cmd.source not in ESTOP_HELD_SOURCES:
                    with self._lock:
                        self._link.on_alive(time.monotonic(), every_s=1.0)  # 명령: 8초
                self._handle_command(cmd)
        elif message.topic == protocol.fall_topic(self.car_id):
            event = protocol.parse_fall(message.payload)
            if event is not None:
                # 낙상 확인은 오래 걸리므로 따로 돌린다 (그동안에도 '멈춰'를 받을 수 있게)
                threading.Thread(target=self._handle_fall, args=(event,), daemon=True).start()
        elif self._video is not None and message.topic == protocol.video_auth_topic(self.car_id):
            self._video.on_auth(message.payload)  # 토큰은 로그에 찍지 않는다 (#200)
        elif message.topic == protocol.arm_status_topic(self.car_id):
            arm = protocol.parse_arm_status(message.payload)
            if arm is not None:
                with self._lock:
                    self._arm_heard_at = time.monotonic()  # 팔 서비스가 살아 있다 (재롱 팔 칸용)
                    if arm.cmd_id is not None and arm.cmd_id.startswith(ARM_ID_PREFIX):
                        # 재롱잔치 팔 동작의 답: 가져오기 잡는 중(#122)으로 보지 않는다
                        if arm.state == "done":
                            self._show.on_arm_done(arm.cmd_id)
                    else:
                        self._handoff.on_arm_status(arm, time.monotonic())
                    # 재롱 중 멈췄으면 팔이 멈춘 뒤 접는다 (2026-12-11 사용자 결정)
                    fold = self._show.on_arm_status(arm.state, arm.cmd_id, arm.result)
                self._on_arm_reply(arm)
                if fold is not None:
                    log(self, "show stopped earlier → folding the arm")
                    self.mqtt.publish(
                        protocol.arm_cmd_topic(self.car_id),
                        json.dumps(fold, ensure_ascii=False),
                        qos=1,
                    )

    def _on_guardian_drive(self, payload: str) -> None:
        """보호자 조이스틱 (#205, cloud.remote_drive): MQTT로 온 명령과 똑같이 처리한다."""
        cmd = protocol.parse_command(payload)
        if cmd is not None:
            self._handle_command(cmd)

    def _status(self, state: str, msg: str, cmd_id: str | None = None) -> None:
        payload = protocol.status(state, msg, cmd_id)
        self.mqtt.publish(protocol.status_topic(self.car_id), payload, qos=1)

    # ---------- 명령 ----------

    def _handle_command(self, cmd: protocol.Command) -> None:
        cmd_id = _cmd_id(cmd)
        if cmd.source not in ESTOP_HELD_SOURCES and self._fetch.running:
            if keeps_fetch(cmd.cmd, cmd.args.get("target")):
                if (
                    cmd.cmd != "grab"
                ):  # 이리 와: 가져오기도 주인한테 가니 그대로 둔다 (가져와는 아래에서 답)
                    log(self, f"{cmd.cmd} ({cmd.source or 'app'}) during fetch: keep fetching")
                    self._status("moving", FETCH_BUSY_MESSAGE, cmd_id)
                    return
            elif self._fetch.cancel():
                # 사람이 멈춤·다른 명령을 주면 가져오기는 그만 (도구가 차·팔에 멈춤을 보내고 끝남)
                log(self, f"fetch cancelled by {cmd.cmd} ({cmd.source or 'app'})")
        if cmd.cmd == "stop":
            # 멈춤은 가장 먼저: 타이머를 기다리지 않고 바로 0을 보낸다.
            self.stop_now()
            if protocol.is_emergency_stop(cmd):
                self._emergency_stop(cmd)
                return
            with self._lock:
                self._drive.on_stop(cmd)  # 이보다 먼저 보낸 drive가 늦게 와도 버린다 (#205)
            log(self, f"STOP ({cmd.source or 'app'})")
            if cmd.source != ARM_SOURCE:
                if self._handoff.active:
                    self._stop_arm()
                with self._lock:
                    self._auto_home.hold("stopped")  # "여기 있어": 다음 명령까지 집에 안 간다
            self._status("idle", "멈췄어요", cmd_id)
            return
        with self._lock:
            held = self._estopped and cmd.source in ESTOP_HELD_SOURCES
            if not held:
                self._estopped = False  # 사람이 새로 시켰다 → 강제 정지 풀림
        if held:
            log(self, f"{cmd.cmd} ({cmd.source}) refused: emergency stop")
            self._status("idle", "강제 정지 뒤라 받지 않아요 (앱에서 다시 시켜 주세요)", cmd_id)
            return
        with self._lock:
            showing = self._show.active
        if showing:
            # 재롱잔치 중에는 멈춤만 받는다. 조이스틱은 1초에 7번 오니 답하지 않는다
            if cmd.cmd != protocol.DRIVE_CMD:
                log(self, f"{cmd.cmd} ({cmd.source or 'app'}) refused: show")
                self._status(protocol.SHOW_STATE, protocol.SHOW_BUSY_MSG, cmd_id)
            return
        if self._track_busy.locked() or self._arm_up_hold:
            if cmd.source == GUARDIAN_SOURCE and cmd.cmd == protocol.DRIVE_CMD:
                # 보호자가 조종하면 따라 보기는 끝 (2026-12-15 팀 합의). 팔은 든 채, 느리게만
                self._end_track(fold=False)
                cmd = dataclasses.replace(cmd, args=cap_arm_up_drive(cmd.args))
            else:
                # 다른 명령: 팔을 접은 뒤 한다 (팔을 든 채 달리지 않게)
                self._end_track(fold=True)
                # 조이스틱은 0.15초마다 다시 오니 접는 중이면 버린다
                if cmd.cmd != protocol.DRIVE_CMD or not self._fold_lock.locked():
                    threading.Thread(
                        target=self._after_fold, args=(cmd, self._cmd_gen), daemon=True
                    ).start()
                return
        if cmd.cmd == protocol.DRIVE_CMD:
            self._handle_drive(cmd)
            return
        if self._fall_busy.locked():
            self._status("checking", "낙상 확인 중이라 멈춤만 받아요", cmd_id)
            return
        if self._owner_busy.locked():
            self._status("moving", "주인을 찾는 중이라 멈춤만 받아요", cmd_id)
            return
        with self._lock:
            gate = self._handoff.decide(cmd)
            skip = self._handoff.skip_obstacle_check(cmd)
        if gate is not Gate.ACCEPT:
            log(self, f"{cmd.cmd} ({cmd.source or 'app'}) refused: {gate.value}")
            self._status("idle", gate_message(gate), cmd_id)
            return
        with self._lock:
            self._auto_home.on_user_command(time.monotonic())
        if cmd.cmd == "go_home":
            self._start_fold_then_home(cmd)  # fold_arm이 없어도 늘 팔부터 접는다 (2026-12-16)
            return
        if cmd.cmd == "grab" and self._fetch.available:
            self._start_fetch(cmd)
            return
        if cmd.cmd == protocol.SHOW_CMD:
            self._start_show(cmd)
            return
        if cmd.cmd == "approach" and cmd.args.get("target") == OBJECT_TARGET:
            self._start_object(cmd)
            return
        if cmd.cmd == "approach" and self._wants_person(cmd):
            if self.args.owner_call:
                self._start_owner_call(cmd)
                return
            if self._start_person(cmd):
                return
        motion = plan_motion(cmd, self._limits, skip_obstacle_check=skip)
        if motion is None:
            self._status("idle", unsupported_message(cmd), cmd_id)
            return
        self._start_motion(motion, cmd)
        log(self, f"{cmd.cmd} ({cmd.source or 'app'}) → {motion.label}")
        self._status("moving", motion.label, cmd_id)

    def _handle_drive(self, cmd: protocol.Command) -> None:
        """조이스틱 조종 (#205). 1초에 약 7번 오므라 로그·답을 줄인다.

        - 멈춤보다 늦게 도착한 drive는 버린다 (멈춘 차가 다시 움직이지 않게)
        - 낙상 확인 중·팔이 잡는 중이면 다른 명령처럼 거절한다 (답은 2초에 한 번)
        - 셋 다 0이면 조종만 멈춘다 (멈춤 명령과 달리 "여기 있어"로 집 가기를 막지는 않는다)
        - 조종 중이면 이어 가고(장애물 기억 유지), 처음이면 "조종 중"을 한 번 알린다
        """
        cmd_id = _cmd_id(cmd)
        with self._lock:
            stale = self._drive.is_stale(cmd)
        if stale:
            return
        if self._fall_busy.locked():
            self._drive_status("checking", "낙상 확인 중이라 멈춤만 받아요", cmd_id)
            return
        if self._owner_busy.locked():
            self._drive_status("moving", "주인을 찾는 중이라 멈춤만 받아요", cmd_id)
            return
        with self._lock:
            gate = self._handoff.decide(cmd)
        if gate is not Gate.ACCEPT:
            self._drive_status("idle", gate_message(gate), cmd_id)
            return
        motion = plan_motion(cmd, self._limits)
        if motion is None:
            return  # 숫자가 아닌 값: 모르는 명령처럼 무시
        now = time.monotonic()
        with self._lock:
            self._auto_home.on_user_command(now)
            current = self._driver.active
            continuing = current is not None and current.continuous
            if motion.kind is MotionKind.STOP:
                if continuing:
                    self._driver.stop()
                    self._active_cmd = None
                return
            if continuing:
                self._driver.renew(motion, now)
                self._active_cmd = cmd
            else:
                self._drive.reset_reports()
        if not continuing:
            self._start_motion(motion, cmd)
            log(self, f"drive ({cmd.source or 'app'}) start")
            self._status("moving", DRIVE_LABEL, cmd_id)

    def _drive_status(self, state: str, msg: str, cmd_id: str | None) -> None:
        """조종 중 답: 같은 말은 2초에 한 번만 (#205)."""
        with self._lock:
            send = self._drive.should_report(msg, time.monotonic())
        if send:
            log(self, f"drive: {msg}")
            self._status(state, msg, cmd_id)

    def _start_motion(self, motion: Motion, cmd: protocol.Command | None) -> None:
        """움직임을 시작한다. 집에 가는 중이었으면 그만둔다.
        후면주차라 집에서는 앞(방 쪽)으로 바로 나가면 된다."""
        with self._lock:
            self._home.stop()
            self._home_cmd = None
            self._object.stop()
            self._object_cmd = None
            self._person.stop()
            self._person_cmd = None
            self._show.stop()
            self._show_cmd = None
            self._driver.start(motion, time.monotonic())
            self._active_cmd = cmd

    # ---------- 재롱잔치 (#252) ----------

    def _start_show(self, cmd: protocol.Command) -> None:
        """재롱을 시작한다. 하던 움직임·집 가기·물건 가기는 그만둔다."""
        cmd_id = _cmd_id(cmd)
        name = protocol.show_name(cmd.args)
        now = time.monotonic()
        with self._lock:
            arm_ready = now - self._arm_heard_at <= ARM_FRESH_S
            label = None if name is None else self._show.start(name, arm_ready=arm_ready)
            if label is not None:
                self._driver.stop()
                self._home.stop()
                self._home_cmd = None
                self._object.stop()
                self._object_cmd = None
                self._person.stop()
                self._person_cmd = None
                self._active_cmd = None
                self._show_cmd = cmd
        if label is None:
            self._status("idle", "모르는 재롱이에요", cmd_id)
            return
        arm = "with arm" if arm_ready else "wheels only"
        log(self, f"show ({cmd.source or 'app'}) → {self._show.name} ({arm})")
        # 이 상태가 첫 소리 신호다 (순서표 첫 칸에는 소리 신호가 없다)
        self._status(protocol.SHOW_STATE, f"🎉 {label}", cmd_id)

    def _end_show(self, why: str) -> None:
        """재롱잔치만 그 자리에서 끝낸다 (팔이 들려 있었으면 팔도 멈춤). 바퀴는 다음 일이 정한다."""
        with self._lock:
            was_on = self._show.active
            arm_up = self._show.stop()
            self._show.cancel_fold()  # 낙상 확인이 팔을 다룬다 (high_wide로 들어 둘러봄)
            self._show_cmd = None
        if arm_up:
            self._stop_arm()
        if was_on:
            log(self, f"show stopped: {why}")

    def _on_show_tick(self, tick: ShowTick) -> None:
        """타이머 밖(lock 밖)에서: 팔 명령·소리 신호·끝 알림을 보낸다."""
        if tick.arm_cmd is not None:
            payload = json.dumps(tick.arm_cmd, ensure_ascii=False)
            self.mqtt.publish(protocol.arm_cmd_topic(self.car_id), payload, qos=1)
        if tick.arm_lost:
            self.get_logger().warn("show: arm did not answer → wheels only")
        if tick.cue is not None:
            self._status(protocol.SHOW_STATE, f"🎉 {tick.cue}")
        if tick.finished:
            with self._lock:
                cmd, self._show_cmd = self._show_cmd, None
            log(self, "show finished")
            self._status("idle", protocol.SHOW_DONE_MSG, _cmd_id(cmd))

    # ---------- 물건 앞에 가기 (#169) ----------

    def _start_object(self, cmd: protocol.Command) -> None:
        cmd_id = _cmd_id(cmd)
        goal = parse_object_goal(cmd.args)
        if goal is None:
            self._status("idle", "물건 위치(x_cm·y_cm)가 없거나 너무 멀어요", cmd_id)
            return
        now = time.monotonic()
        with self._lock:
            odom = self._odom
            remembered = None if odom is None else RememberedObject(*goal, odom)
            started = remembered is not None and remembered.sighting(odom, now) is not None
            if started:
                self._driver.stop()
                self._active_cmd = None
                self._home.stop()
                self._home_cmd = None
                self._person.stop()
                self._person_cmd = None
                self._object_goal = remembered
                self._object.start(now)
                self._object_cmd = cmd
                self._object_reason = ""
        if not started:
            self.get_logger().warn(f"no fresh {ODOM_TOPIC} → object approach refused")
            self._status("idle", "차 위치 기록(/odom)이 없어 물건 앞에 못 가요", cmd_id)
            return
        x_m, y_m = goal
        log(self, f"approach object ({cmd.source or 'app'}) → front {x_m:.2f} m, left {y_m:.2f} m")
        self._status("moving", "물건 앞으로 가요", cmd_id)

    def _on_object_finished(self, reason: str) -> None:
        with self._lock:
            cmd, self._object_cmd = self._object_cmd, None
            seen = self._object_goal.sighting(self._odom, time.monotonic(), max_age_s=1.0)
        where = "" if seen is None else f", object now front {seen.x_m:.2f} m left {seen.y_m:.2f} m"
        log(self, f"approach object finished: {reason}{where}")
        state, msg = finish_status(reason)
        self._status(state, msg, _cmd_id(cmd))

    # ---------- 사람에게 다가가기 ----------

    def _wants_person(self, cmd: protocol.Command) -> bool:
        return self.args.person_approach and cmd.args.get("target", USER_TARGET) == USER_TARGET

    def _start_person(self, cmd: protocol.Command) -> bool:
        """칩을 열고 다가가기를 시작한다. 칩을 못 열면 False (예전 방식으로 간다).

        MQTT 스레드에서 연다(약 1초). 그동안 온 멈춤은 그 뒤에 바로 처리된다.
        """
        with self._person_lock:
            if not self._open_person_detector():
                return False
            with self._lock:
                self._driver.stop()
                self._active_cmd = None
                self._home.stop()
                self._home_cmd = None
                self._object.stop()
                self._object_cmd = None
                self._person.start(time.monotonic())
                self._person_cmd = cmd
                self._person_reason = ""
        speed = self.args.person_speed
        log(self, f"approach user ({cmd.source or 'app'}) → watching people, up to {speed:.2f} m/s")
        self._status("moving", "사용자에게 가는 중", _cmd_id(cmd))
        return True

    def _remember_owner_spot(self) -> None:
        with self._lock:
            pose = self._tracker.pose
            self._owner_spot = OwnerSpot(pose.x, pose.y, pose.theta, time.monotonic())

    def _on_owner_here(self, msg: Bool) -> None:
        """물어와가 주인 앞 자리로 돌아왔다 → 지금 자리를 새 주인 앞으로."""
        if msg.data:
            self._remember_owner_spot()
            log(self, "owner here: remembered this spot")

    def _open_person_detector(self) -> bool:
        """_person_lock 안에서 부른다. 칩이 열려 있거나 새로 열었으면 True."""
        if self._person_detector is not None:
            return True
        self._close_pose_detector()  # 헤일로는 모델 하나만 (따라 보기가 끝난 뒤)
        detector = HailoPersonDetector(self.args.person_model)
        try:
            detector.open()
        except Exception as err:  # 칩이 없거나 다른 프로그램이 쓰는 중
            self.get_logger().warn(f"person detector unavailable ({err})")
            return False
        detector.detect(WARMUP_FRAME)
        self._person_detector = detector
        return True

    def _find_people(self, now: float) -> list[PersonTarget]:
        """ROS 스레드에서 부른다. 최근 컬러 사진 속 사람들 (방향·거리). 사진은 저장하지 않는다."""
        msg, at = self._color_msg, self._color_at
        with self._lock:
            depth, info = self._depth_mm, self._depth_info
        if msg is None or depth is None or info is None or now - at > MAX_FRAME_AGE_S:
            return []
        with self._person_lock:
            if self._person_detector is None:
                return []
            try:
                frame = bgr_from_buffer(
                    bytes(msg.data), msg.width, msg.height, msg.step, msg.encoding
                )
                return make_targets(self._person_detector.detect(frame), depth, info, at)
            except Exception as err:  # 한 장 실패해도 다음 사진으로 계속한다
                self.get_logger().error(f"person frame skipped: {err}")
                return []

    def _release_person_detector(self) -> None:
        """ROS 스레드에서 부른다. 다가가기가 끝났으면 칩을 놓아 다른 프로그램이 쓰게 한다."""
        with self._person_lock:
            if self._person_detector is None or self._person.state is ApproachState.DRIVING:
                return
            if self._owner_busy.locked():
                return  # 빛 찾기가 손목 사진에서 사람을 찾는 중
            detector, self._person_detector = self._person_detector, None
            detector.close()

    def _on_person_finished(self, state: ApproachState) -> None:
        with self._lock:
            cmd, self._person_cmd = self._person_cmd, None
        log(self, f"approach user finished: {state.value}")
        phone_state, msg = person_finish_status(state)
        self._status(phone_state, msg, _cmd_id(cmd))

    # ---------- 이리 와: 빛으로 주인 찾기 (#208) ----------

    def _start_owner_call(self, cmd: protocol.Command) -> None:
        """MQTT 스레드에서 부른다. 빛 찾기를 따로 스레드로 돌린다 (그동안에도 멈춤을 받게)."""
        cmd_id = _cmd_id(cmd)
        if not self._owner_busy.acquire(blocking=False):
            self._status("moving", "주인을 찾는 중이에요", cmd_id)
            return
        self._owner_cancel.clear()
        with self._lock:
            self._driver.stop()
            self._active_cmd = None
            self._home.stop()
            self._home_cmd = None
            self._object.stop()
            self._object_cmd = None
            self._person.stop()
            self._person_cmd = None
            docked = self._tracker.docked
        source = cmd.source or "app"
        log(self, f"approach user ({source}) → look for the owner's light (docked {docked})")
        self._status("moving", "주인을 찾는 중이에요", cmd_id)
        threading.Thread(
            target=self._run_owner_call, args=(cmd, docked), daemon=True, name="owner-call"
        ).start()

    # ---------- 팔 접고 집으로 (#275, 2026-12-16 사용자 결정: 집 가기는 늘 팔부터) ----------

    def _start_fold_then_home(self, cmd: protocol.Command | None, *, auto: bool = False) -> None:
        """집으로 가는 길의 입구 (앱·보호자 go_home, 자동 복귀). MQTT·타이머 스레드에서 부른다.

        팔 서비스에 pose fold를 보낸다. 팔 서비스는 지금 관절 값을 읽어 접힌 자세가 아니면 접고,
        이미 접혀 있으면 바로 pose_ok로 답한다 (= 펴져 있는지 확인하고 접기).
        팔을 든 채 달리면 차가 넘어지거나 하우스에 걸리니, 접기가 끝날 때까지 기다린 뒤 집으로 간다.
        못 접었으면(실패·팔 서비스 답 없음·시간 초과) 서 있지 않고 그 자세 그대로 집으로 간다
        (2026-12-17 사용자 결정: "못 접어서 못 갔어요"로 멈추지 말 것).
        접기는 따로 스레드에서 기다린다 (그동안에도 멈춤을 받게).
        빛 찾기와 같은 잠금(_owner_busy)·그만두기(_owner_cancel)를 쓴다:
        그동안 다른 명령은 멈춤만 받고,
        멈춤이 오면 팔도 그 자리에서 멈추고 집에 가지 않는다.
        (연결이 끊겨 가는 집 가기 _link_home_run은 이미 접고 가므로 여기를 거치지 않는다.)
        """
        cmd_id = _cmd_id(cmd)
        if self._marker is None:
            self._status("idle", unsupported_message(GO_HOME), cmd_id)
            return
        if not self._owner_busy.acquire(blocking=False):
            self._status("moving", "다른 일을 하는 중이에요", cmd_id)
            return
        self._owner_cancel.clear()
        with self._lock:
            self._driver.stop()
            self._active_cmd = None
            self._home.stop()
            self._home_cmd = None
            self._object.stop()
            self._object_cmd = None
            self._person.stop()
            self._person_cmd = None
            gen = self._cmd_gen
        who = "auto" if cmd is None else (cmd.source or "app")
        log(self, f"go_home ({who}) → fold the arm first")
        self._status("moving", FOLD_HOME_MESSAGE, cmd_id)
        threading.Thread(
            target=self._run_fold_then_home,
            args=(cmd, auto, gen),
            daemon=True,
            name="fold-home",
        ).start()

    def _run_fold_then_home(self, cmd: protocol.Command | None, auto: bool, gen: int) -> None:
        """_owner_busy를 쥔 채로 들어오고, 접기가 끝나면 놓은 뒤 집으로 간다."""

        def cancelled() -> bool:
            return self._owner_cancel.is_set() or self._cmd_gen != gen

        try:
            folded = self._owner_arm(
                {"cmd": "pose", "name": "fold"}, FOLD_BEFORE_HOME_S, cancelled=cancelled
            )
            stopped = cancelled()
        finally:
            self._owner_busy.release()
        if stopped:
            log(self, "go_home: stopped while folding the arm → not going home")
            return  # 멈춤이 왔다: 멈춤 쪽이 이미 답했다
        if not folded:
            self.get_logger().warn("arm not folded → going home as it is")
            self._status("moving", FOLD_FAILED_MESSAGE)  # 기록만: 명령의 답은 _start_home이 한다
        self._start_home(cmd, auto=auto)

    def _run_owner_call(self, cmd: protocol.Command, docked: bool) -> None:
        """빛 찾기 → 돌기 → 다가가기. _owner_busy를 쥔 채로 들어오고, 끝나면 놓는다."""
        cmd_id = _cmd_id(cmd)
        reply: tuple[str, str] | None = None
        try:
            with self._person_lock:
                chip = self._open_person_detector()
            if not chip:
                reply = ("idle", "사람 찾기 칩을 열지 못해 주인을 못 찾아요")
                return
            with self._wrist_lock:
                self._wrist_frames.clear()
                self._wrist_collect = True
            self._arm_camera(True, protocol.ARM_BEACON_EXPOSURE)  # 어둡게: 워치 빛이 번지지 않게
            self._start_owner_view()
            keep_arm = cmd.args.get("keep_arm") is True  # 물어와 도중: 주인 앞에서 팔을 안 접는다
            round_no = 1
            while True:
                flow = OwnerFind(call_config(docked))
                flow.start(time.monotonic())
                result = run_owner_call(
                    flow,
                    self._owner_ports(cmd),
                    retry_left=round_no < CALL_ROUNDS,
                    keep_arm=keep_arm,
                )
                log(self, f"owner call finished (round {round_no}): {result}")
                if not look_again(result, round_no) or self._owner_cancel.is_set():
                    break
                round_no += 1  # 못 찾음·놓침: 처음부터 한 번 더 둘러본다 (팔은 든 채)
            if result is not None and result.found and result.reason == "beacon":
                self._remember_owner_spot()
            # 멈춤이면 멈춤이 답했고, 도착·못 감은 사람 다가가기가 답했다
            if result is not None and result.reason not in ("beacon", "cannot_reach"):
                reply = owner_finish_message(result)
        except Exception as err:  # 빛 찾기가 죽어도 차는 멈춰 있어야 한다
            self.stop_now()
            self.get_logger().error(f"owner call failed: {err}")
            reply = ("idle", "주인 찾기에 실패해 멈췄어요")
        finally:
            with self._wrist_lock:
                self._wrist_collect = False
                self._wrist_frames.clear()
            if self._camera.on:
                self._arm_camera(True)  # 녹화·보호자 실시간은 계속: 자동 밝기로 되돌린다
            else:
                self._arm_camera(False)
            self._owner_busy.release()
            if reply is not None:
                self._status(reply[0], reply[1], cmd_id)

    def _owner_ports(self, cmd: protocol.Command) -> OwnerCallPorts:
        return OwnerCallPorts(
            arm=self._owner_arm,
            turn=self._owner_turn,
            approach=lambda: self._owner_approach(cmd),
            collect=self._collect_wrist,
            people=self._wrist_people,
            find=self._find_owner_beacon,
            now=time.monotonic,
            sleep=time.sleep,
            cancelled=self._owner_cancel.is_set,
            log=lambda msg: log(self, msg),
        )

    def _on_arm_reply(self, arm: protocol.ArmStatus) -> None:
        """MQTT 스레드. 빛 찾기가 기다리는 팔 명령의 답이면 깨운다."""
        if arm.cmd_id is None:
            return
        with self._arm_reply:
            waiter = self._arm_waiters.get(arm.cmd_id)
            if waiter is None:
                return
            waiter["heard"] = True
            if arm.state == "done":
                waiter["done"] = arm
            self._arm_reply.notify_all()

    def _owner_arm(
        self, cmd: dict, timeout_s: float, cancelled: Callable[[], bool] | None = None
    ) -> bool:
        """팔 명령 하나를 보내고 끝 답을 기다린다. 성공(pose_ok)이면 True.

        ARM_FIRST_REPLY_S 안에 한마디도 없으면 팔 서비스가 꺼진 것으로 본다.
        멈춤이 들어오면(cancelled, 기본은 빛 찾기 멈춤) 바로 False.
        """
        return self._arm_call(cmd, timeout_s, cancelled) == OWNER_ARM_OK

    def _arm_call(
        self, cmd: dict, timeout_s: float, cancelled: Callable[[], bool] | None = None
    ) -> str | None:
        """_owner_arm과 같되 팔의 끝 답(result)을 준다. 답이 없으면 None."""
        cancelled = cancelled or self._owner_cancel.is_set
        cmd_id = f"owner-{uuid.uuid4().hex[:8]}"
        payload = json.dumps({**cmd, "id": cmd_id, "source": "car"}, ensure_ascii=False)
        start = time.monotonic()
        with self._arm_reply:
            self._arm_waiters[cmd_id] = {"heard": False, "done": None}
        self.mqtt.publish(protocol.arm_cmd_topic(self.car_id), payload, qos=1)
        try:
            with self._arm_reply:
                while True:
                    waiter = self._arm_waiters[cmd_id]
                    if waiter["done"] is not None or cancelled():
                        break
                    waited = time.monotonic() - start
                    if waited > timeout_s or (not waiter["heard"] and waited > ARM_FIRST_REPLY_S):
                        break
                    self._arm_reply.wait(OWNER_POLL_S * 2)
        finally:
            with self._arm_reply:
                self._arm_waiters.pop(cmd_id, None)
        done = waiter["done"]
        result = "no reply" if done is None else done.result
        log(self, f"owner call: arm {cmd} → {result}")
        return None if done is None else done.result

    def _owner_turn(self, angle_deg: float, cancelled: Callable[[], bool] | None = None) -> bool:
        """제자리 회전 (자이로로 잰 각도, #237). 다 돌았으면 True."""
        cancelled = cancelled or self._owner_cancel.is_set
        turn = protocol.Command(
            cmd="turn", source=OWNER_SOURCE, gesture=None, ts=0, args={"angle_deg": angle_deg}
        )
        motion = plan_motion(turn, self._limits)
        if motion is None:
            return False
        self._motion_done.clear()
        self._start_motion(motion, None)
        done = self._wait_unless_cancelled(
            self._motion_done, motion.duration_s * 2 + 2.0, cancelled
        )
        return done and not cancelled()

    def _owner_approach(self, cmd: protocol.Command) -> bool:
        """팔을 든 채 손목 카메라로 빛을 확인한 사람만 보며 다가간다 (OwnerApproach).

        사람 앞에 도착하면 True. 속도는 _owner_vel에 두고 타이머가 멈춤 문(#182)으로 보낸다.
        끝나면 폰에 결과를 알린다. 팔은 빛 찾기(run_owner_call)가 끝에 접는다.
        """
        import cv2

        cmd_id = _cmd_id(cmd)
        flow = OwnerApproach()
        with self._lock:
            self._owner_vel, self._owner_vel_at = (0.0, 0.0, 0.0), time.monotonic()
        self._status("moving", "사용자에게 가는 중", cmd_id)
        flow.start(time.monotonic())
        seen_at: float | None = None
        sighting: Sighting | None = None
        reason = ""
        try:
            while not self._owner_cancel.is_set():
                with self._wrist_lock:
                    last = self._wrist_frames[-1] if self._wrist_frames else None
                if last is not None and last[0] != seen_at:
                    seen_at = last[0]
                    bgr = cv2.imdecode(np.frombuffer(last[1], dtype=np.uint8), cv2.IMREAD_COLOR)
                    if bgr is not None:
                        sighting = Sighting(self._wrist_people(bgr), seen_at)
                now = time.monotonic()
                with self._lock:
                    reading = self._arm_up_sensor.latest()
                    depth, info = self._depth_mm, self._depth_info
                front = self._front_solid(reading, depth, info)
                move = flow.update(sighting, reading, now, front)
                with self._lock:
                    if self._owner_vel is None:
                        break  # 멈춤이 끼어들었다
                    self._owner_vel = (move.linear_mps, move.side_mps, move.angular_radps)
                    self._owner_vel_at = now
                if move.reason != reason:
                    reason = move.reason
                    seen = 0 if sighting is None else len(sighting.boxes)
                    log(
                        self,
                        f"owner approach: {reason} | owner {_describe_box(flow.owner_box)} "
                        f"| people {seen} | {_describe_depth(reading)} | {_describe_front(front)}",
                    )
                if flow.finished:
                    break
                time.sleep(CONTROL_PERIOD_S)
        finally:
            with self._lock:
                self._owner_vel = None
        if self._owner_cancel.is_set():
            return False  # 멈춤이 답했다
        if not flow.finished:
            flow.stop()
        self._status(*owner_approach_status(flow.state), cmd_id)
        return flow.state is OwnerApproachState.ARRIVED

    def _front_solid(self, reading, depth, info) -> FrontSolid | None:
        """앞이 가까울 때만: 앞을 막은 점이 앞쪽에 몰렸는지 (사람인지 다른 물건인지 보려고)."""
        if reading is None or reading.center_m is None or depth is None or info is None:
            return None
        if reading.center_m > DEFAULT_CLOSE_ARRIVE_M:
            return None
        return front_solid(
            depth,
            info,
            reading.center_m,
            camera_height_m=self.args.camera_height_m,
            camera_pitch_deg=self.args.camera_pitch_deg,
            max_height_m=ARM_UP_MAX_OBSTACLE_HEIGHT_M,
        )

    def _wait_unless_cancelled(
        self,
        event: threading.Event,
        timeout_s: float,
        cancelled: Callable[[], bool] | None = None,
    ) -> bool:
        cancelled = cancelled or self._owner_cancel.is_set
        end = time.monotonic() + timeout_s
        while not cancelled() and time.monotonic() < end:
            if event.wait(OWNER_POLL_S * 2):
                return True
        return event.is_set()

    def _collect_wrist(self, start: float, seconds: float) -> tuple[list[np.ndarray], list[float]]:
        """start부터 seconds 동안 온 손목 사진(컬러)과 시각. 그때까지 기다린다 (멈춤이면 바로)."""
        import cv2

        end = start + seconds
        while time.monotonic() < end and not self._owner_cancel.is_set():
            time.sleep(OWNER_POLL_S)
        with self._wrist_lock:
            picked = [(t, jpeg) for t, jpeg in self._wrist_frames if start <= t < end]
        frames, times = [], []
        for t, jpeg in picked:
            bgr = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
            if bgr is not None:
                frames.append(bgr)
                times.append(t)
        return frames, times

    def _wrist_people(self, bgr: np.ndarray) -> list[tuple[float, float, float, float]]:
        with self._person_lock:
            if self._person_detector is None:
                return []
            boxes = self._person_detector.detect(bgr)
        people = [(b.x0, b.y0, b.x1, b.y1) for b in boxes]
        with self._view_lock:
            self._view_people = people
        return people

    def _find_owner_beacon(self, frames, times):
        """성완님 find_beacon + 화면에 그릴 빛 기억."""
        res = find_beacon(list(frames), list(times), hfov_deg=WRIST_HFOV_DEG, cfg=BEACON_CFG)
        with self._view_lock:
            if res.found:
                mark = BeaconMark(res.x_px, res.y_px, res.hz, res.size_px, res.contrast)
                self._view_beacon = (time.monotonic(), mark)
                self._view_status = f"light {res.hz:.1f}Hz"
            else:
                self._view_status = "no light"
        return res

    # ---------- 빛 찾기 화면 (상황판으로 보기) ----------

    def _start_owner_view(self) -> None:
        if self._owner_view_pub is None:
            return
        with self._view_lock:
            self._view_people, self._view_beacon, self._view_status = [], None, "looking"
        threading.Thread(target=self._owner_view_loop, daemon=True, name="owner-view").start()

    def _owner_view_loop(self) -> None:
        """빛 찾기 동안 0.2초마다 마지막 손목 사진에 표시를 그려 보낸다. 저장하지 않는다."""
        import cv2

        pub = self._owner_view_pub
        assert pub is not None
        while self._owner_busy.locked():
            time.sleep(OWNER_VIEW_PERIOD_S)
            if pub.get_subscription_count() == 0:
                continue  # 아무도 안 보면 그리지 않는다 (CPU)
            with self._wrist_lock:
                jpeg = self._wrist_frames[-1][1] if self._wrist_frames else None
            if jpeg is None:
                continue
            bgr = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
            if bgr is None:
                continue
            now = time.monotonic()
            with self._view_lock:
                people, status = list(self._view_people), self._view_status
                held = self._view_beacon
            beacon = held[1] if held is not None and now - held[0] < BEACON_MARK_HOLD_S else None
            try:
                out = draw_owner_view(bgr, people, beacon, f"{status} | people {len(people)}")
                pub.publish(self._bgr_image(out))
            except Exception as err:  # 화면이 망가져도 빛 찾기는 그대로 간다
                self.get_logger().warn(f"owner view failed: {err}")
                return

    # ---------- 낙상 확인 화면 (상황판으로 보기, #46) ----------

    def _set_fall_view_status(self, status: str) -> None:
        with self._view_lock:
            self._fall_view_status = status

    def _start_fall_view(self, status: str) -> None:
        if self._fall_view_pub is None:
            return
        with self._view_lock:
            self._fall_view_shot, self._fall_view_status = None, status
        if not self._fall_view_running.acquire(blocking=False):
            return  # 이미 그리는 중 (새 낙상 신호로 다시 시작해도 하나만)
        threading.Thread(target=self._fall_view_loop, daemon=True, name="fall-view").start()

    def _fall_view_loop(self) -> None:
        """손목 사진을 모으는 동안, 새 손목 사진마다 관절을 그려 보낸다. 저장하지 않는다.

        낙상 확인은 팔·차가 도는 동안 사진을 보지 않아 그때 화면이 멈췄다. 확인이 본 사진은
        그 결과를 쓰고, 안 본 사진은 여기서 자세 모델을 돌린다(한 장 약 15ms, 2026-12-16 실측).
        """
        pub = self._fall_view_pub
        assert pub is not None
        sent_at = None
        try:
            while self._fall_wrist:
                time.sleep(FALL_VIEW_PERIOD_S)
                if pub.get_subscription_count() == 0:
                    continue  # 아무도 안 보면 그리지 않는다 (CPU)
                with self._wrist_lock:
                    newest = self._wrist_frames[-1][0] if self._wrist_frames else None
                if newest is None or newest == sent_at:
                    continue
                view = self._fall_view_frame()
                if view is None:
                    continue
                sent_at, bgr, people, status = view
                try:
                    out = draw_fall_view(bgr, people, f"{status} | people {len(people)}")
                    msg = CompressedImage()
                    msg.header.stamp = self.get_clock().now().to_msg()
                    msg.format = "jpeg"
                    msg.data = encode_fall_view_jpeg(out)
                    pub.publish(msg)
                except Exception as err:  # 화면이 망가져도 낙상 확인은 그대로 간다
                    self.get_logger().warn(f"fall view failed: {err}")
                    return
        finally:
            with self._view_lock:
                self._fall_view_shot = None
            self._fall_view_running.release()

    def _bgr_image(self, bgr: np.ndarray) -> Image:
        msg = Image()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.height, msg.width = int(bgr.shape[0]), int(bgr.shape[1])
        msg.encoding = "bgr8"
        msg.step = int(bgr.shape[1]) * 3
        msg.data = bgr.tobytes()
        return msg

    # ---------- 하우스(집) ----------

    def _start_home(self, cmd: protocol.Command | None, *, auto: bool = False) -> None:
        cmd_id = _cmd_id(cmd)
        if self._marker is None:
            self._status("idle", unsupported_message(GO_HOME), cmd_id)
            return
        with self._lock:
            # 앱에서 누르면 집이라고 믿어도 나가서 마커로 확인한다 (켠 뒤 손으로 옮겼을 수 있다).
            # 자동 복귀만 "이미 집"으로 끝낸다
            docked = self._tracker.docked
            already = docked and cmd is None
            if not already:
                self._driver.stop()
                self._active_cmd = None
                self._object.stop()
                self._object_cmd = None
                self._person.stop()
                self._person_cmd = None
                self._home.start(
                    time.monotonic(),
                    self._tracker.pose_known,
                    self._tracker.last_fix_at,
                    self._tracker.pose,
                    leave_dock=docked,
                )
                if self._home.relocalize:
                    self._tracker.relocalize()  # 기억이 오래됐다 → 둘러보고 마커로 다시 잡는다
                self._home_stage = None  # 새로 갈 때는 첫 단계부터 다시 알린다
                self._marker_stats.reset()
                self._home_cmd = cmd
                if auto:
                    self._auto_home.on_departed()
            first_step = self._home.state.value
            home_known = self._tracker.home_known
        if already:
            self._status("idle", "이미 집에 있어요", cmd_id)
            return
        who = "auto" if cmd is None else (cmd.source or "app")
        log(self, f"go_home ({who}) → {first_step}")
        msg = departure_message(home_known) if auto else "집으로 돌아가요"
        if auto and not home_known:
            log(self, "auto home: marker not seen yet → searching for it")
        self._status("moving", msg, cmd_id)

    def _on_home_stage(self, stage: HomeState) -> None:
        """집 가기 단계가 바뀌었다 → 폰에 지금 무엇을 하는지 보여 준다.
        id는 넣지 않는다 (명령의 답은 시작·끝 status).
        state가 계속 moving이라 소리 안내는 반복되지 않는다."""
        near = " (near marker: entry blocked)" if self._home.near_mode else ""
        log(self, f"go_home stage: {stage.value}{near}")
        msg = stage_message(stage)
        if msg is not None:
            self._status("moving", msg)

    def _on_home_finished(self, reason: str) -> None:
        # 끝나면 0을 여러 번 바로 보낸다 (타이머도 0.1초마다 0을 보내지만, 마지막 속도를
        # 붙잡는 바퀴 보드가 하나를 놓쳐도 서게. 2026-12-09 집 도착 뒤 계속 뒤로 감)
        self._gate.stop(FINAL_STOP_REPEAT)
        with self._lock:
            cmd, self._home_cmd = self._home_cmd, None
            if reason == "docked":
                self._tracker.set_docked()
            elif reason != "stopped":
                self._auto_home.hold(f"home_{reason}")  # 같은 실패를 되풀이하지 않는다
        msg = finish_message(reason)
        why = ""
        if reason in ("not_found", "marker_lost"):
            why = self._marker_stats.summary()
        elif reason == "cannot_align":
            with self._lock:
                why = align_detail(self._home.align_error)
        elif reason == "obstacle":
            with self._lock:
                blocked_at = self._home.blocked_at_m
            if blocked_at is not None:
                why = f"앞 {blocked_at * 100:.0f}cm"
        if why:
            msg = f"{msg} ({why})"
            log(self, f"go_home finished: {reason} — {why}")
        else:
            log(self, f"go_home finished: {reason}")
        self._status(finish_state(reason), msg, _cmd_id(cmd))

    def _emergency_stop(self, cmd: protocol.Command) -> None:
        """🛑 강제 정지: 무엇을 하든 멈춘다 (바퀴는 stop_now가 이미 멈췄다).

        - 팔에도 늘 멈춤을 보낸다 (잡는 중이 아니어도: 팔이 혼자 하는 동작까지)
        - 바퀴에 0을 한 번 더 여러 번 보낸다
        - 사람이 새 명령을 줄 때까지 팔의 이동 부탁·보호자 조종·자동 집 복귀를 받지 않는다
        낙상 확인 중이면 다가가기는 멈추고, 그 자리에서 보기만 한다 (새 낙상 신호는 받는다: 응급).
        재롱으로 들린 팔도 접지 않고 그 자리에 둔다.
        """
        with self._lock:
            self._show.cancel_fold()
        self._stop_arm()
        self._gate.stop(FINAL_STOP_REPEAT)
        with self._lock:
            self._estopped = True
            self._drive.on_stop(cmd)
            self._auto_home.hold("emergency_stop")
        self.get_logger().warn(f"EMERGENCY STOP ({cmd.source or 'app'}) → wheels and arm stopped")
        self._status("idle", "🛑 강제 정지했어요", _cmd_id(cmd))

    def _check_link(self) -> None:
        """1초마다: 폰 연결·와이파이가 끊겼으면 하던 동작을 스스로 멈추고, 10초 지나면 집으로.

        우체국이 차 안에 있어 폰이 끊겨도 차 노드의 MQTT는 멀쩡하다 → 폰 확인 편지로 본다.
        낙상 확인 중이면 멈추지 않는다 (응급 확인은 폰이 없어도 끝까지 한다).
        """
        wifi = read_wifi_up()
        now = time.monotonic()
        with self._lock:
            self._link.on_wifi(wifi)
            event = self._link.check(now)
            busy = (
                self._driver.active is not None
                or self._home.active
                or self._object.active
                or self._show.active
            )
            if event == "back":
                self._link_home.clear()
            elif event is not None:
                self._link_home.on_lost(now)
                self._link_reason = event
            home_due = self._link_home.due(now)
        if home_due:
            self._try_link_home()
        if event is None:
            return
        if event == "back":
            log(self, "link back (phone or wifi)")
            return
        log(self, f"link lost ({event})")
        if not self._fall_busy.locked() and self._fetch.cancel():
            log(self, "link lost → fetch cancelled")
        if self._fall_busy.locked() or not busy:
            return
        self.stop_now()
        with self._lock:
            self._auto_home.hold(f"link_{event}")  # 다시 이어져도 스스로 집에 가지 않는다
        self.get_logger().warn(f"link lost ({event}) → stopped")
        self._status("idle", lost_message(event))

    def _start_fetch(self, cmd: protocol.Command) -> None:
        """가져와: 연습한 가져오기(이리 와 → 찾기 → 잡기 → 돌아오기 → 건네기)를 도구로 켠다."""
        cmd_id = _cmd_id(cmd)
        # 🐶 물어와 버튼은 grab remote + "game":"fetch" (#286) → 연습한 인형 물어와
        target = GAME_TARGET if is_fetch_game(cmd.args) else str(cmd.args.get("target") or "")
        if target not in (*FETCH_TARGETS, GAME_TARGET):
            log(self, f"grab {target!r} refused: not a fetch target")
            self._status("idle", unknown_target_message(target), cmd_id)
            return
        if not self._fetch.start(target):
            self._status("moving", FETCH_BUSY_MESSAGE, cmd_id)
            return
        self._fetch_cmd_id = cmd_id
        log(self, f"grab ({cmd.source or 'app'}) → fetch {target} started")
        self._status("moving", fetch_start_message(target), cmd_id)

    def _on_fetch_finished(self, target: str, code: int, cancelled: bool) -> None:
        log(self, f"fetch {target} finished: exit {code}{' (cancelled)' if cancelled else ''}")
        cmd_id, self._fetch_cmd_id = self._fetch_cmd_id, None
        msg = None if cancelled else fetch_finish_message(target, code)
        if msg is not None:
            self._status("idle", msg, cmd_id)

    def _try_link_home(self) -> None:
        """끊긴 채 10초가 지났다 → 팔을 접고 집으로 간다 (2026-12-15 사용자 결정).

        응급 확정 뒤(곁에 남음)·강제 정지 뒤·이미 집이면 가지 않는다.
        켠 뒤 집 자리(5cm·15°)를 벗어난 적이 없으면(켠 자리가 집) 가지 않는다
        (2026-12-17 사용자 결정).
        낙상 확인·빛 찾기·팔 잡기·따라 보기가 아직 끝나지 않았으면 다음 확인 때 다시 본다.
        """
        with self._lock:
            if self._link_homing:
                return
            drop = (
                self._marker is None
                or self._estopped
                or self._arm_up_hold
                or self._auto_home.hold_reason in LINK_HOME_NEVER
                or self._tracker.docked
                or not self._auto_home.worked
                or self._home.active
            )
            if drop:
                self._link_home.clear()
                return
            if self._is_busy() or self._track_busy.locked():
                return  # 하던 확인이 끝나면 간다
            self._link_home.clear()
            self._link_homing = True
            reason = self._link_reason
            gen = self._cmd_gen
        threading.Thread(target=self._link_home_run, args=(reason, gen), daemon=True).start()

    def _link_home_run(self, reason: str, gen: int) -> None:
        """팔이 들려 있으면 집 가는 동안 부딪히니 먼저 접고, 접혔다는 답을 받은 뒤에만 출발한다."""
        try:
            folded = self._owner_arm(
                {"cmd": "pose", "name": "fold"}, TRACK_FOLD_WAIT_S, cancelled=lambda: False
            )
            with self._lock:
                came_back = not self._link.lost or self._cmd_gen != gen
            if came_back:
                log(self, "link home: link back or new command → not going home")
                return
            if not folded:
                self.get_logger().warn("link home: arm did not fold → staying here")
                self._status("idle", "팔이 대답하지 않아 집에 가지 않고 기다려요")
                return
            log(self, f"link home: lost {HOME_AFTER_LOST_S:.0f}s ({reason}) → go home")
            self._start_home(None, auto=True)
            self._status("moving", home_message(reason))
        finally:
            with self._lock:
                self._link_homing = False

    def _stop_arm(self) -> None:
        """잡는 중인 팔에도 멈춤을 넘긴다 (팔은 stop을 언제든 가장 먼저 처리한다)."""
        payload = protocol.arm_stop()
        self.mqtt.publish(protocol.arm_cmd_topic(self.car_id), payload, qos=1)

    # ---------- 낙상 ----------

    def _handle_fall(self, event: protocol.FallEvent) -> None:
        self._owner_cancel.set()  # 이리 와 빛 찾기 중이면 그만두고 낙상부터 본다
        if not self._fall_busy.acquire(blocking=False):
            self.get_logger().warn("fall check already running, skipped")
            return
        log(self, f"fall suspected ({event.impact_g:.1f}g, {event.source})")
        self._end_show("fall suspected")  # 재롱잔치보다 낙상 확인이 먼저
        if self.args.vision == POSE_VISION:
            self._handle_pose_fall(event)
            return
        try:
            steps = FallCheckSteps(
                status=self._status,
                approach=self._approach_and_wait,
                capture=self._capture,
                sleep=time.sleep,
                publish_result=self._publish_result,
                encode_photo=encode_small_jpeg,
            )
            self._start_dispatch_video()
            payload = run_check(event, self._judge, steps)
            log(self, f"fall result sent: {describe_result(payload)}")
            confirmed = bool(json.loads(payload).get("confirmed"))
            if self._recorder is not None:
                self._recorder.on_result(confirmed)
            if confirmed:
                with self._lock:
                    self._auto_home.hold("emergency")  # 응급이면 집에 가지 않고 곁에 남는다
        except Exception as err:  # 낙상 흐름이 죽어도 차는 멈춰 있어야 한다
            self.stop_now()
            self.get_logger().error(f"fall check failed: {err}")
            if self._recorder is not None:
                self._recorder.on_result(False)  # 확정 못 한 영상은 남기지 않는다
        finally:
            self._fall_busy.release()

    def _handle_pose_fall(self, event: protocol.FallEvent) -> None:
        """_fall_busy를 쥔 채 부른다. 확정이면 낙상 확인을 끝낸 뒤 따라 보기를 시작한다."""
        confirmed = False
        try:
            confirmed = self._run_pose_fall(event)
        except Exception as err:  # 낙상 흐름이 죽어도 차는 멈춰 있어야 한다
            self.stop_now()
            self.get_logger().error(f"pose fall check failed: {err}")
            if self._recorder is not None:
                self._recorder.on_result(False)  # 확정 못 한 영상은 남기지 않는다
            self._publish_result(
                protocol.fall_result(False, MSG_FAILED, event=event, checked=False)
            )
            self._end_fall_eyes()
            self._fold_after_failure()
        finally:
            self._fall_busy.release()
        if confirmed:
            self._start_track()

    def _fold_after_failure(self) -> None:
        """확인하다 죽으면 팔이 든 채일 수 있다. 접어 둔다 (차는 이미 멈춤)."""
        with self._lock:
            self._arm_up_hold = False
        self._owner_arm({"cmd": "pose", "name": "fold"}, TRACK_FOLD_WAIT_S, cancelled=lambda: False)

    # ---------- 낙상: 손목 카메라 자세 모델 (#46 --vision pose) ----------

    def _run_pose_fall(self, event: protocol.FallEvent) -> bool:
        """둘러보기 → 다가가기 → 확인 (→ 가까이·옆에서 다시 보기). 결과를 보낸다. 확정이면 True.

        다른 동작은 모두 멈추고 시작한다. 확인 중 멈춤이 오면 차는 더 움직이지 않고 보기만 한다.
        확정이면 팔을 든 채 두고 칩·손목 사진도 그대로 둔다 (따라 보기가 이어 쓴다).
        """
        self.stop_now()  # 이리 와·다가가기·명령 움직임은 그만 (낙상이 먼저)
        self._fall_hold.clear()
        self._wait_track_end()
        self._status("checking", FALL_STATUS_SCAN)
        self._start_dispatch_video()
        self._start_fall_eyes()
        # 물어와 도중이면 든 물건부터 내려놓는다 (안 들었으면 팔이 바로 답함). 실패해도 확인은 한다
        put_down(
            lambda cmd, timeout: self._arm_call(cmd, timeout, cancelled=lambda: False),
            self._stop_arm,
            time.sleep,
            time.monotonic,
            lambda line: log(self, line),
        )
        chip = self._open_pose_detector_waiting()
        if chip:
            result = run_pose_fall(self._fall_ports(), self._fall_config())
        else:
            result = FallRunResult(False, False, "no_pose_model")
        log(self, f"pose fall finished: {result.reason} (confirmed {result.confirmed})")
        verdict = "CONFIRMED" if result.confirmed else "not fall"
        self._set_fall_view_status(f"{verdict} {result.reason}")
        payload = protocol.fall_result(
            result.confirmed,
            fall_message(result),
            event=event,
            moving=result.moving,
            photo_jpeg=result.photo_jpeg,
            checked=result.checked,
        )
        self._publish_result(payload)
        log(self, f"fall result sent: {describe_result(payload)}")
        if self._recorder is not None:
            self._recorder.on_result(result.confirmed)
        with self._lock:
            self._arm_up_hold = result.confirmed  # 확정: 팔을 든 채 (명령이 오면 접음)
            if result.confirmed:
                self._auto_home.hold("emergency")  # 응급이면 집에 가지 않고 곁에 남는다
        if not result.confirmed:
            self._end_fall_eyes()
        return result.confirmed

    def _fall_config(self) -> FallFlowConfig:
        """집에서는 차를 돌리지 않고 앞쪽만, 아니면 차를 돌려 한 바퀴 (2026-12-15 사용자 결정)."""
        if self._tracker.docked:
            return FallFlowConfig(scan=dataclasses.replace(DEFAULT_SCAN, car_turns=0))
        return FallFlowConfig()

    def _fall_ports(self) -> FallPorts:
        return FallPorts(
            arm=lambda cmd, timeout: self._owner_arm(cmd, timeout, cancelled=lambda: False),
            turn=lambda deg: self._owner_turn(deg, cancelled=self._fall_hold.is_set),
            velocity=self._fall_velocity,
            halt=self._fall_halt,
            reading=self._fall_reading,
            people=self._fall_people,
            photo=self._fall_photo,
            held=self._fall_hold.is_set,
            now=time.monotonic,
            sleep=time.sleep,
            log=lambda msg: log(self, msg),
        )

    def _fall_velocity(self, vx: float, vy: float, wz: float) -> bool:
        """팔 든 채 속도. 타이머가 멈춤 문(#182)으로 보낸다. 멈춤이 끼어들었으면 False."""
        with self._lock:
            if self._fall_hold.is_set():
                self._owner_vel = None
                return False
            self._owner_vel, self._owner_vel_at = (vx, vy, wz), time.monotonic()
        return True

    def _fall_halt(self) -> None:
        with self._lock:
            self._owner_vel = None

    def _fall_reading(self):
        with self._lock:
            return self._arm_up_sensor.latest()

    def _latest_wrist(self) -> tuple[float, np.ndarray] | None:
        import cv2

        with self._wrist_lock:
            last = self._wrist_frames[-1] if self._wrist_frames else None
        if last is None:
            return None
        bgr = cv2.imdecode(np.frombuffer(last[1], dtype=np.uint8), cv2.IMREAD_COLOR)
        return None if bgr is None else (last[0], bgr)

    def _fall_view_frame(self) -> tuple[float, np.ndarray, list, str] | None:
        """가장 새 손목 사진과 그 속 사람들. 낙상 확인이 이미 본 사진이면 그 결과를 쓴다."""
        frame = self._latest_wrist()
        if frame is None:
            return None
        at, bgr = frame
        with self._view_lock:
            shot, status = self._fall_view_shot, self._fall_view_status
        if shot is not None and shot[0] == at:
            return at, shot[1], shot[2], status
        with self._person_lock:
            detector = self._pose_detector
            if detector is None:
                return at, bgr, [], status
            try:
                people = detector.detect(bgr, at)
            except Exception as err:  # 한 장 실패해도 다음 사진으로 계속한다
                self.get_logger().warn(f"fall view pose skipped: {err}")
                people = []
        return at, bgr, people, status

    def _fall_people(self):
        """새로 온 손목 사진 속 사람들 (자세 모델). 새 사진이 없으면 None. 저장하지 않는다."""
        with self._wrist_lock:
            at = self._wrist_frames[-1][0] if self._wrist_frames else None
        if at is None or at == self._pose_seen_at:
            return None
        self._pose_seen_at = at
        frame = self._latest_wrist()
        if frame is None:
            return at, []
        with self._person_lock:
            detector = self._pose_detector
            if detector is None:
                return at, []
            try:
                people = detector.detect(frame[1], at)
            except Exception as err:  # 한 장 실패해도 다음 사진으로 계속한다
                self.get_logger().error(f"pose frame skipped: {err}")
                return at, []
        if self._fall_view_pub is not None:
            with self._view_lock:
                self._fall_view_shot = (at, frame[1], list(people))
        return at, people

    def _fall_photo(self) -> bytes | None:
        frame = self._latest_wrist()
        return None if frame is None else encode_small_jpeg(frame[1])

    def _open_pose_detector(self) -> bool:
        """_person_lock 안에서 부른다. 헤일로는 모델 하나만이라 사람 찾기 칩을 먼저 닫는다."""
        if self._pose_detector is not None:
            return True
        if self._person_detector is not None:
            self._person_detector.close()
            self._person_detector = None
        detector = HailoPoseDetector(self.args.pose_model)
        try:
            detector.open()
        except Exception as err:  # 칩이 없거나 다른 프로그램이 쓰는 중
            self.get_logger().warn(f"pose detector unavailable ({err})")
            return False
        self._pose_detector = detector
        return True

    def _open_pose_detector_waiting(self) -> bool:
        """칩을 연다. 물어와 도구가 막 끝나며 칩을 놓는 중일 수 있어 잠시 다시 해 본다."""
        end = time.monotonic() + POSE_CHIP_WAIT_S
        while True:
            with self._person_lock:
                if self._open_pose_detector():
                    return True
            if time.monotonic() >= end:
                return False
            time.sleep(POSE_CHIP_RETRY_S)

    def _close_pose_detector(self) -> None:
        """_person_lock 안에서 부른다."""
        if self._pose_detector is not None:
            self._pose_detector.close()
            self._pose_detector = None

    def _start_fall_eyes(self) -> None:
        with self._wrist_lock:
            self._wrist_frames.clear()
            self._fall_wrist = True
        self._camera.set_checking(True)
        self._arm_camera(True)  # 자동 밝기 (빛 찾기의 어두운 노출을 물려받지 않게)
        self._start_fall_view("check")

    def _end_fall_eyes(self) -> None:
        """손목 사진 모으기·자세 모델을 놓는다. 녹화·보호자 실시간이 쓰면 카메라는 켜 둔다."""
        with self._wrist_lock:
            self._fall_wrist = False
            self._wrist_frames.clear()
        if self._camera.set_checking(False) is False:
            self._arm_camera(False)
        with self._person_lock:
            self._close_pose_detector()

    # ---------- 확정 뒤 따라 보기 (#46) ----------

    def _start_track(self) -> None:
        """팔 든 채 받침·손목만 돌려 사람을 화면 가운데에 둔다 (차는 안 움직임).

        끝: 보호자 조종(팔 든 채, 2026-12-15 팀 합의)·멈춤(팔 든 채)·다른 명령(팔 접고 그 명령)·
        새 낙상 신호. 팔은 명령이 올 때까지 든 채 둔다 (2026-12-15 사용자 결정).
        """
        if not self._track_busy.acquire(blocking=False):
            return
        self._track_end.clear()
        threading.Thread(target=self._track_loop, daemon=True).start()

    def _track_loop(self) -> None:
        self._set_fall_view_status("track")
        try:
            run_fall_track(self._fall_ports(), self._track_end.is_set)
        except Exception as err:  # 따라 보기가 죽어도 차는 서 있다 (바퀴를 쓰지 않음)
            self.get_logger().error(f"fall track failed: {err}")
        finally:
            self._end_fall_eyes()
            self._track_busy.release()

    def _end_track(self, fold: bool) -> None:
        """따라 보기를 끝낸다. 팔 접기는 _after_fold가 한다."""
        self._track_end.set()
        if fold:
            log(self, "fall track: command → fold arm first")

    def _wait_track_end(self) -> None:
        self._end_track(fold=False)
        end = time.monotonic() + TRACK_FOLD_WAIT_S
        while self._track_busy.locked() and time.monotonic() < end:
            time.sleep(OWNER_POLL_S)

    def _after_fold(self, cmd: protocol.Command, gen: int) -> None:
        """팔을 든 채였으면 접은 뒤 명령을 한다. 그사이 멈춤이 왔으면 명령은 버린다."""
        with self._fold_lock:
            self._wait_track_end()
            if self._arm_up_hold:
                self._status("moving", "팔을 접고 할게요", _cmd_id(cmd))
                folded = self._owner_arm(
                    {"cmd": "pose", "name": "fold"},
                    TRACK_FOLD_WAIT_S,
                    cancelled=lambda: self._cmd_gen != gen,
                )
                if not folded:
                    log(self, f"{cmd.cmd} dropped: arm not folded")
                    self._status("idle", "팔을 접지 못해 하지 않았어요", _cmd_id(cmd))
                    return
                with self._lock:
                    self._arm_up_hold = False
        if self._cmd_gen != gen:
            log(self, f"{cmd.cmd} dropped: stopped while folding")
            return
        self._handle_command(cmd)

    def _approach_and_wait(self) -> None:
        motion = plan_motion(
            protocol.Command(cmd="approach", source="fall", gesture=None, ts=0), self._limits
        )
        self._motion_done.clear()
        self._start_motion(motion, None)
        # 도착·시간 끝·멈춤 명령 중 하나가 오면 깬다. 혹시 몰라 시간 제한도 둔다.
        if not self._motion_done.wait(motion.duration_s + 2.0):
            self.stop_now()

    def _capture(self):
        msg = self._color_msg
        if msg is None:
            self.get_logger().warn(f"no color frame yet on {COLOR_TOPIC} → no photo")
            return None
        age = time.monotonic() - self._color_at
        if age > MAX_FRAME_AGE_S:
            self.get_logger().warn(f"color frame too old ({age:.1f}s) → no photo")
            return None
        try:
            return bgr_from_buffer(bytes(msg.data), msg.width, msg.height, msg.step, msg.encoding)
        except ValueError as err:
            self.get_logger().error(f"color frame skipped: {err}")
            return None

    def _publish_result(self, payload: str) -> None:
        self.mqtt.publish(protocol.fall_result_topic(self.car_id), payload, qos=1)

    # ---------- 출동 영상 (#199) ----------

    def _start_dispatch_video(self) -> None:
        if self._recorder is None:
            return
        self._report_clip(self._recorder.start(), camera_off=False)
        self._camera.set_recording(True)
        self._arm_camera(True)  # 이미 켜져 있어도 보낸다 (팔 서비스를 다시 켰을 수 있음)
        log(self, "dispatch video started (wrist camera on)")

    def _arm_camera(self, on: bool, exposure: int | None = None) -> None:
        payload = protocol.arm_camera(on, exposure)
        self.mqtt.publish(protocol.arm_cmd_topic(self.car_id), payload, qos=1)

    def _sync_live_camera(self) -> None:
        """보호자가 실시간 영상을 켜고 끄는 대로 손목 카메라를 켜고 끈다 (#200)."""
        if self._video is None:
            return
        watching = self._video.wants_camera
        if watching == self._live_watching:
            return
        self._live_watching = watching
        log(self, "guardian live view " + ("on" if watching else "off"))
        change = self._camera.set_watching(watching)
        if change is not None:
            self._arm_camera(change)

    def _on_wrist(self, msg: CompressedImage) -> None:
        # ROS 스레드에서는 받아 두기만 한다.
        # 풀고 쓰는 일은 녹화 스레드가 해서 주행 타이머를 막지 않는다
        recording = self._recorder is not None and self._recorder.active
        with self._wrist_lock:
            if recording or self._camera.on:
                self._wrist_jpeg = bytes(msg.data)
            if self._wrist_collect or self._fall_wrist:
                self._wrist_frames.append((time.monotonic(), bytes(msg.data)))

    def _record_loop(self) -> None:
        import cv2

        recorder = self._recorder
        assert recorder is not None
        while True:
            time.sleep(FRAME_INTERVAL_S / 2)
            with self._wrist_lock:
                jpeg, self._wrist_jpeg = self._wrist_jpeg, None
            try:
                self._sync_live_camera()
                if jpeg is not None and self._video is not None:
                    self._video.offer_frame(jpeg)  # 보는 중일 때만 맡고, 초당 5장으로 보낸다
                if jpeg is not None and recorder.active:
                    frame = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if frame is not None:
                        recorder.add_frame(frame)
                self._report_clip(recorder.tick())
            except Exception as err:  # 녹화가 망가져도 주행·낙상 흐름은 그대로 간다
                self.get_logger().error(f"dispatch video failed: {err}")
                self._report_clip(recorder.abandon())

    def _report_clip(self, outcome: ClipOutcome | None, camera_off: bool = True) -> None:
        if outcome is None:
            return
        if camera_off and self._camera.set_recording(False) is False:
            self._arm_camera(False)  # 보호자가 실시간으로 보는 중이면 끄지 않는다
        if outcome.kept and outcome.path is not None and self._video is not None:
            self._video.on_clip_kept(outcome.path)  # 서버로 올리기 (#200)
        if outcome.kept and outcome.path is not None:
            log(self, f"dispatch video kept: {outcome.path.name} ({outcome.frames} frames)")
        else:
            log(self, f"dispatch video deleted ({outcome.frames} frames)")

    def close_person_detector(self) -> None:
        with self._person_lock:
            if self._person_detector is not None:
                self._person_detector.close()
                self._person_detector = None
            self._close_pose_detector()

    def close_recorder(self) -> None:
        if self._recorder is not None:
            self._report_clip(self._recorder.close())

    def close_video(self) -> None:
        if self._video is not None:
            self._video.close()  # 남은 실시간 장면을 지우고 토큰을 버린다


def _describe_front(front) -> str:
    """앞 막힘 점: 앞쪽/뒤쪽 점 수와 비율 (사람이면 높고, 물건 너머 사람이면 낮다)."""
    if front is None:
        return "solid -"
    ratio = "-" if front.ratio is None else f"{front.ratio:.2f}"
    top = "-" if front.top_m is None else f"{front.top_m * 100:.0f}cm"
    width = "-" if front.width_m is None else f"{front.width_m * 100:.0f}cm"
    return f"solid {ratio} ({front.near}/{front.behind}) top {top} width {width}"


def _describe_box(box) -> str:
    """사람 상자 (손목 사진 픽셀). 크기로 얼마나 가까운지 실물 기록에서 보려고 높이도 적는다."""
    if box is None:
        return "-"
    x0, y0, x1, y1 = box
    return f"({x0:.0f},{y0:.0f})-({x1:.0f},{y1:.0f}) h{y1 - y0:.0f}"


def _describe_depth(reading) -> str:
    """앞 거리 왼쪽·가운데·오른쪽 (m, 안 보이면 -). 옆걸음이 어느 쪽을 골랐는지 실물에서 보려고."""
    if reading is None:
        return "no depth"
    parts = (
        "-" if d is None else f"{d:.2f}"
        for d in (reading.left_m, reading.center_m, reading.right_m)
    )
    return "depth L/C/R " + "/".join(parts)


def _describe_object_step(reason: str, seen, reading) -> str:
    """물건 앞에 가기 판단 이유가 바뀔 때 남길 한 줄 (왜 서 있는지 실물 시험에서 보려고)."""
    where = "object unseen" if seen is None else f"object {seen.x_m:.2f}/{seen.y_m:+.2f} m"
    ahead = "no depth" if reading is None else f"center {reading.center_m}"
    return f"{reason} ({where}, {ahead})"


def _cmd_id(cmd: protocol.Command | None) -> str | None:
    """명령에 붙은 id (끝났을 때 같은 id로 답한다). 없으면 None."""
    if cmd is None:
        return None
    value = cmd.args.get("id")
    return value if isinstance(value, str) else None


def _describe_people(people: list[PersonTarget]) -> str:
    if not people:
        return "no person"
    parts = []
    for t in people:
        distance = "--" if t.distance_m is None else f"{t.distance_m:.2f}m"
        parts.append(f"{distance} {math.degrees(t.bearing_rad):+.0f}deg")
    return "people: " + ", ".join(parts)


def _raise_interrupt(_signum: int, _frame: object) -> None:
    raise KeyboardInterrupt


def fetch_script(args: argparse.Namespace) -> Path | None:
    """가져오기 도구 경로. --no-fetch이거나 파일이 없으면 None (grab은 예전처럼 "못 함")."""
    if not args.fetch:
        return None
    script = Path(args.fetch_script) if args.fetch_script else FETCH_SCRIPT
    return script if script.is_file() else None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="WatchOut 실제 로봇카 노드 (#82)")
    p.add_argument("--id", default="wo-pi", help="MQTT 토픽에 쓰는 차 id")
    p.add_argument("--name", default="WatchOut 로봇카", help="폰 목록에 보일 이름")
    p.add_argument("--host", help="폰에 알려줄 차 주소 (기본: 자동)")
    p.add_argument("--mqtt-host", default="127.0.0.1")
    p.add_argument("--mqtt-port", type=int, default=1883)
    p.add_argument(
        "--embedded-broker", action="store_true", help="mosquitto 대신 amqtt를 직접 연다"
    )
    # 기본 none: ask는 입력 창 없이 켜면 멈췄고, deny는 진짜 낙상도 "아님"으로 보냈다 (#262)
    p.add_argument(
        "--vision",
        choices=(*DemoJudge.MODES, POSE_VISION),
        default="none",
        help="쓰러짐 판단: pose 손목 카메라 자세 모델(#46), none 판단 못 함(checked:false), "
        "ask y/n, auto, deny",
    )
    p.add_argument("--pose-model", default=DEFAULT_POSE_MODEL_PATH, help="헤일로 자세 모델 .hef")
    p.add_argument("--speed", type=float, default=DEFAULT_LINEAR_SPEED_MPS, help="앞뒤 속도 m/s")
    p.add_argument("--turn-speed", type=float, default=DEFAULT_TURN_SPEED_RAD_S, help="rad/s")
    p.add_argument("--approach-s", type=float, default=DEFAULT_APPROACH_S, help="다가가기 최대 초")
    p.add_argument(
        "--no-person-approach",
        dest="person_approach",
        action="store_false",
        help="이리 와를 사람을 보며 가지 않고 앞으로 몇 초만 가기 (예전 방식)",
    )
    p.add_argument(
        "--no-owner-view",
        dest="owner_view",
        action="store_false",
        help="이리 와 빛 찾기 화면(사람 네모·빛 원, 상황판으로 보기)을 보내지 않기",
    )
    p.add_argument(
        "--no-fall-view",
        dest="fall_view",
        action="store_false",
        help="낙상 확인 화면(관절 점·뼈대·자세, 상황판으로 보기)을 보내지 않기",
    )
    p.add_argument(
        "--no-fetch",
        dest="fetch",
        action="store_false",
        help="가져와(grab) 명령으로 차의 가져오기 도구(fetch_run.py)를 켜지 않기",
    )
    p.add_argument("--fetch-script", help="가져오기 도구 경로 (기본: 리포 옆 fetch_run.py)")
    p.add_argument(
        "--no-owner-call",
        dest="owner_call",
        action="store_false",
        help="이리 와 때 팔로 빛을 찾지 않고 정면 사람에게 바로 가기 (#208 전 방식)",
    )
    p.add_argument(
        "--person-speed",
        type=float,
        default=CAR_NODE_LINEAR_MPS,
        help="사람에게 다가가는 최고 속도 m/s (≤0.5)",
    )
    p.add_argument("--person-model", default=DEFAULT_MODEL_PATH, help="사람 찾기 모델(.hef)")
    p.add_argument("--camera-height-m", type=float, default=DEFAULT_CAMERA_HEIGHT_M)
    p.add_argument("--camera-pitch-deg", type=float, default=DEFAULT_CAMERA_PITCH_DEG)
    p.add_argument("--clip-dir", default=DEFAULT_CLIP_DIR, help="출동 영상 작업·보낼 칸 (#199)")
    p.add_argument(
        "--no-record-dispatch",
        dest="record_dispatch",
        action="store_false",
        help="출동 영상(팔 손목 카메라) 녹화 끄기",
    )
    p.add_argument(
        "--no-guardian-video",
        dest="guardian_video",
        action="store_false",
        help="보호자 영상 끄기: 확정 영상 올리기·실시간 영상·보호자 조이스틱 (#200·#205)",
    )
    p.add_argument(
        "--lens-x-m", type=float, default=DEFAULT_LENS_X_M, help="차 중심 → 컬러 렌즈 앞 거리"
    )
    p.add_argument(
        "--arm-base-x-m",
        type=float,
        default=DEFAULT_ARM_BASE_X_M,
        help="차 중심 → 팔 받침 축 앞 거리 (뒤면 음수). 물건 앞에 가기(#169)의 서는 자리",
    )
    p.add_argument(
        "--home-after-s",
        type=float,
        default=DEFAULT_DELAY_S,
        help="일이 끝나고 이만큼 조용하면 집으로 (0 = 자동 복귀 끔)",
    )
    p.add_argument(
        "--home-dock-gap-m",
        type=float,
        default=DEFAULT_DOCK_GAP_M,
        help="주차했을 때 차 중심 → 벽(마커) 거리",
    )
    p.add_argument(
        "--home-entry-m", type=float, default=DEFAULT_ENTRY_M, help="입구 지점: 주차 자리에서 앞"
    )
    p.add_argument(
        "--home-back-m", type=float, default=DEFAULT_BACK_M, help="180° 돈 뒤 뒤로 갈 거리 (≤0.30)"
    )
    p.add_argument(
        "--home-side-offset-cm",
        type=float,
        default=0.0,
        help="주차 자리 좌우 보정 cm (벽을 바라볼 때 오른쪽 +). 늘 한쪽으로 치우치면 반대로",
    )
    p.add_argument(
        "--home-heading-trim-deg",
        type=float,
        default=0.0,
        help="주차 뒤 차 앞이 왼쪽으로 기울면 그만큼(도) 오른쪽으로 더 돈다 (오른쪽 +)",
    )
    p.add_argument(
        "--home-start",
        choices=("docked", "unknown"),
        default="unknown",
        help="켤 때 어디 있나: unknown(기본, 집에 갈 때 마커부터 찾음) · docked(주차 자리에서 켬)",
    )
    p.add_argument(
        "--imu-yaw-sign",
        type=float,
        choices=(1.0, -1.0, 0.0),
        default=1.0,
        help="/imu 자이로 z 부호 (차에 붙은 방향이 반대면 -1, 자이로를 안 쓰려면 0)",
    )
    p.add_argument("--home-marker-id", type=int, default=DEFAULT_MARKER_ID)
    p.add_argument("--home-marker-size-m", type=float, default=DEFAULT_MARKER_SIZE_M)
    return p.parse_args(argv)


def main() -> None:
    args = parse_args()
    # cloud(보호자 영상·조이스틱) 모듈 기록도 car_node.log에 남긴다 (토큰·영상은 찍지 않음)
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(levelname)s %(message)s")
    try:
        protocol.mqtt_login()  # 아이디·비밀번호 설정이 반쪽이면 차를 켜기 전에 바로 알린다 (#135)
    except ValueError as e:
        raise SystemExit(f"MQTT 설정 오류: {e}") from None
    if os.environ.get("ROS_DOMAIN_ID") != TEAM_DOMAIN_ID:
        print(f"⚠ ROS_DOMAIN_ID={os.environ.get('ROS_DOMAIN_ID')} (팀 값은 {TEAM_DOMAIN_ID})")
    if args.embedded_broker:
        start_embedded_broker(args.mqtt_port)
    # ROS 기본 종료 처리를 끄고 직접 처리한다: 종료 직전에 0 속도를 보내야 한다 (#80과 같은 방식).
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    signal.signal(signal.SIGINT, _raise_interrupt)
    signal.signal(signal.SIGTERM, _raise_interrupt)
    node = WatchOutCarNode(args)
    stop = threading.Event()
    host = args.host or local_ip()
    threading.Thread(
        target=announce_forever,
        args=(args.id, args.name, host, args.mqtt_port, stop),
        daemon=True,
    ).start()
    node.start_mqtt()
    log(node, f"ready: '{args.name}' {host}:{args.mqtt_port}, UDP {protocol.DISCOVERY_PORT}")
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        node.stop_now()
        node.close_person_detector()
        node.close_recorder()
        node.close_video()
        node.close_mqtt()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
