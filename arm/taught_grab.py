"""차가 물건 앞에 선 뒤 집기 (2026-12-10, GPT 상의): 손목 카메라로 '한 번' 재고 → 가르친 쥐는 자세를 그만큼 옮겨 집기.

왜: 가르친 자세(teach-and-repeat)는 리모컨 10/10 이지만 물건이 ±0.5cm 안에 있어야 함.
    차는 물건 앞에 앞뒤 ±3 · 좌우 ±2cm 로 섬 → 그 차이를 팔이 메움.

순서 (grab):
  ① 팔을 '재는 자리'(가르친 자리 위 MEASURE_UP) 로 → 손목 카메라 5장 중 3장 투표로 물건 가운데(픽셀)
  ② 미리 기록한 기준(물건을 ㄱ자 테이프 = 가르친 자리에 놓았을 때 픽셀 + 픽셀↔cm 표)과 비교 → 앞·왼 cm
  ③ LIMIT_CM 안이면 taught_poses.shift_down 으로 쥐는 자세를 옮겨 pick_taught. 밖이거나 못 보면 그 회차 끝
     (차 좌표로 대신 집거나 다시 다가가지 않음 — 어디서 실패했는지 바로 보이게, GPT 권고)

기준 기록: scripts/53_taught_grab_test.py --ref <물건> (물건을 테이프에 놓고 한 번). 물건 · 집게마다 따로.
"""

import json
import math
import os
import time
from datetime import datetime

import numpy as np

import arm_skills
import config
import taught_poses
from arm_ik import TICKS_PER_DEG

SPOT = "정면24"  # 가르친 자리 이름 (data/grab_poses/<집게>/<물건>.json)
# 재는 자세 (12-10 3차): 가르친 쥐는 자세를 '집게 방향 그대로' 위로 MEASURE_UP 만큼 평행이동 (taught_poses.shift_down).
# 예전엔 '집게 아래로' 계산(reach)이었는데 손목이 한계(95°)라 앞뒤로 옮길 때마다 카메라 기울기가 8.4~11.1° 로 바뀌어
# 화면이 비대칭으로 움직임 (x+ +61px, x- 0px) → 기준이 틀어짐. 방향 그대로는 16cm 까지 ±2cm 가능, 18cm↑ 불가
MEASURE_UP = float(os.environ.get("MOBILE_ARM_MEASURE_UP", "0.15"))
LIMIT_CM = 4.0  # 이보다 멀면 안 집음. 12-11: 3→4 (가르친 자세 ±4cm · 대각 3+3 모두 계산됨 확인)
# 재는 자리를 왼쪽으로 옮겨 둠: 손목 카메라가 집게 옆에 달려 리모컨이 화면 왼쪽(480 중 122)에 보였고,
# 팔을 오른쪽 2cm 옮기자 화면 끝에 잘림 (2026-12-10 차 기준 기록). 팔 왼쪽 2cm = 화면 +82 픽셀 → 2.5cm 면 가운데 근처
MEASURE_DY = float(
    os.environ.get("MOBILE_ARM_MEASURE_DY", "0.04")
)  # 12-11 16시: 집는 점(흰 테이프)이 화면 왼쪽 끝 → 재는 자세를 왼쪽 4cm (±2cm 까지 닿음 확인)
MEASURE_MODE = "grip_marks"  # 기준 파일에 적어 둠 (예전 방식 기준은 거부)
REF_DELTA = 0.02  # 기준 기록 때 팔을 앞뒤 · 좌우로 옮겨 보는 거리 (m)
REF_SYM_PX = 30  # 12-11: 12 는 팔 자체 위치 오차(몇 mm)로도 넘음. 보정은 앞-뒤 차이만 써서 이 어긋남엔 안 흔들림
REF_MIN_PX = 15  # 2cm 옮겼는데 화면에서 이것보다 덜 움직이면 잘못 잰 것
EDGE_PX = 3  # 상자가 화면 끝에서 이 픽셀 안 = 잘림 → 가운데를 못 믿음
REF_DIR = config.DATA_DIR / "taught_ref"
PRESET_DIR = config.DATA_DIR / "grab_presets"
_PRESET_KEYS = ("DESCEND_OPEN", "GRIP_TORQUE", "GRASP_MAX", "REGRASP_DX", "ABOVE", "DESCEND_SPEED")


class TaughtGrabError(RuntimeError):
    """준비물(가르친 자세 · 기준 · 설정 파일)이 없음 → 팔은 움직이지 않음"""


class HoldNotReached(TaughtGrabError):
    """재고 나서 들어 두기 자세에 못 감 → 차는 움직이지 않아야 함"""


def ref_file(obj, gripper=None):
    return REF_DIR / (gripper or taught_poses.current_gripper()) / f"{obj}.json"


def available(obj):
    """이 물건을 '가르친 자세 + 한 번 재기' 로 집을 준비가 됐나 (자세 · 기준 · 설정 파일 셋 다)"""
    try:
        taught_poses.get(obj, SPOT, "down")
    except (taught_poses.PoseError, OSError, KeyError, ValueError):
        return False
    return ref_file(obj).exists() and (PRESET_DIR / f"{obj}.json").exists()


def floor_z(preset=None):
    """쥐는 높이 (팔 받침 기준 m). grab_session 과 같은 계산"""
    down_cm = float((preset or {}).get("down_cm", 0))
    return -config.ARM_BASE_HEIGHT + config.GRASP_HEIGHT - down_cm / 100


# B안: 가까이(쥐는 자세 위 FINE_UP) 에서 다시 보기. 기준 때 흰 테이프가 화면 가운데쯤 보이는 높이 · 옆을 골라 저장
FINE_UPS = (0.07, 0.09, 0.11)  # 이 높이들 중 (7cm 먼저)
FINE_DYS = (0.0, 0.02, 0.04, -0.02)  # 이 옆 옮김들 중 (m, 왼쪽 +)
FINE_DELTA = 0.01  # 가까이에서 J 잴 때 팔을 ±1cm
FINE_OK_CM = 0.3  # 남은 어긋남이 이 안이면 내려감
FINE_FIX_MAX = 2  # 고치기 최대 횟수 (그래도 안 맞으면 안 내려감, GPT)
FINE_SYM_PX = 40  # 가까이 대칭 검사 허용 (멀리 30 의 약 2배 확대 감안)
FINE_BOX = (100, 380, 80, 460)  # 흰 테이프 가운데가 이 안(u0,u1,v0,v1)에 보이는 높이 · 옆만 씀
GRAB_MODES = ("none", "coarse", "servo")  # A안(보정 없음) · 멀리서 한 번 · B안(가까이 다시 보기)
APPROACH_UP = (
    0.02  # 12-11: 모터 기어 헐거움(백래시) → 늘 '가운데 2cm 위' 에서 내려와 재기 (방향 같게)
)


def measure_up(obj):
    """재는 높이 (m): 물건 설정 "measure_up" 이 있으면 그것 (12-14 곰인형 0.22: 15cm 에선 화면을 꽉 채워 끝에 잘림.
    곰인형 쥐는 자세는 손목을 덜 숙여 22cm 까지 ±2cm 계산됨), 없으면 MEASURE_UP"""
    try:
        v = json.loads((PRESET_DIR / f"{obj}.json").read_text(encoding="utf-8")).get("measure_up")
    except (OSError, ValueError):
        v = None
    return float(v) if v else MEASURE_UP


def measure_goals(obj, dx=0.0, dy=0.0, extra_up=0.0):
    """재는 자세 {관절: 틱} = 가르친 쥐는 자세(물건 설정의 내림 포함)를 방향 그대로 위 MEASURE_UP · 앞 dx · 왼 dy(+MEASURE_DY) m.
    못 만들면 TaughtGrabError (팔은 움직이지 않음)"""
    preset = json.loads((PRESET_DIR / f"{obj}.json").read_text(encoding="utf-8"))
    _, down = poses(obj, 0, 0, preset)
    try:
        return taught_poses.shift_down(
            down, dx * 100, (MEASURE_DY + dy) * 100, (measure_up(obj) + extra_up) * 100
        )
    except taught_poses.PoseError as e:
        raise TaughtGrabError(
            f"재는 자세를 못 만들어요 ({e}). MOBILE_ARM_MEASURE_UP 을 낮추세요"
        ) from e


def fine_goals(obj, fwd_m, left_m, fine, extra_up=0.0):
    """가까이 보는 자세 {관절: 틱} = 가르친 쥐는 자세를 방향 그대로 위 fine["up"] · 앞 fwd · 왼 (fine["dy"] + left) m"""
    preset = json.loads((PRESET_DIR / f"{obj}.json").read_text(encoding="utf-8"))
    _, down = poses(obj, 0, 0, preset)
    try:
        return taught_poses.shift_down(
            down, fwd_m * 100, (fine["dy"] + left_m) * 100, (fine["up"] + extra_up) * 100
        )
    except taught_poses.PoseError as e:
        raise TaughtGrabError(f"가까이 보는 자세를 못 만들어요 ({e})") from e


def _go_fine(skills, obj, fine, fwd_m=0.0, left_m=0.0, first=False):
    """가까이 보는 자세로. 늘 '그 자리 1.5cm 위' 에서 내려와 도착 (기어 헐거움 방향 같게)"""
    pre = fine_goals(obj, fwd_m, left_m, fine, 0.015)
    goals = fine_goals(obj, fwd_m, left_m, fine)
    if first:
        skills.move_safely(pre, "가까이 보는 자세 위", avoid_car=True)
    else:
        skills._move_sync(pre, "가까이 보는 자세 위", arm_skills.SLOW)
    skills._move_sync(goals, "가까이 보는 자세", arm_skills.SLOW)
    time.sleep(0.5)


def _grab_marks(eyes, tries=10):
    """새 사진 몇 장에서 흰 테이프 두 개 → (가운데 점, 두 점) 또는 None"""
    for _ in range(tries):
        frame, _t = eyes.cam.latest()
        if frame is not None:
            eyes.last_frame = frame
            found = find_grip_marks(frame)
            if found:
                return found
        time.sleep(0.1)
    return None


