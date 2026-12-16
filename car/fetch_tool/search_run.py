"""1단계 물건 찾기 실물 시험 (#136). 차 컨테이너 /home/ubuntu/shared/watchout 에서:

    python3 search_run.py remote                 리모컨 찾기 (팔 서비스 + 차 노드가 켜져 있어야 함)
    python3 search_run.py remote --no-car-turn   차는 돌리지 않고 앞쪽 6곳만
    python3 search_run.py remote --dry           팔·차를 움직이지 않고 순서만 출력

- 팔: 팔 서비스(arm/cmd)에 pose·tilt·pan·fold를 보내고 같은 id의 done을 기다린다.
- 차: 차 노드(cmd)에 turn을 보내고 같은 id의 idle을 기다린다 (바퀴는 차 노드만 돌린다).
- 눈: 손목 카메라(/arm/wrist_cam/image/compressed) + 헤일로 YOLOv8s(COCO).
- 움직이기 전에 부저 한 번. 찾으면 두 번, 못 찾으면 길게 한 번.
- floor_map.json(바닥 보정)이 있으면 찾은 물건의 차 기준 위치도 출력한다.
- Ctrl+C: 팔·차에 stop을 보낸다. 사진은 저장하지 않는다.
"""

import argparse
import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path

import cv2
import mqtt_tool
import numpy as np
import paho.mqtt.client as mqtt
import rclpy
from obj_wrist import ObjectDetector
from ros_robot_controller_msgs.msg import BuzzerState
from sensor_msgs.msg import CompressedImage
from test_sound import DONE, FAIL, FOUND, START, sound

from car.floor_map import FloorMaps
from car.object_search import ActionKind, Detection, ObjectSearch, SearchConfig, SearchState

CAR = "wo-pi"
ARM_CMD, ARM_STATUS = f"watchout/cars/{CAR}/arm/cmd", f"watchout/cars/{CAR}/arm/status"
CAR_CMD, CAR_STATUS = f"watchout/cars/{CAR}/cmd", f"watchout/cars/{CAR}/status"
WRIST_TOPIC = "/arm/wrist_cam/image/compressed"
FLOOR_MAP = Path(__file__).with_name("floor_map.json")
# COCO 모델은 위에서 본 리모컨을 "cell phone"으로 볼 때가 많다 (2026-12-03 실물 0.81~0.86) → 둘 다
# 리모컨으로
COCO_NAMES = {
    "remote": ("remote", "cell phone"),
    "phone": ("cell phone",),
    "cup": ("cup",),
    "bottle": ("bottle",),
    # 옆으로 누운 인형은 길쭉해서 "bottle"로 더 많이 본다 (2026-12-07 실물 2m, 위쪽 2배: 병 24/29장
    # 최고
    # 0.62)
    "teddy": ("teddy bear", "bottle"),
}
ARM_TIMEOUT_S = 60.0
# 먼 곳(15° 숙임)은 사진 위쪽을 잘라 2배로 한 번 더 본다. 2m 앞 인형은 통째로는 60px이라 0장,
# 위쪽 2배로는 잡혔다 (2026-12-07 실물). 가까운 곳(30° 숙임)과 도는 중은 통째로만 (한 장 약 15ms →
# 확대 더하면 약
# 100ms)
ZOOM_FROM_TILT_DEG = -20.0
ZOOM_TILE_W, ZOOM_TILE_H = 320, 240
ZOOM_TILE_XS = (0, 160, 320)
ZOOM_TILE_YS = (0, 120)
CAR_TIMEOUT_S = 15.0
T0 = time.monotonic()


