"""차 연결 창구 — 팔 프로그램이 차에게 하는 말은 여기로만 간다.

    car = FakeCar()        # 지금: 가짜 차 (시험용)
    car = Ros2Car()        # 실제 차: 자동차 Pi 의 ROS2 (controller/cmd_vel · /odom · /imu). 아래 설명 참고

차 좌표 (차 기준): x = 앞, y = 왼쪽, 회전 + = 왼쪽(반시계)
안전 규칙: 팔은 car.is_stopped() 가 True 일 때만 움직인다 (mission 이 지킴)
"""

import math
import time

MAX_V = 0.06  # 이 프로그램이 차에 요청하는 최대 속도 (m/s). 팀원 권장: 15cm 는 0.05 m/s 로 3초
MAX_W = 0.6  # 최대 회전 속도 (rad/s ≈ 34°/s)


class CarLink:
    """차가 해 줘야 하는 일 (실제 차 · 가짜 차가 같은 이름을 쓴다)"""

    def drive(self, vx, vy, wz, seconds):
        """vx 앞뒤, vy 옆(메카넘), wz 회전 으로 seconds 초 동안 움직인 뒤 멈춤"""
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    def is_stopped(self):
        """차가 '완전히 멈췄다' 고 확인해 줄 때만 True"""
        raise NotImplementedError


def _limit(vx, vy, wz):
    vx = max(-MAX_V, min(MAX_V, vx))
    vy = max(-MAX_V, min(MAX_V, vy))
    wz = max(-MAX_W, min(MAX_W, wz))
    return vx, vy, wz


class FakeCar(CarLink):
    """가짜 차: 움직임을 계산만 하고 기록한다. world(가상 세계)에 차 위치를 알려 준다"""

    def __init__(self, world=None, log=print, speedup=10.0):
        self.world = world  # 가상 세계 (물체 · 사람 위치를 차 움직임에 맞춰 바꿈)
        self.log = log
        self.speedup = speedup  # 시험을 빨리 돌리려고 시간을 줄임
        self.moving = False

    def drive(self, vx, vy, wz, seconds):
        vx, vy, wz = _limit(vx, vy, wz)
        self.moving = True
        if self.world:
            self.world.move_car(vx * seconds, vy * seconds, wz * seconds)
        time.sleep(seconds / self.speedup)
        self.stop()

    def stop(self):
        self.moving = False

    def is_stopped(self):
        return not self.moving


# ── 실제 차 (자동차 Pi, ROS2 Humble) ────────────────────────────────────
# 팀원 확인 (2026-11-30): 차는 '마지막으로 받은 속도' 를 계속 유지한다. 프로그램이 죽어도 계속 굴러감!
#   → 움직이는 동안 속도를 계속 보내고, 끝나면 반드시 0 을 여러 번 보낸다 (오류 · Ctrl+C · 종료 때도)
#   /odom 은 '보낸 명령' 으로 계산한 값 → 참고만. 실제로 멈췄는지는 /imu 가 조용해졌는지로 본다
SEND_HZ = 15  # 움직이는 동안 1초에 몇 번 속도를 보내나 (0.067초마다. 감시 프로그램은 0.5초 끊기면 멈춤 → 넉넉)
ZERO_REPEAT = 3  # 멈출 때 0 을 몇 번 보내나 (하나가 빠져도 멈추게)
ODOM_STILL_V, ODOM_STILL_W = 0.01, 0.02  # odom 속도가 이보다 작으면 '명령상 멈춤' (m/s, rad/s)
DATA_MAX_AGE = 1.0  # IMU · odom 이 이 초 넘게 안 오면 '모름' = 멈췄다고 보지 않음 (안전 쪽)


def adjust_speed(vx, vy, wz, seconds, min_v=None):
    """속도 제한 + 너무 느린 속도 보정. 0.03 m/s 보다 느리면 바퀴가 안 돈다(팀원 시험)
    → 가야 할 거리(속도 × 시간)는 그대로 두고, 속도를 올리고 시간을 줄인다"""
    import config

    min_v = config.CAR_MIN_V if min_v is None else min_v
    vx, vy, wz = _limit(vx, vy, wz)
    v = math.hypot(vx, vy)
    if 0 < v < min_v and wz == 0:
        k = min_v / v
        vx, vy, seconds = vx * k, vy * k, seconds / k
    return vx, vy, wz, seconds


