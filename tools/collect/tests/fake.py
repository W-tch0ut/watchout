"""테스트용 가짜 워치 기록 (실제 센서 값 아님). 100Hz, 가속도 m/s², 자이로 rad/s."""

from __future__ import annotations

import numpy as np

T0 = 1_796_000_000_000  # 가짜 시작 시각 (epoch ms)
G = 9.81


class Rec:
    def __init__(self, seconds: float, hz: int = 100, seed: int = 0, t0: int = T0):
        rng = np.random.default_rng(seed)
        self.hz, self.t0 = hz, t0
        n = int(seconds * hz)
        self.t = t0 + (np.arange(n) * 1000 // hz)
        self.acc = np.tile([0.0, 0.0, G], (n, 1)) + rng.normal(0, 0.05, (n, 3))
        self.gyr = rng.normal(0, 0.02, (n, 3))
        self.marks: list[tuple[int, str]] = []
        self.rng = rng

    def i(self, s: float) -> int:
        return int(round(s * self.hz))

    def ms(self, s: float) -> int:
        return self.t0 + int(round(s * 1000))

    def fall(self, at: float, g: float = 3.1, turn_deg: float = 70.0, lie_s: float = 8.0):
        """떨어지고(0.3초) 쿵, 손목이 turn_deg 돌아간 채 가만히 lie_s초"""
        i = self.i(at)
        self.acc[i - 30 : i] = [0, 0, 0.3 * G]
        self.gyr[i - 30 : i + 20, 0] += 3.0
        self.acc[i : i + 3] = [0, 0, g * G]
        r = np.radians(turn_deg)
        e = min(i + self.i(lie_s), len(self.acc))
        self.acc[i + 3 : e] = np.array([0, np.sin(r), np.cos(r)]) * G + self.rng.normal(
            0, 0.03, (e - i - 3, 3)
        )
        self.gyr[i + 20 : e] = self.rng.normal(0, 0.02, (e - i - 20, 3))

    def hit(self, at: float, g: float = 2.2, move_s: float = 3.0):
        """툭 치고 손목 방향 그대로 계속 움직임 (일상)"""
        i = self.i(at)
        self.acc[i : i + 2, 2] = g * G
        e = min(i + self.i(move_s), len(self.acc))
        k = np.arange(e - i - 2)
        self.gyr[i + 2 : e, 1] = 2.0 * np.sin(k / 8)
        self.acc[i + 2 : e, 0] += 2.0 * np.sin(k / 5)

    def swing(self, at: float, dur: float = 1.5, amp: float = 4.0):
        """충격 없이 팔만 크게 휘두름"""
        i, n = self.i(at), self.i(dur)
        self.gyr[i : i + n, 2] = amp * np.sin(np.linspace(0, np.pi, n))

    def wave(self, at: float, dur: float = 1.0, amp: float = 3.0):
        """제스처처럼 짧게 움직임 (자이로 반 사인)"""
        self.swing(at, dur, amp)

    def mark(self, at: float, text: str):
        self.marks.append((self.ms(at), text))

    def lines(self, kind: str = "daily", hand: str = "LEFT") -> list[str]:
        out = [
            f"# watchout session v1,hand={hand},imu_period_us=10000,kind={kind}",
            "epoch_ms,sensor,values...",
        ]
        rows: list[tuple[int, int, str]] = []
        for k, t in enumerate(self.t):
            a, w = self.acc[k], self.gyr[k]
            rows.append((int(t), 0, f"{t},acc,{a[0]:.4f},{a[1]:.4f},{a[2]:.4f}"))
            rows.append((int(t), 1, f"{t},gyr,{w[0]:.4f},{w[1]:.4f},{w[2]:.4f}"))
            if k % 50 == 0:
                rows.append((int(t), 2, f"{t},ppg,123456.0,654321.0"))
        for t, text in self.marks:
            rows.append((t, 3, f"{t},mark,{text}"))
        rows.sort(key=lambda r: (r[0], r[1]))
        return out + [r[2] for r in rows]

    def write(self, path, kind: str = "daily") -> None:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(self.lines(kind)) + "\n")
