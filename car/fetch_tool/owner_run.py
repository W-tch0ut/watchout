"""4단계 주인한테 가기 실물 시험 (#136). 차 컨테이너 /home/ubuntu/shared/watchout 에서:

    python3 owner_run.py                둘러보며 워치 빛 찾기 → 그쪽으로 돌아 다가가기
    python3 owner_run.py --no-drive     빛만 찾고 차는 돌리지도·다가가지도 않음 (앉아서 시험)
    python3 owner_run.py --no-approach  앞뒤 6곳을 보고 빛 쪽으로 돌기까지만, 사람한테 다가가지 않음
    python3 owner_run.py --no-car-turn  차를 반 바퀴 돌리지 않고 앞쪽 3곳만
    python3 owner_run.py --dry          팔·차·카메라 없이 순서만 출력

준비: 팔 서비스 + 차 노드가 켜져 있어야 한다. beacon.py(성완님 arm/vision/beacon.py)를 이 폴더에
복사.
워치는 개발자 모드 "빛 신호 테스트"(60초)를 켜 둔다 (보통 "이리 와" 빛은 20초라 시험에 빠듯하다).
- 눈: 손목 카메라 가로 화면(66°)에서 한 곳마다 1.2초 사진을 모아 find_beacon.
- 시작 전 부저 한 번, 빛을 찾으면 두 번, 끝에 도착이면 세 번, 아니면 길게 한 번.
- Ctrl+C: 팔·차에 stop. 사진은 저장하지 않는다 (메모리에서만 본다).
"""

import argparse
import dataclasses
import threading
import time

import cv2
import numpy as np
import rclpy
from beacon import BeaconConfig, find_beacon
from ros_robot_controller_msgs.msg import BuzzerState
from search_run import ARM_CMD, CAR_CMD, Eyes, Link, beep, do_action, log

from car.object_search import ActionKind
from car.owner_find import OwnerFind, OwnerFindConfig, OwnerStage

# 느슨한 빛 찾기 (owner_walk와 같음, 2026-12-04 실물). 착각은 돈 뒤 다시 보기로 걸러진다.
# 빠르기는 기본(1.5~2.5Hz) 그대로: 손목 사진이 1초에 약 8.7장이라 워치(2Hz)가 1.76Hz로도 2.2Hz로도
# 재진다. 1.9~2.5Hz로 좁히면 워치를 30번 중 5번만 찾았다 (기본은 17번, 2026-12-07 실물).
BEACON_CFG = BeaconConfig(ring_allow=10_000, max_cells=300)
WRIST_HFOV_DEG = 66.0  # high_wide 가로 화면 (낙상 흐름과 같은 값)
# 한 곳에서 1.2초 창을 최대 3번 본다. 2026-12-04 실물: 워치가 보여도 1.2초 한 번은 약 50%만 찾고,
# 2초로 길게 모으면 오히려 1/13 (사진 간격이 들쭉날쭉). 찾으면 바로 멈춘다.
LOOKS_PER_VIEW = 3
APPROACH_TRIES = 4  # 5초 × 4번 ≈ 2m
APPROACH_TIMEOUT_S = 40.0  # 차 노드 사람 다가가기는 최대 30초


def run_owner_action(link, action, no_drive, dry, no_approach=False):
    """OwnerFind가 준 일 하나. 성공이면 True."""
    if action.kind is ActionKind.CAR_APPROACH:
        log("차: 가장 가까운 사람에게 다가가기 (앞 0.60m)")
        if no_drive or no_approach or dry:
            log("  (다가가기 건너뜀)")
            return True
        # 차 노드 approach는 5초 동안 곧장 가다 앞이 막히면(사람 다리) arrived. 실제로는 명령의
        # 절반쯤만
        # 가서
        # (2026-12-04: 5초에 약 55cm) 1.5m 떨어진 주인한테 한 번에 못 간다 → 도착할 때까지 이어서
        # 보낸다.
        for k in range(APPROACH_TRIES):
            answer = link.ask(
                CAR_CMD,
                {"cmd": "approach", "target": "user", "source": "fetch"},
                APPROACH_TIMEOUT_S,
            )
            log(f"  답 {k + 1}: {answer}")
            if answer is None:
                return False
            if answer.get("state") in ("arrived", "stopped"):
                return True
        return False
    if action.kind is ActionKind.CAR_TURN and no_drive:
        log(f"(차 회전 {action.value:+.0f}° 건너뜀)")
        return True
    return do_action(link, action, dry)


