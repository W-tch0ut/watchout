"""팔 서비스 실행 — 팔 보드·손목 카메라를 열어 두고 MQTT 명령을 받는다 (#123, 판단은 arm_service.py).

차 Pi 도커(h1-car) 안에서, mobile_arm 폴더에서:
    python3 scripts/30_arm_service.py             실물 팔 (보드는 일련번호로 찾음, arm_port.py)
    python3 scripts/30_arm_service.py --fake      가상 팔 (실물 없이 명령 흐름만 시험)
멈추기: Ctrl+C (팔은 그 자리에서 멈춘 채 힘을 유지한다)

시작하면 팔 힘(토크)을 켜서 지금 자세를 붙잡는다. 움직이는 것은 명령을 받았을 때뿐이다.
팔을 실제로 움직이는 일은 성완님 ArmSkills(arm_skills.py)를 그대로 부른다.
손목 카메라 화면은 camera on 명령을 받은 동안만 ROS2 /arm/wrist_cam/image/compressed로 보낸다.
"""

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from arm_ik import TICKS_PER_DEG, check_reach  # noqa: E402
from arm_port import arm_port  # noqa: E402
from arm_service import (  # noqa: E402
    DANCE_MAX_SPEED,
    HEARTBEAT_S,
    POSE_FAIL_DEG,
    ArmService,
    GrabResult,
    MeasureResult,
    PlaceResult,
    PoseNotReached,
    Stopped,
    pose_shortfall,
    synced_speeds,
    twist_goal,
)
from arm_skills import (  # noqa: E402
    ARRIVE_DEG,
    READ_LOST_MSG,
    READ_LOST_S,
    ArmSkills,
    fold_goals,
    known_error_deg,
)
from arm_skills import OPEN as OPEN_PCT  # noqa: E402
from arm_skills import Stopped as SkillStopped  # noqa: E402
from config import camera_names  # noqa: E402  (옛 grab_service.py 에 기대지 않음, #219)
from mqtt_login import connect_failed, login_refused, mqtt_login, use_mqtt_login  # noqa: E402
from soarm import Robot, RobotError  # noqa: E402
from soarm.robot import deg_to_pos  # noqa: E402

