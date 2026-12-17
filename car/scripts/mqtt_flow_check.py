"""장비 없이 차 노드의 MQTT 명령 흐름을 확인한다 (PC 시험용).

진짜 차 노드(car.watchout_car_node)를 그대로 쓰고, ROS2(바퀴·카메라)만 가짜로 바꾼다.
PC 안에 시험용 MQTT 브로커(amqtt)를 열고, 폰·팔 흉내 클라이언트가 명령을 보낸다.
바퀴로 나간 속도(/controller/cmd_vel)는 가짜 publisher가 모두 기록한다.

확인하는 것
1. 명령 id 가 그 명령의 답(status)에 그대로 들어가는가
2. 팔이 작업 중(arm/status working)일 때 폰의 이동 명령이 막히는가
3. 정지 · 시간 초과 · 연결 끊김 뒤에 바퀴가 다시 움직이지 않는가

    pip install -r car/scripts/requirements-mqtt-flow-check.txt   # PC에서 한 번 (차에는 안 깜)
    python car/scripts/mqtt_flow_check.py                          # 저장소 맨 위 폴더에서, 약 1분

끝에 "결과: 42/42 통과"가 나오면 된다. 깊이 카메라는 "앞이 늘 빔"으로 두므로 장애물 판단은
이 시험 범위 밖이다 (car/tests 단위 테스트가 본다). 차 id 는 wo-test 라 실제 차와 섞이지 않는다.
설계 그림: docs/uml/car-mqtt-flow-check.puml (#247)
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import tempfile
import threading
import time
import types
import uuid
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
CAR_ID = "wo-test"  # 진짜 차(wo-pi)와 섞이지 않게 다른 id
# 다가가기 최대 시간. 차 기본값은 5초인데, 팔 working 끊김(5초)·폰 끊김(8초, #298) 판정이
# 달리는 도중에 일어나게 하려고 시험에서만 늘린다 (--approach-s).
APPROACH_S = 20.0
# 폰 편지(1초)가 끊긴 뒤 차가 멈출 때까지 (car/link_guard.py MIN_TIMEOUT_S와 같아야 한다, #298)
LINK_LOST_S = 8.0


# ---------------------------------------------------------------- 가짜 ROS2
# 차 노드가 import 하는 rclpy·메시지 모듈을 흉내 낸다. 바퀴로 보낸 속도만 기록한다.

WHEELS: list[tuple[float, tuple[float, float, float]]] = []  # (시각, (vx, vy, wz))
WHEELS_LOCK = threading.Lock()


class _Vec:
    def __init__(self) -> None:
        self.x = self.y = self.z = 0.0


class Twist:  # geometry_msgs/Twist 흉내
    def __init__(self) -> None:
        self.linear, self.angular = _Vec(), _Vec()


class _Msg:  # 쓰지 않는 메시지 자리 채우기
    pass


class _Pub:
    def publish(self, msg: Twist) -> None:
        if not hasattr(msg, "linear"):  # 바퀴 속도가 아닌 메시지(집에 있는지 Bool 등)는 건너뜀
            return
        with WHEELS_LOCK:
            WHEELS.append((time.monotonic(), (msg.linear.x, msg.linear.y, msg.angular.z)))


class _Logger:
    def info(self, m: str) -> None:
        print(f"    [car] {m}")

    warn = warning = error = info


class Node:  # rclpy.node.Node 흉내: 타이머는 스레드로 돌린다
    def __init__(self, name: str) -> None:
        self._timers: list[tuple[float, object]] = []
        self._run = threading.Event()

    def create_publisher(self, *_a, **_k) -> _Pub:
        return _Pub()

    def create_subscription(self, *_a, **_k) -> None:
        return None

    def create_timer(self, period: float, cb) -> None:
        self._timers.append((period, cb))

    def get_logger(self) -> _Logger:
        return _Logger()

    def start_timers(self) -> None:
        self._run.set()
        for period, cb in self._timers:
            threading.Thread(target=self._loop, args=(period, cb), daemon=True).start()

    def _loop(self, period: float, cb) -> None:
        nxt = time.monotonic()
        while self._run.is_set():
            cb()
            nxt += period
            time.sleep(max(0.0, nxt - time.monotonic()))


def install_fake_ros() -> None:
    def mod(name: str, **attrs) -> None:
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        sys.modules[name] = m

    mod("rclpy", init=lambda **_: None, shutdown=lambda: None, ok=lambda: True)
    mod("rclpy.node", Node=Node)
    mod(
        "rclpy.qos",
        qos_profile_sensor_data=None,
        QoSProfile=lambda **_: None,
        DurabilityPolicy=types.SimpleNamespace(TRANSIENT_LOCAL=1),
    )
    mod("std_msgs")
    mod("std_msgs.msg", Bool=lambda **k: types.SimpleNamespace(**k))
    mod("rclpy.signals", SignalHandlerOptions=types.SimpleNamespace(NO=0))
    mod("geometry_msgs")
    mod("geometry_msgs.msg", Twist=Twist)
    mod("nav_msgs")
    mod("nav_msgs.msg", Odometry=_Msg)
    mod("sensor_msgs")
    mod("sensor_msgs.msg", CameraInfo=_Msg, CompressedImage=_Msg, Image=_Msg, Imu=_Msg)


# ---------------------------------------------------------------- 시험용 브로커


class TestBroker:
    """PC 안에서만 여는 MQTT 브로커 (127.0.0.1). 끊김 시험을 위해 껐다 켤 수 있다."""

    def __init__(self, port: int) -> None:
        self.port = port
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True, name="broker").start()
        self._broker = None

    def _run(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(15)

    def start(self) -> None:
        from amqtt.broker import Broker

        async def go():
            self._broker = Broker(
                {
                    "listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{self.port}"}},
                    "plugins": {
                        "amqtt.plugins.authentication.AnonymousAuthPlugin": {
                            "allow_anonymous": True
                        }
                    },
                }
            )
            await self._broker.start()

        self._run(go())

    def stop(self) -> None:
        self._run(self._broker.shutdown())


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------------------------------------------------------------- 폰·팔 흉내


@dataclass
class Peer:
    """폰(또는 팔) 흉내 MQTT 클라이언트. 차가 보낸 status·arm/cmd 를 모은다."""

    port: int
    name: str
    status: list[tuple[float, dict]] = field(default_factory=list)
    arm_cmds: list[tuple[float, dict]] = field(default_factory=list)

    def __post_init__(self) -> None:
        import paho.mqtt.client as mqtt

        self._lock = threading.Lock()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.name)
        self.client.on_message = self._on_message
        self.client.on_connect = self._on_connect
        self.client.on_subscribe = self._on_subscribe
        self._subscribed = threading.Event()
        self._ping_stop = threading.Event()
        self._pinger: threading.Thread | None = None
        self.pings_seen: list[
            tuple[float, str]
        ] = []  # 브로커에서 받은 남의 확인 편지 (시각, 보낸 이)
        self.client.connect("127.0.0.1", self.port, keepalive=15)
        self.client.loop_start()
        # 브로커가 구독을 받았다(SUBACK)고 답한 뒤에 쓴다: 한 번만 오는 알림을 놓치지 않게
        if not self._subscribed.wait(5):
            raise RuntimeError(f"{self.name}: 구독 확인(SUBACK)이 오지 않았습니다")

    def _on_connect(self, client, *_a) -> None:
        client.subscribe(
            [
                (f"watchout/cars/{CAR_ID}/status", 1),
                (f"watchout/cars/{CAR_ID}/arm/cmd", 1),
                (f"watchout/cars/{CAR_ID}/ping/+", 0),  # 차가 받는 것과 같은 편지를 본다
            ]
        )

    def _on_subscribe(self, *_a) -> None:
        self._subscribed.set()

    def _on_message(self, _c, _u, msg) -> None:
        data = json.loads(msg.payload)
        if "/ping/" in msg.topic:
            with self._lock:
                self.pings_seen.append((time.monotonic(), msg.topic.rsplit("/", 1)[-1]))
            return
        with self._lock:
            target = self.arm_cmds if msg.topic.endswith("/arm/cmd") else self.status
            target.append((time.monotonic(), data))

    def cmd(self, cmd: str, qos: int = 1, **fields) -> str:
        cid = fields.pop("id", None) or uuid.uuid4().hex[:8]
        body = {"cmd": cmd, "id": cid, "ts": int(time.time() * 1000), **fields}
        self.client.publish(f"watchout/cars/{CAR_ID}/cmd", json.dumps(body), qos=qos)
        return cid

    def arm_status(self, state: str, **fields) -> None:
        body = {"state": state, **fields}
        self.client.publish(f"watchout/cars/{CAR_ID}/arm/status", json.dumps(body), qos=1)

    def ping(self) -> None:
        body = {"ts": int(time.time() * 1000), "every_ms": 1000}
        self.client.publish(f"watchout/cars/{CAR_ID}/ping/{self.name}", json.dumps(body), qos=0)

    def start_pinging(self) -> None:
        """진짜 폰처럼 1초마다 확인 편지 (없으면 차가 8초 뒤 '폰 끊김'으로 멈춘다)."""
        self._ping_stop = threading.Event()

        def loop() -> None:
            while not self._ping_stop.is_set():
                self.ping()
                self._ping_stop.wait(1.0)

        self._pinger = threading.Thread(target=loop, daemon=True)
        self._pinger.start()

    def stop_pinging(self) -> None:
        """편지를 멈추고, 보내던 편지가 끝날 때까지 기다린다."""
        self._ping_stop.set()
        if self._pinger is not None:
            self._pinger.join(2)

    def last_ping_from(self, sender: str) -> float | None:
        """브로커를 거쳐 받은 sender 의 마지막 편지 시각 (차도 이때쯤 받았다)."""
        with self._lock:
            times = [t for t, who in self.pings_seen if who == sender]
        return times[-1] if times else None

    def replies(self, cid: str) -> list[dict]:
        with self._lock:
            return [d for _, d in self.status if d.get("id") == cid]

    def wait_reply(self, cid: str, state: str | None = None, timeout: float = 3.0) -> dict | None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for d in self.replies(cid):
                if state is None or d.get("state") == state:
                    return d
            time.sleep(0.02)
        return None

    def wait_status(self, pred, since: float, timeout: float) -> dict | None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self._lock:
                for t, d in self.status:
                    if t >= since and pred(d):
                        return d
            time.sleep(0.02)
        return None

    def close(self) -> None:
        self._ping_stop.set()
        self.client.loop_stop()
        self.client.disconnect()


# ---------------------------------------------------------------- 바퀴 확인


def moving(v: tuple[float, float, float]) -> bool:
    return any(abs(x) > 1e-9 for x in v)


def wheels_since(t: float) -> list[tuple[float, tuple[float, float, float]]]:
    with WHEELS_LOCK:
        return [w for w in WHEELS if w[0] >= t]


def wait_moving(timeout: float = 2.0) -> bool:
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        if any(moving(v) for _, v in wheels_since(start)):
            return True
        time.sleep(0.02)
    return False


def last_move_after(t: float, wait: float = 1.0) -> float | None:
    """t 뒤 wait 초 동안 기다린 다음, t 뒤로 마지막 '움직임' 속도가 나간 때(초). 없으면 None."""
    time.sleep(wait)
    moves = [when for when, v in wheels_since(t) if moving(v)]
    return (moves[-1] - t) if moves else None


def fmt_lag(t: float | None) -> str:
    return "멈춘 뒤 움직임 0번" if t is None else f"멈춘 뒤 {t:.3f}초까지 움직임"


def stayed_still(since: float, until: float) -> tuple[bool, int]:
    """since~until 사이에 바퀴로 0 아닌 속도가 한 번이라도 나갔나. (가만히?, 보낸 개수)"""
    ws = [w for w in wheels_since(since) if w[0] <= until]
    return all(not moving(v) for _, v in ws), len(ws)


# ---------------------------------------------------------------- 결과 모으기

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"  {'통과' if ok else '실패'}  {name}" + (f"  ({detail})" if detail else ""))


def settle(phone: Peer, seconds: float = 0.6) -> None:
    """앞 시험이 남긴 동작을 정리: 멈춤을 보내고 잠깐 기다린다."""
    phone.cmd("stop", source="button")
    time.sleep(seconds)


# ---------------------------------------------------------------- 시험들


def test_ids(phone: Peer) -> None:
    print("\n[1] 명령 id ↔ 답 id")
    cid = phone.cmd("move", source="button", dist_cm=10)
    moving_ = phone.wait_reply(cid, "moving")
    done = phone.wait_reply(cid, "idle", timeout=5)
    check("move 답(moving)에 같은 id", moving_ is not None)
    check("move 끝난 답(idle)에 같은 id", done is not None, done and done.get("msg", ""))

    cid = phone.cmd("turn", source="button", angle_deg=30)
    check("turn 답에 같은 id", phone.wait_reply(cid, "moving") is not None)
    settle(phone)

    cid = phone.cmd("dance", source="button")  # 모르는 명령
    r = phone.wait_reply(cid)
    check("모르는 명령의 거절 답에도 같은 id", r is not None, r and r.get("msg", ""))

    cid = phone.cmd("stop", source="button")
    check("stop 답에 같은 id", phone.wait_reply(cid, "idle") is not None)

    # 연달아 보낸 두 명령: 걸러 내기 전 원본 status 에서 답을 내용으로 찾아 id 를 본다
    since = time.monotonic()
    a = phone.cmd("move", source="button", dist_cm=10)
    b = phone.cmd("stop", source="button")
    time.sleep(1.0)
    with phone._lock:
        raw = [d for t, d in phone.status if t >= since]
    went = [d for d in raw if d.get("state") == "moving"]  # move 의 출발 답
    halted = [d for d in raw if d.get("msg") == "멈췄어요"]  # stop 의 답
    check(
        "연달아 보낸 move·stop 의 답이 각자 제 id 로 옴",
        len(went) == 1 and went[0].get("id") == a and len(halted) == 1 and halted[0].get("id") == b,
        f"move 답 {[d.get('id') for d in went]}, stop 답 {[d.get('id') for d in halted]}",
    )
    settle(phone)


def test_arm_busy(phone: Peer, arm: Peer) -> None:
    print("\n[2] 팔 작업 중 차량 이동 차단")
    stop_beat = threading.Event()

    def beat() -> None:  # 팔 서비스처럼 working 을 1초마다
        while not stop_beat.is_set():
            arm.arm_status("working", id="grab-1")
            stop_beat.wait(1.0)

    threading.Thread(target=beat, daemon=True).start()
    time.sleep(0.5)

    t0 = time.monotonic()
    cid = phone.cmd("move", source="button", dist_cm=50)
    r = phone.wait_reply(cid)
    check("폰 move 거절 (같은 id)", r is not None and r["state"] == "idle", r and r["msg"])
    cid = phone.cmd("approach", source="gesture", target="user")
    r = phone.wait_reply(cid)
    check("폰 approach 거절", r is not None and "팔" in r.get("msg", ""), r and r["msg"])
    cid = phone.cmd("drive", qos=0, source="button", vx=0.2, vy=0.0, wz=0.0)
    r = phone.wait_reply(cid, timeout=1.5)
    check("폰 조이스틱 drive 거절", r is not None, r and r["msg"])
    cid = phone.cmd("go_home", source="button")
    r = phone.wait_reply(cid)
    check("폰 go_home 거절", r is not None and "팔" in r.get("msg", ""), r and r["msg"])
    time.sleep(0.5)
    still, n = stayed_still(t0, time.monotonic())
    check("그동안 바퀴는 0 속도만", still, f"속도 {n}번 보냄")

    # 팔이 부탁한 이동은 받는다
    cid = arm.cmd("move", source="arm", dist_cm=5)
    r = arm.wait_reply(cid, "moving")
    check("팔의 move 부탁은 받음", r is not None and wait_moving())
    done = arm.wait_reply(cid, "idle", timeout=4)
    check("팔 move 끝나면 같은 id 로 idle", done is not None, done and done["msg"])

    # 팔 작업 중 폰 stop → 팔에도 stop 넘김
    t1 = time.monotonic()
    phone.cmd("stop", source="button")
    time.sleep(0.5)
    fwd = [d for t, d in phone.arm_cmds if t >= t1 and d.get("cmd") == "stop"]
    check("팔 작업 중 폰 stop → 팔에도 stop 넘김", bool(fwd))

    # 팔 done 뒤에는 폰 명령을 다시 받는다
    stop_beat.set()
    arm.arm_status("done", id="grab-1", result="picked")
    time.sleep(0.3)
    cid = phone.cmd("move", source="button", dist_cm=10)
    r = phone.wait_reply(cid)
    check("팔 done 뒤 폰 move 다시 받음", r is not None and r["state"] == "moving")
    cid = arm.cmd("move", source="arm", dist_cm=5)
    r = arm.wait_reply(cid)
    check(
        "잡는 중이 아닐 때 팔 move 부탁은 거절",
        r is not None and r["state"] == "idle" and "아니라" in r["msg"],
        r and r["msg"],
    )
    settle(phone)


def test_stop_holds(phone: Peer) -> None:
    print("\n[3-1] 정지 뒤 정지 유지")
    phone.cmd("move", source="button", dist_cm=100)
    check("출발", wait_moving())
    time.sleep(0.3)
    t_stop = time.monotonic()
    old_ts = int(time.time() * 1000) - 500  # stop 보다 먼저 보낸(늦게 도착한) drive 흉내
    phone.cmd("stop", source="button")
    lag = last_move_after(t_stop, 0.5)
    check("stop 보낸 뒤 0.15초 안에 움직임 끝", lag is None or lag < 0.15, fmt_lag(lag))
    # 늦게 도착한 옛 drive 는 버려야 한다
    phone.client.publish(
        f"watchout/cars/{CAR_ID}/cmd",
        json.dumps({"cmd": "drive", "vx": 0.2, "vy": 0, "wz": 0, "ts": old_ts, "id": "late"}),
        qos=0,
    )
    time.sleep(2.0)
    still, n = stayed_still(t_stop + 0.15, time.monotonic())
    check("stop 뒤 2초 동안 바퀴 0 (늦게 온 옛 drive 포함)", still, f"속도 {n}번")

    print("\n[3-2] 🛑 강제 정지 뒤 팔·보호자 이동 거절")
    phone.cmd("move", source="button", dist_cm=100)
    wait_moving()
    t_e = time.monotonic()
    phone.cmd("stop", source="button", emergency=True)
    lag = last_move_after(t_e, 0.5)
    check("강제 정지 뒤 0.15초 안에 움직임 끝", lag is None or lag < 0.15, fmt_lag(lag))
    arm_stop = [d for t, d in phone.arm_cmds if t >= t_e and d.get("cmd") == "stop"]
    check("강제 정지 → 팔에도 stop", bool(arm_stop))
    cid = phone.cmd("drive", qos=1, source="guardian", vx=0.2, vy=0, wz=0)
    r = phone.wait_reply(cid)
    check("강제 정지 뒤 보호자 drive 거절", r is not None and "강제 정지" in r["msg"])
    time.sleep(0.5)
    still, n = stayed_still(t_e + 0.15, time.monotonic())
    check("강제 정지 뒤 바퀴 0 유지", still, f"속도 {n}번")
    settle(phone)


def moved_between(a: float, b: float) -> bool:
    """a~b 사이에 바퀴로 움직임 속도가 나갔나 (그때 정말 달리고 있었나)."""
    return any(moving(v) for when, v in wheels_since(a) if when <= b)


def test_motion_timeout(phone: Peer) -> None:
    print(f"\n[3-3] 시간 초과(다가가기 최대 {APPROACH_S:.0f}초) 뒤 정지 유지")
    t0 = time.monotonic()
    cid = phone.cmd("approach", source="gesture", target="user")
    check("approach 출발", wait_moving())
    done = phone.wait_reply(cid, "idle", timeout=APPROACH_S + 3)
    t_done = time.monotonic()
    check(
        "최대 시간 뒤 스스로 끝남 (같은 id)",
        done is not None and APPROACH_S - 0.5 < t_done - t0 < APPROACH_S + 1,
        f"{t_done - t0:.1f}초, {done and done['msg']}",
    )
    time.sleep(2.0)
    still, n = stayed_still(t_done + 0.15, time.monotonic())
    check("끝난 뒤 2초 동안 바퀴 0", still, f"속도 {n}번")


def test_arm_timeout(phone: Peer, arm: Peer) -> None:
    print("\n[3-4] 팔 working 끊김(5초) 뒤 정지 유지")
    # 끊김 판정(5초)보다 오래 달리는 이동이 있어야 "달리다 멈춤"을 볼 수 있다.
    # 팔이 부탁하는 이동은 모두 짧아서, 폰 approach 로 달리는 중에 팔이 working 을 한 번 보낸다.
    phone.cmd("approach", source="gesture", target="user")
    check("approach 출발", wait_moving())
    t0 = time.monotonic()
    arm.arm_status("working", id="grab-2")  # 이 뒤로 working 이 끊긴다
    r = phone.wait_status(lambda d: "팔 응답" in d.get("msg", ""), t0, timeout=8)
    t_lost = time.monotonic()
    # 너무 일찍(예: 1초) 멈춰도 안 된다: 팔이 2초마다 보내는 working 사이에 끊김이 나면 안 됨
    check(
        "working 끊김 → 약 5초 뒤 '팔 응답이 없어 멈췄어요'",
        r is not None and 4.8 < t_lost - t0 < 6.3,
        f"{t_lost - t0:.2f}초",
    )
    check("끊김 직전까지 실제로 달리는 중", moved_between(t_lost - 0.6, t_lost - 0.2))
    lag = last_move_after(t_lost - 0.15, 0.5)
    check("끊김 알림 무렵 움직임 끝", lag is None or lag < 0.3, fmt_lag(lag))
    time.sleep(1.0)
    still, n = stayed_still(t_lost + 0.15, time.monotonic())
    check("그 뒤 바퀴 0 유지", still, f"속도 {n}번")
    cid = arm.cmd("move", source="arm", dist_cm=5)
    r = arm.wait_reply(cid)
    check("주도권 되찾음: 팔 move 부탁 거절", r is not None and r["state"] == "idle")
    cid = phone.cmd("move", source="button", dist_cm=10)
    r = phone.wait_reply(cid)
    check("주도권 되찾음: 폰 move 받음", r is not None and r["state"] == "moving")
    settle(phone)

    print("\n[3-5] 팔 서비스 시간 초과 답(done failed timeout) 뒤")
    arm.arm_status("working", id="grab-3")
    time.sleep(0.3)
    arm.arm_status("done", id="grab-3", result="failed", reason="timeout", retry=False)
    time.sleep(0.3)
    cid = phone.cmd("move", source="button", dist_cm=10)
    r = phone.wait_reply(cid)
    check("timeout done 뒤 폰 명령 받음 (잠기지 않음)", r is not None and r["state"] == "moving")
    settle(phone)


# 가짜 가져오기 도구 (차의 fetch_run.py 대신): remote면 앞으로 가라고 하고 Ctrl+C를 기다린다.
# Ctrl+C를 받으면 진짜 도구처럼 차에 stop(source fetch)을 보내고 끝난다. cup이면 바로 "가져옴"(0)
FAKE_FETCH = """
import json, os, sys, time
import paho.mqtt.client as mqtt
topic = "watchout/cars/{car_id}/cmd"
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="fake-fetch")
c.connect("127.0.0.1", int(os.environ["FLOW_PORT"]))
c.loop_start()
if sys.argv[1] in ("cup", "teddy"):
    time.sleep(0.3)
    sys.exit(0)
