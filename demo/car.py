"""PC 데모 로봇카: 진짜 로봇카 대신 PC가 로봇카 역할을 한다 (#34, #78, #126).

폰·워치 데모를 로봇카 없이 끝까지 보여주기 위한 것이다. 메시지 형식은 demo/protocol.py를 따른다.

1. MQTT 브로커를 연다 (포트 1883).
2. 같은 Wi-Fi에 "나 여기 있어요"를 1초마다 방송한다 → 폰 앱의 '로봇카 찾기'에 나타난다.
3. 폰이 전달한 명령(워치 제스처 → 이리 와 등)을 받아 화면에 차가 할 동작을 보여준다.
4. 낙상 의심을 받으면: 다가가기 → 웹캠으로 사진 → 쓰러짐 확인(데모: 자동/질문)
   → 결과와 작은 사진을 폰에 돌려준다. **보호자 알림·문자는 폰이 보낸다** (#78, CLAUDE.md 팀 결정).
   119는 이 PC의 outbox 폴더에 시뮬레이션 기록만 남긴다.

실행 (저장소 폴더에서):
    demo\\.venv\\Scripts\\python -m demo.car
    demo\\.venv\\Scripts\\python -m demo.car --vision ask   # 쓰러짐 확인을 직접 y/n
    demo\\.venv\\Scripts\\python -m demo.car --vision deny  # 늘 '쓰러지지 않음'
    demo\\.venv\\Scripts\\python -m demo.car --vision none  # 늘 '판단 못 함' (checked:false, #257)

처음 실행하면 Windows 방화벽이 Python의 네트워크 허용을 물어본다. '허용'해야 폰이 접속할 수 있다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import threading
import time
from datetime import datetime
from pathlib import Path

import paho.mqtt.client as mqtt
from amqtt.broker import Broker

from demo import protocol
from demo.alert import Profile, compose_message, is_blocked
from demo.discovery import announce_forever, broker_config, local_ip
from demo.outbox import save_to_outbox

# ── 설정 ──────────────────────────────────────────────

HERE = Path(__file__).parent
OUTBOX = HERE / "outbox"
MOVE_DEMO_S = 4.0  # 데모: 명령을 받고 이만큼 뒤 '대기 중'으로 돌아간다
# --stop-reason 으로 멈춘 척할 때의 말 (#269, 실제 차 말의 흉내)
STOP_REASON_MSG = {
    "obstacle": "🚧 앞에 장애물이 있어 멈췄어요",
    "link_lost": "폰과 연결이 끊겨 멈췄어요",
    "timeout": "시간이 지나 멈췄어요",
    "lost_person": "주인을 놓쳐 멈췄어요",
    "beacon_not_found": "빛을 못 찾았어요. 워치나 폰 빛 신호를 켜고 다시 불러 주세요",
    "lost_object": "물건 위치를 놓쳐 멈췄어요",
    "out_of_reach": "물건이 팔이 닿는 자리에서 너무 벗어나 멈췄어요",
    "marker_not_found": "집 마커를 놓쳐서 멈췄어요",
    "sensor_unavailable": "사람 찾기 칩을 열지 못해 주인을 못 찾아요",
    "arm_no_reply": "팔 응답이 없어 멈췄어요",
    "grab_failed": "물건을 잡지 못했어요",
    "stop_unconfirmed": "팔이 멈췄는지 확인하지 못했어요",
    "estop": "강제 정지로 멈췄어요",
    "fall_check": "낙상 확인 중이라 멈춤만 받아요",
    "wheel_stuck": "바퀴가 막혀 멈췄어요",
}
DRIVE_HOLD_S = 0.5  # 조이스틱(drive, #205): 이만큼 안에 다음 drive가 없으면 조종이 끝난 것으로 본다
DRIVE_REPORT_GAP_S = 2.0  # 같은 답(장애물)은 이만큼에 한 번만


# ── 도우미 (로그·주소·설정 파일·방송) ──────────────────


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def load_config() -> dict:
    path = HERE / "config.json"
    if not path.exists():
        path = HERE / "config.example.json"
        log(f"⚠ demo/config.json 이 없어서 예시 설정을 씁니다 ({path.name})")
    return json.loads(path.read_text(encoding="utf-8"))


# ── 카메라 (사진은 이 PC 안에만) ──────────────────────


def capture_photo(path: Path) -> Path | None:
    """웹캠으로 사진을 한 장 찍는다. 카메라가 없으면 안내 그림을 만든다. (영상은 PC 안에만 저장)"""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(0)
    ok, frame = False, None
    if cap.isOpened():
        # 켜자마자 찍으면 노출이 안 맞아 까맣게 나온다. 1초쯤 버리고 찍는다.
        for _ in range(15):
            ok, frame = cap.read()
            time.sleep(0.05)
    cap.release()
    if not ok or frame is None:
        frame = np.zeros((360, 480, 3), dtype=np.uint8)
        cv2.putText(frame, "WatchOut demo (no camera)", (20, 180), 0, 0.8, (255, 255, 255), 2)
    cv2.putText(
        frame, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), (10, 25), 0, 0.6, (0, 0, 255), 2
    )
    cv2.imwrite(str(path), frame)
    return path


def small_jpeg(path: Path | None) -> bytes | None:
    """폰에 보낼 작은 사진 (320x240 JPEG). 응급 확정 때만 쓴다. 영상은 보내지 않는다."""
    if path is None or not path.exists():
        return None
    try:
        import cv2
    except ImportError:
        return None
    frame = cv2.imread(str(path))
    if frame is None:
        return None
    ok, buf = cv2.imencode(".jpg", cv2.resize(frame, (320, 240)), [cv2.IMWRITE_JPEG_QUALITY, 70])
    return buf.tobytes() if ok else None


# ── 데모 로봇카 ──────────────────────────────────────


class DemoCar:
    """MQTT로 폰과 이야기하는 가짜 로봇카: 명령은 화면에 보여 주고, 낙상 의심은 확인해서 답한다."""

    def __init__(self, args: argparse.Namespace, config: dict):
        self.args = args
        self.config = config
        self.car_id = args.id
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"car-{args.id}")
        self.client.on_connect = self._on_connect
        # 메시지 하나에서 예외가 나도 받는 스레드가 살아 있게 (그래야 그 뒤 '멈춰'를 받는다, #214)
        self.client.on_message = protocol.guard_callback(self._on_message, self._on_callback_error)
        self.busy = threading.Lock()
        self._drive_until = 0.0  # 조이스틱 조종이 이어지는 동안 (#205)
        self._blocked_said = 0.0
        # 🔁 다시 하기 (#269): 지금 하는 일, 멈춘 일과 멈춘 때·다시 할 수 있나
        self._task: protocol.Command | None = None
        self._stopped_task: protocol.Command | None = None
        self._stopped_at = 0.0
        self._stopped_retry = False
        # 보호자 응급 영상 (#200): --video면 웹캠으로 출동 영상·실시간 영상을 흉내 낸다
        self.video = None
        if getattr(args, "video", False):
            from demo.video_camera import DemoVideo

            # 보호자가 실시간 영상 화면 조이스틱을 밀면 폰과 같은 drive 명령으로 받는다 (#205)
            self.video = DemoVideo(OUTBOX / "video", on_drive=self._on_guardian_drive)

    # ---------- MQTT ----------

    def start(self) -> None:
        # 갑자기 죽으면 브로커가 {"online": false}를 붙인다 (유언, #126). 접속 전에 정해 둔다.
        protocol.set_online_will(self.client, self.car_id)
        protocol.use_mqtt_login(self.client)  # 환경변수에 아이디·비밀번호가 있으면 (#135)
        self.client.connect("127.0.0.1", self.args.port)
        self.client.loop_start()
        if self.video is not None:
            self.video.start()

    def stop(self) -> None:
        # 정상 종료에는 유언이 안 나가서 직접 "꺼져요"를 붙이고 나간다
        protocol.announce_offline(self.client, self.car_id)
        if self.video is not None:
            self.video.close()
        self.client.loop_stop()
        self.client.disconnect()

    def _on_callback_error(self, error: BaseException) -> None:
        log(f"⚠ 메시지 처리 중 오류 (계속 받습니다): {type(error).__name__}: {error}")

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        client.subscribe(protocol.cmd_topic(self.car_id), qos=1)
        client.subscribe(protocol.fall_topic(self.car_id), qos=1)
        if self.video is not None:
            client.subscribe(protocol.video_auth_topic(self.car_id), qos=1)
        protocol.publish_online(client, self.car_id, True)  # 출생 신고 (retained)
        self._status("idle", "대기 중")

    def _status(
        self, state: str, msg: str, reason: str | None = None, retry: bool | None = None
    ) -> None:
        payload = protocol.status(state, msg, reason=reason, retry=retry)
        self.client.publish(protocol.status_topic(self.car_id), payload, qos=1)

    def _on_message(self, client, userdata, message) -> None:
        if message.topic == protocol.cmd_topic(self.car_id):
            cmd = protocol.parse_command(message.payload)
            if cmd is not None:
                self._handle_command(cmd)
        elif message.topic == protocol.fall_topic(self.car_id):
            event = protocol.parse_fall(message.payload)
            if event is not None:
                # 낙상 처리는 오래 걸리므로 따로 돌린다 (그동안 '멈춰' 같은 명령도 받을 수 있게)
                threading.Thread(target=self._handle_fall, args=(event,), daemon=True).start()
        elif self.video is not None and message.topic == protocol.video_auth_topic(self.car_id):
            self.video.on_auth(message.payload)  # 토큰은 화면·로그에 찍지 않는다

    def _on_guardian_drive(self, payload: str) -> None:
        """보호자 조이스틱 (#205, cloud.remote_drive): MQTT로 온 명령과 똑같이 처리한다."""
        cmd = protocol.parse_command(payload)
        if cmd is not None:
            self._handle_command(cmd)

    # ---------- 명령 ----------

    def _handle_command(self, cmd: protocol.Command) -> None:
        if cmd.cmd == protocol.DRIVE_CMD:
            self._handle_drive(cmd)
            return
        self._drive_until = 0.0
        if cmd.cmd == protocol.RETRY_CMD:
            task = self._retry_task()
            if task is None:
                return
            cmd = task
        # 새로 시킨 일(멈춤 포함)이 오면 멈췄던 일은 잊는다: 다시 하기는 마지막 멈춤에만
        self._stopped_task = None
        self._task = None if cmd.cmd == "stop" else cmd
        who = f"제스처 '{cmd.gesture}'" if cmd.gesture else "버튼"
        icon = "🦾" if cmd.cmd == "grab" else "🚗"
        log(f"{icon} [{who}] {cmd.cmd} → {cmd.description}")
        state = "idle" if cmd.cmd == "stop" else "moving"
        if cmd.cmd == protocol.SHOW_CMD:
            state = protocol.SHOW_STATE  # 재롱잔치 (#252): 소리 안내가 재롱 소리를 낸다
        self._status(state, cmd.description)
        if state != "idle":
            # 데모: 몇 초 뒤 일을 마쳤다고 알린다. 상태가 계속 moving이면
            # 폰이 로봇카를 늘 "바쁨"으로 보고 "쿵!" 보러 오기(#45)를 보내지 않는다.
            # 낙상 확인 중(busy)이면 그 상태를 덮어쓰지 않는다.
            threading.Timer(MOVE_DEMO_S, self._done_moving).start()

    def _handle_drive(self, cmd: protocol.Command) -> None:
        """조이스틱 조종 (#205). 1초에 약 7번 오므로 처음에만 보여 주고 이어지는 동안은 조용히.
        --blocked-ahead면 앞으로 가려 할 때 실제 차처럼 "장애물 때문에 못 가요"로 답한다
        (폰 알림 시험)."""
        now = time.monotonic()
        vx = cmd.args.get("vx", 0)
        forward = isinstance(vx, int | float) and not isinstance(vx, bool) and vx > 0
        who = "보호자 조이스틱" if cmd.source == "guardian" else "조이스틱"
        if all(cmd.args.get(k, 0) == 0 for k in ("vx", "vy", "wz")):
            # 셋 다 0: 조종만 멈춘다 (보호자가 손을 뗌, #205). 실제 차의 plan_drive STOP과 같다
            if self._drive_until > now:
                log(f"🎮 [{who}] 손을 뗐어요 → 멈춤")
            self._drive_until = 0.0
            return
        if self.args.blocked_ahead and forward:
            if now - self._blocked_said >= DRIVE_REPORT_GAP_S:
                self._blocked_said = now
                log(f"🚧 [{who}] 앞으로 → {protocol.DRIVE_BLOCKED_MSG}")
                self._status("stopped", protocol.DRIVE_BLOCKED_MSG)
            return
        if now >= self._drive_until:
            log(
                f"🎮 [{who}] 조종 시작 (vx={cmd.args.get('vx')}, vy={cmd.args.get('vy')}, "
                f"wz={cmd.args.get('wz')})"
            )
            self._status("moving", cmd.description)
            threading.Timer(MOVE_DEMO_S, self._done_moving).start()
        self._drive_until = now + DRIVE_HOLD_S

    def _retry_task(self) -> protocol.Command | None:
        """🔁 다시 하기 (#269): 다시 할 일. 못 하면 까닭을 답하고 None.

        일하는 중(명령·낙상 확인)이면 지금 상태를 덮어쓰지 않게 그 상태로 답하고,
        멈춘 일이 없거나 retry:false로 멈췄거나 RETRY_VALID_S가 지났으면 받지 않는다.
        """
        if self.busy.locked():
            log("🔁 다시 하기 → 낙상 확인 중이라 받지 않아요")
            self._status("checking", "낙상 확인 중이라 다시 할 수 없어요", retry=False)
            return None
        if self._task is not None:
            log("🔁 다시 하기 → 지금 하는 일이 있어 받지 않아요")
            self._status("moving", "지금 하는 일이 있어 다시 할 수 없어요", retry=False)
            return None
        task = self._stopped_task
        if task is None or not self._stopped_retry:
            msg = "다시 할 일이 없어요" if task is None else "이 일은 다시 할 수 없어요"
        elif time.monotonic() - self._stopped_at > protocol.RETRY_VALID_S:
            msg = "멈춘 지 오래돼 다시 할 수 없어요. 새로 시켜 주세요"
        else:
            log(f"🔁 다시 하기 → {task.cmd}")
            return task
        log(f"🔁 다시 하기 → {msg}")
        self._stopped_task = None
        self._status("idle", msg, retry=False)
        return None

    def _done_moving(self) -> None:
        if self.busy.locked():
            return
        task, self._task = self._task, None
        reason = getattr(self.args, "stop_reason", None)
        if reason and task is not None:
            # --stop-reason: 일을 끝내지 못하고 멈춘 척 (폰 🔁 다시 하기 시험, #269)
            retry = reason not in protocol.NO_RETRY_REASONS
            log(f"⏸ 멈춤 ({reason}, 다시 하기 {'됨' if retry else '안 됨'})")
            self._stopped_task, self._stopped_at, self._stopped_retry = (
                task,
                time.monotonic(),
                retry,
            )
            # 낙상 확인으로 멈춘 일은 실제 차처럼 checking 상태로 알린다
            state = "checking" if reason == "fall_check" else "stopped"
            self._status(state, STOP_REASON_MSG.get(reason, reason), reason=reason, retry=retry)
            return
        # 재롱잔치는 실제 차(watchout_car_node)처럼 "재롱잔치 끝!"으로 끝낸다 (#252)
        done = task is not None and task.cmd == protocol.SHOW_CMD
        self._status("idle", protocol.SHOW_DONE_MSG if done else "대기 중")

    # ---------- 낙상 ----------

    def _handle_fall(self, event: protocol.FallEvent) -> None:
        # 확인 중에 온 낙상 의심은 버린다: 지금 하는 확인이 같은 사람을 카메라로 보므로
        # 뒤 것도 같이 확인된다 (2026-12-08 팀 결정, #181). 폰은 먼저 것의 결과로 둘 다 정리한다
        if not self.busy.acquire(blocking=False):
            log(f"⏭ 낙상을 확인하는 중이라 이번 신호({event.source})는 지금 확인으로 같이 봅니다")
            return
        try:
            self._check_fall(event)
        finally:
            self.busy.release()

    def _check_fall(self, event: protocol.FallEvent) -> None:
        """낙상 의심 하나를 확인하고 결과를 보낸다. busy를 잡은 쪽만 부른다.

        확인하다 오류가 나도 결과는 꼭 보낸다(#257): 안 보내면 폰은 5분 기다리다 잊고
        보호자는 아무것도 모른다.
        """
        sent = False
        try:
            log(f"🆘 낙상 의심 수신 (충격 {event.impact_g:.1f}g, {event.source})")
            if self.video is not None:
                self.video.on_fall()  # 출동 영상 녹화 시작 (확정이 아니면 지움)
            self._status("moving", "사용자에게 가는 중")
            log("🚗 사용자를 찾아 다가가는 중… (데모: 3초)")
            time.sleep(3)
            self._status("checking", "카메라로 확인 중")
            photo = capture_photo(OUTBOX / f"fall__{datetime.now():%Y%m%d-%H%M%S}.jpg")
            log(f"📷 사진: {photo if photo else '카메라 없음'}")
            confirmed = self._vision_check()
            if confirmed is None:
                log("❓ 카메라로 판단하지 못함 → 폰이 보호자에게 '확인 못 한 낙상 의심'으로 알림")
                if self.video is not None:
                    self.video.on_result(False)
                self._result(False, "로봇카가 카메라로 판단하지 못했어요", event, checked=False)
                sent = True
                return
            if not confirmed:
                log("👀 쓰러진 모습이 아님 → 알리지 않음 (사진도 보내지 않음)")
                if self.video is not None:
                    self.video.on_result(False)
                self._result(False, "쓰러진 모습이 보이지 않았어요", event)
                sent = True
                return
            moving = False  # 데모: 움직임 판단은 비전 AI(#46)가 맡는다
            log("✅ 쓰러짐 확인 → 폰에 결과·사진 전달 (보호자 알림·문자는 폰이 보냄)")
            self._simulate_119(event, photo, moving)
            self._result(True, "로봇카 카메라로 쓰러짐 확인", event, moving, small_jpeg(photo))
            sent = True
            if self.video is not None:
                self.video.on_result(True)
                log("📹 출동 영상 녹화 중 (낙상 신호부터 5분) — 폰이 토큰을 주면 서버에 올립니다")
        except Exception as e:  # 어떤 오류든 결과는 보낸다
            log(f"⚠ 낙상 확인 중 오류: {type(e).__name__}")
            if not sent:
                self._result(False, "로봇카가 확인하다 문제가 생겼어요", event, checked=False)
        finally:
            self._status("idle", "대기 중")

    def _vision_check(self) -> bool | None:
        """쓰러짐이면 True, 아니면 False, 판단하지 못했으면 None (#257)."""
        mode = self.args.vision
        if mode == "auto":
            log("🧠 쓰러짐 판단: (데모) 자동으로 '쓰러짐'")
            return True
        if mode == "deny":
            log("🧠 쓰러짐 판단: (데모) 자동으로 '아님'")
            return False
        if mode == "none":
            log("🧠 쓰러짐 판단: (데모) 판단하지 못함")
            return None
        try:
            answer = input("🧠 카메라에 쓰러진 사람이 보이나요? [y/n] ").strip().lower()
        except EOFError:  # 입력 창 없이 켬: 멈추지 않고 '판단 못 함'
            return None
        return answer.startswith("y")

    def _simulate_119(self, event: protocol.FallEvent, photo: Path | None, moving: bool) -> None:
        """119는 항상 시뮬레이션: outbox 폴더에 기록만 남긴다 (실제로 연락하지 않는다)."""
        cfg = self.config
        number = cfg.get("emergency_number", "119")
        if not is_blocked(number):
            log(f"⚠ emergency_number({number})가 긴급 번호가 아니에요. 그래도 기록만 남깁니다")
        text = compose_message(
            Profile(**cfg["user"]),
            datetime.fromtimestamp(event.ts / 1000) if event.ts else datetime.now(),
            event.impact_g,
            "로봇카 카메라로 쓰러짐 확인",
            moving=moving,
        )
        print("-" * 40 + "\n" + text + "\n" + "-" * 40, flush=True)
        path = save_to_outbox(OUTBOX, number, "119", text, photo)
        log(f"🚑 (시뮬레이션) 119 → {path.name}")

    def _result(
        self,
        confirmed: bool,
        msg: str,
        event: protocol.FallEvent,
        moving: bool | None = None,
        photo_jpeg: bytes | None = None,
        checked: bool = True,
    ) -> None:
        payload = protocol.fall_result(
            confirmed, msg, event=event, moving=moving, photo_jpeg=photo_jpeg, checked=checked
        )
        self.client.publish(protocol.fall_result_topic(self.car_id), payload, qos=1)


# ── 실행 ──────────────────────────────────────────────


async def run(args: argparse.Namespace) -> None:
    config = load_config()
    broker = Broker(broker_config(args.port))
    await broker.start()
    host = args.host or local_ip()
    # 같은 Wi-Fi에 데모카가 여러 대 켜져 있어도 폰 목록에서 구분되게 주소 끝자리를 붙인다 (#126)
    args.name = args.name or protocol.default_car_name(host)
    stop = threading.Event()
    threading.Thread(
        target=announce_forever, args=(args.id, args.name, host, args.port, stop), daemon=True
    ).start()
    car = DemoCar(args, config)
    car.start()
    log(f"🚗 '{args.name}' 준비 완료 — 브로커 {host}:{args.port}")
    log(f"   UDP 방송 포트 {protocol.DISCOVERY_PORT} 로 1초마다 알리는 중")
    log("   폰 앱: 🚗 로봇카 → 로봇카 찾기. 끝내려면 Ctrl+C")
    try:
        while True:
            await asyncio.sleep(1)
    finally:
        stop.set()
        car.stop()
        await broker.shutdown()


def main() -> None:
    parser = argparse.ArgumentParser(description="WatchOut 데모 로봇카 (PC)")
    parser.add_argument("--id", default="demo-car")
    parser.add_argument("--name", help="폰 목록 이름 (기본: '데모 로봇카(PC .68)'처럼 주소 끝자리)")
    parser.add_argument("--host", help="폰에 알려줄 이 PC 주소 (기본: 자동)")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument(
        "--vision",
        choices=["auto", "ask", "deny", "none"],
        default="auto",
        help="쓰러짐 확인 방식 (데모. 실제 비전 AI는 S2 담당 #46)",
    )
    parser.add_argument(
        "--blocked-ahead",
        action="store_true",
        help="조이스틱으로 앞으로 가려 하면 장애물 때문에 못 간다고 답한다 (폰 알림 시험, #205)",
    )
    parser.add_argument(
        "--stop-reason",
        choices=list(protocol.STOP_REASONS),
        help="명령을 받으면 끝내지 못하고 이 까닭으로 멈춘 척한다 (폰 🔁 다시 하기 시험, #269)",
    )
    parser.add_argument(
        "--video",
        action="store_true",
        help="보호자 응급 영상(#200) 흉내: 웹캠으로 출동 영상 녹화·실시간 영상 (서버 배포 뒤 동작)",
    )
    args = parser.parse_args()
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        log("끝")


if __name__ == "__main__":
    main()