WRIST_TOPIC = "/arm/wrist_cam/image/compressed"
CAMERA_FPS = 10  # 손목 카메라 화면을 보내는 빠르기 (보기용이라 낮게)
# 접기 속도 (서보 틱/초). ArmSkills 기본(SLOW 70)은 look에서 접는 데 약 17초 걸려 너무 느렸다
# (2026-12-02 실물). 140도 14초라 300으로 올림 (어깨·팔꿈치가 차례로 약 90°씩 움직임).
# 시험·시연에서 접고 펴는 시간이 아까워 700으로 (high_wide에서 약 7초 → 500은 4.2초 → 700은 약 3초,
# 차 흔들림 없음, 2026-12-07 실물).
FOLD_SPEED = 700
# high 자세: 손목 카메라를 가장 높이 들고 정면(위아래 0°)을 보는 관절 값 (서보값, 관절 2·3·4).
# 2026-12-02 이 팔의 calibration.json 범위 안에서 기구학으로 찾음: 카메라 약 바닥 48cm, 받침 앞 23cm.
# 팔이 35cm보다 높아지므로 차가 서 있을 때만 쓴다.
HIGH_LOOK = {2: 1881, 3: 1212, 4: 3052}
# 펼치기 속도 (가장 많이 움직이는 관절 기준). 70(SLOW)은 접힌 자세에서 약 29초 걸려 너무
# 느렸다 (2026-12-03 실물). 250이면 약 8초, 450이면 4.7초, 650이면 약 3.5초 (차 흔들림 없음, 2026-12-07 실물).
HIGH_SPEED = 650
# 받침만 돌릴 때 속도. 기본 200(FAST)은 +60°→-60°에 약 6.8초 걸려 둘러보기가 느렸다
# (2026-12-04 실물, 3방향 9곳에 돌리기만 41초). 팔을 높이 든 채라 너무 빠르면 차가 흔들려 400으로.
PAN_SPEED = 400
# high·high_wide에서 펴고 접을 때는 관절마다 속도를 나눠 모두 같이 도착하게 한다 (synced_speeds).
# 계산상 팔이 늘 받침보다 약 7cm 앞 (성완님 접기 순서로는 받침 뒤 19cm까지 가서 차가 넘어질 뻔함).
# 구간을 나눠 멈췄다 가는 방식은 계단처럼 덜컥거려서(2026-12-03 실물) 한 번에 움직인다.
MIN_JOINT_SPEED = 20  # 조금만 움직이는 관절도 이 속도 이상 (0은 서보가 최고 속도로 해석)
# 어깨·팔꿈치가 HIGH_LOOK에서 이 각도 안이면 high로 보고 위처럼 접는다
RAISED_TOL_DEG = 20.0
# high 자세의 손목 비틀기 = 가르친 look 자세 값 + 이 각도. look 값 그대로면 화면이 약 11° 기울었다
# (2026-12-02 실물, 문틀 세로선으로 재서 +12°에서 0°).
HIGH_ROLL_OFFSET_DEG = 12.0
# high_wide: 손목 카메라는 옆으로 누운 채 달려 있어 평소엔 화면을 90° 돌려 세로로 본다.
# 손목을 90° 더 비틀고 화면 돌리기를 끄면 가로로 넓은 화면이 된다 (누운 사람이 잘리지 않게).
# 손목 비틀기 = 가르친 look 값 + 이 각도. +쪽으로 돌리면 카메라 받침이 아래로 내려가서 -쪽으로
# 돌린다. 2026-12-02 실물: 화면 속 가로선(가구 윗면)이 수평이 되게 맞춤 → look-85. 카메라가 아래·옆을
# 비스듬히 봐서 세로선은 약 5° 기울어 보인다 (가로·세로를 둘 다 0으로는 못 맞춤, 사용자가 가로를 고름).
WIDE_ROLL_DEG = -85.0
# high_wide 화면을 소프트웨어로 더 돌릴 각도 (0 또는 180). 화면이 뒤집혀 보이면 180으로
WIDE_IMAGE_ROTATE = 0
# twist(손목 비틀기)가 갈 수 있는 끝: 가르친 look 값에서 ± 이 각도 (#183). 관절 5는 한 바퀴 전체를
# 돌 수 있어 상대값 twist를 여러 번 보내면 손목 카메라 선이 꼬인다. high(+12°)·high_wide(-85°)는 안쪽
TWIST_LIMIT_DEG = 120.0
# 손목(관절 4) 서보값이 커지면 카메라가 아래를 본다 (2026-12-02 실물 확인) → 위(+)로 가려면 줄인다
WRIST_UP_SIGN = -1
JPEG_QUALITY = 70
# place where=side: 차 옆 바닥에 내려놓는 자리 (m, 팔 받침 기준 앞·왼쪽). 받침을 약 54° 돌림
# (둘러보기 한계 60° 안, 케이블 여유). 차 중심 기준 앞 약 11cm · 옆 19cm = 차 옆면(폭 17.5cm)에서
# 약 10cm 밖. 2026-12-10 실물: 왼쪽·오른쪽 모두 바퀴·차체에 닿지 않음
PLACE_SIDE_XY = (0.14, 0.19)
# stop 뒤 작업 스레드가 그만두기를 기다리는 최대 시간. ArmSkills는 0.05~0.1초마다 멈춤을 확인한다
STOP_CONFIRM_S = 1.0