def zoom_detect(detector, bgr):
    """위쪽(먼 바닥)을 반씩 겹치는 320×240 조각으로 잘라 본다. 모델이 조각을 640 폭으로 키워 봐서
    2배가
    된다.
    상자는 원래 사진 좌표로 돌려준다."""
    out = []
    for y in ZOOM_TILE_YS:
        for x in ZOOM_TILE_XS:
            tile = np.ascontiguousarray(bgr[y : y + ZOOM_TILE_H, x : x + ZOOM_TILE_W])
            for name, score, (x0, y0, x1, y1) in detector.detect_objects(tile):
                out.append((name, score, (x0 + x, y0 + y, x1 + x, y1 + y)))
    return out


def detect_view(detector, bgr, tilt_deg):
    """통째로 본 것 + 먼 곳이면 위쪽 2배로 본 것."""
    hits = list(detector.detect_objects(bgr))
    if tilt_deg > ZOOM_FROM_TILT_DEG:
        hits += zoom_detect(detector, bgr)
    return [Detection(n, s, b) for n, s, b in hits]


def log(msg):
    print(f"{time.monotonic() - T0:6.1f}s {msg}", flush=True)


class Link:
    """MQTT로 팔·차에 명령을 보내고 같은 id의 답을 기다린다."""

    def __init__(self):
        self.answers = {}
        self.cv = threading.Condition()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="search-run")
        self.client.on_message = self._on_message
        mqtt_tool.connect(self.client)
        self.client.subscribe([(ARM_STATUS, 1), (CAR_STATUS, 1)])
        self.client.loop_start()

    def _on_message(self, client, userdata, msg):
        try:
            data = json.loads(msg.payload)
        except ValueError:
            return
        cid = data.get("id")
        finished = (
            data.get("state") == "done"
            if msg.topic == ARM_STATUS
            else data.get("state") in ("idle", "arrived", "stopped")
        )
        if cid and finished:
            with self.cv:
                self.answers[cid] = data
                self.cv.notify_all()

    def ask(self, topic, data, timeout):
        cid = uuid.uuid4().hex[:8]
        self.client.publish(topic, json.dumps({**data, "id": cid}, ensure_ascii=False), qos=1)
        end = time.monotonic() + timeout
        with self.cv:
            while cid not in self.answers:
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.cv.wait(left)
            return self.answers.pop(cid)

    def stop_all(self):
        for topic in (ARM_CMD, CAR_CMD):
            self.client.publish(topic, json.dumps({"cmd": "stop", "source": "fetch"}), qos=1)


class Eyes:
    def __init__(self, node):
        self.jpeg, self.stamp = None, 0.0
        node.create_subscription(CompressedImage, WRIST_TOPIC, self._on, 1)

    def _on(self, msg):
        self.jpeg, self.stamp = bytes(msg.data), time.monotonic()


# WATCHOUT_QUIET=1이면 부저·스피커를 전혀 쓰지 않는다 (같은 방에서 면접 등, 2026-12-07)
QUIET = os.environ.get("WATCHOUT_QUIET") == "1"


def beep(pub, repeat=1, on=0.15):
    # 부저가 안 울려서(2026-12-03) 스피커 펫 소리도 함께: 시작 1번, 찾음 2번, 성공 3번, 실패 길게
    if QUIET:
        return
    if repeat == 1:
        sound(FAIL if on >= 0.5 else START)
    else:
        sound(FOUND if repeat == 2 else DONE)
    m = BuzzerState()
    m.freq, m.on_time, m.off_time, m.repeat = 1900, on, 0.15, repeat
    pub.publish(m)


class WheelStall(Exception):
    """돌라고 했는데 자이로로 보니 거의 안 돌았다 (바퀴 멈춤, 2026-12-07 실물)."""


# 자이로 방향(도)을 돌려주는 함수. 넣어 두면 차 회전마다 실제로 돌았는지 본다 (fetch_run이 넣음).
TURN_CHECK = None
STALL_MIN_TURN_DEG = 20.0  # 이보다 작은 회전은 따지지 않는다
STALL_RATIO = 0.3  # 명령의 30%도 못 돌면 바퀴 멈춤


