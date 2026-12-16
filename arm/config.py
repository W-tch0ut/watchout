"""설정 모음 — 자주 바꾸는 값은 여기만 고치면 된다 (나중에 UI 도 이 값을 읽고 쓴다).

경로는 모두 '이 폴더 기준' 이라서, 폴더째 라즈베리파이로 옮겨도 그대로 동작한다.
환경변수(MOBILE_ARM_CAMERA 등)를 주면 파일을 안 고치고도 바꿀 수 있다.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent  # mobile_arm 폴더 (어디로 옮겨도 자기 위치)
DATA_DIR = ROOT / "data"  # 보정값 · 자세 · 녹화
MODELS_DIR = ROOT / "models"  # AI 모델 파일 (.pt / _ncnn_model 폴더)
DATASET_DIR = ROOT / "dataset"  # 학습용으로 모은 사진
IS_PI = sys.platform.startswith("linux")  # 라즈베리파이(리눅스)인지

# ── 카메라 ──────────────────────────────────────────────────────────────
_WRIST_CAM_PI = (
    "/dev/v4l/by-id/usb-icSpring_icspring_camera-video-index0"  # 손목 카메라 고정 이름 (Pi)
)
CAMERA = os.environ.get("MOBILE_ARM_CAMERA") or (
    _WRIST_CAM_PI if IS_PI and Path(_WRIST_CAM_PI).exists() else "0"
)  # 카메라 번호(0,1..) 또는 장치 경로
CAMERA_SIZE = (640, 480)  # 카메라에서 받는 크기 (가로 × 세로, 클수록 느림)
# 손목 카메라가 옆으로 누워 달려 있음 (2026-11-30 사진 확인) → 반시계 90° 돌려서 똑바로.
# 0 = 안 돌림, 90 = 반시계, -90 = 시계, 180 = 뒤집기. PC 노트북 카메라로 시험할 때는 MOBILE_ARM_CAMERA_ROTATE=0
CAMERA_ROTATE = int(os.environ.get("MOBILE_ARM_CAMERA_ROTATE", "90" if IS_PI else "0"))

# ── 손목 카메라 위치 · 렌즈 (근접 모드: 화면 속 물체 → 바닥 위 cm) ───────────
# 렌즈 값: 17_cam_intrinsics.py (체스판) 로 재면 data/wrist_cam_intrinsics.json 이 생기고 그것을 우선 씀
WRIST_CAM_INTRINSICS = DATA_DIR / "wrist_cam_intrinsics.json"
WRIST_CAM_HFOV_DEG = 52  # 보정 전 대략값: 돌린 화면(세로로 긴 480×640)의 가로 시야각
# 렌즈 위치: 그리퍼 끝(두 손가락 사이) 기준 (m) — ⚠ 실측 필요 (사진으로 짐작한 값)
WRIST_CAM_BACK = 0.125  # 그리퍼 끝에서 손목 쪽으로 렌즈까지 (그리퍼가 가리키는 방향의 반대). 2026-11-30 대략 실측 125mm
WRIST_CAM_LEFT = 0.07  # 그리퍼 가운데에서 왼쪽으로 (차 앞에서 볼 때 오른쪽)
WRIST_CAM_UP = 0.00  # 그리퍼 가운데보다 위 (기본 자세에서)
WRIST_CAM_MASK_RIGHT = 0.20  # 돌린 화면 오른쪽 20% 는 그리퍼 손가락이 가림 → 그 안의 인식은 버림

# ── AI 물체 인식 (YOLO) ─────────────────────────────────────────────────
# YOLOv8s = 자동차 Pi 의 Hailo 예제(yolov8s_h8.hef)와 같은 모델 → PC · CPU · Hailo 결과가 비슷하게 나옴
# Pi 에서는 NCNN 형식이 몇 배 빠름 → scripts/09_export_for_pi.py 로 만든 뒤 자동으로 그것을 씀
MODEL_NAME = os.environ.get("MOBILE_ARM_MODEL_NAME", "yolov8s")  # 더 가볍게: yolov8n
MODEL_PT = MODELS_DIR / f"{MODEL_NAME}.pt"  # 기본 모델 (사람·컵·병 등 80가지)
MODEL_NCNN = MODELS_DIR / f"{MODEL_NAME}_ncnn_model"  # Pi 용 빠른 형식
MODEL = os.environ.get("MOBILE_ARM_MODEL") or str(
    MODEL_NCNN if (IS_PI and MODEL_NCNN.exists()) else MODEL_PT
)
CONFIDENCE = 0.45  # 이 확신도(0~1) 이상만 '찾았다' 로 봄
# 내 물체 모델(my_best)의 물체별 기준선. 여기 없는 물체는 CONFIDENCE. 모델을 바꾸면 다시 정해야 한다
CLASS_CONFIDENCE = {"glasses": 0.60, "phone": 0.70, "remote": 0.25}
# 같은 모델을 Hailo 칩용(8비트)으로 바꾼 my_best.hef 의 기준선 (칩에선 점수 분포가 달라 따로 정함).
# 2026-12-15 hef 66cffc66 기준, 차에서 쓰는 값. hef 를 바꾸면 다시 정해야 한다
HAILO_CLASS_CONFIDENCE = {
    "glasses": 0.55,
    "phone": 0.60,
    "remote": 0.60,
    "cup": 0.60,
    "teddy": 0.50,
}
IMG_SIZE = 320 if IS_PI else 640  # AI 에 넣는 사진 크기 (Pi 는 작게 → 빠르게)

# ── Hailo-8 AI 가속기 (자동차 Pi 에만 있음) ─────────────────────────────
# "auto" = Hailo 칩 · 라이브러리 · 모델이 다 있으면 Hailo, 아니면 위의 YOLO(CPU)
# "hailo" = Hailo 만 (없으면 오류) / "yolo" = 항상 CPU
DETECTOR = os.environ.get("MOBILE_ARM_DETECTOR", "auto")
_HEF_CANDIDATES = [
    MODELS_DIR / "yolov8s_h8.hef",  # 이 폴더에 넣어 둔 것 (우선)
    Path("/home/ubuntu/shared/hailo/models/yolov8s_h8.hef"),  # 자동차 Pi 도커 공유 폴더의 예제 모델
]


def path_exists(p: Path) -> bool:
    """파일이 있나. 들어갈 권한이 없는 폴더(예: CI 컴퓨터의 /home/ubuntu)면 오류 대신 '없음'.
    Python 3.12 의 Path.exists() 는 권한이 없으면 False 가 아니라 PermissionError 를 던져서,
    이 파일을 불러오기만 해도 테스트가 멈췄다 (#150)"""
    try:
        return p.exists()
    except OSError:
        return False


HAILO_HEF = os.environ.get("MOBILE_ARM_HEF") or str(
    next((p for p in _HEF_CANDIDATES if path_exists(p)), _HEF_CANDIDATES[0])
)
# 자동차 프로그램과 Hailo 칩을 '동시에' 쓸 때만 1 (hailort 서비스가 켜져 있어야 함). 평소엔 0
HAILO_SHARED = os.environ.get("MOBILE_ARM_HAILO_SHARED", "0") == "1"
# 팔의 물체 인식(vision/object_finder.py): auto = 차(칩 있음)면 my_best.hef, 아니면 my_best.pt(CPU)
ARM_DETECTOR = os.environ.get("MOBILE_ARM_ARM_DETECTOR", "auto")
CHIP_OPEN_RETRIES = 3  # 칩을 다른 프로그램이 쓰고 있을 때 몇 번 다시 열어 볼지
CHIP_OPEN_WAIT = 1.0  # 다시 열기 전에 쉬는 시간 (초)


def hailo_service_socket():
    """hailort 서비스 소켓 파일 경로 (HAILORT_SERVICE_ADDRESS 가 없으면 Hailo 기본값)"""
    addr = os.environ.get("HAILORT_SERVICE_ADDRESS", "unix:///tmp/hailort_uds.sock")
    return addr[len("unix://") :] if addr.startswith("unix://") else addr


# ── 사람 안전 ───────────────────────────────────────────────────────────
PERSON_STOP_ANY = True  # True: 사람이 화면에 '보이기만' 해도 팔 멈춤 (가장 안전, 처음엔 이것)
PERSON_NEAR_AREA = 0.10  # False 일 때: 사람 상자가 화면의 10% 이상이면 '가깝다' → 멈춤
DETECTION_MAX_AGE = 1.0  # 인식 결과가 이 초보다 오래되면(카메라 멈춤 등) '위험' 으로 봄
RESUME_DELAY = 1.5  # 사람이 사라진 뒤 이 초 동안 계속 안 보여야 다시 움직임

# ── 내가 학습한 모델 (있으면 '사람 감지 모델' 과 함께 돌림) ───────────────
# 내 모델은 내 물체만 안다 → 사람 감지(안전)는 항상 기본 모델(YOLOv8s, 차에서 검증됨)이 맡고,
# 내 모델은 물체 찾기만 더한다. 내 모델은 더 정확하고 가벼운 YOLO11s 에서 출발해 학습
# (Hailo 로 바꿨을 때 정확도가 많이 떨어지면: MOBILE_ARM_MY_BASE=yolov8s 로 다시 학습 — 사진·이름표는 그대로)
MY_BASE_NAME = os.environ.get("MOBILE_ARM_MY_BASE", "yolo11s")
MY_BASE_PT = MODELS_DIR / f"{MY_BASE_NAME}.pt"  # 학습 출발점 (공식 모델)
MY_MODEL_PT = MODELS_DIR / "my_best.pt"  # 13_train.py 결과 (PC · CPU 용)
MY_MODEL_HEF = MODELS_DIR / "my_best.hef"  # Hailo 용으로 바꾼 것 (14_export_for_hailo.py → 변환)
MY_LABELS = MODELS_DIR / "my_best.labels.json"  # 내 모델의 이름 목록 (순서 중요, 13 이 만듦)
# GPU 서버 학습 (28_gpu_train_ui.py). 접속은 SSH 열쇠로만 — 비밀번호는 여기 적지 않기
GPU_HOST = os.environ.get("MOBILE_ARM_GPU_HOST", "")  # 공개 저장소 → 주소는 각자 PC 환경변수로만

# ── 집을 물체 ───────────────────────────────────────────────────────────
TARGET_CLASSES = ["cup", "bottle", "sports ball"]  # 기본 모델이 아는 이름 중 집을 것
if MY_LABELS.exists():  # 내 모델이 있으면 그 이름들을 집을 물체로 씀
    import json

    TARGET_CLASSES = [
        n for n in json.loads(MY_LABELS.read_text(encoding="utf-8"))["names"] if n != "person"
    ]

# ── 각도 계산 방식 (arm_ik.py 설명 참고) ─────────────────────────────────
# "center" = 서보 2048 이 설계도 0° (모터에 가운데 기준이 저장된 팔). 08_zero_check.py 로 눈 확인
ANGLE_MODEL = os.environ.get("MOBILE_ARM_ANGLE_MODEL", "center")

# ── 기본 자세 (접기) ─────────────────────────────────────────────────────
# 팔은 작게 접되, 그리퍼(= 손목 카메라)는 주변을 보도록. 0 = 정면, + = 위, - = 아래 (도)
# -5 = 정면에서 살짝 아래: 서 있는 사람과 차 앞 바닥의 물체를 같이 본다
FOLD_VIEW_PITCH_DEG = -5

# ── 차 위의 팔 · 카메라 위치 (⚠ 실측 필요: 자로 재서 고치기, 단위 m) ──────────
# 팔 기준점 = '팔이 도는 중심' (위에서 보이는 베이스 회전판, 나사 4개 가운데 구멍). 모든 팔 거리는 여기서 잰다
ARM_OFFSET_X = -0.03  # 차 중심에서 팔이 도는 중심까지 앞쪽 거리 (- = 뒤쪽). 2026-11-30 실측: 뒤쪽 30mm (기준점 재확인 필요)
# 설계도(URDF) 좌표와 '팔이 도는 중심' 기준 좌표의 앞뒤 차이 → 계산할 때 이만큼 옮김 (우리 x + 이 값 = 설계도 x)
# 2026-11-30 실측 (도는 중심에서 수평으로 잼): 모터가 알린 손끝 = 설계도 23.4cm, 자로 잰 값 = 25.5cm,
#   높이는 계산 3.5cm = 실측 3.5cm (각도는 정확, 앞뒤만 밀림) → -2.1cm
#   (그 전의 +2.5cm 는 받침 앞부분에서 잰 값이라 버림)
ARM_X_CORRECTION = -0.021
ARM_BASE_HEIGHT = 0.12  # 바닥에서 팔 받침 바닥까지 높이 (바닥 물체는 팔 기준 z = -이 값). 2026-11-30 대략 실측 120mm
GRASP_HEIGHT = 0.03  # 물체를 잡을 높이 (바닥에서 위로). 작은 컵 · 공 기준
# (C270 고정 카메라는 쓰지 않기로 함 — 2026-11-30. 위치는 차량 깊이 카메라 + 손목 카메라가 맡음)

# ── 차량 깊이 카메라 Angstrong HP60C (차 프로그램이 켜고, ROS2 로 '받기만' 함) ──────
# 켜는 명령(차 쪽): ros2 launch peripherals depth_camera.launch.py — 이 프로그램은 카메라를 직접 열지 않는다
DEPTH_RGB_TOPIC = "/ascamera/camera_publisher/rgb0/image"  # 컬러 사진 (bgr8)
DEPTH_TOPIC = "/ascamera/camera_publisher/depth0/image_raw"  # 거리 사진 (16UC1, mm)
DEPTH_INFO_TOPIC = "/ascamera/camera_publisher/depth0/camera_info"  # 렌즈 정보 (fx, fy, cx, cy)
ROS_DOMAIN_ID = "2"  # 차 프로그램과 같은 'ROS2 방 번호'. 상수로 둬야 환경변수가 다를 때 ros_common 이 경고한다 (#263)
# 1 = ROS2 를 자동차 Pi 안에서만 (와이파이로 안 나감). 차 프로그램도 같이 1 이어야 서로 보임 → 팀원과 함께 켜기
ROS_LOCALHOST_ONLY = os.environ.get("MOBILE_ARM_ROS_LOCALHOST_ONLY", "0") == "1"

# ── 차 움직이기 (ROS2 Humble, 도커 h1-car) ───────────────────────────────
# 지금(개발): cmd_vel 을 직접 보냄 — 팀원 시험 노드 · #82 바퀴 노드가 꺼져 있을 때만 (17_car_check 가 확인)
# 나중(제품): #82 바퀴 노드에 팀 명령 형식(#34, 팀 리포 CLAUDE.md)으로 요청 — MQTT
#   {"cmd": "move", "dist_cm": 10}(앞 +) · {"cmd": "turn", "angle_deg": 15}(왼쪽 +) · {"cmd": "stop"}
#   · {"cmd": "strafe", "dist_cm": 5}(옆, 왼쪽 +: 팀원 제안으로 추가 예정) — 모두 "id" 를 붙여 끝났다는 답을 받음
CAR_MODE = os.environ.get(
    "MOBILE_ARM_CAR_MODE", "direct"
)  # direct = cmd_vel 직접 / request = #82 에 요청
CAR_CMD_TOPIC = (
    "/controller/cmd_vel"  # geometry_msgs/Twist. ⚠ 차는 마지막 속도를 계속 유지 → 꼭 0 보내기
)
# '다른 퍼블리셔가 있으면 거부' 검사에서 뺄 노드: 팀원 감시 프로그램 (켜져 있으면 늘 퍼블리셔로 잡힘.
#  움직이라는 명령이 0.5초 끊길 때만 0 을 3번 보내고 평소엔 안 보냄 → 우리는 0.5초보다 자주 보내야 함)
CAR_IGNORE_PUBLISHERS = ["cmd_vel_watchdog"]
CAR_ID = "wo-pi"  # 차 이름 → MQTT 토픽 watchout/cars/wo-pi/cmd · /status
CAR_MQTT_HOST = os.environ.get(
    "MOBILE_ARM_MQTT_HOST", "localhost"
)  # 팔 프로그램이 차 Pi 안에서 돌면 localhost
CAR_MQTT_PORT = 1883
# MQTT 아이디 · 비밀번호: 코드에 쓰지 않는다. 환경변수로만 받고 mqtt_login.py 가 읽는다 (#135)
#   차: WATCHOUT_MQTT_USER · WATCHOUT_MQTT_PASS (~/shared/mqtt.env), PC: MOBILE_ARM_MQTT_USER · _PASS

# ── 팔 명령 토픽 (차 노드가 넘겨 줌). 형식은 #92 에서 시작해 #123 팔 서비스(arm_service.py)로 확정 — CLAUDE.md 표
ARM_CMD_TOPIC = f"watchout/cars/{CAR_ID}/arm/cmd"  # #82 → 팔: {"cmd":"grab","target":"cup","id":...} · {"cmd":"stop"}
ARM_STATUS_TOPIC = f"watchout/cars/{CAR_ID}/arm/status"  # 팔 → 차: working(진행) · done(picked/failed/released/stopped …, arm_service.py)
# 옛 가상 시험(21_grab_service.py --mqtt) 전용 토픽 (#219). 진짜 arm/cmd·arm/status 를 쓰면 팔 서비스(30)와
# 같이 켰을 때 명령 하나에 답이 둘 → 차 노드가 엉뚱하게 잠기거나 풀림. 차 노드는 이 토픽을 듣지 않는다
ARM_SIM_CMD_TOPIC = f"watchout/cars/{CAR_ID}/arm_sim/cmd"
ARM_SIM_STATUS_TOPIC = f"watchout/cars/{CAR_ID}/arm_sim/status"
GRAB_TIMEOUT_S = 180  # grab 하나에 최대 몇 초 (넘으면 실패로 끝내고 알림). 가상 세계만 약 73초 걸림
# (팔이 안전하게 천천히 움직임) → 실제 차 이동 · 인식까지 더해 넉넉히. 실물에서 재고 조정
# 팀 target 이름(#34) → 카메라가 아는 이름. 빈 목록 = 기본 모델이 모름 (학습 필요: 13_train.py)
# 내 모델(my_best)에 같은 이름(예: medicine)을 학습시키면 자동으로 더해짐
GRAB_TARGETS = {
    "phone": ["cell phone"],
    "remote": ["remote"],
    "cup": ["cup"],
    "medicine": [],
    "glasses": [],
}


def camera_names(target):
    """팀 target 이름 → 카메라가 아는 이름 목록. 모르면 빈 목록.
    (팔 서비스 30 이 옛 grab_service.py 에 기대지 않게 여기로 옮김, #219)"""
    names = list(GRAB_TARGETS.get(target, []))
    if target in TARGET_CLASSES and target not in names:  # 내 모델에 같은 이름으로 학습했으면
        names.append(target)
    return names


CAR_ODOM_TOPIC = "/odom"  # nav_msgs/Odometry 약 90Hz (보낸 명령으로 계산한 값 → 참고만)
CAR_IMU_TOPIC = "/imu"  # sensor_msgs/Imu: 실제로 멈췄는지는 이것으로 확인
CAR_MIN_V = 0.03  # 이보다 느리면 바퀴가 안 돎 (m/s) → 거리는 그대로, 속도만 올리고 시간을 줄임
CAR_SETTLE_S = 0.5  # 0 속도를 보낸 뒤 이만큼 기다린 다음 IMU 를 봄
IMU_QUIET_GYRO = 0.05  # 회전 속도가 이보다 작아야 '조용' (rad/s)  ⚠ 실물 값 보고 조정 (17 --watch)
IMU_QUIET_ACC_STD = (
    0.08  # 가속도 크기의 흔들림(표준편차)이 이보다 작아야 '조용' (m/s²)  ⚠ 실물 값 보고 조정
)
DEPTH_SIZE = (640, 480)  # 초당 15장
DEPTH_HFOV_DEG, DEPTH_VFOV_DEG = 58.7, 45.8  # 시야각 (camera_info 가 안 올 때만 씀)
DEPTH_MIN_M, DEPTH_MAX_M = 0.25, 4.0  # 이 밖의 거리는 믿지 않음 (가까운 곳은 손목 카메라가 맡음)
# 차 위 깊이 카메라 렌즈 위치 (⚠ 실측 필요: 자로 재기. m · 도)
DEPTH_CAM_X = 0.085  # 차 중심에서 렌즈까지 앞쪽 거리. 2026-11-30 자로 실측 85mm (이전 대략값 95mm)
DEPTH_CAM_Y = 0.0  # 차 중심에서 왼쪽(+) 거리 (렌즈가 좌우 가운데)
DEPTH_CAM_Z = 0.085  # 바닥에서 렌즈까지 높이. 2026-11-30 자로 실측 85mm (이전 대략값 80mm)
DEPTH_CAM_PITCH_DEG = 0.0  # 아래로 숙인 각도 (+ = 아래). 받침이 꺾이는 구조라 살짝 아래일 수 있음
# → 나중에 깊이 사진의 '바닥 면' 으로 자동 계산 예정 (차와 연결 후)

# ── 임무 (찾아서 사람에게 건네기) ─────────────────────────────────────────
PICK_DIST = 0.24  # 물체가 팔 받침에서 이 거리(앞쪽)에 오도록 차를 세움. 집을 수 있는 차 밖 바닥 15~33cm 의 가운데 (2026-11-30 계산)
HANDOVER_DIST = 0.60  # 사람 앞 이 거리에서 차를 세우고 팔을 뻗음
HANDOVER_MIN_DIST = 0.35  # 팔이 뻗는 중 사람이 이보다 가까우면 잠깐 멈춤
PERSON_SAFE_DIST = 0.80  # 집는 중 사람이 이보다 가까우면 팔 멈춤
PERSON_HEIGHT = 1.65  # 사람 키 (거리 짐작용: 화면 속 키가 클수록 가까움)