class WristStream:
    """camera on인 동안 손목 카메라 사진을 JPEG로 압축해 ROS2로 보낸다. 사진은 저장하지 않는다."""

    def __init__(self, log=print):
        self.log = log
        self._cam = None
        self._node = None
        self._stop_ros = None
        self._pub = None
        self._running = False
        self._thread = None
        self._upright = True
        self._exposure = None  # None = 자동 밝기, 숫자 = 고정 노출 (0.1ms 단위)

    def set_upright(self, rotate_image):
        """화면을 소프트웨어로 돌릴지 (True: 평소 세로 화면, False: high_wide 가로 화면)"""
        self._upright = rotate_image
        if self._cam is not None:
            self._cam.rotate = self._rotate_code()

    def _rotate_code(self):
        from vision.camera import Camera

        return Camera._ROT.get(config.CAMERA_ROTATE if self._upright else WIDE_IMAGE_ROTATE)

    def set(self, on, exposure=None):
        """exposure: 숫자 = 노출 고정, "auto" = 자동, None = 지금 그대로 (처음 켤 때는 자동)."""
        if not on:
            self._exposure = None
        elif exposure is not None:
            self._exposure = None if exposure == "auto" else exposure
            if self._running:
                self._cam.set_exposure(self._exposure)  # 켜 있으면 노출만 바꾼다
        if on and not self._running:
            self._start()
        elif not on and self._running:
            self._stop()

    def _start(self):
        import cv2  # noqa: F401  (카메라·압축은 켤 때만 불러온다)
        from sensor_msgs.msg import CompressedImage

        from ros_common import ros_node
        from vision.camera import Camera

        self._cam = Camera(config.CAMERA, config.CAMERA_SIZE).start()
        self._cam.rotate = self._rotate_code()
        # 자동이어도 꼭 보낸다: 카메라 장치는 지난번 고정 노출을 기억하고 있을 수 있다
        self._cam.set_exposure(self._exposure)
        self._node, self._stop_ros = ros_node("arm_wrist_cam")
        self._pub = self._node.create_publisher(CompressedImage, WRIST_TOPIC, 1)
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        self.log(f"wrist camera → {WRIST_TOPIC}")

    def _loop(self):
        import cv2
        from sensor_msgs.msg import CompressedImage

        last = 0.0
        while self._running:
            frame, stamp = self._cam.latest()
            if frame is not None and stamp > last:
                last = stamp
                ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
                if ok:
                    msg = CompressedImage()
                    msg.format = "jpeg"
                    msg.data = buf.tobytes()
                    self._pub.publish(msg)
            time.sleep(1.0 / CAMERA_FPS)

    def _stop(self):
        self._running = False
        # 보내기 반복이 정말 끝난 뒤에 정리한다. 0.2초만 쉬고 비우면, 반복이 그때 사진을 압축하는
        # 중이면 None을 만나 오류가 났다 (#219)
        self._thread.join(timeout=2.0)
        if self._thread.is_alive():
            self.log("⚠ wrist camera loop still running (2s) → closing anyway")
        self._thread = None
        self._cam.set_exposure(None)  # 다음에 여는 프로그램을 위해 자동 밝기로 되돌린다
        self._cam.stop()
        self._stop_ros()
        self._cam = self._node = self._pub = self._stop_ros = None
        self.log("wrist camera off")


# 재롱 팔 춤(#252) 관절 번호 → arm_service.DANCE_MAX_SPEED 이름 (받침·팔꿈치·손목 끄덕·손목 비틀기)
DANCE_JOINTS = {1: "pan", 3: "elbow", 4: "tilt", 5: "twist"}


# 가르친 자세 집기에서 retry=True 로 답할 이유. 차가 그대로면 못 봄·너무 멂은 다시 해도 같고,
# 빈손만 물건이 밀렸을 수 있어 다시 재면 된다 (2026-12-11)
TAUGHT_RETRY = ("empty",)


def _taught_ok(target):
    """이 물건을 가르친 자세로 집을 준비가 됐나 (자세·기준 사진·물건 설정이 data/ 에 다 있을 때만, #311).
    파일은 팔·집게마다 달라 저장소에 없다 → 없으면 예전 방식(pick_at). 끄기: MOBILE_ARM_TAUGHT_GRAB=0"""
    if os.environ.get("MOBILE_ARM_TAUGHT_GRAB", "1") == "0":
        return False
    import taught_grab

    return taught_grab.available(target)