def record_fine(skills, eyes, obj, log=print):
    """B안 기준: 물건이 집는 자리에 그대로 있을 때, 가까이(7~11cm) 에서 흰 테이프 가운데 · 무늬 · J(±1cm) 를 잼.
    돌려줌: dict (기준 파일 "fine" 에 넣음) — 못 하면 TaughtGrabError"""
    from vision.grip_align import solve_calibration

    chosen = None
    for up in FINE_UPS:
        for dy in FINE_DYS:
            fine = {"up": up, "dy": dy}
            try:
                _go_fine(
                    skills,
                    obj,
                    fine,
                    first=chosen is None and up == FINE_UPS[0] and dy == FINE_DYS[0],
                )
            except TaughtGrabError as e:
                log(f"  (가까이 {up * 100:.0f}cm · 옆 {dy * 100:+.0f}cm: 못 감 — {e})")
                continue
            found = _grab_marks(eyes)
            if found:
                (u, v), marks = found
                ok = FINE_BOX[0] <= u <= FINE_BOX[1] and FINE_BOX[2] <= v <= FINE_BOX[3]
                log(
                    f"  가까이 {up * 100:.0f}cm · 옆 {dy * 100:+.0f}cm: 흰 테이프 가운데 {u:.0f},{v:.0f} {'✓' if ok else '(화면 끝 쪽)'}"
                )
                if ok:
                    chosen = (fine, found)
                    break
            else:
                log(
                    f"  가까이 {up * 100:.0f}cm · 옆 {dy * 100:+.0f}cm: 흰 테이프 두 개가 다 안 보임"
                )
        if chosen:
            break
    if chosen is None:
        raise TaughtGrabError(
            "가까이에서 흰 테이프 두 개가 함께 보이는 높이를 못 찾았어요 → 카메라 화면을 Claude 에게 보여 주세요"
        )
    fine, (g, _marks) = chosen
    _go_fine(skills, obj, fine)  # 같은 방향에서 다시 도착한 뒤 무늬 자르기
    found = _grab_marks(eyes)
    if found:
        g = found[0]
    tpl, offset = make_template(eyes.last_frame, g)
    pts = {}
    for name, (dx, dy) in {
        "center": (0, 0),
        "x+": (FINE_DELTA, 0),
        "x-": (-FINE_DELTA, 0),
        "y+": (0, FINE_DELTA),
        "y-": (0, -FINE_DELTA),
    }.items():
        eyes.status, eyes.mark_px = f"FINE {name}: moving", None
        _go_fine(skills, obj, fine, dx, dy)
        p = _find_tpl(eyes, tpl, offset)
        if p is None:
            raise TaughtGrabError(
                f"가까이 '{name}' 자리에서 무늬를 못 찾았어요 → 카메라 화면을 보여 주세요"
            )
        pts[name] = p
        if name == "center":
            center_frame = (
                eyes.last_frame
            )  # 사진은 가운데 자리 것으로 저장 (12-11: y- 사진에 가운데 점을 그렸었음)
        log(f"  가까이 {name}: 화면 ({p[0]:.0f}, {p[1]:.0f})")
    for a_, b_ in (("x+", "x-"), ("y+", "y-")):
        mid = (np.array(pts[a_]) + np.array(pts[b_])) / 2
        gap = float(np.hypot(*(mid - np.array(pts["center"]))))
        log(f"  가까이 {a_}·{b_}: 가운데와 {gap:.0f} 픽셀 어긋남 (허용 {FINE_SYM_PX})")
        if gap > FINE_SYM_PX:
            raise TaughtGrabError(
                f"가까이 '{a_}·{b_}' 가 가운데와 {gap:.0f} 픽셀 어긋나요 → 리모컨이 움직였는지 확인하고 1번 다시"
            )
    cal = solve_calibration(pts["center"], pts["x+"], pts["x-"], pts["y+"], pts["y-"], FINE_DELTA)
    f = ref_file(obj).with_name(f"{obj}.fine.png")
    import cv2

    f.write_bytes(cv2.imencode(".png", tpl)[1].tobytes())
    if center_frame is not None:
        _save_photo(ref_file(obj).with_name(f"{obj}.fine.jpg"), center_frame, pts["center"])
    return {
        "up": fine["up"],
        "dy": fine["dy"],
        "pattern": f.name,
        "pattern_offset": list(offset),
        "ref_px": cal["target_px"],
        "J": cal["J"],
        "points": pts,
    }


def edges_cut(d, frame_shape):
    """상자가 화면 어느 끝에 닿았나 → {"left","right","top","bottom"} 중 닿은 것들"""
    h, w = frame_shape[:2]
    x1, y1, x2, y2 = d["box"]
    return {
        k
        for k, hit in (
            ("left", x1 <= EDGE_PX),
            ("right", x2 >= w - 1 - EDGE_PX),
            ("top", y1 <= EDGE_PX),
            ("bottom", y2 >= h - 1 - EDGE_PX),
        )
        if hit
    }


def choose_rules(cut):
    """잘린 쪽을 보고 '어느 점을 잴지' 정함. 리모컨은 화면보다 길어서(약 12cm 화면에 20cm) 한쪽 끝이 늘 잘림
    → 잘리지 않은 끝을 잼 (2026-12-10 차 사진: 왼쪽 끝 잘림, 오른쪽 끝 = 전원 버튼 쪽은 보임).
    돌려줌: (가로 규칙, 세로 규칙) "center"·"x1"·"x2"·"y1"·"y2", 양쪽 다 잘렸으면 None"""

    def one(lo, hi, a, b):
        if lo in cut and hi in cut:
            return None
        return b if lo in cut else a if hi in cut else "center"

    u, v = one("left", "right", "x1", "x2"), one("top", "bottom", "y1", "y2")
    return None if u is None or v is None else (u, v)


def point_of(d, rules):
    """규칙대로 상자에서 잴 점 (u, v) 픽셀"""
    x1, y1, x2, y2 = d["box"]
    u = {"center": (x1 + x2) / 2, "x1": x1, "x2": x2}[rules[0]]
    v = {"center": (y1 + y2) / 2, "y1": y1, "y2": y2}[rules[1]]
    return float(u), float(v)


def rules_ok(cut, rules):
    """이 규칙으로 잰 점을 믿을 수 있나 (재는 끝이나 가운데 쪽이 잘리지 않았나)"""
    need = {"center": {"left", "right"}, "x1": {"left"}, "x2": {"right"}}[rules[0]] | {
        "center": {"top", "bottom"},
        "y1": {"top"},
        "y2": {"bottom"},
    }[rules[1]]
    return not (need & cut)


class WristEyes:
    """손목 카메라 + 내 물체 모델. with 블록 안에서만 카메라 · 칩을 잡고, 끝나면 꼭 돌려줌.
    live=True 면 시험 중 화면을 브라우저(127.0.0.1:8097, vision/live_view.py)로 보여 줌.
    make_camera · make_finder 는 시험용 (가짜)"""

    CAMERA_WARMUP_S = 0.5

    def __init__(
        self, log=print, make_camera=None, make_finder=None, live=False, camera_only=False
    ):
        self.log = log
        self._make_camera = make_camera
        self._make_finder = make_finder
        self._camera_only = camera_only
        self._camera_ready_at = 0.0
        self.cam = self.finder = self._session = None
        self.last_t = None
        self.last_frame = None
        self.last_hits = []  # 마지막 사진의 인식 결과 (화면 그리기용)
        self.status = ""  # 화면 위에 쓸 글 (영어, OpenCV 는 한글 못 씀)
        self.ref_px = None  # 기준 점 (파란 +)
        self.mark_px = None  # 방금 잰 점 (빨간 +)
        self.angle = None  # 잰 물건이 기준보다 돌아간 각도 (°)
        self.turned = None  # 못 찾았을 때 돌아간 각도 (알림용)
        self.tpl_box = None  # 무늬를 찾은 자리 (보라 네모: x, y, w, h)
        self._live = live
        self._view = None
        self._detect_lock = None  # 화면용 인식과 재기용 인식이 칩을 동시에 쓰지 않게
        self._stop_draw = None

    def __enter__(self):
        try:
            if self._make_camera:
                self.cam = self._make_camera()
            else:
                from vision.camera import Camera

                self.cam = Camera(config.CAMERA, config.CAMERA_SIZE)
                self.cam.start()
            if self._camera_only:
                # 무늬를 재는 자세로 가는 동안 카메라가 밝기를 맞춘다.
                self._camera_ready_at = time.monotonic() + self.CAMERA_WARMUP_S
            else:
                if self._make_finder:
                    self.finder = self._make_finder()
                else:
                    from vision.object_finder import ObjectFinder  # 차 = Hailo 칩 / PC = CPU

                    self.finder = ObjectFinder()
                session = self.finder.session()
                session.__enter__()  # YOLO는 팔을 움직이기 전에 칩을 확보
                self._session = session
            if self._live:
                self._start_live()
            if not self._camera_only:
                time.sleep(self.CAMERA_WARMUP_S)
        except BaseException:
            self._close()
            raise
        return self

    def wait_camera_ready(self):
        remaining = self._camera_ready_at - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)

    def __exit__(self, *exc):
        self._close()
        return False

    def _start_live(self):
        import threading

        from vision.live_view import LiveView

        self._view = LiveView().start()
        self._detect_lock = threading.Lock()
        self._stop_draw = stop = threading.Event()
        view = self._view

        def loop():
            # 쉬는 동안(Enter 기다림 · 팔 움직임)에도 3장/초 정도 인식해서 상자를 보여 줌
            # (12-10: 재는 동안에만 인식해서 '인식을 못 한다' 로 보였음)
            last_detect = 0.0
            while not stop.is_set():
                frame, t = self.cam.latest()
                if frame is not None:
                    if (
                        self.finder is not None
                        and time.time() - last_detect > 0.3
                        and self._detect_lock.acquire(blocking=False)
                    ):
                        try:
                            self.last_hits = self.finder.detect(frame)
                        except Exception:  # noqa: BLE001  화면용이라 실패해도 시험은 계속
                            pass
                        finally:
                            self._detect_lock.release()
                        last_detect = time.time()
                    view.update(self._draw(frame))
                stop.wait(0.1)

        threading.Thread(target=loop, daemon=True).start()

    def _draw(self, frame):
        import cv2

        img = frame.copy()
        for d in list(self.last_hits):
            x1, y1, x2, y2 = map(int, d["box"])
            cut = edges_cut(d, img.shape)
            cv2.rectangle(img, (x1, y1), (x2, y2), (0, 220, 255) if cut else (0, 255, 0), 2)
            cv2.putText(
                img,
                f"{d['name']} {d.get('conf', 0):.2f}",
                (x1 + 4, max(48, y1 - 6)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 255, 0),
                2,
            )
        if self.tpl_box is not None:
            x, y, w, h = map(int, self.tpl_box)
            cv2.rectangle(img, (x, y), (x + w, y + h), (255, 0, 255), 2)
        if self.ref_px is not None:
            cv2.drawMarker(img, tuple(map(int, self.ref_px)), (255, 80, 0), cv2.MARKER_CROSS, 28, 3)
        if self.mark_px is not None:
            cv2.drawMarker(img, tuple(map(int, self.mark_px)), (0, 0, 255), cv2.MARKER_CROSS, 28, 3)
        if self.status:
            cv2.rectangle(img, (0, 0), (img.shape[1], 30), (0, 0, 0), -1)
            cv2.putText(
                img, self.status, (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2
            )
        return img

    def _close(self):
        if self._stop_draw is not None:
            self._stop_draw.set()
            self._stop_draw = None
        if self._view is not None:
            self._view.stop()
            self._view = None
        if self._session is not None:
            try:
                self._session.__exit__(None, None, None)
            finally:
                self._session = None
        if self.finder is not None:
            try:
                self.finder.close()
            finally:
                self.finder = None
        if self.cam is not None:
            self.cam.stop()
            self.cam = None

    def look(self):
        """가장 최근 사진의 인식 결과. 오래된 사진(카메라 끊김)이면 [] + 사진 번호 None (투표에서 안 셈)"""
        frame, t = self.cam.latest()
        if frame is None or t is None or time.time() - t > config.DETECTION_MAX_AGE:
            self.last_t = None
            return []
        self.last_t, self.last_frame = t, frame
        if self._detect_lock is not None:
            with self._detect_lock:
                hits = self.finder.detect(frame)
        else:
            hits = self.finder.detect(frame)
        self.last_hits = hits
        return hits

    def frame_id(self):
        return self.last_t


VOTE_FRAMES, VOTE_NEED, VOTE_RADIUS_PX = (
    5,
    3,
    40,
)  # grip_align 과 같은 투표: 새 사진 5장 중 3장이 같은 자리


def _find(eyes, obj, rules=None):
    """새 사진 5장을 보고 3장 이상에서 같은 자리에 보인 물건의 '잴 점' (u, v) 중앙값.
    rules 가 없으면(기준 기록 가운데) 잘린 쪽을 보고 정함. 돌려줌: (점, 규칙, 이유)
    이유: "" · "not_seen"(3장 미만) · "cut"(재는 끝까지 잘림)"""
    samples, last = [], object()
    for _ in range(VOTE_FRAMES * 3):
        hits = [d for d in eyes.look() if d["name"] == obj]
        fid = eyes.frame_id()
        if fid is not None and fid != last:
            last = fid
            if hits and eyes.last_frame is not None:
                d = max(hits, key=lambda d: d.get("conf", 0))  # 가장 확실한 것 하나
                samples.append((d, edges_cut(d, eyes.last_frame.shape)))
            else:
                samples.append(None)
            if len(samples) >= VOTE_FRAMES:
                break
        time.sleep(0.08)
    seen = [s for s in samples if s is not None]
    eyes.status = f"{len(seen)}/{len(samples)} seen"
    if len(seen) < VOTE_NEED:
        return None, rules, "not_seen"
    if rules is None:  # 가장 많이 나온 잘림 모양으로 규칙 정하기
        from collections import Counter

        cut = set(Counter(frozenset(c) for _, c in seen).most_common(1)[0][0])
        rules = choose_rules(cut)
        if rules is None:
            return None, None, "cut"
    good = [point_of(d, rules) for d, c in seen if rules_ok(c, rules)]
    if len(good) < VOTE_NEED:
        return None, rules, "cut"
    pts = np.array(good, float)
    med = np.median(pts, axis=0)
    close = pts[np.hypot(*(pts - med).T) <= VOTE_RADIUS_PX]
    if len(close) < VOTE_NEED:
        return None, rules, "not_seen"
    p = tuple(float(x) for x in np.median(close, axis=0))
    eyes.mark_px = p
    return p, rules, ""


# ── 무늬 찾기 (12-11): AI 상자는 리모컨(화면보다 김) 일부만 덮고 사진마다 20~40 픽셀 튐 → 기준 대칭 검사 실패 반복.
# 높이 · 방향이 고정이라 물건 모양이 거의 같음 → 기준 때 버튼 부분 무늬를 저장해 두고 그 무늬를 찾음 (빠르고 1 픽셀 안팎)
TPL_W, TPL_H = 160, 120  # 저장하는 무늬 크기 (픽셀)
GRAB_TURN_MAX = 20.0  # 이보다 많이 돌아가 있으면 집지 않음 (손가락 여유가 양쪽 1cm 뿐)
TPL_MIN = 0.5  # 이 점수 밑이면 '못 봄' (다른 곳은 0.24 정도라 여유 큼)
TPL_AMBIG = 0.08  # 다른 곳 점수가 이만큼 가까우면 헷갈림 → '못 봄' (비슷한 버튼 오매칭 막기)
TPL_FRAMES, TPL_NEED, TPL_SPREAD_PX = 3, 2, 6  # 새 사진 3장 중 2장 이상, 서로 6 픽셀 안


def _gray(frame):
    import cv2

    return frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)


