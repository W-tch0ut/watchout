"""mqtt_flow_check 테스트 (#247): 바퀴 기록 판정과, 꾸러미가 있으면 시험 전체를 돌린다.

시험 전체(약 1분)는 amqtt 가 깔린 PC에서만 돈다. CI에는 amqtt 가 없어 건너뛴다.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "mqtt_flow_check.py"


@pytest.fixture
def flow(monkeypatch):
    """스크립트를 모듈로 불러온다. 가짜 ROS(install_fake_ros)는 부르지 않는다."""
    spec = importlib.util.spec_from_file_location("mqtt_flow_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    # dataclass 가 모듈을 sys.modules 에서 찾으므로 테스트 동안만 등록한다
    monkeypatch.setitem(sys.modules, spec.name, module)
    monkeypatch.setattr(sys, "path", list(sys.path))  # 스크립트가 넣는 경로도 테스트 뒤 되돌림
    spec.loader.exec_module(module)
    module.WHEELS.clear()
    return module


def test_moving_is_any_nonzero_speed(flow):
    assert not flow.moving((0.0, 0.0, 0.0))
    assert flow.moving((0.2, 0.0, 0.0))
    assert flow.moving((0.0, -0.1, 0.0))  # 옆걸음
    assert flow.moving((0.0, 0.0, 0.6))  # 제자리 돌기


def test_fake_publisher_records_wheel_speed(flow):
    twist = flow.Twist()
    twist.linear.x, twist.angular.z = 0.2, -0.5
    flow._Pub().publish(twist)
    assert [v for _, v in flow.WHEELS] == [(0.2, 0.0, -0.5)]


def test_stayed_still_only_looks_inside_window(flow):
    flow.WHEELS.extend([(1.0, (0.2, 0, 0)), (2.0, (0, 0, 0)), (3.0, (0, 0, 0)), (4.0, (0.1, 0, 0))])
    assert flow.stayed_still(1.5, 3.5) == (True, 2)  # 앞뒤의 움직임은 창 밖
    assert flow.stayed_still(1.5, 4.0) == (False, 3)  # 4초의 움직임은 잡는다


def test_last_move_after_reports_latest_move(flow):
    now = time.monotonic()
    flow.WHEELS.extend(
        [(now + 0.01, (0.2, 0, 0)), (now + 0.05, (0.2, 0, 0)), (now + 0.1, (0, 0, 0))]
    )
    assert flow.last_move_after(now, wait=0.0) == pytest.approx(0.05)
    flow.WHEELS.clear()
    flow.WHEELS.append((now + 0.01, (0, 0, 0)))
    assert flow.last_move_after(now, wait=0.0) is None  # 0만 나갔으면 움직임 없음


def test_whole_flow_passes_when_broker_is_installed():
    pytest.importorskip("amqtt")  # PC에서 requirements-mqtt-flow-check.txt 를 깔았을 때만
    pytest.importorskip("paho.mqtt")
    done = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=SCRIPT.parents[2],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=300,
    )
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