class RealActions:
    """ArmService가 부르는 실제 팔 동작. 성완님 ArmSkills를 그대로 쓴다."""

    def __init__(self, bot, should_quit, log=print):
        self.bot = bot
        self.skills = ArmSkills(bot, should_quit=should_quit, log=log)
        self.stream = WristStream(log)
        self.log = log
        self._pick_xyz = None  # 지금 든 물건을 집은 자리 (팔 기준 m). place back 이 다시 놓는 곳
        self._measure_held = (
            False  # 팔이 measure 뒤 들어 둔 자세에 있나 (다음 measure 는 접었다 펴지 않음)
        )
        self._idle = threading.Event()  # 동작이 없으면 set (stop이 동작이 그만두기를 기다릴 때 씀)
        self._idle.set()

    def _act(self, fn, *args):
        self._idle.clear()
        self._measure_held = False  # 어떤 동작이든 시작하면 들어 둔 자세가 아니게 됨
        try:
            return fn(*args)
        except SkillStopped as err:
            raise Stopped() from err
        finally:
            self._idle.set()

    def pose(self, name):
        if name == "fold" and self._is_raised():
            self._act(self._move_synced, fold_goals(self.bot), "접기", FOLD_SPEED)
            target = dict(self.bot._goals)  # _move_synced가 범위 안으로 자른 목표
        elif name == "fold":
            self._act(self.skills.fold, FOLD_SPEED)
            # fold는 관절을 몇 번에 나눠 움직여 마지막 목표엔 일부 관절만 있다 → 전체 목표로 본다
            target = {sid: self.bot._clamp(sid, g) for sid, g in fold_goals(self.bot).items()}
        elif name in ("high", "high_wide"):
            # 손목 비틀기: 화면이 수평이 되는 값 (가르친 look 값 + 자세별 보정)
            offset = WIDE_ROLL_DEG if name == "high_wide" else HIGH_ROLL_OFFSET_DEG
            roll = self._taught_roll("look") + round(offset * TICKS_PER_DEG)
            goals = {**HIGH_LOOK, 5: roll}
            self._act(self._move_synced, goals, name, HIGH_SPEED)
            target = dict(self.bot._goals)
        else:
            self._act(self.skills.pose, name)
            target = dict(self.bot._goals)  # 관절 1~5 (그리퍼는 그대로라 없음)
        self._check_reached(name, target)  # 못 갔으면 화면 방향은 바꾸지 않는다
        self.stream.set_upright(name != "high_wide")

    def _check_reached(self, name, target):
        """막히거나 시간이 넘어 끝났으면 ArmSkills는 그냥 돌아온다. 목표와 POSE_FAIL_DEG보다
        멀면 pose_ok 대신 not_reached로 답하게 한다 (#263). 그리퍼(6)는 보지 않는다
        (물건을 쥐면 덜 닫힌 게 정상). 잡기의 내려가기는 일부러 막혀 서므로 여기서만 본다."""
        target = {sid: g for sid, g in target.items() if sid != 6}
        sid, diff = pose_shortfall(target, self.bot.positions())
        if diff > 2.0:  # 도착 판정보다 멀면 기록해 둔다 (실패 기준을 실물로 맞추려고)
            self.log(f"  {name}: 남은 차이 관절 {sid} {diff:.1f}°")
        if diff > POSE_FAIL_DEG:
            raise PoseNotReached(f"{name} 관절 {sid} {diff:.1f}° 모자람")

    def _is_raised(self):
        """어깨·팔꿈치가 high 자세 근처인가. 기억하지 않고 지금 값으로 본다
        (서비스를 다시 켰을 때도 맞게. pan·tilt·twist는 어깨·팔꿈치를 바꾸지 않는다)"""
        near = round(RAISED_TOL_DEG * TICKS_PER_DEG)
        return all(abs(self._present(sid) - HIGH_LOOK[sid]) <= near for sid in (2, 3))

    def _move_synced(self, goals, label, speed):
        """관절마다 움직일 양에 맞춰 속도를 나눠, 모두 같이 출발해 같이 도착한다 (멈춤 없이 한 번에).
        ArmSkills._move는 모든 관절에 같은 속도를 주므로, 기다리는 부분만 같은 규칙으로 따로 한다."""
        start = {sid: self._present(sid) for sid in goals}
        speeds = synced_speeds(start, goals, speed, MIN_JOINT_SPEED)
        self.skills._check_quit()
        for sid, sp in speeds.items():
            self.bot._set_speed(sid, sp)
        goals = {sid: self.bot._clamp(sid, pos) for sid, pos in goals.items()}
        self.bot._goals = goals
        self.bot.driver.set_all_positions(goals)
        far = max(abs(goals[sid] - start[sid]) for sid in goals)
        deadline = time.time() + 8.0 + far / speed * 1.5
        prev, still_since, lost_since = None, None, None
        while True:
            self.skills._check_quit()  # stop이 오면 그 자리에 멈추고 Stopped
            pos = self.bot.positions()
            err_deg = known_error_deg(goals, pos)
            if err_deg is None:  # 하나도 못 읽음 (ArmSkills._move와 같은 규칙, #263)
                lost_since = lost_since or time.time()
                if time.time() - lost_since > READ_LOST_S:
                    self.bot.stop()
                    raise RobotError(READ_LOST_MSG)
                time.sleep(0.05)
                continue
            lost_since = None
            err = err_deg * TICKS_PER_DEG
            if err_deg <= ARRIVE_DEG:
                break
            if prev is not None and all(
                pos.get(sid) is not None
                and prev.get(sid) is not None
                and abs(pos[sid] - prev[sid]) <= 2
                for sid in goals
            ):
                still_since = still_since or time.time()
                if time.time() - still_since > 0.7:  # 막혀서 안 움직임
                    break
            else:
                still_since = None
            prev = pos
            if time.time() > deadline:
                self.log(f"  ⚠ {label}: 시간 초과 (남은 차이 {err / TICKS_PER_DEG:.1f}°)")
                break
            time.sleep(0.05)
        self.log(f"  → {label}")

    def _taught_roll(self, name):
        """가르친 자세의 손목 비틀기 서보값 (카메라가 수평으로 보이는 값)"""
        from soarm.robot import POSE_FORMAT, _decode

        entry = self.bot.poses()[name]
        return _decode(entry.get("positions"), entry.get("format") == POSE_FORMAT)[5]

    def look(self, pan_deg):
        def go():
            self.skills.look()
            self._pan_base(pan_deg)

        self._act(go)

    def pan(self, pan_deg):
        """지금 자세 그대로 받침만 돌린다 (high_wide로 둘러보며 물건 찾기)"""
        self._act(self._pan_base, pan_deg)

    def _pan_base(self, pan_deg):
        # 받침(관절 1)만 돌린다. 관절 각도는 +가 차의 오른쪽이라(2026-12-02 실물 확인:
        # -30°가 차 뒤에서 볼 때 왼쪽) 팀 규칙(pan_deg +가 왼쪽)에 맞춰 부호를 뒤집는다.
        self.skills._move({1: deg_to_pos(-pan_deg)}, f"받침 {pan_deg:+.0f}°", PAN_SPEED)

    def _present(self, sid):
        """서보 지금 값. 못 읽으면(모터 전원·선 문제) 알아보기 쉬운 오류로 멈춘다"""
        value = self.bot.positions().get(sid)
        if value is None:
            raise RobotError(f"관절 {sid} 값을 못 읽었어요 (팔 12V 전원선·3핀 케이블 확인)")
        return value

    def tilt(self, deg):
        def go():
            now = self._present(4)
            goal = round(now + WRIST_UP_SIGN * deg * TICKS_PER_DEG)
            self.skills._move({4: goal}, f"손목 {deg:+.0f}°")

        self._act(go)

    def twist(self, deg):
        def go():
            now = self._present(5)
            # 가르친 look 값 ± TWIST_LIMIT_DEG 안에서만 (여러 번 보내 한 바퀴 돌면 카메라 선이 꼬임, #183)
            center = self._taught_roll("look")
            limit = round(TWIST_LIMIT_DEG * TICKS_PER_DEG)
            goal = twist_goal(now, round(deg * TICKS_PER_DEG), center, limit)
            if goal != round(now + deg * TICKS_PER_DEG):
                self.log(f"  ⚠ 손목 비틀기 한계 ±{TWIST_LIMIT_DEG:g}° → 여기까지만")
            self.skills._move({5: goal}, f"손목 비틀기 {deg:+.0f}°")

        self._act(go)

    def dance(self, frames, frame_s):
        """재롱잔치 팔 춤 (#252). frame_s마다 다음 목표를 미리 보내 팔이 서지 않고 흐른다.

        다른 동작은 목표에 닿을 때까지 기다리지만, 여기서는 닿기 전에 다음 목표를 보낸다. 관절마다
        속도는 "다음 칸까지 갈 거리 / frame_s"로 맞춰 한 칸 시간에 거의 닿게 한다(DANCE_MAX_SPEED까지).
        high 자세에서만 한다(접힌 팔로 받침·팔꿈치를 흔들면 차 몸체에 닿을 수 있음).
        받침은 절대 각도(정면 0), 팔꿈치·손목은 춤을 시작한 자세에서 더한 값. 끝 칸은 처음 자세다."""

        def go():
            if not self._is_raised():
                raise RobotError("팔 춤은 high 자세에서만 해요")
            start = {sid: self._present(sid) for sid in (1, 3, 4, 5)}
            caps = {sid: DANCE_MAX_SPEED[key] for sid, key in DANCE_JOINTS.items()}
            prev = dict(start)
            next_at = time.monotonic()
            for f in frames:
                self.skills._check_quit()  # stop이 오면 그 자리에 멈추고 Stopped
                goals = {
                    1: deg_to_pos(-f.pan),  # 관절 +가 오른쪽이라 뒤집음 (_pan_base와 같음)
                    3: round(start[3] + f.elbow * TICKS_PER_DEG),
                    4: round(start[4] + WRIST_UP_SIGN * f.tilt * TICKS_PER_DEG),
                    5: round(start[5] + f.twist * TICKS_PER_DEG),
                }
                goals = {sid: self.bot._clamp(sid, pos) for sid, pos in goals.items()}
                for sid, pos in goals.items():
                    need = abs(pos - prev[sid]) / frame_s * 1.2
                    self.bot._set_speed(sid, int(min(caps[sid], max(MIN_JOINT_SPEED, need))))
                self.bot._goals = goals
                self.bot.driver.set_all_positions(goals)
                prev = goals
                next_at += frame_s
                time.sleep(max(0.0, next_at - time.monotonic()))
            deadline = time.monotonic() + 1.5  # 끝 칸(처음 자세)에 닿기를 잠깐 기다림
            while time.monotonic() < deadline:
                self.skills._check_quit()
                pos = self.bot.positions()
                if all(
                    pos.get(sid) is not None and abs(pos[sid] - g) / TICKS_PER_DEG <= ARRIVE_DEG
                    for sid, g in prev.items()
                ):
                    break
                time.sleep(0.05)
            self.log(f"  → 팔 춤 ({len(frames)}칸)")

        self._act(go)

    def measure(self, target):
        """재기만 하고 집지 않는다 (#305). 잰 뒤 팔은 재는 자세 2cm 위에 들어 둔다."""
        if not _taught_ok(target):
            return MeasureResult(False, "not_ready")  # 재는 기준이 없음 → 팔을 움직이지 않는다
        import taught_grab
        from vision.object_finder import ChipBusy

        held = self._measure_held  # _act 가 지우기 전에 기억

        def go():
            self.stream.set(False)  # 손목 카메라를 재기에 써야 하므로 영상 보내기는 끈다
            try:
                ok, why, read = taught_grab.measure_only(
                    self.skills, target, log=self.log, held=held
                )
            except taught_grab.HoldNotReached as e:
                self.log(f"  ✗ {e}")
                return MeasureResult(False, "not_reached")
            except taught_grab.TaughtGrabError as e:
                self.log(f"  ✗ {e}")
                return MeasureResult(False, "not_ready")
            except ChipBusy as e:
                self.log(f"  ✗ Hailo 칩을 못 씀: {e}")
                return MeasureResult(False, "chip_busy")
            self._measure_held = True
            return MeasureResult(ok, why, read.get("angle"), read.get("offset_cm"))

        return self._act(go)

    def grab(self, target, car_xy_m):
        if _taught_ok(target):  # 가르친 자세 + 손목 카메라로 한 번 재기 (taught_grab.py)
            return self._grab_taught(target)
        if car_xy_m is None:
            return GrabResult(False, "no_position", False)
        names = camera_names(target)
        x, y = car_xy_m
        # vision/locate.py Locator.arm_xyz와 같은 계산: 차 기준 → 팔 기준, 바닥 물건 잡는 높이
        xyz = (x - config.ARM_OFFSET_X, y, -config.ARM_BASE_HEIGHT + config.GRASP_HEIGHT)
        ok, why = check_reach(xyz)
        if not ok:
            self.log(f"  ✗ 닿지 않음: {why}")
            return GrabResult(False, "out_of_reach", True)

        def go():
            self._pick_xyz = None
            if not self.skills.pick_at(xyz, names=names or None):
                return GrabResult(False, "empty", True)
            self._pick_xyz = xyz  # 낙상 때 place back 이면 여기에 다시 놓는다
            self.skills.carry()  # 들고 이동하는 자세 (35cm 안)
            return GrabResult(True)

        return self._act(go)

    def _grab_taught(self, target):
        """차가 물건 앞에 선 뒤: 손목 카메라로 물건이 가르친 자리에서 몇 cm 어긋났나 재고, 가까우면 가르친
        쥐는 자세를 그만큼 옮겨 집는다. 못 보거나 멀면 이번은 끝 (차가 준 x_cm·y_cm 으로 대신 집지 않는다).
        다시 해 볼지는 retry 로 차에 알린다 (TAUGHT_RETRY)."""
        import taught_grab
        from vision.object_finder import ChipBusy

        def go():
            self._pick_xyz = None
            self.stream.set(False)  # 손목 카메라를 재기에 써야 하므로 영상 보내기는 끈다
            try:
                ok, why, info = taught_grab.grab(self.skills, target, log=self.log)
            except taught_grab.TaughtGrabError as e:
                self.log(f"  ✗ {e}")
                return GrabResult(False, "not_ready", False)
            except ChipBusy as e:  # 칩을 차 노드가 쓰는 중 (재기 전에 남 → 팔은 안 움직임)
                self.log(f"  ✗ Hailo 칩을 못 씀: {e}")
                return GrabResult(False, "chip_busy", False)
            if not ok:
                self.skills.fold(FOLD_SPEED)  # 팔을 뻗은 채 두지 않는다
                again = why in TAUGHT_RETRY and "막힘" not in (info.get("fail_reason") or "")
                read = info.get("report") or {}
                return GrabResult(False, why, again, read.get("angle"), read.get("offset_cm"))
            fwd, left = info.get("offset_cm") or (0.0, 0.0)  # 재지 않는 방식(none)이면 가르친 자리
            floor = -config.ARM_BASE_HEIGHT + config.GRASP_HEIGHT
            self._pick_xyz = (config.PICK_DIST + fwd / 100, left / 100, floor)  # place back 자리
            self.skills.carry()
            return GrabResult(True)

        return self._act(go)

    def release(self, wait_s):
        def go():
            given = self.skills.handover(wait_s=wait_s)
            if given:
                self._pick_xyz = None
                self.skills.fold(FOLD_SPEED)  # 건넸으면 접기 (팔을 접은 다음 released)
            return given

        return self._act(go)

    def place(self, where, side):
        """낙상 신호 때 든 물건을 바닥에 내려놓고 접는다 (그다음 차가 high_wide 로 사람을 본다).
        들고 있지 않으면 움직이지 않는다 (차가 곧 high_wide 로 올리니 접을 필요 없음)."""

        def go():
            if not self._maybe_holding():
                self._pick_xyz = None
                return PlaceResult(False, held=False)
            if where == "back":
                if self._pick_xyz is None:  # 서비스를 다시 켰거나 집은 기록이 없음
                    return PlaceResult(False, "no_spot")
                xyz = self._pick_xyz
            else:
                x, y = PLACE_SIDE_XY
                floor = -config.ARM_BASE_HEIGHT + config.GRASP_HEIGHT  # 잡을 때와 같은 높이
                xyz = (x, y if side == "left" else -y, floor)
            self.skills.holding = True  # 들고 있다고 봄 → place_at 이 놓으면 False 로 바꾼다
            try:
                why = self.skills.place_at(xyz)
                if why:
                    return PlaceResult(False, why)
                self._pick_xyz = None
                self.skills.fold(FOLD_SPEED)
                folded = (
                    self.skills.is_folded()
                )  # fold 는 막혀도 오류 없이 끝나므로 자세를 직접 확인
            except SkillStopped:
                raise  # 멈춤은 그대로 stopped 로 (놓기 전이면 물건은 쥔 채)
            except RobotError as e:
                if self.skills.holding:  # 놓기 전 오류 → 그대로 실패(error)
                    raise
                # 놓은 뒤 손 빼기·접기 오류 → 물건은 놓았으니 placed + 덜 접힘 (차가 다시 놓으라고 하지 않게)
                self._pick_xyz = None
                self.log(f"  ✗ 놓은 뒤 손 빼기·접기 실패: {e}")
                folded = False
            return PlaceResult(True, folded=folded)

        return self._act(go)

    def _maybe_holding(self):
        """물건을 들고 있을 수 있나. 집은 기록(skills.holding)이 먼저이고, 기록이 없을 때(서비스를
        다시 켬)만 그리퍼를 본다. 끝까지 벌어져 있으면 빈손 — _holding()은 '닫은 뒤'에만 맞아서
        벌어진 빈손도 '덜 닫힘 = 잡음'으로 본다. 애매하면 들고 있다고 보고 내려놓는다 (떨어뜨리지 않게)."""
        if self.skills.holding:
            return True
        pct = self.bot.gripper_percent()
        if pct is not None and pct >= OPEN_PCT - 5:
            return False
        held, _ = self.skills._holding("내려놓기 전")
        return held

    def stop(self) -> bool:
        """팔을 바로 멈춘다 (#219). 전에는 동작 중이면 ArmSkills가 멈춤 확인에 닿을 때까지
        아무것도 안 해서, 그리퍼 기다리기 등에서 최대 약 4초 늦었다. 보드 선은 driver_sdk의
        Lock이 한 번에 하나씩만 쓰게 하므로 작업 스레드와 같이 불러도 된다.
        ArmService가 should_quit을 먼저 켜 두므로 작업 쪽은 다음 확인에서 Stopped로 그만둔다."""
        self._measure_held = False
        self.bot.stop()
        if self._idle.is_set():
            return True
        # 작업 쪽이 그만두기를 잠깐 기다린다. 멈춤 바로 앞에서 새 목표를 보냈을 수 있어서
        # 그만둔 뒤 한 번 더 멈춘다
        if not self._idle.wait(STOP_CONFIRM_S):
            return False  # 그만두지 않음: 팔은 멈췄지만 작업이 어디서 걸렸는지 모름
        self.bot.stop()
        return True

    def camera(self, on, exposure=None):
        self.stream.set(on, exposure)