def do_action(link, action, dry):
    kind, value = action.kind, action.value
    if kind is ActionKind.CAR_TURN:
        log(f"차 제자리 회전 {value:+.0f}°")
        if dry:
            return True
        before = TURN_CHECK() if TURN_CHECK is not None else None
        answer = link.ask(
            CAR_CMD, {"cmd": "turn", "angle_deg": value, "source": "fetch"}, CAR_TIMEOUT_S
        )
        # 차 노드가 거절해도 같은 id의 idle로 답한다 ("…받지 않아요", "못 하는 명령")
        ok = (
            answer is not None
            and "받" not in answer.get("msg", "")
            and "못" not in answer.get("msg", "")
        )
        if ok and before is not None and abs(value) >= STALL_MIN_TURN_DEG:
            turned = TURN_CHECK() - before
            if abs(turned) < STALL_RATIO * abs(value):
                log(f"  ✗ 바퀴 멈춤: {value:+.0f}° 돌라고 했는데 자이로로 {turned:+.1f}°")
                raise WheelStall(f"{value:+.0f}° → {turned:+.1f}°")
    else:
        cmd = {
            ActionKind.ARM_POSE: {"cmd": "pose", "name": value},
            ActionKind.ARM_TILT: {"cmd": "tilt", "deg": value},
            ActionKind.ARM_PAN: {"cmd": "pan", "pan_deg": value},
            ActionKind.ARM_FOLD: {"cmd": "pose", "name": "fold"},
        }[kind]
        log(f"팔 {cmd}")
        if dry:
            return True
        answer = link.ask(ARM_CMD, cmd, ARM_TIMEOUT_S)
        ok = answer is not None and answer.get("result") == "pose_ok"
    if not ok:
        log(f"  ✗ 실패/시간 초과: {answer}")
    return ok


def run_watching(link, action, dry, search, eyes, detector, coco):
    """받침·차가 도는 일은 하는 동안에도 사진을 본다 (후보는 search가 기억했다가 멈춰서 확인)."""
    if dry or action.kind not in (ActionKind.ARM_PAN, ActionKind.CAR_TURN):
        return do_action(link, action, dry)
    result = {}
    worker = threading.Thread(
        target=lambda: result.update(ok=do_action(link, action, dry)), daemon=True
    )
    search.action_started(time.monotonic())
    worker.start()
    last_frame = eyes.stamp or 0.0
    while worker.is_alive():
        if eyes.jpeg is None or eyes.stamp <= last_frame:
            time.sleep(0.03)
            continue
        last_frame = eyes.stamp
        bgr = cv2.imdecode(np.frombuffer(eyes.jpeg, np.uint8), cv2.IMREAD_COLOR)
        found = [Detection(n, s, b) for n, s, b in detector.detect_objects(bgr)]
        mine = [d for d in found if d.name in coco]
        if mine:
            best = max(mine, key=lambda d: d.score)
            log(
                f"  (도는 중) {best.name} {best.score:.2f}"
                f" @({best.center[0]:.0f},{best.center[1]:.0f})"
            )
        search.update_moving(found, time.monotonic())
    worker.join()
    return result.get("ok", False)