class ImuQuiet:
    """IMU 가 '조용한가' (= 차가 실제로 멈췄나) 판단. 최근 window 초 동안
    ① 회전 속도가 작고 ② 가속도가 앞뒤 · 좌우 · 위아래 '각 방향' 으로 거의 안 흔들려야 조용.
    (크기만 보면 좌우로 흔들릴 때 크기가 같아 놓친다 → 방향별로 봄). 데이터가 끊기면 조용하지 않다고 봄"""

    def __init__(self, window=0.3, gyro=None, acc_std=None, max_age=DATA_MAX_AGE, min_samples=5):
        import config

        self.window, self.max_age, self.min_samples = window, max_age, min_samples
        self.gyro = config.IMU_QUIET_GYRO if gyro is None else gyro
        self.acc_std = config.IMU_QUIET_ACC_STD if acc_std is None else acc_std
        self.samples = []  # (시각, 회전 속도 크기, (가속도 x, y, z))

    def add(self, t, gyro_xyz, acc_xyz):
        self.samples.append((t, math.sqrt(sum(g * g for g in gyro_xyz)), tuple(acc_xyz)))
        self.samples = [
            s for s in self.samples if t - s[0] <= max(self.window, 1.0)
        ]  # 오래된 것 버림

    def status(self, now):
        """→ (조용한가, 설명, 최대 회전 속도, 가속도 흔들림)"""
        if not self.samples or now - self.samples[-1][0] > self.max_age:
            return False, "IMU 데이터 없음", None, None
        recent = [s for s in self.samples if now - s[0] <= self.window]
        if len(recent) < self.min_samples:
            return False, "IMU 데이터 부족", None, None
        g = max(s[1] for s in recent)
        std = 0.0
        for axis in range(3):  # 앞뒤 · 좌우 · 위아래 중 가장 많이 흔들린 방향
            vals = [s[2][axis] for s in recent]
            mean = sum(vals) / len(vals)
            std = max(std, math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals)))
        if g >= self.gyro:
            return False, f"돌고 있음 ({g:.3f} rad/s)", g, std
        if std >= self.acc_std:
            return False, f"흔들림 ({std:.3f} m/s²)", g, std
        return True, "조용함", g, std


# ── 팀 명령 형식 (#34, 팀 리포 CLAUDE.md) — #82 바퀴 노드에 MQTT 로 요청 ───────────
MOVE_FWD_MAX_CM, MOVE_BACK_MAX_CM, TURN_MAX_DEG = (
    100,
    30,
    180,
)  # #82 상한 (앞 ≤100cm, 뒤 ≤30cm, 회전 ≤180°)


def team_commands(dx_m, dy_m, dyaw_rad, source="arm"):
    """팔이 원하는 움직임 (m, m, rad) → 팀 형식 명령 목록 (cm, 도). 순서: 돌기 → 앞뒤 → 옆.
    1cm · 1° 보다 작은 것은 보내지 않는다 (바퀴가 거의 안 움직임). 명령마다 id 를 붙여 '끝났다' 답을 받는다"""
    import uuid

    out = []
    deg = max(-TURN_MAX_DEG, min(TURN_MAX_DEG, math.degrees(dyaw_rad)))
    fwd = max(-MOVE_BACK_MAX_CM, min(MOVE_FWD_MAX_CM, dx_m * 100))
    side = dy_m * 100
    if abs(deg) >= 1:
        out.append({"cmd": "turn", "angle_deg": round(deg, 1)})  # 왼쪽 +
    if abs(fwd) >= 1:
        out.append({"cmd": "move", "dist_cm": round(fwd, 1)})  # 앞 +
    if abs(side) >= 1:
        out.append(
            {"cmd": "strafe", "dist_cm": round(side, 1)}
        )  # 왼쪽 + (팀원 제안, #82 에 추가 예정)
    for c in out:
        c.update({"source": source, "ts": int(time.time() * 1000), "id": uuid.uuid4().hex[:8]})
    return out