# 12-14 저녁: 핀레이한쪽 집게의 흰 TPU 손가락이 손목 화면 오른쪽 아래에 크게 보임 → 흰 테이프로 착각해
# 집는 점이 손가락 끝이 되고, 무늬에 손가락이 들어가 팔을 옮겨도 무늬가 안 움직임 (x+ 4·7픽셀, 기준 저장 실패 2번).
# 손가락은 카메라와 같이 움직여 화면에서 늘 같은 자리 → 집게마다 '무시할 화면 영역' (세로 480×640 화면 기준 다각형).
# GPT 상의: 테이프 찾기 전에 지우고, 무늬 자르기 · 무늬 찾기 때 이 영역과 겹치면 못 본 것으로.
GRIPPER_IGNORE = {
    "핀레이한쪽": [
        (325, 380),
        (480, 355),
        (480, 640),
        (425, 640),
    ],  # 12-14 기준 사진 (손가락 덩어리 408~480, 377~)
}
IGNORE_MARGIN_PX = 10  # 다각형 둘레 여유


def _ignore_mask(shape):
    """지금 집게의 무시할 영역 (uint8 0/255, 사진 크기) 또는 None. 화면 크기가 480×640 이 아니면 None (다른 설정)"""
    import cv2

    poly = GRIPPER_IGNORE.get(taught_poses.current_gripper())
    if not poly or tuple(shape[:2]) != (640, 480):
        return None
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(m, [np.array(poly, np.int32)], 255)
    k = 2 * IGNORE_MARGIN_PX + 1
    return cv2.dilate(m, np.ones((k, k), np.uint8))


def _box_hits_ignore(shape, corners, max_frac=0.0):
    """네 꼭짓점 [(x,y)...] 의 네모가 무시할 영역과 max_frac (넓이 비율) 넘게 겹치나. 0 = 조금이라도 겹치면"""
    import cv2

    m = _ignore_mask(shape)
    if m is None:
        return False
    box = np.zeros_like(m)
    cv2.fillPoly(box, [np.array(corners, np.int32)], 255)
    inter = int(np.count_nonzero(box & m))
    return inter > max_frac * max(int(np.count_nonzero(box)), 1)


def _point_in_ignore(shape, pt):
    """점이 무시할 영역 (여유 포함) 안인가"""
    m = _ignore_mask(shape)
    if m is None:
        return False
    x, y = round(pt[0]), round(pt[1])
    return 0 <= y < m.shape[0] and 0 <= x < m.shape[1] and bool(m[y, x])


def make_template(frame, p):
    """사진에서 점 p 주변 무늬를 잘라 냄 → (무늬, 무늬 안에서 p 의 자리). 화면 끝이면 안쪽으로 밀어서 자름"""
    g = _gray(frame)
    h, w = g.shape
    cx0 = int(min(max(round(p[0] - TPL_W / 2), 0), w - TPL_W))
    cy0 = int(min(max(round(p[1] - TPL_H / 2), 0), h - TPL_H))
    # 손가락 영역에 걸리면 네모를 왼쪽 · 위로 조금씩 밀어 피함 (집는 점은 네모 안 여백 20px 안에만 있으면 됨)
    for x0, y0 in sorted(
        ((cx0 + dx, cy0 + dy) for dx in range(0, -61, -5) for dy in range(0, -41, -5)),
        key=lambda q: abs(q[0] - cx0) + abs(q[1] - cy0),
    ):
        if (
            x0 < 0
            or y0 < 0
            or not (x0 + 20 <= p[0] <= x0 + TPL_W - 20 and y0 + 20 <= p[1] <= y0 + TPL_H - 20)
        ):
            continue
        if not _box_hits_ignore(
            g.shape, [(x0, y0), (x0 + TPL_W, y0), (x0 + TPL_W, y0 + TPL_H), (x0, y0 + TPL_H)]
        ):
            break
    else:
        raise TaughtGrabError(
            "집는 점 둘레 무늬에 집게 손가락이 들어가요 → 리모컨을 손가락 사이 왼쪽으로 조금 옮겨 다시 기록하세요"
        )
    tpl = g[y0 : y0 + TPL_H, x0 : x0 + TPL_W].copy()
    if float(tpl.std()) < 8:
        raise TaughtGrabError(
            "재는 자리에 무늬가 거의 없어요 (바닥만 보임) → 물건을 집게 사이에 다시 놓아 주세요"
        )
    return tpl, (float(p[0] - x0), float(p[1] - y0))


def _peak(res, x, y):
    """점수판 꼭대기를 소수점 픽셀까지 (양옆 점수로 포물선)"""

    def sub(a, b, c):
        d = a - 2 * b + c
        return 0.0 if abs(d) < 1e-9 else float(np.clip(0.5 * (a - c) / d, -0.5, 0.5))

    h, w = res.shape
    dx = sub(res[y, x - 1], res[y, x], res[y, x + 1]) if 0 < x < w - 1 else 0.0
    dy = sub(res[y - 1, x], res[y, x], res[y + 1, x]) if 0 < y < h - 1 else 0.0
    return x + dx, y + dy


TPL_ANGLES = (
    (0,) + tuple(a for k in (2.5, 5, 7.5, 10, 12.5, 15, 17.5, 20, 22.5, 25) for a in (-k, k))
)  # 12-11 GPT: ±25°       # 12-11: 손으로 놓으면 몇 도 돌아감 → 7° 넘으면 점수 0.6 밑 '못 봄' 이었음