def collect_frames(eyes, start, seconds, color=False):
    """start 시각부터 seconds 동안 새로 온 손목 사진을 흑백(color면 컬러)으로 모은다 (저장하지
    않음)."""
    while time.monotonic() < start:
        time.sleep(0.02)
    frames, times, last = [], [], 0.0
    end = start + seconds
    while time.monotonic() < end:
        if eyes.jpeg is None or eyes.stamp <= last:
            time.sleep(0.01)
            continue
        last = eyes.stamp
        mode = cv2.IMREAD_COLOR if color else cv2.IMREAD_GRAYSCALE
        gray = cv2.imdecode(np.frombuffer(eyes.jpeg, np.uint8), mode)
        if gray is not None:
            frames.append(gray)
            times.append(last)
    return frames, times


def look_beacon(eyes, start, seconds):
    """기본 눈: 워치 빛. (찾음?, 화면 각도, 설명)"""
    for _ in range(LOOKS_PER_VIEW):
        frames, times = collect_frames(eyes, start, seconds)
        res = find_beacon(frames, times, hfov_deg=WRIST_HFOV_DEG, cfg=BEACON_CFG)
        if res.found:
            return True, res.angle_deg, f"빛 {res.hz:.1f}Hz, {len(frames)}장"
        start = time.monotonic()
    return False, 0.0, f"빛 없음 ({len(frames)}장): {res.reason}"


# 초록 빛 신호 (2026-12-07 워치 앱에서 초록↔검정으로 시험). 밝기만 보면 시연 장소 창문·전등 깜빡임을
# 워치로 착각한다 → 깜빡이는 점이 켜질 때 "더 밝아진 색"이 초록인지 본다 (흰·노란 빛은 초록/빨강이
# 비슷).
GREEN_PATCH_PX = 12  # 점 둘레 이만큼(픽셀)을 본다
GREEN_ON_RATIO = 0.3  # 밝은 쪽 30% 사진 = 켜짐, 어두운 쪽 30% = 꺼짐
GREEN_MIN = 1.3  # 켜질 때 늘어난 초록이 빨강·파랑 중 큰 쪽의 1.3배 이상이어야 초록


def green_ratio(frames, x_px, y_px):
    """깜빡이는 점(x, y)이 켜질 때 늘어난 밝기의 초록/max(빨강, 파랑). 컬러(BGR) 사진만."""
    h, w = frames[0].shape[:2]
    r = GREEN_PATCH_PX
    x0, x1 = max(int(x_px) - r, 0), min(int(x_px) + r, w)
    y0, y1 = max(int(y_px) - r, 0), min(int(y_px) + r, h)
    patches = np.stack([f[y0:y1, x0:x1].astype(np.float32) for f in frames])  # (n, ph, pw, 3)
    bright = patches.max(axis=3).mean(axis=(1, 2))
    order = np.argsort(bright)
    k = max(1, int(len(frames) * GREEN_ON_RATIO))
    diff = patches[order[-k:]].mean(axis=0) - patches[order[:k]].mean(
        axis=0
    )  # (ph, pw, 3) 켜짐 - 꺼짐
    gain = np.clip(diff, 0, None).sum(axis=(0, 1))  # B, G, R 늘어난 양
    return min(float(gain[1] / max(gain[0], gain[2], 1.0)), 99.0)  # 빨강·파랑이 0이면 끝없이 커진다


def look_beacon_green(eyes, start, seconds):
    """워치 빛 + 초록 확인. (찾음?, 화면 각도, 설명)"""
    note = ""
    for _ in range(LOOKS_PER_VIEW):
        frames, times = collect_frames(eyes, start, seconds, color=True)
        res = find_beacon(frames, times, hfov_deg=WRIST_HFOV_DEG, cfg=BEACON_CFG)
        if res.found:
            ratio = green_ratio(frames, res.x_px, res.y_px)
            if ratio >= GREEN_MIN:
                return (
                    True,
                    res.angle_deg,
                    f"초록 빛 {res.hz:.1f}Hz, 초록 {ratio:.1f}배, {len(frames)}장",
                )
            note = f" (깜빡임 {res.angle_deg:+.0f}°는 초록 아님 {ratio:.1f}배)"
        start = time.monotonic()
    return False, 0.0, f"초록 빛 없음 ({len(frames)}장){note}"


