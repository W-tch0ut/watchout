"""임무: 물체를 찾아 집어서, 사람을 찾아가 건네기 (상태 기계 = 한 번에 한 단계만 하는 순서표)

  시작 → 물체 찾기 → 물체로 다가가기 → 집기 → 들기 → 사람 찾기 → 사람에게 다가가기 → 건네기 → 접기 → 끝

AI(인식)는 '눈', 무엇을 할지는 이 순서표가 정한다 (AI 가 마음대로 팔을 움직이지 않게).
안전 규칙 (모든 단계):
  ① 차가 '멈췄다' 고 확인되기 전에는 팔이 움직이지 않는다
  ② 팔을 뻗은 채로 차를 움직이지 않는다 (움직이기 전에 접기 / 들기 자세)
  ③ 사람이 가까우면 팔이 멈춘다 (집기: PERSON_SAFE_DIST, 건네기: HANDOVER_MIN_DIST)
  ④ 인식 결과가 끊기면(카메라 · AI 멈춤) 팔이 멈춘다
"""

import math
import time

import config
from arm_ik import check_reach
from car_link import MAX_V, MAX_W

SEARCH_TURN = 0.5  # 찾을 때 한 번에 도는 양 (rad ≈ 29°)
MAX_STEPS = 80  # 무한히 헤매지 않게 (단계 총 횟수 상한)
STOP_WAIT_S = 5.0  # 집기 전 '차가 멈췄다' 확인을 최대 이만큼 기다림