def match_template(frame, tpl, offset, angles=TPL_ANGLES):
    """사진에서 무늬 찾기 → (점 또는 None, 점수, 무늬 네모). 사진을 몇 도씩 돌려 가며 찾아 가장 잘 맞는 것.
    점수가 낮거나 비슷한 곳이 또 있으면 None"""
    import cv2

    g = _gray(frame)
    h, w = g.shape
    c = (w / 2, h / 2)
    th, tw = tpl.shape
    best = None
    for ang in angles:
        M = cv2.getRotationMatrix2D(c, ang, 1.0)
        gi = g if ang == 0 else cv2.warpAffine(g, M, (w, h), borderMode=cv2.BORDER_REPLICATE)
        res = np.nan_to_num(cv2.matchTemplate(gi, tpl, cv2.TM_CCOEFF_NORMED), nan=-1.0)
        _, score, _, loc = cv2.minMaxLoc(res)
        if best is None or score > best[0]:
            best = (float(score), loc, res, M, ang)
        if ang == 0 and score > 0.9:  # 거의 그대로면 돌려 볼 필요 없음 (빠르게)
            break
    score, (x, y), res, M, ang = best
    other = res.copy()
    other[max(0, y - th // 2) : y + th // 2 + 1, max(0, x - tw // 2) : x + tw // 2 + 1] = -1.0
    if score < TPL_MIN or float(other.max()) > score - TPL_AMBIG:
        return None, score, None, None
    fx, fy = _peak(res, x, y)
    pt = np.array([fx + offset[0], fy + offset[1], 1.0])
    Minv = cv2.invertAffineTransform(M)  # 돌린 사진의 점 → 원래 사진의 점
    u, v = Minv @ pt
    # 무늬는 손가락을 빼고 잘랐으니 가장자리가 손가락에 조금 닿는 건 괜찮음 (12-14 실물: 앞 2cm 에서 점수 0.92 인데
    # '조금이라도 겹침' 으로 버려 기준 실패). 집는 점이 손가락 위거나 네모 35% 넘게 손가락이면 손가락에 맞춘 것으로 봄
    corners = [
        tuple(Minv @ np.array([cx, cy, 1.0]))
        for cx, cy in ((x, y), (x + tw, y), (x + tw, y + th), (x, y + th))
    ]
    if abs(ang) > TPL_ANGLES[-1] and any(not (0 <= cx < w and 0 <= cy < h) for cx, cy in corners):
        return None, score, None, None
    if _point_in_ignore(g.shape, (u, v)) or _box_hits_ignore(g.shape, corners, max_frac=0.35):
        return None, score, None, None
    return (float(u), float(v)), score, (x, y, tw, th), float(ang)


TURN_MAX_DEG = 60.0
# 65°도 비교해서 범위 밖 물체를 60°로 잘못 보고하는 경우를 줄인다.
TURN_ANGLES = tuple(a for k in (27.5, *range(30, 70, 5)) for a in (-k, k))
TURN_AGREE_DEG = 5.0
TURN_MIN_SCORE = 0.68  # 실물 40° 실패 프레임은 0.702. 노란 띠와 여러 사진의 일치도 함께 확인한다.

# 12-16 차에 보내는 각도 약속 (차 쪽 · GPT 상의): 차 위에서 내려다봐 물건이 반시계로 돌아갔으면 +, 시계면 -.
# match_template 는 사진을 +ang(OpenCV 반시계) 돌려 맞춤 → 사진 속 물건은 시계로 ang 돌아간 것 → 보낼 값 = -ang.
# 카메라가 좌우 반전이 없다는 가정의 추측 → 실물(위에서 보며 시계·반시계 15°·35° 돌려 measure)로 확정할 것.
# 틀리면 이 값만 +1 로 바꾸면 됨
ANGLE_SIGN = -1.0


def car_angle(ang):
    """무늬 찾기 각도(사진 기준 °) → 차에 보내는 각도 (차 위에서 보아 반시계 +), 소수 1자리"""
    return round(ANGLE_SIGN * float(ang), 1) + 0.0  # + 0.0: -0.0 을 0.0 으로


def report_of(eyes, off):
    """차에 보낼 잰 값 {"angle": °, "offset_cm": [앞, 왼]} — 잰 것만 넣음 (못 잰 값은 키를 뺌, 0° 는 잰 값).
    YOLO 상자 방식(곰인형)은 각도를 못 재므로 angle 을 넣지 않음. 큰 각도에서는 angle 만 보냄."""
    rep = {}
    if off is not None:
        rep["offset_cm"] = [round(float(off[0]), 1), round(float(off[1]), 1)]
        if getattr(eyes, "angle_known", False) and getattr(eyes, "angle", None) is not None:
            rep["angle"] = car_angle(eyes.angle)
    elif getattr(eyes, "turned", None):
        rep["angle"] = car_angle(eyes.turned)
    return rep


MARK_LEVELS = (
    (225, 40),
    (215, 35),
    (235, 45),
    (205, 30),
    (190, 60),
)  # (밝기 이상, 색 진하기 이하) 차례로 시도
#   12-16: 어두운 날 아래 테이프가 205 미만 → (190, 60) 추가 (노란 띠 쌍 고르기와 함께 써야 바닥 반사를 안 집음)
MARK_GAP_PX = (60, 260)  # 두 테이프 사이 (리모컨 폭 5cm ≈ 120px)
MARK_TOP_BLOBS = 10  # 큰 흰 덩어리 몇 개까지 짝지어 보나 (12-16: 진짜 테이프가 8번째)
BAND_HSV = (15, 40, 35, 140)  # 노란 띠: 색상 15~40 · 채도 35 이상 · 밝기 140 이상


def _on_band(frame, a, b):
    """두 테이프 사이(30~70% 구간) 색의 중앙값이 노란 띠인가 — 진짜 쌍은 노란 띠 양 가장자리에 붙어 있음.
    12-16 실물: 위 테이프 + 바닥 반사점이 쌍으로 잡혀 집는 점이 바닥 · 빨간 띠에 찍힘"""
    import cv2

    h, w = frame.shape[:2]
    pts = [
        (min(w - 1, int(a[0] + t * (b[0] - a[0]))), min(h - 1, int(a[1] + t * (b[1] - a[1]))))
        for t in np.linspace(0.3, 0.7, 9)
    ]
    px = cv2.cvtColor(np.array([[frame[y, x] for x, y in pts]], np.uint8), cv2.COLOR_BGR2HSV)[0]
    hue, sat, val = (float(np.median(px[:, k])) for k in range(3))
    return BAND_HSV[0] <= hue <= BAND_HSV[1] and sat >= BAND_HSV[2] and val >= BAND_HSV[3]


def find_grip_marks(frame, band_only=False):
    """흰 테이프 두 개 (집게 두 손가락이 닿는 리모컨 앞뒤 가장자리) → (가운데 점, [점1, 점2]) 또는 None.
    12-11: 사용자가 쥐는 자리 리모컨 양 가장자리에 흰 테이프를 붙임 (노란 띠 위).
    12-16: 사이가 노란 띠인 쌍을 먼저 고름. band_only 면 노란 띠 쌍만 (기준 기록 — 틀린 쌍으로 저장 안 하게, GPT)"""
    first = None
    for pair in _mark_pairs(frame):
        if _on_band(frame, *pair[1]):
            return pair
        first = first or pair
    return None if band_only else first


def _mark_pairs(frame):
    """흰 테이프 두 개 후보 쌍을 차례로 (가장 그럴듯한 것 먼저) → (가운데 점, [점1, 점2])"""
    import cv2

    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    h = frame.shape[0]
    ignore = _ignore_mask(frame.shape)  # 집게 손가락 (흰 TPU) 은 테이프 후보에서 뺌
    for vmin, smax in MARK_LEVELS:
        m = ((hsv[..., 2] >= vmin) & (hsv[..., 1] <= smax)).astype(np.uint8) * 255
        if ignore is not None:
            m[ignore > 0] = 0
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        n, _, st, cen = cv2.connectedComponentsWithStats(m)
        blobs = [
            (int(st[i, 4]), cen[i])
            for i in range(1, n)
            if 300 <= st[i, 4] <= 6000 and cen[i][1] < h * 0.75
        ]  # 아래쪽 = 집게 · 공
        blobs.sort(key=lambda b: -b[0])
        top = min(len(blobs), MARK_TOP_BLOBS)
        for i in range(top):
            for j in range(i + 1, top):
                a, b = blobs[i][1], blobs[j][1]
                gap = float(np.hypot(*(a - b)))
                if MARK_GAP_PX[0] <= gap <= MARK_GAP_PX[1] and max(
                    blobs[i][0], blobs[j][0]
                ) <= 3 * min(blobs[i][0], blobs[j][0]):
                    mid = (a + b) / 2
                    yield (
                        (float(mid[0]), float(mid[1])),
                        [tuple(map(float, a)), tuple(map(float, b))],
                    )


MARK_CONFIRM_PX = (
    40  # 무늬로 찾은 집는 점과 흰 테이프 두 개 가운데가 이만큼 안이어야 '리모컨' 으로 인정
)
#   12-15 실물: 충전기만 둔 바닥에서 무늬 찾기가 충전기를 리모컨으로 잡음 (앞 +13.5cm, 4cm 밖이라 안 집음).
#   진짜 리모컨 사진(12-11)은 두 점이 14~16px, 기준 사진은 0px. 충전기 · 바닥 반사는 둘이 같은 곳에 겹치기 어려움


# 12-16: 무늬 점수가 이 이상이면 흰 테이프 확인 없이 리모컨으로 인정. 흰 바닥 실측: 빈 바닥 최고 0.51, 진짜 리모컨 0.69~0.84
# (테이프 하나가 손가락에 가려 테이프 확인도 실패) → 0.8 에서 0.65 로 (GPT 상의, 시연엔 충전기 없음)
MARK_SKIP_SCORE = 0.65


def _marks_agree(frame, q):
    """같은 사진에서 흰 테이프 두 개 가운데가 무늬 점 q 근처에 있나 → (맞나, 가장 가까운 거리 px 또는 None).
    후보 쌍을 모두 봄 (흰 버튼 + 테이프처럼 엉뚱한 쌍이 먼저 잡혀도 진짜 쌍이 q 근처면 인정).
    12-16: 사이가 노란 띠인 쌍만 셈 (밝기 단계 · 후보 수를 늘린 만큼 바닥 반사 쌍은 거름)"""
    ds = [
        float(np.hypot(q[0] - m[0][0], q[1] - m[0][1]))
        for m in _mark_pairs(frame)
        if _on_band(frame, *m[1])
    ]
    if not ds:
        return False, None
    return min(ds) <= MARK_CONFIRM_PX, min(ds)


def _yellow_near_grip(frame, point):
    """반사나 가림으로 흰 테이프가 끊겨도 집는 점 주변의 노란 띠는 확인한다."""
    import cv2

    radius = 15
    x, y = map(round, point)
    h, w = frame.shape[:2]
    if not (radius <= x < w - radius and radius <= y < h - radius):
        return False
    patch = frame[y - radius : y + radius + 1, x - radius : x + radius + 1]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    hue_min, hue_max, sat_min, val_min = BAND_HSV
    mask = cv2.inRange(hsv, (hue_min, sat_min, val_min), (hue_max, 255, 255))
    return cv2.countNonZero(mask) > mask.size / 2


def _find_tpl(eyes, tpl, offset, need_marks=False, *, after=None, turn_only=False):
    """새 사진 3장에서 무늬 찾기 → 2장 이상 같은 자리면 중앙값 점, 아니면 None.
    큰 각도에서는 높은 무늬 점수, 집는 점 주변 노란 띠, 사진 사이 위치와 각도 일치를 모두 확인한다."""
    pts, angs, n, last = [], [], 0, object()
    mark_miss = 0
    angles = TPL_ANGLES + TURN_ANGLES if turn_only else TPL_ANGLES
    for _ in range(TPL_FRAMES * 10):
        frame, t = eyes.cam.latest()
        if (
            frame is not None
            and t is not None
            and t != last
            and (after is None or t > after)
            and time.time() - t <= config.DETECTION_MAX_AGE
        ):
            last, n = t, n + 1
            eyes.last_frame = frame
            q, score, box, ang = match_template(frame, tpl, offset, angles)
            # 12-16: 무늬가 아주 잘 맞으면(MARK_SKIP_SCORE 이상) 흰 테이프 확인 생략 — 흰 바닥 · 어두운 곳에선
            # 테이프(밝기 175~193)가 바닥과 붙어 안 보여 진짜 리모컨(점수 0.84)을 버렸음. 시연엔 충전기 없음 (사용자 결정)
            if q is not None:
                if turn_only:
                    if not (
                        TPL_ANGLES[-1] < abs(ang) <= TURN_MAX_DEG
                        and score >= TURN_MIN_SCORE
                        and _yellow_near_grip(frame, q)
                    ):
                        q = None
                elif need_marks and score < MARK_SKIP_SCORE and not _marks_agree(frame, q)[0]:
                    q, mark_miss = None, mark_miss + 1
            if q is not None:
                pts.append(q)
                angs.append(ang)
                eyes.tpl_box = box
            eyes.status = f"pattern {len(pts)}/{n} score {score:.2f}" + (
                f" no_tape {mark_miss}" if mark_miss else ""
            )
            if n >= TPL_FRAMES:
                break
        time.sleep(0.03)
    if len(pts) < TPL_NEED:
        return None
    arr = np.array(pts, float)
    med = np.median(arr, axis=0)
    spread = np.hypot(*(arr - med).T).max()
    if turn_only and (spread > TPL_SPREAD_PX / 2 or max(angs) - min(angs) > TURN_AGREE_DEG):
        return None
    if not turn_only and spread > TPL_SPREAD_PX and len(pts) < TPL_FRAMES:
        return None
    p = tuple(float(v) for v in med)
    eyes.mark_px = p
    eyes.angle = float(np.median(angs))  # 기준보다 돌아간 각도 (사진 기준 °)
    return p


def _save_photo(path, frame, p):
    """본 사진에 찾은 가운데(빨간 +)를 그려 저장 (실패해도 시험은 계속)"""
    try:
        import cv2

        from vision.imgio import save_image

        img = frame.copy()
        if p is not None:  # p 없으면 그림 없이 (못 찾은 사진)
            cv2.drawMarker(img, (int(p[0]), int(p[1])), (0, 0, 255), cv2.MARKER_CROSS, 30, 2)
        path.parent.mkdir(parents=True, exist_ok=True)
        save_image(path, img)
    except Exception as e:  # noqa: BLE001
        print(f"  (사진 저장 못 함: {e})")


# 12-14 저녁: 핀레이 집게 리모컨 기준이 'x+ 4픽셀' 로 실패. 실물 진단 = 어깨(2)·팔꿈치(3)가 부하로 3~4° 모자란 채 서는데
# arm_skills.SAG_DEG(5°) 가 '처짐 = 도착' 으로 받아 줌 → 재는 자리가 ±1cm 틀림 (앞 2cm 명령에 실제 1.1cm, 같은 가운데가 1.2cm 다름).
# GPT 상의: 기준 기록에서만 모자란 관절을 목표 쪽으로 조금씩 덧보내 맞추고, 그래도 안 맞으면 저장하지 않고 실패.
SETTLE_OK_DEG = 2.0  # 이 안이면 재는 자리에 왔다고 봄 (arm_skills.ARRIVE_DEG 와 같음. 1.5 는 모터 자체 오차로도 넘음, 12-14 실물)
SETTLE_TRIES = 6  # 덧보내기 최대 횟수 (12-14 19시: 4번으로 어깨 2.8° 남아 실패)
SETTLE_GAIN = 0.7  # 모자란 만큼의 70% 씩 (한 번에 다 더하면 넘칠 수 있음)
SETTLE_MAX_DEG = 10.0  # 관절마다 덧보내는 양의 합 상한 (6° 는 어깨 부하에 모자랄 수 있음. 재는 자세는 바닥 위 15cm)


def _joint_gaps(bot, goals):
    """{관절: 목표 - 지금 (틱)}. 못 읽은 관절이 있으면 TaughtGrabError"""
    pos = bot.positions()
    if any(pos.get(s) is None for s in goals):
        raise TaughtGrabError("관절 위치를 못 읽었어요 → 케이블을 확인하세요")
    return {s: goals[s] - pos[s] for s in goals}


def _settle(skills, goals, label, log=print, out=None):
    """처져 선 관절을 목표 쪽으로 덧보내 SETTLE_OK_DEG 안으로 맞춤. 돌려줌: 남은 가장 큰 차이(°).
    out (dict) 을 주면 맞춘 덧보냄 {관절: 틱} 을 담아 줌 (집을 때 쥐는 자세에도 같은 덧보냄을 쓰려고)
    더 나빠지거나 횟수를 다 써도 안 맞으면 TaughtGrabError (잘못된 자리에서 잰 기준을 저장하지 않게)"""
    deg = 1 / TICKS_PER_DEG
    extra = {s: 0.0 for s in goals}
    best = None
    for i in range(SETTLE_TRIES + 1):
        gaps = _joint_gaps(skills.bot, goals)
        worst_sid = max(gaps, key=lambda s: abs(gaps[s]))
        worst = abs(gaps[worst_sid]) * deg
        if worst <= SETTLE_OK_DEG:
            if i:
                log(f"    {label}: 덧보내기 {i}번 → 남은 차이 {worst:.1f}°")
            if out is not None:
                out.update({s: round(extra[s]) for s in goals})
            return worst
        if i:
            log(f"    {label}: 덧보내기 {i}번 → 관절 {worst_sid} {worst:.1f}° 남음")
        if i == SETTLE_TRIES or (
            best is not None and worst > best + 1.5
        ):  # 1.5° 넘게 나빠지면 그만 (모터 흔들림은 넘기)
            break
        best = worst if best is None else min(best, worst)
        cap = SETTLE_MAX_DEG / deg
        for s, g in gaps.items():
            if abs(g) * deg > SETTLE_OK_DEG / 2:
                extra[s] = float(np.clip(extra[s] + SETTLE_GAIN * g, -cap, cap))
        cmd = {s: goals[s] + round(extra[s]) for s in goals}
        skills._move_sync(cmd, f"{label} 맞추기", arm_skills.SLOW, allow_block=True)
        time.sleep(0.6)  # 작은 차이는 _move 가 바로 '도착' 으로 끝내므로 모터가 따라올 시간
    raise TaughtGrabError(
        f"{label}: 팔이 재는 자리에 정확히 못 가요 (관절 {worst_sid} {worst:.1f}° 모자람, "
        f"허용 {SETTLE_OK_DEG}°) → 기준을 저장하지 않아요. 이 화면을 Claude 에게 알려 주세요"
    )


def _go_measure(skills, obj, dx=0.0, dy=0.0, first=False, settle=False, log=print):
    """재는 자세로. first = 접힌 자세 등 멀리서 올 때 (나눠서 안전하게).
    settle = 기준 기록: 처져 선 관절을 덧보내 맞추고, 안 맞으면 실패 (_settle). 아니면 많이 모자랄 때 기록만"""
    # 12-11 16:47 기준: 같은 2cm 인데 앞 71px · 뒤 30px → 기어 헐거움으로 오는 방향마다 덜 감.
    # 기준(아래에서 올라옴)과 실제 잴 때(접힌 자세에서 옴)도 방향이 달라 1cm 쯤 틀릴 수 있음
    # → 어디를 재든 '가운데 2cm 위' 를 먼저 들렀다가 내려옴 (늘 같은 방향에서 도착)
    pre = measure_goals(obj, 0.0, 0.0, APPROACH_UP)
    goals = measure_goals(obj, dx, dy)
    if first:
        skills.move_safely(pre, "물건 재는 자세 위 (가르친 방향 그대로)", avoid_car=True)
    else:
        skills._move_sync(pre, "재는 자세 위", arm_skills.SLOW)
    skills._move_sync(goals, "물건 재는 자세", arm_skills.SLOW)
    if getattr(skills, "bot", None) is None:  # PC 시험의 가짜 팔 (관절 없음)
        pass
    elif settle:
        _settle(skills, goals, "재는 자세", log)
    else:  # 집을 때: 고치지 않고 얼마나 처졌는지만 남김 (다음 판단용)
        gaps = _joint_gaps(skills.bot, goals)
        worst = max(abs(g) for g in gaps.values()) / TICKS_PER_DEG
        if worst > SETTLE_OK_DEG:
            log(
                f"    재는 자세 남은 차이 {worst:.1f}° (관절별 { ({s: round(g / TICKS_PER_DEG, 1) for s, g in gaps.items()}) })"
            )
    time.sleep(0.5)  # 흔들림이 멎을 때까지


def _log_tip(skills, label, log=print):
    """12-15: 실제로 도착한 손끝 위치(모터 값으로 계산, cm)를 기록 — 0번(보여 주기)과 8번(집기)이 같은 자리에 섰는지
    로그로 비교하려고 (GPT: 명령 자세가 같아도 실제 도착은 다를 수 있으니 따로 확인). 기록만 하고 팔은 안 움직임"""
    bot = getattr(skills, "bot", None)
    if bot is None:  # PC 시험의 가짜 팔
        return None
    try:
        from arm_ik import arm_tip

        pos = bot.positions()
        raw = {s: pos.get(s) for s in taught_poses.ARM_IDS}
        if any(v is None for v in raw.values()):
            return None
        t = arm_tip(taught_poses.raw_to_deg(raw)) * 100
    except Exception as e:  # 기록용이라 실패해도 집기는 계속
        log(f"    ({label}: 손끝 위치를 못 읽음 — {e})")
        return None
    log(f"    {label} 실제 손끝: 앞 {t[0]:.1f} · 왼 {t[1]:+.1f} · 높이 {t[2]:.1f}cm")
    return t


def show_spot(skills, obj, confirm, log=print):
    """기준 기록 전에 '집는 자리' 를 보여 줌 (12-10 GPT 상의): 팔이 가르친 쥐는 자세로 내려가 집게를 벌린 채
    멈추면, 사람이 물건을 두 손가락 사이에 맞춰 놓고 손을 뺀 뒤 Enter → 팔이 위로 비킴.
    이렇게 하면 기준(픽셀)이 가르친 자세가 실제로 집는 자리에 묶임 (테이프에 놓으면 1cm 쯤 어긋나 실패함).
    confirm() 이 False 면 그만 (위로 비키고 TaughtGrabError). 사람 손이 있는 동안 팔은 움직이지 않음"""
    with _with_preset(obj) as preset:
        above, down = poses(obj, 0, 0, preset)
        skills.grip(arm_skills.DESCEND_OPEN)
        skills.move_safely(above, "집는 자리 위 (가르친 자세)", avoid_car=True)
        # 12-15: 8번(A안 집기)과 같은 속도로 내려감 → 두 번이 같은 자리에 서게 (예전엔 SLOW 150 vs 집기 80)
        if (
            skills._move_sync(
                down, "집는 자리 보여 주기", arm_skills.DESCEND_SPEED, allow_block=True
            )
            == "blocked"
        ):
            skills._move_sync(above, "위로 비킴", arm_skills.SLOW)
            raise TaughtGrabError(
                "물건 없이 내려가다 막혔어요 (바닥에 닿음) → 쥐는 자세를 다시 가르치세요"
            )
        time.sleep(0.2)  # 모터가 멈춘 뒤 읽기
        _log_tip(skills, "0번 보여 주기", log)  # 8번 '쥐는 자세' 손끝과 비교하는 기록 (12-15 GPT)
        ok = confirm()
        skills._move_sync(above, "위로 비킴", arm_skills.SLOW)
    if not ok:
        raise TaughtGrabError("그만뒀어요 (기준 저장 안 함)")
    log("  집는 자리 보여 주기 끝 → 위로 비킴")


def locate_mode(obj):
    """물건 위치를 무엇으로 재나 (data/grab_presets/<물건>.json 의 "locate"):
    "tape" (기본) = 흰 테이프 두 개 + 무늬 찾기 (리모컨 · 안경집)
    "yolo" = 내 물체 모델 상자 가운데, 5장 중 3장 투표 (12-14 곰인형: 테이프가 없고 흰 방울 · 모자 테두리를
             테이프로 착각해 기준이 틀어짐. 곰인형은 화면 안에 다 들어오고 모델 점수 0.9↑ → GPT 동의 A안)"""
    try:
        p = json.loads((PRESET_DIR / f"{obj}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "tape"
    return "yolo" if p.get("locate") == "yolo" else "tape"


REF_MARGIN_PX = 80  # 12-14 곰인형: 기준 기록 때 팔을 좌우 2cm 옮기면 화면이 약 56px 밀림 → 상자 끝이 화면 끝에서 이만큼은 떨어져야 안 잘림


def margin_rules(box, shape, need=REF_MARGIN_PX):
    """상자가 화면 끝에서 얼마나 떨어졌나 보고 잴 점 규칙: 양쪽 다 넉넉하면 "center",
    아니면 넉넉한 쪽 끝("x1"/"x2", "y1"/"y2"). 어느 쪽도 안 되면 None.
    (12-14 곰인형: 누우면 22cm 에서도 가로 360/480px → 가운데 규칙으론 좌우 2cm 옮길 때 끝이 잘림. GPT 동의)"""
    h, w = shape[:2]
    x1, y1, x2, y2 = box

    def one(lo_gap, hi_gap, a, b):
        if lo_gap >= need and hi_gap >= need:
            return "center"
        if hi_gap >= need and hi_gap >= lo_gap:
            return b  # 끝 쪽(오른쪽 · 아래)이 넉넉 → 그 끝을 잼
        if lo_gap >= need:
            return a
        return None

    u = one(x1, w - 1 - x2, "x1", "x2")
    v = one(y1, h - 1 - y2, "y1", "y2")
    return None if u is None or v is None else (u, v)


def _median_box(eyes, obj):
    """새 사진 5장 중 3장 이상에서 본 물건 상자의 중앙값 [x1, y1, x2, y2] (못 보면 None)"""
    boxes, last, frames = [], object(), 0
    for _ in range(VOTE_FRAMES * 3):
        hits = [d for d in eyes.look() if d["name"] == obj]
        fid = eyes.frame_id()
        if fid is not None and fid != last:
            last, frames = fid, frames + 1
            if hits:
                boxes.append(max(hits, key=lambda d: d.get("conf", 0))["box"])
            if frames >= VOTE_FRAMES:  # _find 와 같은 투표: 새 사진 5장 중 3장 (GPT 리뷰)
                break
        time.sleep(0.08)
    return (
        [float(x) for x in np.median(np.array(boxes, float), axis=0)]
        if len(boxes) >= VOTE_NEED
        else None
    )


def _record_ref_yolo(skills, eyes, obj, log):
    """locate=yolo 기준: 5자리 모두 _find (모델 상자 가운데). 무늬 · 가까이(B안) 기준은 안 만듦"""
    from vision.grip_align import solve_calibration

    pts, rules = {}, None
    for name, (dx, dy) in {
        "center": (0, 0),
        "x+": (REF_DELTA, 0),
        "x-": (-REF_DELTA, 0),
        "y+": (0, REF_DELTA),
        "y-": (0, -REF_DELTA),
    }.items():
        eyes.status, eyes.mark_px, eyes.tpl_box = f"REF {name}: moving", None, None
        _go_measure(skills, obj, dx, dy, first=(name == "center"), settle=True, log=log)
        if name == "center":  # 가운데에서 한 번: 상자 여유를 보고 잴 점(가운데 · 한쪽 끝) 정함
            box = _median_box(eyes, obj)
            if box is None:
                _save_fail(eyes, obj, name)
                raise TaughtGrabError(
                    f"가운데 자리에서 {obj} 를 5장 중 3장 넘게 못 찾았어요 → 카메라 화면을 보여 주세요"
                )
            rules = margin_rules(box, eyes.last_frame.shape)
            log(
                f"  상자 [{box[0]:.0f}, {box[1]:.0f}, {box[2]:.0f}, {box[3]:.0f}] → 잴 점: 가로 {rules[0] if rules else '-'} · "
                f"세로 {rules[1] if rules else '-'}"
            )
            if rules is None:
                _save_fail(eyes, obj, name)
                raise TaughtGrabError(
                    f"{obj} 가 화면에 너무 크게 보여 좌우 · 앞뒤 어느 쪽 끝도 {REF_MARGIN_PX}픽셀 여유가 없어요 "
                    "→ 집게 가운데에 다시 놓고 기록하세요"
                )
        p, _r, why = _find(eyes, obj, rules)
        if p is None:
            _save_fail(eyes, obj, name)
            what = (
                "화면 끝에 잘렸어요"
                if why == "cut"
                else "5장 중 3장 넘게 같은 자리에서 못 찾았어요"
            )
            raise TaughtGrabError(
                f"'{name}' 자리에서 {obj} 를 {what} (사진이 남았으면 {obj}_fail_{name}.jpg)"
            )
        eyes.status = f"REF {name}: OK ({p[0]:.0f},{p[1]:.0f})"
        pts[name] = p
        log(
            f"  {name}: 화면 ({p[0]:.0f}, {p[1]:.0f})  [모델 상자 {'가운데' if tuple(rules) == ('center', 'center') else '/'.join(rules)}]"
        )
        if name == "center" and eyes.last_frame is not None:
            _save_photo(ref_file(obj).with_suffix(".jpg"), eyes.last_frame, p)
    _go_measure(skills, obj)
    for a_, b_ in (("x+", "x-"), ("y+", "y-")):
        mid = (np.array(pts[a_]) + np.array(pts[b_])) / 2
        gap = float(np.hypot(*(mid - np.array(pts["center"]))))
        moved = min(
            float(np.hypot(*(np.array(pts[k]) - np.array(pts["center"])))) for k in (a_, b_)
        )
        log(
            f"  {a_}·{b_}: 가운데와 {gap:.0f} 픽셀 어긋남 (허용 {REF_SYM_PX}) · 덜 움직인 쪽 {moved:.0f} 픽셀 (최소 {REF_MIN_PX})"
        )
        if moved < REF_MIN_PX:
            raise TaughtGrabError(
                f"팔을 2cm 옮겼는데 '{a_}·{b_}' 중 한쪽이 화면에서 {moved:.0f} 픽셀밖에 안 움직였어요 → 화면을 보여 주세요"
            )
        if gap > REF_SYM_PX:
            raise TaughtGrabError(
                f"'{a_}·{b_}' 가 가운데와 {gap:.0f} 픽셀 어긋나요 (기준 {REF_SYM_PX}) — 물건이 움직였거나 "
                "모델 상자가 흔들렸어요. 주변 물건을 치우고 다시 기록하세요"
            )
    cal = solve_calibration(pts["center"], pts["x+"], pts["x-"], pts["y+"], pts["y-"], REF_DELTA)
    f = ref_file(obj)
    f.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "object": obj,
        "spot": SPOT,
        "gripper": taught_poses.current_gripper(),
        "measure_up": measure_up(obj),
        "measure_dy": MEASURE_DY,
        "measure_mode": MEASURE_MODE,
        "locate": "yolo",
        "rules": list(rules),
        "ref_px": cal["target_px"],
        "J": cal["J"],
        "points": pts,
        "made": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "camera_rotate": config.CAMERA_ROTATE,
    }
    f.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"  기준 저장: {f}  (모델 상자 방식 · 가까이 다시 보기(B안)는 안 씀)")
    return data


def _save_fail(eyes, obj, name):
    """기준 기록이 실패한 자리의 사진을 남김 (data/taught_ref/<집게>/<물건>_fail_<자리>.jpg)"""
    try:
        if eyes.last_frame is not None:
            _save_photo(
                ref_file(obj).with_name(f"{obj}_fail_{name}.jpg"),
                eyes.last_frame,
                eyes.mark_px or (0, 0),
            )
    except Exception:  # noqa: BLE001  사진은 진단용이라 실패해도 계속
        pass


def record_ref(skills, eyes, obj, log=print, confirm=None):
    """물건이 '가르친 자세가 실제로 집는 자리' 에 있는 상태에서: 가운데 사진 + 팔을 앞뒤 · 좌우 2cm 옮긴 사진 4장
    → 기준 픽셀 + 픽셀↔m 표를 저장. confirm 이 있으면 먼저 show_spot (사람이 집게 사이에 맞춰 놓음).
    돌려줌: 저장한 dict"""
    from vision.grip_align import solve_calibration

    if confirm is not None:
        show_spot(skills, obj, confirm, log)
        log("  이제 위에서 기준을 잽니다 (물건은 건드리지 마세요)")
    if locate_mode(obj) == "yolo":
        return _record_ref_yolo(skills, eyes, obj, log)
    pts, rules, tpl, offset = {}, None, None, None
    for name, (dx, dy) in {
        "center": (0, 0),
        "x+": (REF_DELTA, 0),
        "x-": (-REF_DELTA, 0),
        "y+": (0, REF_DELTA),
        "y-": (0, -REF_DELTA),
    }.items():
        eyes.status, eyes.mark_px, eyes.tpl_box = f"REF {name}: moving", None, None
        _go_measure(skills, obj, dx, dy, first=(name == "center"), settle=True, log=log)
        if name == "center":  # 흰 테이프 두 개 가운데 = 집는 점 → 그 둘레 무늬를 잘라 둠
            found = None
            for _ in range(10):  # 새 사진 몇 장 중 찾히는 것
                frame, _t = eyes.cam.latest()
                if frame is not None:
                    eyes.last_frame = frame
                    found = find_grip_marks(
                        frame, band_only=True
                    )  # 12-16: 노란 띠 쌍만 (바닥 반사 쌍으로 저장 금지)
                    if found:
                        break
                time.sleep(0.1)
            if found is None:
                if eyes.last_frame is not None:  # 무엇을 봤는지 Claude 가 확인하게
                    _save_photo(
                        ref_file(obj).with_name(f"{obj}.nomarks.jpg"), eyes.last_frame, None
                    )
                raise TaughtGrabError(
                    "노란 띠 양쪽 흰 테이프 두 개를 못 찾았어요 (어둡거나 가려짐) → 카메라 화면을 보여 주세요"
                )
            p0, marks = found
            log(
                f"  흰 테이프: {marks[0][0]:.0f},{marks[0][1]:.0f} · {marks[1][0]:.0f},{marks[1][1]:.0f} → 집는 점 {p0[0]:.0f},{p0[1]:.0f}"
            )
            rules = ("marks", "marks")
            tpl, offset = make_template(eyes.last_frame, p0)
        p = _find_tpl(eyes, tpl, offset)
        if p is None:
            raise TaughtGrabError(
                f"'{name}' 자리에서 무늬를 못 찾았어요 (물건이 움직였거나 화면 밖) → 카메라 화면을 보여 주세요"
            )
        eyes.status = f"REF {name}: OK ({p[0]:.0f},{p[1]:.0f})"
        pts[name] = p
        log(f"  {name}: 화면 ({p[0]:.0f}, {p[1]:.0f})")
        if name == "center" and eyes.last_frame is not None:  # 나중에 확인용 사진
            _save_photo(ref_file(obj).with_suffix(".jpg"), eyes.last_frame, p)
    _go_measure(skills, obj)  # 가운데로 돌아옴
    # 물건은 그대로고 팔만 ±2cm 움직였으니 '앞·뒤' 의 가운데 = '가운데' 여야 함. 많이 어긋나면 잘못 본 것
    # (12-10 19시: 옆 안경집 · 상자 흔들림으로 20~28 픽셀 어긋났는데 저장됨 → 집기 위치가 틀어짐)
    for a_, b_ in (("x+", "x-"), ("y+", "y-")):
        mid = (np.array(pts[a_]) + np.array(pts[b_])) / 2
        gap = float(np.hypot(*(mid - np.array(pts["center"]))))
        moved = min(
            float(np.hypot(*(np.array(pts[k]) - np.array(pts["center"])))) for k in (a_, b_)
        )
        log(
            f"  {a_}·{b_}: 가운데와 {gap:.0f} 픽셀 어긋남 (허용 {REF_SYM_PX}) · 덜 움직인 쪽 {moved:.0f} 픽셀 (최소 {REF_MIN_PX})"
        )
        if moved < REF_MIN_PX:
            raise TaughtGrabError(
                f"팔을 2cm 옮겼는데 '{a_}·{b_}' 중 한쪽이 화면에서 {moved:.0f} 픽셀밖에 안 움직였어요 → 화면을 보여 주세요"
            )
        if gap > REF_SYM_PX:
            raise TaughtGrabError(
                f"'{a_}·{b_}' 가 가운데와 {gap:.0f} 픽셀 어긋나요 (기준 {REF_SYM_PX}) — 물건이 움직였거나 "
                "옆 물건과 헷갈렸어요. 주변 물건을 치우고 다시 기록하세요"
            )
    cal = solve_calibration(pts["center"], pts["x+"], pts["x-"], pts["y+"], pts["y-"], REF_DELTA)
    import cv2

    f = ref_file(obj)
    f.parent.mkdir(parents=True, exist_ok=True)
    tpl_file = f.with_name(f"{obj}.pattern.png")
    tpl_file.write_bytes(
        cv2.imencode(".png", tpl)[1].tobytes()
    )  # 한글 폴더(기본집게)라 imwrite 대신
    data = {
        "object": obj,
        "spot": SPOT,
        "gripper": taught_poses.current_gripper(),
        "measure_up": measure_up(obj),
        "measure_dy": MEASURE_DY,
        "measure_mode": MEASURE_MODE,
        "rules": list(rules),
        "pattern": tpl_file.name,
        "pattern_offset": list(offset),
        "ref_px": cal["target_px"],
        "J": cal["J"],
        "points": pts,
        "made": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "camera_rotate": config.CAMERA_ROTATE,
    }
    log("  [B안] 가까이에서도 기준을 잽니다 (물건 그대로)")
    try:
        data["fine"] = record_fine(skills, eyes, obj, log)
        log(
            f"  [B안] 가까이 기준 OK: 높이 {data['fine']['up'] * 100:.0f}cm · 옆 {data['fine']['dy'] * 100:+.0f}cm"
        )
    except TaughtGrabError as e:
        log(f"  ⚠ [B안] 가까이 기준을 못 만들었어요 — B안은 못 쓰고 A안 · 멀리 재기만 돼요: {e}")
    f.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"  기준 저장: {f}")
    return data


def offset_cm(ref, p):
    """물건 픽셀 p 가 기준보다 앞 · 왼쪽으로 몇 cm 떨어졌나.
    J = '팔을 옮기면 물건 픽셀이 얼마나' → 물건이 d 만큼 옮겨진 것은 팔이 -d 옮겨진 것과 같음"""
    J = np.array(ref["J"], float)
    d = np.linalg.solve(J, np.array(ref["ref_px"], float) - np.array(p, float))
    return float(d[0] * 100), float(d[1] * 100)


def _go_measure_settled(skills, eyes, obj, first=True):
    """집을 때도 기준 기록과 똑같이: 재는 자세로 가서 처진 관절을 덧보내 2° 안으로 맞춤.
    (12-15 곰인형 확인 집기: 물건을 안 건드렸는데 어깨가 3.6° 처진 채 재서 '앞 +1.0cm' 로 잘못 잼 →
    1cm 옮겨 내려가 손가락이 물건 위에 얹힘. GPT 동의) 못 맞추면 False (eyes.sag = True, 집지 않음)
    first=False: 이미 '재는 자세 2cm 위'(들어 두기)에 있을 때 — 접었다 펴지 않고 바로 내려와 재기 (처짐 맞추기는 그대로)"""
    eyes.sag = False
    try:
        _go_measure(skills, obj, first=first, settle=True)
    except TaughtGrabError as e:
        print(f"  ✗ {e}")
        eyes.sag, eyes.status = True, "MEASURE: sag"
        return False
    return True


def measure(skills, eyes, obj, first=True, *, locate=None):
    """재는 자리로 가서 물건이 가르친 자리보다 (앞 cm, 왼 cm) 어디 있나. 못 보면 None.
    eyes.angle_known: 각도까지 잰 방식인가 (무늬 찾기 = True, YOLO 상자 = False)"""
    eyes.angle_known = False
    eyes.turned = None
    ref = json.loads(ref_file(obj).read_text(encoding="utf-8"))
    same_up = abs(float(ref.get("measure_up", MEASURE_UP)) - measure_up(obj)) < 1e-3
    same_dy = abs(float(ref.get("measure_dy", 0.0)) - MEASURE_DY) < 1e-3
    if not (same_up and same_dy and ref.get("rules") and ref.get("measure_mode") == MEASURE_MODE):
        raise TaughtGrabError("기준을 잰 자리(높이 · 옆)가 지금 설정과 달라요 → --ref 다시")
    if (locate if locate is not None else locate_mode(obj)) == "yolo":
        if ref.get("locate") != "yolo":
            raise TaughtGrabError("기준이 예전(흰 테이프) 방식이에요 → --ref 다시")
        eyes.ref_px, eyes.mark_px, eyes.tpl_box, eyes.status = (
            ref["ref_px"],
            None,
            None,
            "MEASURE: moving",
        )
        if not _go_measure_settled(skills, eyes, obj, first):
            return None
        p, _rules, why = _find(eyes, obj, tuple(ref["rules"]))
        eyes.angle = 0.0  # 상자 방식은 돌아간 각도를 못 잼 → 시연은 기준과 같은 방향으로 놓기
        if p is None:
            eyes.status = f"MEASURE: {why or 'not_seen'}"
            return None
        off = offset_cm(ref, p)
        eyes.status = f"MEASURE: fwd {off[0]:+.1f}cm left {off[1]:+.1f}cm"
        return off
    import cv2

    tpl_file = ref_file(obj).with_name(ref.get("pattern", "-"))
    tpl = (
        cv2.imdecode(np.frombuffer(tpl_file.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
        if tpl_file.is_file()
        else None
    )
    if tpl is None:
        raise TaughtGrabError("기준 무늬 사진이 없어요 → --ref 다시")
    eyes.ref_px, eyes.mark_px, eyes.tpl_box, eyes.status = (
        ref["ref_px"],
        None,
        None,
        "MEASURE: moving",
    )
    if not _go_measure_settled(skills, eyes, obj, first):
        return None
    wait_camera_ready = getattr(eyes, "wait_camera_ready", None)
    if wait_camera_ready is not None:
        wait_camera_ready()
    eyes.angle_known = True
    offset = tuple(ref["pattern_offset"])
    need_marks = ref.get("measure_mode") == "grip_marks"
    p = _find_tpl(eyes, tpl, offset, need_marks=need_marks, after=time.time())
    # 탐색 범위 끝에 걸린 값은 실제 각도가 범위 밖일 수 있다 (기준 사진을 35° 돌리면 25°로 잡힘).
    if obj == "remote" and need_marks and (p is None or abs(eyes.angle) == TPL_ANGLES[-1]):
        if _find_tpl(eyes, tpl, offset, after=time.time(), turn_only=True) is not None:
            eyes.turned = eyes.angle
            eyes.status = f"MEASURE: turned about {abs(eyes.turned)} deg [{eyes.status}]"
            return None
    if p is None:
        eyes.status = f"MEASURE: not_seen [{eyes.status}]"
        return None
    off = offset_cm(ref, p)
    eyes.status = f"MEASURE: fwd {off[0]:+.1f}cm left {off[1]:+.1f}cm"
    return off


def _with_preset(obj):
    """물건 설정(data/grab_presets/<물건>.json)을 잠깐 적용하고, 끝나면 원래 값으로 (다른 동작에 안 새게)"""
    from contextlib import contextmanager

    p = json.loads((PRESET_DIR / f"{obj}.json").read_text(encoding="utf-8"))

    @contextmanager
    def cm():
        old = {k: getattr(arm_skills, k) for k in _PRESET_KEYS}
        try:
            arm_skills.DESCEND_OPEN = float(p["descend_open"])
            arm_skills.GRIP_TORQUE = int(p["grip_torque"])
            arm_skills.GRASP_MAX = float(p["grasp_max"])
            arm_skills.REGRASP_DX = float(p["regrasp_dx_cm"]) / 100
            arm_skills.ABOVE = float(p["above_m"])
            arm_skills.DESCEND_SPEED = int(p.get("descend_speed", arm_skills.SLOW))
            yield p
        finally:
            for k, v in old.items():
                setattr(arm_skills, k, v)

    return cm()


def _settle_hook(skills, log):
    """pick_taught 가 위 자세에서 부르는 맞추기 → 덧보냄 {관절: 틱}. 못 맞추면 TaughtGrabError"""

    def hook(goals, label):
        if getattr(skills, "bot", None) is None:  # PC 시험의 가짜 팔
            return {}
        comp = {}
        _settle(skills, goals, label, log, out=comp)
        if any(comp.values()):
            log(
                f"    {label}: 쥐는 자세에도 같은 덧보냄 (관절별 °) "
                f"{ {s: round(v / TICKS_PER_DEG, 1) for s, v in comp.items() if v} }"
            )
        return comp

    return hook


def _pick(skills, above, down, log):
    """가르친 자세로 집기 + 위 자세에서 처짐 맞추기 (12-14). 못 맞추면 위로 비키고 False"""
    skills.settle_pose = _settle_hook(skills, log)
    try:
        return skills.pick_taught(above, down)
    except TaughtGrabError as e:
        log(f"  ✗ {e}")
        skills.fail_reason = "위 자세에서 처짐을 못 맞춤"
        skills._move_sync(above, "위로 비킴", arm_skills.SLOW, allow_block=True)
        return False
    finally:
        skills.settle_pose = None


def fixed_clear_cm(preset):
    """12-14 한쪽 핀레이: 쥔 채로 가르친 자세라 고정 손가락(흰 TPU, 차에서 먼 쪽 — 19:55 사용자 관찰로 확인)이 물건 가장자리에 여유 0 으로 내려와
    몇 mm 만 어긋나도 물건 위에 얹힘 (메뉴 7 빈손 2번). 집으러 내려갈 때만 위 · 쥐는 자세를 앞(+, 차에서 먼 쪽)으로 이만큼 옮겨 내려가고
    (화면 속 손가락 위치로 방향을 판단하면 틀림 — 카메라가 비스듬함. 눈으로 본 것 기준),
    닫으면 움직이는 손가락이 물건을 고정 손가락 쪽으로 밀어 쥠 (GPT 상의: 0.5 → 0.8 → 1.0cm 순서로 실물 확인).
    기준 기록 · 재는 자세 · 내려놓기에는 쓰지 않음"""
    return float(preset.get("fixed_clear_cm", 0) or 0)


def poses(obj, fwd_cm, left_cm, preset):
    """가르친 쥐는 자세를 (앞, 왼) cm 옮긴 (위 자세, 쥐는 자세). grab_session 과 같은 계산"""
    down = taught_poses.get(obj, SPOT, "down")
    lower = float(preset.get("taught_lower_cm", 0))
    if lower:
        down = taught_poses.auto_above(down, lift=-lower / 100)
    if fwd_cm or left_cm:
        down = taught_poses.shift_down(down, fwd_cm, left_cm)
    return taught_poses.auto_above(down), down


def grab_mode(obj, mode=None):
    """어떤 방식으로 집나: 인자 > data/grab_mode.txt (none/coarse/servo) > 가까이 기준이 있으면 servo, 없으면 coarse"""
    if mode is None:
        f = config.DATA_DIR / "grab_mode.txt"
        if f.is_file():
            mode = f.read_text(encoding="utf-8").strip() or None
    if mode is None:
        try:
            mode = (
                "servo"
                if "fine" in json.loads(ref_file(obj).read_text(encoding="utf-8"))
                else "coarse"
            )
        except (OSError, ValueError):
            mode = "coarse"
    if mode not in GRAB_MODES:
        raise TaughtGrabError(f"집기 방식 '{mode}' 는 없어요 ({', '.join(GRAB_MODES)})")
    if mode == "servo" and locate_mode(obj) == "yolo":
        mode = "coarse"  # B안은 흰 테이프 무늬로 가까이 다시 봄 → 모델 상자 물건은 멀리서 한 번만
    if mode == "servo":
        try:
            has_fine = "fine" in json.loads(ref_file(obj).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            has_fine = False
        if not has_fine:
            raise TaughtGrabError(
                "B안에 필요한 '가까이 기준' 이 없어요 → 1번(기준 기록)을 새 프로그램으로 다시 해 주세요"
            )
    return mode


def _log_joint_error(skills, goals, log):
    """진단 (12-11 B안 첫 실물: 고쳐도 안 움직이다 한 번에 2배 감): 목표와 실제 관절 차이(°)를 기록.
    팔은 목표 2° 안이면 '도착' 으로 봄 → 어깨 2° ≈ 손끝 0.9cm 라서 이 값이 크면 보정이 안 먹힘"""
    try:
        pos = skills.bot.positions()
        errs = {s: (pos[s] - g) / TICKS_PER_DEG for s, g in goals.items() if pos.get(s) is not None}
        log("    관절 남은 차이(°): " + " ".join(f"{s}:{e:+.1f}" for s, e in sorted(errs.items())))
    except Exception:  # noqa: BLE001  진단이라 실패해도 계속
        pass


def refine(skills, eyes, obj, fwd, left, log=print):
    """B안: 가까이 가서 다시 보고 (fwd, left) cm 를 고침. 최대 FINE_FIX_MAX 번 고치고, 남은 어긋남이 FINE_OK_CM 안이면
    (fwd, left, "") · 아니면 (fwd, left, 이유 "not_seen"·"servo"·"too_far")"""
    import cv2

    ref = json.loads(ref_file(obj).read_text(encoding="utf-8"))
    fine = ref["fine"]
    f = ref_file(obj).with_name(fine["pattern"])
    tpl = (
        cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
        if f.is_file()
        else None
    )
    if tpl is None:
        raise TaughtGrabError("가까이 기준 무늬가 없어요 → 1번 다시")
    eyes.ref_px = fine["ref_px"]
    for k in range(FINE_FIX_MAX + 1):
        _go_fine(skills, obj, fine, fwd / 100, left / 100)
        _log_joint_error(skills, fine_goals(obj, fwd / 100, left / 100, fine), log)
        p = _find_tpl(eyes, tpl, tuple(fine["pattern_offset"]))
        if p is None:
            log(f"  ✗ 가까이에서 흰 테이프 무늬를 못 찾음 ({k + 1}번째 보기)")
            return fwd, left, "not_seen"
        dfwd, dleft = offset_cm(fine, p)
        res = math.hypot(dfwd, dleft)
        log(
            f"  가까이 {k + 1}번째 보기: 남은 어긋남 앞 {dfwd:+.1f} · 왼 {dleft:+.1f}cm ({res:.1f}cm)"
        )
        eyes.status = f"FINE {k + 1}: off {res:.1f}cm"
        if res <= FINE_OK_CM:
            return fwd, left, ""
        if k == FINE_FIX_MAX:
            break
        fwd, left = fwd + dfwd, left + dleft
        if math.hypot(fwd, left) > LIMIT_CM:
            log(f"  ✗ 고치다 보니 {LIMIT_CM:g}cm 밖 → 안 내려감")
            return fwd, left, "too_far"
    log(f"  ✗ {FINE_FIX_MAX}번 고쳐도 {FINE_OK_CM:g}cm 안으로 안 들어옴 → 안 내려감 (GPT 기준)")
    return fwd, left, "servo"


def grab(skills, obj, eyes_factory=None, log=print, mode=None):
    """집기. mode: "none"(A안: 가르친 자세 그대로) · "coarse"(15cm 에서 한 번 재기) · "servo"(B안: + 가까이 다시 보고 고치기).
    돌려줌: (성공?, 이유, 기록 dict). 이유: "" · "not_seen" · "turned" · "too_far" · "servo" · "pose" · "empty"
    """
    started = time.monotonic()
    mode = grab_mode(obj, mode)
    info = {"object": obj, "offset_cm": None, "mode": mode}
    if mode == "none":
        log("  [A안] 보정 없이 가르친 자세 그대로 집기")
        with _with_preset(obj) as preset:
            clear = fixed_clear_cm(preset)
            if clear:
                log(f"  고정 손가락 여유: 앞으로 {clear:g}cm 옮겨 내려감")
            above, down = poses(obj, clear, 0, preset)
            # 12-15 (GPT 상의): A안은 0번이 보여 준 자리와 '같은 명령 · 같은 속도' 로 내려감.
            # 위 자세 처짐 덧보내기(_pick)는 쓰지 않음 — 덧보냄을 쥐는 자세에 더하면 0번보다 0.7cm 앞으로 가서
            # (fixed_clear 1cm 와 합쳐 1.7cm) 손가락이 리모컨 윗면에 앉았음. 실제 손끝은 기록해서 0번과 비교
            prev_hook = getattr(skills, "on_down", None)

            def _down_hook():
                if prev_hook:
                    prev_hook()
                _log_tip(skills, "8번 쥐는 자세", log)

            skills.settle_pose, skills.on_down = None, _down_hook
            try:
                ok = skills.pick_taught(above, down)
            finally:
                skills.on_down = prev_hook
        info["fail_reason"] = skills.fail_reason
        log(f"  [시간] {obj} 집기 {time.monotonic() - started:.2f}초")
        return ok, ("" if ok else "empty"), info
    if not available(obj):
        raise TaughtGrabError(f"{obj}: 가르친 자세 · 기준(--ref) · 설정 파일 중 없는 것이 있어요")
    locate = locate_mode(obj)
    eyes_context = (
        eyes_factory() if eyes_factory else WristEyes(log=log, camera_only=locate == "tape")
    )
    with eyes_context as eyes:
        ready = time.monotonic()
        off = measure(skills, eyes, obj, locate=locate)
        # 12-16 차 쪽: 실패해도 차가 맞춰 서도록 멀리서 잰 값을 답에 넣음 (B안이 고치다 실패해도 처음 잰 값 쌍)
        info["report"] = report_of(eyes, off)
        if off is not None and mode == "servo":
            fwd0, left0 = off
            ang = getattr(eyes, "angle", None) or 0.0
            if abs(ang) <= GRAB_TURN_MAX and math.hypot(fwd0, left0) <= LIMIT_CM:
                log(
                    f"  멀리서 잰 집는 점: 앞 {fwd0:+.1f} · 왼 {left0:+.1f}cm · 돌아감 {ang:+.1f}° → 가까이 가서 다시 봄"
                )
                fwd, left, why = refine(skills, eyes, obj, fwd0, left0, log)
                info["coarse_cm"] = [round(fwd0, 2), round(left0, 2)]
                if why:
                    info["offset_cm"] = [round(fwd, 2), round(left, 2)]
                    return False, why, info
                off = (fwd, left)
                eyes.angle = ang
    log(
        f"  [시간] {obj} 카메라 준비 {ready - started:.2f}초 · 위치 재기 및 정리 {time.monotonic() - ready:.2f}초"
    )
    if off is None and getattr(eyes, "sag", False):
        log(
            "  ✗ 팔이 재는 자리에 정확히 못 가서(처짐) 이번엔 집지 않음 → 이 화면을 Claude 에게 알려 주세요"
        )
        return False, "sag", info
    if off is None:
        turned = getattr(eyes, "turned", None)
        if turned:
            log(
                f"  ✗ {obj} 가 약 {abs(turned)}° 돌아가 있어요 ({GRAB_TURN_MAX:g}° 까지만 집음) → 기준 때처럼 놓아 주세요"
            )
            return False, "turned", info
        log(f"  ✗ 손목 카메라로 {obj} 를 못 봄 (화면 밖이거나 뒤집힘) → 이번엔 집지 않음")
        return False, "not_seen", info
    fwd, left = off
    info["offset_cm"] = [round(fwd, 2), round(left, 2)]
    ang = getattr(eyes, "angle", None) or 0.0
    info["angle"] = round(ang, 1)
    dist = math.hypot(fwd, left)
    log(
        f"  집는 점(흰 테이프 가운데): 가르친 자리보다 앞 {fwd:+.1f} · 왼 {left:+.1f}cm (거리 {dist:.1f}cm) · 돌아감 {ang:+.1f}°"
    )
    if abs(ang) > GRAB_TURN_MAX:
        log(
            f"  ✗ {abs(ang):.0f}° 돌아가 있어요 ({GRAB_TURN_MAX:g}° 까지만 집음) → 기준 때처럼 놓아 주세요"
        )
        return False, "turned", info
    if dist > LIMIT_CM:
        log(f"  ✗ {LIMIT_CM:g}cm 보다 멀어서 집지 않음 (차가 다시 서야 함)")
        return False, "too_far", info
    with _with_preset(obj) as preset:
        clear = fixed_clear_cm(preset)
        if clear:
            log(
                f"  고정 손가락 여유: 앞으로 {clear:g}cm 더 옮겨 내려감 (닫으면 물건이 고정 손가락 쪽으로 밀려 쥐어짐)"
            )
        info["fixed_clear_cm"] = clear
        try:
            above, down = poses(obj, fwd + clear, left, preset)
        except taught_poses.PoseError as e:
            log(f"  ✗ 옮긴 자세를 못 만듦: {e}")
            return False, "pose", info
        pick_started = time.monotonic()
        ok = _pick(skills, above, down, log)
    log(
        f"  [시간] {obj} 집기 {time.monotonic() - pick_started:.2f}초 · 전체 {time.monotonic() - started:.2f}초"
    )
    info["fail_reason"] = skills.fail_reason
    return ok, ("" if ok else "empty"), info


HOLD_UP = (
    APPROACH_UP  # 12-16 measure 뒤 들어 두는 높이 = 재는 자세 위 2cm (다음 재기도 여기서 내려옴)
)
HOLD_OK_DEG = 5.0  # 들어 두기 자세에 이 안으로 와야 done (차는 done 받으면 바로 움직임)


def _save_measure_shot(eyes, obj, tag, log):
    """measure 때 재는 자세에서 본 마지막 사진을 data/taught_grab_logs 에 남김 (최근 30장만). 실패해도 동작엔 영향 없음"""
    frame = getattr(eyes, "last_frame", None)
    if frame is None or not isinstance(frame, np.ndarray):
        return
    try:
        import cv2

        d = config.DATA_DIR / "taught_grab_logs"
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{time.strftime('%m%d_%H%M%S')}_measure_{obj}_{tag}_raw.jpg"
        f.write_bytes(cv2.imencode(".jpg", frame)[1].tobytes())
        for old in sorted(d.glob("*_measure_*_raw.jpg"))[:-30]:
            old.unlink()
    except Exception as e:  # 사진 저장 실패로 measure 가 깨지면 안 됨
        log(f"  (measure 사진 저장 실패: {e})")


def measure_only(skills, obj, eyes_factory=None, log=print, held=False):
    """12-16 차 쪽 measure 명령: 재기만 하고 집지 않음. 돌려줌 (잰 값 있나, 이유, 잰 값 dict).
    이유: "" · "not_seen" · "turned"(±25° 밖, 각도만) · "sag". 잰 뒤 팔은 접지 않고 재는 자세 2cm 위로 들어 둠
    (도착 확인 뒤 돌려줌 — 차가 바로 돌아도 리모컨 · 바닥에 안 닿게). held=True: 이미 들어 둔 자세 → 접었다 펴지 않고 바로 재기.
    못 들어 두면 TaughtGrabError (서비스가 failed 로 답함, 차는 멈춘 채)"""
    started = time.monotonic()
    if not available(obj):  # A안(grab_mode none)이어도 재기는 기준 파일로 함
        raise TaughtGrabError(f"{obj}: 가르친 자세 · 기준(--ref) · 설정 파일 중 없는 것이 있어요")
    locate = locate_mode(obj)
    eyes_context = (
        eyes_factory() if eyes_factory else WristEyes(log=log, camera_only=locate == "tape")
    )
    with eyes_context as eyes:
        ready = time.monotonic()
        off = measure(skills, eyes, obj, first=not held, locate=locate)
        rep = report_of(eyes, off)
    measured = time.monotonic()
    if off is None and getattr(eyes, "sag", False):
        why = "sag"
    elif off is None:
        why = "turned" if getattr(eyes, "turned", None) else "not_seen"
    else:
        why = ""
    parts = []
    if "offset_cm" in rep:
        parts.append(f"앞 {rep['offset_cm'][0]:+.1f} · 왼 {rep['offset_cm'][1]:+.1f}cm")
    if "angle" in rep:
        parts.append(f"돌아감 {rep['angle']:+.1f}° (차 위에서 반시계 +)")
    log(
        f"  재기만: {' · '.join(parts) if parts else '못 잼 (' + why + ')'}  [{getattr(eyes, 'status', '')}]"
    )
    _save_measure_shot(eyes, obj, why or "ok", log)  # 12-16 흰 바닥 점수 살피기용 (재는 자세 사진)
    lifting = time.monotonic()
    hold = measure_goals(
        obj, 0.0, 0.0, HOLD_UP
    )  # 재는 자세 가운데 위 2cm (_go_measure 가 들르는 자리와 같음)
    skills._move_sync(hold, "들어 두기 (재는 자세 위 2cm)", arm_skills.SLOW)
    if getattr(skills, "bot", None) is not None:  # PC 가짜 팔은 관절이 없음
        time.sleep(0.3)
        gaps = _joint_gaps(skills.bot, hold)
        worst = max(abs(g) for g in gaps.values()) / TICKS_PER_DEG
        if worst > HOLD_OK_DEG:
            raise HoldNotReached(
                f"들어 두기 자세에 못 감 (남은 차이 {worst:.1f}°) → 차는 움직이지 마세요"
            )
    log(
        f"  [시간] {obj} 카메라 준비 {ready - started:.2f}초 · 위치 재기 및 정리 {measured - ready:.2f}초"
        f" · 기록 저장 {lifting - measured:.2f}초 · 들어 두기 {time.monotonic() - lifting:.2f}초"
    )
    return bool(off is not None), why, rep