def run_owner(
    link,
    eyes,
    buzzer,
    config,
    no_drive=False,
    dry=False,
    no_approach=False,
    look=None,
    approach=None,
    carry_as=None,
    verify_look=None,
):
    """4단계 한 번. OwnerFindResult (멈추면 None).

    verify_look: 돈 뒤 다시 볼 때 쓸 눈 (없으면 look). 빛을 찾은 뒤 사람으로 다시 확인할 때.
    carry_as: 팔 carry 자세 대신 쓸 자세 ("fold"). carry는 성완님 자세라 느리다(약 10초,
    2026-12-07).

    look(eyes, start, seconds) → (찾음?, 화면 각도, 설명): 기본은 워치 빛.
    approach(찾은 쪽인가): 마지막 다가가기를 바꿀 때 (성공이면 True). 못 찾으면 False로 부른다.
    """
    look = look or look_beacon
    flow = OwnerFind(config)
    flow.start(time.monotonic())
    while flow.stage in (OwnerStage.SCAN, OwnerStage.VERIFY, OwnerStage.APPROACH):
        if flow.check_time(time.monotonic()) is OwnerStage.DONE:
            break
        action = flow.next_action()
        if (
            action is not None
            and carry_as
            and action.kind is ActionKind.ARM_POSE
            and action.value == "carry"
        ):
            action = dataclasses.replace(action, value=carry_as)
        if action is not None:
            if approach is not None and action.kind is ActionKind.CAR_APPROACH:
                ok = approach(flow.by_beacon)
            else:
                ok = run_owner_action(link, action, no_drive, dry, no_approach)
            if ok:
                flow.action_done(time.monotonic())
            else:
                log("  ✗ 일이 실패")
                flow.action_failed()
            continue
        if not flow.observing:
            time.sleep(0.02)
            continue
        log(f"{'다시 보는 중' if flow.stage is OwnerStage.VERIFY else '보는 중'}: {flow.view}")
        if dry:
            flow.beacon_seen(None, time.monotonic())
            continue
        eye = verify_look if verify_look is not None and flow.stage is OwnerStage.VERIFY else look
        found, angle, info = eye(eyes, flow.observe_from, flow.observe_s)
        if found:
            log(f"  ★ 찾음: 화면 {angle:+.1f}°, {info}")
            beep(buzzer, 2)
            flow.beacon_seen(angle, time.monotonic())
        else:
            log(f"  {info}")
            was_verify = flow.stage is OwnerStage.VERIFY
            flow.beacon_seen(None, time.monotonic())
            if was_verify and flow.stage is OwnerStage.SCAN:
                log("  → 돈 뒤 다시 보니 없음: 착각한 것, 남은 곳 계속 둘러보기")
    log(f"4단계 결과: {flow.result}")
    for action in flow.finish_actions():
        if carry_as and action.kind is ActionKind.ARM_POSE and action.value == "carry":
            action = dataclasses.replace(action, value=carry_as)
        do_action(link, action, dry)
    return flow.result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-drive", action="store_true")
    ap.add_argument("--no-approach", action="store_true")
    ap.add_argument("--no-car-turn", action="store_true")
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    config = OwnerFindConfig(car_turns=0 if args.no_car_turn else 1)
    rclpy.init()
    node = rclpy.create_node("owner_run")
    buzzer = node.create_publisher(BuzzerState, "/ros_robot_controller/set_buzzer", 1)
    eyes = Eyes(node)
    threading.Thread(target=rclpy.spin, args=(node,), daemon=True).start()
    link = Link()
    time.sleep(1.0)
    if not args.dry:
        link.ask(ARM_CMD, {"cmd": "camera", "on": True}, 10)
    try:
        beep(buzzer)
        time.sleep(1.5)
        result = run_owner(link, eyes, buzzer, config, args.no_drive, args.dry, args.no_approach)
        if result is not None and result.found:
            beep(buzzer, 3)
        else:
            beep(buzzer, 1, on=0.8)
    except KeyboardInterrupt:
        log("Ctrl+C → stop")
        link.stop_all()
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
        link.client.loop_stop()
        log("끝")


if __name__ == "__main__":
    main()
