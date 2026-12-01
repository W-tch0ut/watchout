"""가상 세계 — 실물 없이 '찾아서 사람에게 건네기' 전체 흐름을 시험한다.

차가 움직이면 물체 · 사람의 '차 기준 위치' 가 바뀌고, 카메라 시야(앞쪽 ±30°, 3m) 안에 있는 것만 보인다.
진짜 인식기 대신 detections() 가 같은 모양의 결과를 돌려준다 (sim_xy = 정답 위치).
"""

import math
import random

GRIP_CALIB = {
    "target_px": [240.0, 300.0],  # 가상 손목 카메라의 보정값 (카메라가 누워 있는 것처럼:
    "J": [[0.0, -2500.0], [-2500.0, 0.0]],  #  팔이 앞으로 가면 물체는 화면 위로, 왼쪽이면 왼쪽으로)
    "delta": 0.02,
}
GRIP_FRAME = (480, 640)  # 가상 손목 카메라 화면 (돌린 뒤 가로 × 세로)


class SimWorld:
    def __init__(
        self, obj=("cup", 1.2, 0.6), person=(-0.5, -1.5), seed=1, log=print, locate_bias=(0.0, 0.0)
    ):
        self.locate_bias = (
            locate_bias  # 깊이 카메라 위치 오차 흉내 (m): 손목 카메라가 고치는지 시험
        )
        # 방 기준 좌표 (m). 차는 (0, 0) 에서 앞(+x)을 보고 출발
        self.car = [0.0, 0.0, 0.0]  # x, y, 방향(rad)
        self.obj = {"name": obj[0], "x": obj[1], "y": obj[2], "held": False}
        self.person = {"x": person[0], "y": person[1]}
        self.rng = random.Random(seed)
        self.log = log
        self.pull_after = None  # 사람이 언제 당길지

    # ── 차 움직임 ───────────────────────────────────────────────────────
    def move_car(self, dx, dy, dth):
        x, y, th = self.car
        self.car = [
            x + dx * math.cos(th) - dy * math.sin(th),
            y + dx * math.sin(th) + dy * math.cos(th),
            th + dth,
        ]

    def _to_car(self, wx, wy):
        x, y, th = self.car
        dx, dy = wx - x, wy - y
        return (dx * math.cos(-th) - dy * math.sin(-th), dx * math.sin(-th) + dy * math.cos(-th))

    # ── 카메라 흉내 ─────────────────────────────────────────────────────
    def detections(self):
        out = []
        items = [("person", self.person["x"], self.person["y"])]
        if not self.obj["held"]:
            items.append((self.obj["name"], self.obj["x"], self.obj["y"]))
        for name, wx, wy in items:
            cx, cy = self._to_car(wx, wy)
            dist, ang = math.hypot(cx, cy), math.atan2(cy, cx)
            if cx > 0.05 and abs(ang) < math.radians(30) and dist < 3.0:
                noise = self.rng.gauss(0, 0.01)  # 1cm 정도 흔들림
                bx, by = self.locate_bias if name != "person" else (0.0, 0.0)
                out.append(
                    {
                        "name": name,
                        "conf": 0.9,
                        "sim_xy": (cx + noise + bx, cy + noise + by),
                        "box": (0, 0, 1, 1),
                        "center": (0.5, 0.5),
                        "area": 0.05,
                    }
                )
        return out

    def grip_detections(self, bot):
        """가상 손목 카메라: 지금 손끝 위치에서 물체가 화면 어디에 보이나 (GRIP_CALIB 규칙대로)"""
        import config
        from arm_ik import arm_tip, current_urdf_deg

        if self.obj["held"]:
            return []
        tx, ty, _ = arm_tip(current_urdf_deg(bot))  # 손끝 위치 (팔이 도는 중심 기준)
        cx, cy = self._to_car(self.obj["x"], self.obj["y"])
        ox, oy = cx - config.ARM_OFFSET_X - tx, cy - ty  # 손끝에서 물체까지 (m)
        phi = math.atan2(ty, tx)  # 베이스가 돌아간 만큼 카메라도 돌아감
        lx = math.cos(phi) * ox + math.sin(phi) * oy
        ly = -math.sin(phi) * ox + math.cos(phi) * oy
        (j11, j12), (j21, j22) = GRIP_CALIB["J"]
        u = (
            GRIP_CALIB["target_px"][0] - (j11 * lx + j12 * ly) + self.rng.gauss(0, 2)
        )  # 2픽셀 흔들림
        v = GRIP_CALIB["target_px"][1] - (j21 * lx + j22 * ly) + self.rng.gauss(0, 2)
        if not (0 <= u < GRIP_FRAME[0] and 0 <= v < GRIP_FRAME[1]):
            return []  # 화면 밖
        return [
            {
                "name": self.obj["name"],
                "conf": 0.9,
                "box": (u - 30, v - 30, u + 30, v + 30),
                "center": (u / GRIP_FRAME[0], v / GRIP_FRAME[1]),
                "area": 0.01,
            }
        ]

    # ── 팔 흉내 (ArmSkills 의 sim) ──────────────────────────────────────
    def grasp(self, arm_xyz):
        """팔이 집으려는 위치가 실제 물체와 3cm 안이면 잡힘"""
        import config

        cx, cy = self._to_car(self.obj["x"], self.obj["y"])
        ax, ay = cx - config.ARM_OFFSET_X, cy
        ok = math.hypot(arm_xyz[0] - ax, arm_xyz[1] - ay) < 0.03
        if ok:
            self.obj["held"] = True
        self.log(
            f"    [가상] 물체까지 오차 {math.hypot(arm_xyz[0] - ax, arm_xyz[1] - ay) * 100:.1f}cm → {'잡힘' if ok else '빗나감'}"
        )
        return ok

    def pulled(self):
        """건네기 자세가 된 뒤 1초쯤 지나면 사람이 당김"""
        import time

        if self.pull_after is None:
            self.pull_after = time.time() + 1.0
        return time.time() > self.pull_after

    def person_dist(self):
        cx, cy = self._to_car(self.person["x"], self.person["y"])
        return math.hypot(cx, cy)