class MqttCarLink:
    """차 Pi 의 MQTT 우체국(mosquitto)으로 #82 노드에 명령을 보내고, status 답을 듣는다.
    paho-mqtt 는 차 컨테이너에 있음 (팀 문서: pip install paho-mqtt==2.2.0)"""

    def __init__(self, log=print):
        import threading

        import paho.mqtt.client as mqtt

        import config

        self.log = log
        self.cmd_topic = f"watchout/cars/{config.CAR_ID}/cmd"
        self.status_topic = f"watchout/cars/{config.CAR_ID}/status"
        self._cv = threading.Condition()
        self.statuses = []  # 받은 status 답 (순서 번호, 내용) — 최근 50개만
        self._seq = 0  # 받은 답에 붙이는 순서 번호 (시계는 너무 거칠어서 안 씀)
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="mobile_arm")
        if config.CAR_MQTT_USER:  # 브로커에 비밀번호를 걸었으면 (환경변수에서만 읽음)
            self.client.username_pw_set(config.CAR_MQTT_USER, config.CAR_MQTT_PASS)
        self.client.on_message = self._on_message
        self.client.connect(config.CAR_MQTT_HOST, config.CAR_MQTT_PORT, keepalive=30)
        self.client.subscribe(self.status_topic, qos=1)
        self.client.loop_start()  # 뒤에서 계속 받기

    def _on_message(self, client, userdata, msg):
        import json

        try:
            data = json.loads(msg.payload)
        except ValueError:
            return
        if isinstance(data, dict):
            with self._cv:
                self._seq += 1
                self.statuses = (self.statuses + [(self._seq, data)])[-50:]
                self._cv.notify_all()

    def send(self, cmd):
        """명령 보내기 → 보내기 직전까지 받은 답의 번호 (이보다 큰 번호 = 보낸 '뒤에' 온 답)"""
        import json

        with self._cv:
            seen = self._seq
        self.client.publish(self.cmd_topic, json.dumps(cmd, ensure_ascii=False), qos=1)
        return seen

    def wait_done(self, cmd, timeout, after=0):
        """명령이 끝났나 기다림 → (끝남, 차가 보낸 말). after = send() 가 돌려준 번호.
        ① 같은 id 로 state=idle 답 (팀원이 추가 예정) ② 아직 id 답이 없으면: 보낸 '뒤에' 온 idle 답
           (다 움직였거나, 못 하는 명령이라 거절한 경우. 예: strafe 가 #82 에 아직 없을 때)"""
        deadline = time.time() + timeout
        with self._cv:
            while time.time() < deadline:
                for n, s in self.statuses:
                    if n <= after or s.get("state") != "idle":
                        continue
                    if s.get("id") in (None, cmd["id"]):  # 다른 명령의 id 답은 무시
                        return True, s.get("msg", "")
                self._cv.wait(timeout=0.1)
        return False, "시간 초과"

    def close(self):
        self.client.loop_stop()
        self.client.disconnect()