c.publish(topic, json.dumps({"cmd": "move", "dist_cm": 100, "source": "fetch"}), qos=1)
try:
    while True:
        time.sleep(0.1)
except KeyboardInterrupt:
    c.publish(topic, json.dumps({"cmd": "stop", "source": "fetch"}), qos=1).wait_for_publish(2)
    sys.exit(130)
""".replace("{car_id}", CAR_ID)


def test_fetch(phone: Peer, node) -> None:
    print("\n[7] 가져와(grab) → 가져오기 도구 켜기·끄기")
    cid = phone.cmd("grab", source="button", target="medicine")
    r = phone.wait_reply(cid, "idle")
    check("모르는 물건(약) → 못 찾는다고 답", r is not None and "못 찾는" in r["msg"])
    cid = phone.cmd("grab", source="button", target="remote")
    r = phone.wait_reply(cid, "moving")
    check("리모컨 가져와 → 가져오러 간다고 답", r is not None and "가져오러" in r["msg"])
    check("도구가 보낸 move(source fetch)로 출발", wait_moving(3.0))
    cid2 = phone.cmd("grab", source="button", target="cup")
    r = phone.wait_reply(cid2, "moving")
    check("가져오는 중 또 가져와 → 이미 가져오는 중", r is not None and "이미" in r["msg"])
    time.sleep(0.5)
    check("도구 명령으로는 가져오기가 안 끊김", node._fetch.running)
    cid3 = phone.cmd("approach", source="gesture", target="user")
    r = phone.wait_reply(cid3, "moving")
    check("가져오는 중 이리 와 → 가져오기 계속", r is not None and "이미" in r["msg"])
    check("이리 와로 가져오기가 안 끊김", node._fetch.running)
    t_stop = time.monotonic()
    phone.cmd("stop", source="button")
    lag = last_move_after(t_stop, 0.5)
    check("멈춤 → 0.15초 안에 바퀴 멈춤", lag is None or lag < 0.15, fmt_lag(lag))
    end = time.monotonic() + 5
    while node._fetch.running and time.monotonic() < end:
        time.sleep(0.05)
    check("멈춤 → 가져오기 도구 꺼짐 (Ctrl+C)", not node._fetch.running)
    still, n = stayed_still(t_stop + 0.15, time.monotonic())
    check("도구가 꺼진 뒤에도 바퀴 0", still, f"속도 {n}번")
    cid = phone.cmd("grab", source="button", target="cup")
    r = phone.wait_reply(cid, "idle", timeout=5.0)
    check("도구가 끝나면 같은 id로 가져왔다고 답", r is not None and "가져왔어요" in r["msg"])
    cid = phone.cmd("grab", source="button", target="remote", game="fetch")
    r = phone.wait_reply(cid, "moving")
    check("🐶 물어와(game fetch) → 물어와로 답", r is not None and "물어와" in r["msg"])
    r = phone.wait_reply(cid, "idle", timeout=5.0)
    check("물어와가 끝나면 인형 물어왔다고 답", r is not None and "물어왔어요" in r["msg"])
    settle(phone)


def test_phone_link_lost(port: int) -> None:
    print("\n[3-6] 폰 연결 끊김(확인 편지 끊김) 뒤 정지 유지")
    watcher = Peer(port, "watcher")  # 먼저 붙여 둔다 (끊김 알림은 한 번만 온다)
    phone = Peer(port, "phone-link")
    phone.start_pinging()
    time.sleep(0.5)
    t_cmd = time.monotonic()
    phone.cmd("approach", source="gesture", target="user")  # 이 뒤로 명령은 안 보낸다
    check("출발", wait_moving())
    # 명령만으로는 LINK_LOST_S 뒤 끊김이다. 그보다 1.5초 뒤에도 달리면 편지(ping)가 살려 둔 것
    alive_s = LINK_LOST_S + 1.5
    time.sleep(max(0.0, t_cmd + alive_s - time.monotonic()))
    check(
        f"명령 {alive_s:.1f}초 뒤에도 편지 덕에 계속 달림",
        moved_between(time.monotonic() - 0.4, time.monotonic()),
    )
    phone.stop_pinging()
    phone.close()  # 폰이 갑자기 사라짐
    time.sleep(0.2)  # 마지막 편지가 watcher 에 닿을 틈
    # 기준: watcher 가 브로커에서 받은 마지막 편지 시각 (차는 LINK_LOST_S + 확인 간격 1초 안에 판정)
    t0 = watcher.last_ping_from("phone-link") or time.monotonic()
    r = watcher.wait_status(
        lambda d: "연결이 끊겨" in d.get("msg", ""), t0, timeout=LINK_LOST_S + 3
    )
    t_lost = time.monotonic()
    check("편지 끊김 → 스스로 멈춤 알림", r is not None, f"{t_lost - t0:.1f}초, {r and r['msg']}")
    moves = [w for w, v in wheels_since(t0) if moving(v)]
    last = (moves[-1] - t0) if moves else None
    check(
        f"마지막 편지 뒤 {LINK_LOST_S:.0f}~{LINK_LOST_S + 1:.0f}초 사이에 움직임 끝"
        f" ({APPROACH_S:.0f}초 이동을 중간에 끊음)",
        # 판정은 마지막 편지 LINK_LOST_S 뒤 ~ 1초 간격 확인 안. 마지막 '움직임' 속도는 멈춤보다
        # 제어 한 칸(0.1초) 앞이고, 차가 편지를 watcher 보다 조금 먼저 받을 수 있어 여유를 둔다
        last is not None and LINK_LOST_S - 0.3 < last < LINK_LOST_S + 1.3,
        f"마지막 편지 뒤 {last:.2f}초까지 움직임" if last else "움직임 없음",
    )
    time.sleep(2.0)
    still, n = stayed_still(t_lost + 0.15, time.monotonic())
    check("그 뒤 2초 동안 바퀴 0", still, f"속도 {n}번")
    # 폰이 다시 붙어도 하던 이동을 이어 하지 않는다
    phone2 = Peer(port, "phone-link")
    for _ in range(3):
        phone2.ping()
        time.sleep(0.3)
    t_back = time.monotonic()
    time.sleep(1.0)
    still, n = stayed_still(t_back, time.monotonic())
    check("폰 다시 붙어도 이동 이어 하지 않음", still, f"속도 {n}번")
    phone2.close()
    watcher.close()


def test_broker_drop(broker: TestBroker, phone_port: int) -> list[Peer]:
    print("\n[3-7] 브로커 연결 끊김 뒤 정지 유지")
    phone = Peer(phone_port, "phone-drop")
    time.sleep(0.3)
    phone.cmd("move", source="button", dist_cm=100)
    check("출발", wait_moving())
    t0 = time.monotonic()
    broker.stop()  # 우체국이 죽음 → 차 노드 MQTT 끊김
    t_down = time.monotonic()
    z = last_move_after(t0, 1.0)
    check(
        "브로커 끊김 → 곧 움직임 끝",
        z is None or z < (t_down - t0) + 0.3,
        f"{fmt_lag(z)}, 브로커 끄는 데 {t_down - t0:.2f}초",
    )
    time.sleep(1.0)
    still, n = stayed_still(t0 + (z or 0) + 0.15, time.monotonic())
    check("끊긴 동안 바퀴 0", still, f"속도 {n}번")
    broker.start()  # 다시 살아남
    t_up = time.monotonic()
    watcher = Peer(phone_port, "watcher2")
    # 차가 다시 붙었는지는 새 명령에 답하는지로 본다. 차는 1~5초 뒤 다시 접속하고,
    # 그 전에 보낸 편지는 받을 사람이 없어 사라지므로 답이 올 때까지 0.5초마다 다시 보낸다.
    r = None
    while r is None and time.monotonic() - t_up < 10:
        cid = watcher.cmd("stop", source="button")
        r = watcher.wait_reply(cid, "idle", timeout=0.5)
    check(
        "차 노드가 스스로 다시 접속해 명령에 답함",
        r is not None,
        f"{time.monotonic() - t_up:.1f}초",
    )
    time.sleep(1.5)
    still, n = stayed_still(t_up, time.monotonic())
    check("다시 붙은 뒤에도 하던 이동을 이어 하지 않음", still, f"속도 {n}번")
    return [watcher]


def test_show(phone: Peer, arm: Peer) -> None:
    print("\n[4] 재롱잔치 (#252)")
    answered: list[str] = []
    answering = threading.Event()
    answering.set()
    stop_answer = threading.Event()

    def answer() -> None:  # 팔 서비스 흉내: show- 명령에 0.3초 뒤 done (answering일 때만)
        while not stop_answer.is_set():
            for _, d in list(arm.arm_cmds):
                cid = d.get("id")
                if (
                    answering.is_set()
                    and isinstance(cid, str)
                    and cid.startswith("show-")
                    and cid not in answered
                ):
                    answered.append(cid)
                    time.sleep(0.3)
                    arm.arm_status("done", id=cid, result="pose_ok")
            stop_answer.wait(0.05)

    threading.Thread(target=answer, daemon=True).start()
    arm.arm_status("ready")  # 팔 서비스가 살아 있다
    time.sleep(0.3)

    t0 = time.monotonic()
    cid = phone.cmd("show", source="button", name="dance")
    r = phone.wait_reply(cid, "show")
    check("show 받으면 state show로 답 (같은 id)", r is not None, r and r.get("msg", ""))
    check("재롱 시작하면 바퀴가 움직임", wait_moving())
    other = phone.cmd("move", source="button", dist_cm=30)
    r = phone.wait_reply(other)
    check(
        "재롱 중 다른 명령은 거절",
        r is not None and r["state"] == "show" and "재롱" in r["msg"],
        r and r["msg"],
    )
    done = phone.wait_reply(cid, "idle", timeout=45)
    check("춤이 끝나면 같은 id로 idle", done is not None, done and done.get("msg", ""))
    sent = [d for t, d in arm.arm_cmds if t >= t0 and str(d.get("id", "")).startswith("show-")]
    names = [d.get("name") or d.get("cmd") for d in sent]
    raised_then_folded = names[:1] == ["high"] and names[-1:] == ["fold"]
    check("팔: 높이 들기 → 흔들기 → 접기", raised_then_folded, str(names))
    ws = wheels_since(t0)
    check("재롱 중 앞뒤 속도는 늘 0", all(abs(v[0]) < 1e-9 for _, v in ws), f"속도 {len(ws)}번")
    cues = [d for t, d in phone.status if t >= t0 and d.get("state") == "show" and "id" not in d]
    check("소리 신호(state show)가 중간에 나감", len(cues) >= 2, f"{len(cues)}번")

    # 팔이 들린 채(답 안 함) 멈춤 → 바퀴 멈춤 + 팔에도 stop
    answering.clear()
    cid = phone.cmd("show", source="button", name="dance")
    phone.wait_reply(cid, "show")
    end = time.monotonic() + 15
    while time.monotonic() < end and not any(
        d.get("name") == "high" and d.get("id") not in answered for _, d in arm.arm_cmds
    ):
        time.sleep(0.05)
    t1 = time.monotonic()
    phone.cmd("stop", source="button")
    lag = last_move_after(t1, wait=0.8)
    check("팔 칸에서 멈춤 → 바퀴 곧 멈춤", lag is None or lag < 0.15, fmt_lag(lag))
    fwd = [d for t, d in arm.arm_cmds if t >= t1 and d.get("cmd") == "stop"]
    check("팔이 들린 채 멈추면 팔에도 stop", bool(fwd))
    arm.arm_status("done", result="stopped")  # 팔이 멈췄다 → 차가 팔을 접게 한다
    end = time.monotonic() + 3
    folds: list = []
    while time.monotonic() < end and not folds:
        folds = [d for t, d in arm.arm_cmds if t >= t1 and d.get("name") == "fold"]
        time.sleep(0.05)
    check(
        "멈춘 뒤 팔이 멈추면 팔 접기",
        bool(folds) and str(folds[0].get("id", "")).startswith("show-"),
        str(folds[:1]),
    )
    if folds:
        arm.arm_status("done", id=folds[0]["id"], result="pose_ok")
    cid = phone.cmd("move", source="button", dist_cm=10)
    r = phone.wait_reply(cid)
    check("멈춘 뒤 다른 명령 다시 받음", r is not None and r["state"] == "moving")
    stop_answer.set()
    settle(phone)


# ---------------------------------------------------------------- 실행


def main() -> int:
    # 윈도우 터미널(cp949)에서도 한국어·그림 글자가 깨지거나 멈추지 않게
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    install_fake_ros()
    from car import watchout_car_node as carnode
    from car.obstacle_sensor import ObstacleReading

    port = free_port()
    broker = TestBroker(port)
    broker.start()
    print(f"시험용 브로커 127.0.0.1:{port}")

    fake_dir = Path(tempfile.mkdtemp(prefix="flow_fetch_"))
    fake_fetch = fake_dir / "fetch_run.py"
    fake_fetch.write_text(FAKE_FETCH, encoding="utf-8")
    os.environ["FLOW_PORT"] = str(port)  # 가짜 도구가 물려받아 시험 브로커에 붙는다
    args = carnode.parse_args(
        [
            "--id", CAR_ID,
            "--mqtt-port", str(port),
            "--vision", "deny",
            "--no-record-dispatch",
            "--home-after-s", "0",
            "--imu-yaw-sign", "0",
            "--home-start", "docked",
            "--approach-s", str(APPROACH_S),
            "--no-owner-call",  # 이리 와 빛 찾기(#208)는 팔·손목 카메라가 필요해 이 시험 범위 밖
            "--fetch-script", str(fake_fetch),
        ]
    )  # fmt: skip
    node = carnode.WatchOutCarNode(args)
    # 깊이 카메라 대신: 앞이 늘 비어 있다고 본다 (장애물 판단은 이 시험 범위 밖)
    node._sensor.latest = lambda: ObstacleReading(
        stamp=time.monotonic(), left_m=None, center_m=None, right_m=None, unknown_ratio=0.0
    )
    node.start_timers()
    node.start_mqtt()

    phone = Peer(port, "phone-1")
    arm = Peer(port, "arm-1")
    # 차의 첫 '대기 중'은 폰이 붙기 전에 나갈 수 있으니, 명령에 답하는지로 준비를 본다
    ready, t_start = None, time.monotonic()
    while ready is None and time.monotonic() - t_start < 10:
        ready = phone.wait_reply(phone.cmd("stop", source="button"), "idle", timeout=0.5)
    if ready is None:
        print("차 노드가 브로커에 붙지 않았습니다")
        return 2
    phone.start_pinging()
    time.sleep(0.5)

    test_ids(phone)
    test_arm_busy(phone, arm)
    test_stop_holds(phone)
    test_motion_timeout(phone)
    test_arm_timeout(phone, arm)
    test_show(phone, arm)
    test_fetch(phone, node)
    phone.stop_pinging()  # 끊김 시험은 다른 폰 하나만 붙은 것처럼
    time.sleep(1.2)
    test_phone_link_lost(port)
    phone.close()
    arm.close()
    extra = test_broker_drop(broker, port)

    for p in extra:
        p.close()
    node.close_mqtt()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n결과: {len(RESULTS) - len(failed)}/{len(RESULTS)} 통과")
    for name, _, detail in failed:
        print(f"  실패: {name} {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