def main():
    ap = argparse.ArgumentParser(description="팔 서비스 (#123)")
    ap.add_argument("--fake", action="store_true", help="가상 팔로 시험")
    ap.add_argument("--mqtt-host", default=config.CAR_MQTT_HOST)
    ap.add_argument("--mqtt-port", type=int, default=config.CAR_MQTT_PORT)
    args = ap.parse_args()
    try:
        mqtt_login()  # 아이디·비밀번호 설정이 반쪽이면 팔 힘을 켜기 전에 바로 알린다 (#135)
    except ValueError as e:
        raise SystemExit(f"MQTT 설정 오류: {e}") from None

    import paho.mqtt.client as mqtt

    bot = Robot("fake" if args.fake else arm_port())
    bot.lock()  # 힘을 켜서 지금 자세를 붙잡는다 (움직이지 않음)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="arm-service")

    def publish(message):
        client.publish(config.ARM_STATUS_TOPIC, json.dumps(message, ensure_ascii=False), qos=1)
        if message["state"] != "ready":
            print(f"→ {json.dumps(message, ensure_ascii=False)}", flush=True)

    service = None
    actions = RealActions(bot, should_quit=lambda: service.should_quit())
    service = ArmService(actions, publish)

    def on_connect(c, userdata, flags, reason_code, properties):
        if connect_failed(reason_code):  # 거절당하면 "MQTT connected" 를 찍지 않는다
            why = " 아이디·비밀번호 확인 (~/shared/mqtt.env)" if login_refused(reason_code) else ""
            print(f"MQTT refused ({reason_code}).{why}", flush=True)
            return
        c.subscribe(config.ARM_CMD_TOPIC, qos=1)
        print(f"MQTT connected ({reason_code}), listening {config.ARM_CMD_TOPIC}", flush=True)

    def safe_handle(data):
        """콜백 안에서 난 오류가 paho 스레드를 끝내지 않게 막는다. 스레드가 끝나면
        그 뒤 stop을 받지 못한다 (#263)."""
        try:
            service.handle(data)
        except Exception as err:
            print(f"⚠ 명령 처리 오류 {data.get('cmd')!r}: {err!r}", flush=True)

    def on_disconnect(c, userdata, flags, reason_code, properties):
        safe_handle({"cmd": "stop"})  # 통신이 끊기면 스스로 멈춘다
        print(f"MQTT disconnected ({reason_code}) → stopped", flush=True)

    def on_message(c, userdata, msg):
        try:
            data = json.loads(msg.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if isinstance(data, dict):
            print(f"← {json.dumps(data, ensure_ascii=False)}", flush=True)
            safe_handle(data)

    client.on_connect, client.on_disconnect, client.on_message = (
        on_connect,
        on_disconnect,
        on_message,
    )
    if use_mqtt_login(client):  # 환경변수에서만 읽는다 (#135)
        print("MQTT login: 환경변수 아이디 사용 (비밀번호 숨김)", flush=True)
    # 부팅 때 mosquitto가 늦게 켜져도 죽지 않게: 접속은 뒤에서 하고, 안 되면 다시 시도한다 (#263)
    client.reconnect_delay_set(min_delay=1, max_delay=10)
    client.connect_async(args.mqtt_host, args.mqtt_port, keepalive=15)
    client.loop_start()
    print(f"arm service ready ({'fake' if args.fake else bot.port})", flush=True)
    try:
        while True:
            service.heartbeat()
            time.sleep(HEARTBEAT_S)
    except KeyboardInterrupt:
        pass
    finally:
        service.handle({"cmd": "stop"})
        service.wait_idle(5)
        service.wait_camera(5)  # 줄에 선 카메라 켜기·끄기가 끝난 뒤에 끈다
        actions.camera(False)
        client.loop_stop()
        client.disconnect()
        bot.close()  # 힘은 그대로 (팔이 축 처지지 않게)


if __name__ == "__main__":
    main()