class Ros2Car(CarLink):
    """자동차 Pi 의 ROS2 로 차를 움직이고, 멈췄는지 확인한다 (도커 h1-car 안에서).

        car = Ros2Car()                       # 읽기만 (odom · imu). 차를 절대 안 움직임
        car = Ros2Car(allow_drive=True)       # 움직이기 허용 — 스크립트가 사용자 확인(Enter)을 받은 뒤에만!

    mode "direct"(개발): controller/cmd_vel 로 직접. 팀원 시험 노드 · #82 바퀴 노드가 꺼져 있어야 함
    mode "request"(제품): #82 바퀴 노드에 팀 형식(#34) move · turn · strafe 를 MQTT 로 요청 (team_commands)
    allow_drive 가 기본 False 인 이유: 같은 와이파이 · 같은 ROS_DOMAIN_ID 의 다른 Pi(보관용 Pi 등)에서
    이 코드를 실수로 돌려도 차가 움직이지 않게."""

    def __init__(self, allow_drive=False, mode=None, log=print, discover_s=1.0):
        import atexit
        import signal
        import sys
        import threading

        from nav_msgs.msg import Odometry
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import Imu

        import config
        from ros_common import ros_node

        self.cfg, self.log = config, log
        self.mode = mode or config.CAR_MODE
        self.allow_drive = allow_drive
        self._lock = threading.Lock()
        self.imu = ImuQuiet()
        self.odom = None  # (받은 시각, vx, vy, wz)
        self.moving = False
        self.ever_drove = False  # 한 번이라도 움직였나 (안 움직였으면 끝날 때 0 도 안 보냄)
        self.last_zero = 0.0  # 마지막으로 0 을 보낸(또는 움직임이 끝난) 시각
        self.request_until = 0.0  # request 모드: 요청한 움직임이 끝날 예상 시각
        self._pub = None  # direct 모드: cmd_vel 보내는 곳
        self._mqtt = None  # request 모드: #82 노드에 요청 보내는 곳
        self.node, self._stop_ros = ros_node("mobile_arm_car")
        self.node.create_subscription(
            Odometry, config.CAR_ODOM_TOPIC, self._on_odom, qos_profile_sensor_data
        )
        self.node.create_subscription(
            Imu, config.CAR_IMU_TOPIC, self._on_imu, qos_profile_sensor_data
        )
        if allow_drive:
            if self.mode == "direct":
                from geometry_msgs.msg import Twist

                self._Twist = Twist
                self._pub = self.node.create_publisher(Twist, config.CAR_CMD_TOPIC, 10)
            else:
                self._mqtt = MqttCarLink(log=log)  # #82 노드에 MQTT 로 요청
            atexit.register(self.close)  # 프로그램이 끝날 때도 0 보내기
            try:  # 'kill'(SIGTERM) 로 꺼질 때도 0 보내기
                signal.signal(signal.SIGTERM, lambda *_: (self.close(), sys.exit(1)))
            except ValueError:  # 메인 스레드가 아니면 못 씀 (괜찮음)
                pass
        time.sleep(discover_s)  # 다른 노드(차 · 다른 퍼블리셔)를 찾는 시간

    # ── 받기 ────────────────────────────────────────────────────────────
    def _on_odom(self, msg):
        t = msg.twist.twist
        self.odom = (time.time(), t.linear.x, t.linear.y, t.angular.z)

    def _on_imu(self, msg):
        g, a = msg.angular_velocity, msg.linear_acceleration
        with self._lock:
            self.imu.add(time.time(), (g.x, g.y, g.z), (a.x, a.y, a.z))

    # ── 확인 ────────────────────────────────────────────────────────────
    def other_publishers(self):
        """controller/cmd_vel 에 속도를 보내는 '다른' 프로그램 수 (팀원 시험 노드 · #82 노드).
        이 프로그램 자신과 팀원 감시 프로그램(cmd_vel_watchdog: 평소엔 안 보내고 지켜만 봄)은 뺀다"""
        skip = {self.node.get_name(), *self.cfg.CAR_IGNORE_PUBLISHERS}
        infos = self.node.get_publishers_info_by_topic(self.cfg.CAR_CMD_TOPIC)
        return sum(1 for i in infos if i.node_name not in skip)

    def publisher_names(self):
        """controller/cmd_vel 에 보내는 노드 이름들 (화면 확인용)"""
        return [i.node_name for i in self.node.get_publishers_info_by_topic(self.cfg.CAR_CMD_TOPIC)]

    def stop_status(self):
        """→ (멈췄나, 이유) — 화면 출력 · 임계값 조정용"""
        now = time.time()
        if self.moving:
            return False, "움직이는 중"
        if now - self.last_zero < self.cfg.CAR_SETTLE_S or now < self.request_until:
            return False, "멈춘 직후 기다리는 중"
        if self.odom is None or now - self.odom[0] > DATA_MAX_AGE:
            return False, "odom 데이터 없음"
        _, vx, vy, wz = self.odom
        if math.hypot(vx, vy) > ODOM_STILL_V or abs(wz) > ODOM_STILL_W:
            return False, f"odom 상 움직이는 중 ({vx:.2f}, {vy:.2f}, {wz:.2f})"
        with self._lock:
            quiet, why, _, _ = self.imu.status(now)
        return quiet, why

    def is_stopped(self):
        return self.stop_status()[0]

    # ── 움직이기 ────────────────────────────────────────────────────────
    def drive(self, vx, vy, wz, seconds):
        if not self.allow_drive:
            raise PermissionError(
                "차 움직이기가 허용되지 않았습니다 (Ros2Car(allow_drive=True) + 사용자 확인 필요)"
            )
        vx, vy, wz, seconds = adjust_speed(vx, vy, wz, seconds)
        if self.mode != "direct":
            return self._request(vx * seconds, vy * seconds, wz * seconds, seconds)
        others = self.other_publishers()
        if others > 0:  # 다른 프로그램도 속도를 보내는 중 → 명령이 섞이면 위험
            raise RuntimeError(
                f"{self.cfg.CAR_CMD_TOPIC} 에 다른 프로그램이 {others}개 있습니다 "
                "(팀원 시험 노드 · #82 바퀴 노드를 먼저 끄기)"
            )
        self.moving = self.ever_drove = True
        try:
            end = time.time() + seconds
            while time.time() < end:  # 계속 보냄 (한 번만 보내면 놓칠 수 있음)
                self._send(vx, vy, wz)
                time.sleep(1.0 / SEND_HZ)
        finally:  # 오류 · Ctrl+C 가 나도 반드시 멈춤
            self.stop()

    def _send(self, vx, vy, wz):
        msg = self._Twist()
        msg.linear.x, msg.linear.y, msg.angular.z = float(vx), float(vy), float(wz)
        self._pub.publish(msg)

    def _request(self, dx, dy, dyaw, seconds):
        """#82 바퀴 노드에 팀 형식(#34)으로 '돌기 → 앞뒤 → 옆' 을 하나씩 요청하고, 끝났다는 답을 기다린다.
        답이 시간 안에 안 오면 stop 을 보내고 그만둔다 (임무는 다음 단계에서 다시 보고 판단)"""
        self.ever_drove = True
        for cmd in team_commands(dx, dy, dyaw):
            self.moving = True
            seen = self._mqtt.send(cmd)
            done, msg = self._mqtt.wait_done(cmd, timeout=seconds + 5.0, after=seen)
            self.moving = False
            self.last_zero = time.time()
            if not done:
                self.log(f"  ⚠ 차가 '{cmd['cmd']}' 를 시간 안에 안 끝냄 → 멈춤 요청")
                self.stop()
                return
            if msg:
                self.log(f"  차: {msg}")

    def stop(self):
        if not self.ever_drove or (self._pub is None and self._mqtt is None):
            self.moving = False  # 한 번도 안 움직였으면 아무것도 안 보냄 (다른 노드 방해 X)
            return
        for _ in range(ZERO_REPEAT):
            if self.mode == "direct":
                self._send(0.0, 0.0, 0.0)
            else:
                self._mqtt.send({"cmd": "stop", "source": "arm", "ts": int(time.time() * 1000)})
            time.sleep(0.05)
        self.moving = False
        self.last_zero = time.time()

    def close(self):
        """끝내기: (움직인 적 있으면) 0 보내고 ROS2 정리. 여러 번 불러도 안전"""
        if self._stop_ros is None:
            return
        try:
            self.stop()
        finally:
            if self._mqtt is not None:
                self._mqtt.close()
                self._mqtt = None
            self._stop_ros()
            self._stop_ros = None


def bearing_deg(x, y):
    """차 기준 점 (x, y) 의 방향 (도). + = 왼쪽"""
    return math.degrees(math.atan2(y, x))