class FetchMission:
    def __init__(self, skills, car, perceive, locator, targets=None, log=print, on_state=None):
        self.on_state = on_state  # 단계가 바뀔 때마다 불림 (새 단계 이름) → 폰에 진행 상황 알리기
        self.skills = skills  # ArmSkills (팔)
        self.car = car  # CarLink (차)
        self.perceive = perceive  # () → (인식 목록, 최신인가)
        self.loc = locator  # Locator (화면 → 위치)
        self.targets = targets or config.TARGET_CLASSES
        self.log = log
        self.mode = "pick"  # 사람 거리 규칙을 고르는 데 씀 (pick / handover)
        self.state = "시작"
        self.tries = {}
        skills.is_unsafe = self.arm_unsafe  # 팔은 이 규칙으로만 움직인다

    # ── 안전 판단 ────────────────────────────────────────────────────────
    def arm_unsafe(self):
        if not self.car.is_stopped():
            return True  # ①
        found, fresh = self.perceive()
        if not fresh:
            return True  # ④
        limit = config.HANDOVER_MIN_DIST if self.mode == "handover" else config.PERSON_SAFE_DIST
        for d in found:
            if d["name"] == "person":
                p = self.loc.car_xy(d)
                if p is not None and math.hypot(*p) < limit:
                    return True  # ③
        return False

    # ── 도우미 ───────────────────────────────────────────────────────────
    def _nearest(self, names):
        found, fresh = self.perceive()
        best = None
        for d in found:
            if d["name"] in names:
                p = self.loc.car_xy(d)
                if p is not None and (best is None or math.hypot(*p) < math.hypot(*best[1])):
                    best = (d, p)
        return best

    def _drive_to(self, dx, dy):
        """차 기준 (dx, dy) 만큼 옮기기 (메카넘: 옆으로도). 한 번에 최대 15cm"""
        n = math.hypot(dx, dy)
        if n > 0.15:
            dx, dy = dx * 0.15 / n, dy * 0.15 / n
        t = max(0.4, max(abs(dx), abs(dy)) / MAX_V)
        self.car.drive(dx / t, dy / t, 0.0, t)

    def _turn(self, angle):
        a = max(-SEARCH_TURN, min(SEARCH_TURN, angle))
        self.car.drive(0.0, 0.0, a / (abs(a) / MAX_W if a else 1), abs(a) / MAX_W if a else 0.1)

    def _try(self, key, limit):
        self.tries[key] = self.tries.get(key, 0) + 1
        return self.tries[key] <= limit

    # ── 단계들 ───────────────────────────────────────────────────────────
    def s_시작(self):
        self.skills.fold()
        return "물체 찾기"

    def s_물체_찾기(self):
        if self._nearest(self.targets):
            return "물체로 다가가기"
        if not self._try("물체 찾기", 13):  # 한 바퀴 돌아도 없음
            return "실패: 물체가 안 보임"
        self._turn(SEARCH_TURN)
        return "물체 찾기"

    def s_물체로_다가가기(self):
        hit = self._nearest(self.targets)
        if not hit:
            return "물체 찾기"
        (x, y) = hit[1]
        ax = x - config.ARM_OFFSET_X  # 팔 받침 기준 앞쪽 거리
        err_x, err_y = ax - config.PICK_DIST, y
        if abs(err_x) < 0.03 and abs(err_y) < 0.02:  # 팔이 닿는 자리에 들어옴
            self.car.stop()
            return "집기"
        if math.hypot(x, y) > 0.6 and abs(math.atan2(y, x)) > math.radians(15):
            self._turn(math.atan2(y, x))  # 멀면 먼저 몸을 돌려 정면으로
        else:
            self._drive_to(err_x, err_y)  # 가까우면 앞뒤 · 옆으로 미세 조정
        return "물체로 다가가기"

    def s_집기(self):
        self.car.stop()
        t0 = time.time()
        while not self.car.is_stopped():  # ① 멈춤 확인을 받을 때까지
            if time.time() - t0 > STOP_WAIT_S:  # 무한히 기다리지 않음 (IMU 가 안 조용하면)
                self.log(
                    f"  ⚠ {STOP_WAIT_S:.0f}초 안에 차가 멈췄다는 확인이 없음 → 다시 다가가기부터"
                )
                return "물체로 다가가기"
            time.sleep(0.05)
        xs = []
        for _ in range(5):  # 몇 번 보고 평균 (흔들림 줄이기)
            hit = self._nearest(self.targets)
            if hit:
                xs.append(self.loc.arm_xyz(hit[0]))
            time.sleep(0.05)
        if not xs:
            return "물체 찾기"
        xyz = tuple(sum(v[i] for v in xs) / len(xs) for i in range(3))
        ok, why = check_reach(xyz)
        self.log(
            f"  물체 위치(팔 기준): {xyz[0] * 100:.1f}, {xyz[1] * 100:.1f}, {xyz[2] * 100:.1f} cm  ({why})"
        )
        self.mode = "pick"
        if ok and self.skills.pick_at(xyz, names=self.targets):  # 손목 카메라로 마지막 위치 맞춤
            return "들기"
        if not self._try("집기", 2):
            return "실패: 집기 3번 실패"
        self.skills.fold()  # ② 다시 다가가기 전에 접기
        return "물체로 다가가기"

    def s_들기(self):
        self.skills.carry()  # ② 들고 이동하는 자세
        return "사람 찾기"

    def s_사람_찾기(self):
        if self._nearest(["person"]):
            return "사람에게 다가가기"
        if not self._try("사람 찾기", 13):
            return "실패: 사람이 안 보임 (물건은 들고 있음)"
        self._turn(SEARCH_TURN)
        return "사람 찾기"

    def s_사람에게_다가가기(self):
        hit = self._nearest(["person"])
        if not hit:
            return "사람 찾기"
        x, y = hit[1]
        dist, bear = math.hypot(x, y), math.atan2(y, x)
        if abs(bear) > math.radians(8):
            self._turn(bear)  # 사람을 정면에
            return "사람에게 다가가기"
        gap = dist - config.HANDOVER_DIST
        if gap > 0.05:
            self._drive_to(min(gap, 0.15), 0.0)  # 앞으로 (사람 쪽으로는 천천히, 조금씩)
            return "사람에게 다가가기"
        self.car.stop()
        return "건네기"

    def s_건네기(self):
        self.mode = "handover"
        try:
            ok = self.skills.handover()
        finally:
            self.mode = "pick"
        if ok:
            return "물러나기"
        if self._try("건네기", 2):
            return "사람 찾기"  # 다시 사람을 찾아 한 번 더
        return "실패: 아무도 안 받음 (물건은 들고 있음)"

    def s_물러나기(self):
        """건넨 뒤: 팔은 carry(몸 쪽) 자세 그대로, 차가 뒤로 물러나 사람과 거리를 둔 뒤 접는다"""
        hit = self._nearest(["person"])
        dist = math.hypot(*hit[1]) if hit else 99
        if dist >= config.PERSON_SAFE_DIST + 0.05 or not self._try("물러나기", 8):
            return "접기"
        self._drive_to(-0.15, 0.0)  # 뒤로 15cm
        return "물러나기"

    def s_접기(self):
        self.skills.fold()
        return "끝"

    # ── 실행 ─────────────────────────────────────────────────────────────
    def run(self, max_seconds=None, should_stop=lambda: False):
        """끝까지 실행 → 마지막 단계 이름 ("끝" / "실패: ..." / "중단")
        max_seconds: 전체 시간 제한 / should_stop: True 가 되면 다음 단계로 넘어가지 않고 그만 (폰의 stop)"""
        steps, t0 = 0, time.time()
        if self.on_state:
            self.on_state(self.state)
        while not (self.state in ("끝", "중단") or self.state.startswith("실패")):
            steps += 1
            if should_stop():
                self.state = "중단"
                break
            if steps > MAX_STEPS:
                self.state = "실패: 너무 오래 걸림"
                break
            if max_seconds and time.time() - t0 > max_seconds:
                self.state = f"실패: 시간 초과 ({max_seconds:.0f}초)"
                break
            handler = getattr(self, "s_" + self.state.replace(" ", "_"))
            nxt = handler()
            if nxt != self.state:
                self.log(f"[{self.state}] → [{nxt}]")
                if self.on_state:
                    self.on_state(nxt)
            self.state = nxt
        self.car.stop()
        return self.state