def run_search(link, eyes, buzzer, detector, target, config, maps, dry=False, on_candidate=None):
    """1단계 한 번. (ObjectSearch, 차 기준 위치 또는 None). 끝나면 팔을 접는다."""
    coco = frozenset(COCO_NAMES[target])
    search = ObjectSearch(coco, config)
    last_frame = 0.0
    xy = None
    search.start(time.monotonic())
    while search.state not in (SearchState.FOUND, SearchState.NOT_FOUND, SearchState.TIME_LIMIT):
        action = search.next_action()
        if action is not None:
            was_confirming = search.confirming
            if not run_watching(link, action, dry, search, eyes, detector, coco):
                search.stop()
                break
            search.action_done(time.monotonic())
            if search.confirming and not was_confirming:
                log(f"  ↪ 도는 중에 본 후보 → 멈춰서 확인: {search.view}")
            if search.next_action() is None:
                log(f"보는 중: {search.view}{' (후보 확인)' if search.confirming else ''}")
            continue
        if dry:
            search.update([], time.monotonic() + 10)  # 바로 다음 곳으로
            continue
        if eyes.jpeg is None or eyes.stamp <= last_frame:
            time.sleep(0.03)
            continue
        last_frame = eyes.stamp
        bgr = cv2.imdecode(np.frombuffer(eyes.jpeg, np.uint8), cv2.IMREAD_COLOR)
        found = detect_view(detector, bgr, search.view.tilt_deg)
        mine = [d for d in found if d.name in coco]
        if mine:
            best = max(mine, key=lambda d: d.score)
            log(f"  보임 {best.name} {best.score:.2f} @({best.center[0]:.0f},{best.center[1]:.0f})")
        was_confirming = search.confirming
        before = len(search.candidates)
        search.update(found, time.monotonic())
        if len(search.candidates) > before:
            c = search.candidates[-1]
            log(f"  ☆ 후보 {len(search.candidates)}: 최고 {c.score:.2f}, {c.hits}장, {c.view}")
            if on_candidate is not None:
                on_candidate(c)
        if was_confirming and not search.confirming and search.state is not SearchState.FOUND:
            log("  ✗ 멈춰서 보니 아니었다 → 하던 곳을 마저 본다")

    log(f"1단계 결과: {search.state.value}")
    if search.found is not None:
        f = search.found
        log(
            f"  {f.name} 점수 {f.score:.2f}, {f.hits}장, 화면 {f.center[0]:.0f},{f.center[1]:.0f},"
            f" 방향"
            f" {f.view}"
        )
        if maps is not None:
            xy = maps.locate(f.box, f.view.pan_deg, f.view.tilt_deg)
            place = "모름" if xy is None else f"앞 {xy[0] * 100:.0f}cm, 왼쪽 {xy[1] * 100:.0f}cm"
            log(f"  차 기준 위치: {place}")
            if xy is not None and f.view.car_heading_deg:
                log("  (차가 돌아 있으니 지금 차 방향 기준)")
        beep(buzzer, 2)
    else:
        beep(buzzer, 1, on=0.8)
    for action in search.finish_actions():
        do_action(link, action, dry)
    return search, xy


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", choices=sorted(COCO_NAMES))
    ap.add_argument("--no-car-turn", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--min-score", type=float, default=0.4)
    args = ap.parse_args()

    # 기본은 3방향(120°씩 두 번, 18곳)
    config = (
        SearchConfig(min_score=args.min_score, car_turns=0)
        if args.no_car_turn
        else SearchConfig(min_score=args.min_score)
    )
    maps = FloorMaps.load(FLOOR_MAP) if FLOOR_MAP.exists() else None
    log(f"찾기: {args.target} ({len(config.views())}곳), 바닥 보정 {'있음' if maps else '없음'}")

    rclpy.init()
    node = rclpy.create_node("search_run")
    buzzer = node.create_publisher(BuzzerState, "/ros_robot_controller/set_buzzer", 1)
    eyes = Eyes(node)
    threading.Thread(target=rclpy.spin, args=(node,), daemon=True).start()
    link = Link()
    time.sleep(1.0)
    if not args.dry:
        link.ask(ARM_CMD, {"cmd": "camera", "on": True}, 10)

    detector = ObjectDetector(min_score=0.25)
    detector.open()
    try:
        beep(buzzer)
        time.sleep(1.5)
        run_search(link, eyes, buzzer, detector, args.target, config, maps, args.dry)
    except KeyboardInterrupt:
        log("Ctrl+C → stop")
        link.stop_all()
    finally:
        detector.close()
        node.destroy_node()
        rclpy.try_shutdown()
        link.client.loop_stop()
        log(f"끝 (총 {time.monotonic() - T0:.0f}초)")


if __name__ == "__main__":
    sys.exit(main())
