"""워치 수집 기록 파일(collect__<종류>__<시각>.csv) 읽기.

    # watchout session v1,hand=LEFT,imu_period_us=10000,kind=daily
    epoch_ms,sensor,values...
    1795742707790,acc,0.12,0.3,9.81
    1795742707791,gyr,0.01,-0.02,0.003
    1795742712000,mark,앞으로 넘어짐

- acc는 m/s², gyr는 rad/s, 약 100Hz. ppg 줄은 쓰지 않는다.
- mark 줄은 "이름표를 붙인 순간"이다(PC에서 보낸 표시, 워치 화면 버튼의 fall_demo 등).
- 가속도·자이로는 tools/fall_model/train_export.session_grid 와 같은 방법으로 50Hz 칸에 맞춘다
  (가속도는 g로 바꾼다). 축은 원본 그대로(착용 손 보정 없음): 여기서는 크기와 방향 바뀜만 본다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

FS = 50  # 칸 / 초 (train_export.FS 와 같다)
STEP_MS = 1000 / FS
GRAVITY = 9.81
INFO_PREFIX = "# watchout session v1"


@dataclass
class Mark:
    t_ms: int
    text: str


@dataclass
class Session:
    acc: np.ndarray  # [N,3] g
    gyr: np.ndarray  # [N,3] rad/s
    t0: float  # 첫 칸 시각 (epoch ms)
    info: dict[str, str] = field(default_factory=dict)
    marks: list[Mark] = field(default_factory=list)

    @property
    def kind(self) -> str:
        return self.info.get("kind", "")

    @property
    def hand(self) -> str:
        return self.info.get("hand", "")

    def __len__(self) -> int:
        return len(self.acc)

    def time_of(self, i: int | float) -> float:
        """칸 번호 → epoch ms"""
        return self.t0 + float(i) * STEP_MS

    def index_of(self, t_ms: float) -> int:
        """epoch ms → 가장 가까운 칸 번호 (범위 밖이면 끝으로 붙임)"""
        if len(self) == 0:
            return 0
        i = int(round((t_ms - self.t0) / STEP_MS))
        return min(max(i, 0), len(self) - 1)

    @property
    def end_ms(self) -> float:
        return self.time_of(max(len(self) - 1, 0))


def parse_info(line: str) -> dict[str, str]:
    """`# watchout session v1,hand=LEFT,kind=daily` → {"hand": "LEFT", "kind": "daily"}"""
    out: dict[str, str] = {}
    for part in line.lstrip("﻿#").split(",")[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def parse_lines(lines) -> Session:
    """줄들 → Session. 깨진 줄은 건너뛴다(기록이 갑자기 끝나 마지막 줄이 잘릴 수 있다)."""
    info: dict[str, str] = {}
    acc: list[list[float]] = []
    gyr: list[list[float]] = []
    marks: list[Mark] = []
    for raw in lines:
        line = raw.lstrip("﻿").rstrip("\r\n")
        if not line:
            continue
        if line.startswith("#"):
            if line.startswith(INFO_PREFIX):
                info.update(parse_info(line))
            continue
        p = line.split(",")
        if len(p) < 3 or not p[0].strip().lstrip("-").isdigit():
            continue  # 헤더(epoch_ms,...)나 깨진 줄
        t = int(p[0])
        sensor = p[1].strip()
        if sensor == "mark":
            marks.append(Mark(t, ",".join(p[2:]).strip()))
        elif sensor in ("acc", "gyr") and len(p) >= 5:
            try:
                row = [float(t)] + [float(v) for v in p[2:5]]
            except ValueError:
                continue
            (acc if sensor == "acc" else gyr).append(row)
    marks.sort(key=lambda m: m.t_ms)
    A, G, t0 = _grid(acc, gyr)
    return Session(A, G, t0, info, marks)


def read_session(path: str | Path) -> Session:
    with open(path, encoding="utf-8", errors="replace") as f:
        return parse_lines(f)


def _grid(acc: list[list[float]], gyr: list[list[float]]):
    """train_export.session_grid 와 같은 방법. 자이로가 없으면 0으로 채운다."""
    if len(acc) < 2:
        return np.zeros((0, 3)), np.zeros((0, 3)), float(acc[0][0]) if acc else 0.0
    acc_a = np.array(sorted(acc, key=lambda r: r[0]))
    grid = np.arange(acc_a[0, 0], acc_a[-1, 0], STEP_MS)
    A = np.column_stack([np.interp(grid, acc_a[:, 0], acc_a[:, k]) for k in (1, 2, 3)]) / GRAVITY
    if len(gyr) >= 2:
        gyr_a = np.array(sorted(gyr, key=lambda r: r[0]))
        G = np.column_stack([np.interp(grid, gyr_a[:, 0], gyr_a[:, k]) for k in (1, 2, 3)])
    else:
        G = np.zeros_like(A)
    return A, G, float(grid[0])
