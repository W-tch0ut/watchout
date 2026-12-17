"""로봇카 OLED 얼굴을 MQTT 방송에 붙인다. 라즈베리파이 **본체**(도커 밖)에서 실행한다.

    python -m oled.mqtt_face            # 우리 차: 2.42인치 SSD1309, bitbang 핀

voice/mqtt_listener.py와 같은 방식이다. 차 노드(도커 안)가 보내는 상태(watchout/cars/{id}/status)와
살아 있음(.../online), 배터리(.../battery, car/battery_mqtt_node.py)를 따로 듣고 화면만
바꾼다. 그래서
- 주행 코드를 고치지 않고, 도커에 SPI·GPIO 장치를 넘기지 않아도 된다.
- 이 프로그램이 멈추거나 화면이 고장 나도 주행에는 영향이 없다.

표정은 차가 실제로 하고 있는 일(상태)을 따른다. 그 밖에 듣는 것 (#308):
- 차 → 팔 명령(arm/cmd)의 release·grab·stop·camera와 팔 답(arm/status)의 done: 팔이 물건을
  다 내밀었다는 소식이 따로 없어서 release부터 시간을 재어 "가져가 주세요"를 띄우고, grab 동안
  "집는 중", 차가 손목 카메라를 켜 둔 동안 보호자 카메라 그림을 얹는다(녹화 중에는 얹지 않음).
- 폰 명령(cmd): 조이스틱 drive의 속도(조종 중 눈이 가는 쪽으로 쏠림)와 명령 이름. 일하던 중
  잠깐 온 idle은 앞 모습을 두는데(FaceModel IDLE_HOLD_S), stop이면 바로 쉬는 중, grab(물어와)이면
  건네기가 끝날 때까지 쉬는 중을 가린다.
- 낙상 신호(fall): 곧 켜지는 손목 카메라가 출동 영상 녹화인지 가른다.
받은 메시지 내용은 로그에 출력하지 않는다.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import signal
import sys
import threading
import time

from demo import protocol
from oled.face import DOCKED, DRIVING_STATE, HOME_STATE, REASON_LOOKS, REASON_PREFIX, FaceModel

FPS = 10  # 화면을 확인하는 횟수(초당). 바뀐 때만 실제로 그린다.

# ("state", "moving"), ("online", True), ("battery", 64),
# ("handover", "id"), ("grab", "id"), ("arm_done", ("id", "released")), ("arm_stop", None),
# ("arm_alive", None),
# ("camera", True), ("fall", None), ("drive", (vx, vy, wz)), ("command", "stop")
Event = tuple[str, object]

# 차 노드는 이리 와·물어와의 주인 찾기, 집 마커 찾기 동안에도 state를 "moving"으로 보내고
# msg("주인을 찾는 중이에요" 등)로만 알린다. 이 글자가 있으면 "찾는 중" 표정을 보인다
# (2026-12-15 사용자: 사람 찾을 때 "가는 중"이 떴음). 차 노드·폰은 바꾸지 않는다.
SEARCH_WORD = "찾"
# 집 가기가 끝나 집에 들어가 서면 차 노드가 보내는 말 (car/home_return.py finish_message("docked"))
DOCKED_WORDS = "집에 도착"
DRIVE_WORDS = "조종 중"  # car/motion.py DRIVE_LABEL "🎮 조종 중"
HOME_WORD = "집"  # 집 가기 중 msg ("집으로 돌아가요", "집 앞으로 가는 중" 등, car/home_return.py)

# 멈춘 까닭 (#269): 차가 status에 reason을 넣으면 그것을 쓴다. 지금 차 노드는 아직 reason을
# 보내지 않으므로(2026-12-16) 멈출 때의 msg 글자로 어림한다. 위에서부터 먼저 맞는 것을 쓴다.
# (글자, 까닭). 글자는 car/ 의 finish 말들(approach_policy·owner_call·owner_approach·
# object_approach·home_return·link_guard)에서 왔다.
REASON_WORDS: tuple[tuple[str, str], ...] = (
    ("강제 정지", "estop"),
    ("와이파이가 끊겨", "wifi_lost"),
    ("연결이 끊겨", "link_lost"),
    ("빛을 못 찾", "beacon_not_found"),
    ("주인을 놓쳐", "lost_person"),
    ("사람을 못 찾", "lost_person"),
    ("팔 응답이 없", "arm_no_reply"),
    ("팔이 응답하지", "arm_no_reply"),
    ("팔이 닿는 자리에서", "out_of_reach"),
    ("물건 위치를 놓쳐", "lost_object"),
    ("물건을 못 찾", "lost_object"),
    ("못 잡았", "grab_failed"),
    ("집을 못 찾", "marker_not_found"),
    ("집 마커를 놓쳐", "marker_not_found"),
    ("똑바로 못 섰", "marker_not_found"),
    ("막혀", "obstacle"),
    ("장애물", "obstacle"),
    ("시간이 다 돼", "timeout"),
    ("오래 걸려", "timeout"),
    ("시간이 지나", "timeout"),
)
# 이 상태일 때만 까닭을 본다 (일하는 중의 msg는 까닭이 아니다)
REASON_STATES = ("idle", "stopped")


def parse_message(topic: str, payload: bytes, car_id: str) -> Event | None:
    """MQTT 메시지 하나 → 사건. 다른 차, 깨진 JSON, 모르는 토픽은 None."""
    if topic == protocol.battery_topic(car_id):
        percent = protocol.parse_battery(payload)
        return None if percent is None else ("battery", percent)
    if topic == protocol.online_topic(car_id):
        online = protocol.parse_online(payload)
        return None if online is None else ("online", online)
    if topic == protocol.arm_cmd_topic(car_id):
        return _parse_arm_cmd(payload)
    if topic == protocol.cmd_topic(car_id):
        return _parse_command(payload)
    if topic == protocol.fall_topic(car_id):
        return None if protocol.parse_fall(payload) is None else ("fall", None)
    if topic == protocol.arm_status_topic(car_id):
        arm = protocol.parse_arm_status(payload)
        if arm is None:
            return None
        if arm.state != "done":
            return ("arm_alive", None)  # ready·working: 팔 서비스가 켜져 있다
        return ("arm_done", (arm.cmd_id, arm.result))
    if topic != protocol.status_topic(car_id):
        return None
    try:
        message = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(message, dict) or not isinstance(message.get("state"), str):
        return None
    state = message["state"]
    text = message.get("msg")
    text = text if isinstance(text, str) else ""
    if state == "moving":
        if DRIVE_WORDS in text:
            return ("state", DRIVING_STATE)
        if SEARCH_WORD in text:
            return ("state", "searching")
        if HOME_WORD in text:
            return ("state", HOME_STATE)
    if state == "arrived" and DOCKED_WORDS in text:
        return ("state", DOCKED)  # 잠깐 "도착!" 뒤 쉬는 중 (FaceModel.look)
    if state in REASON_STATES:
        reason = stop_reason(message.get("reason"), text)
        if reason is not None:
            return ("state", REASON_PREFIX + reason)
    return ("state", state)


def stop_reason(reason: object, text: str) -> str | None:
    """멈춘 까닭: 차가 보낸 reason이 있으면 그것, 없으면 msg 글자로 어림. 모르면 None."""
    if isinstance(reason, str) and reason in REASON_LOOKS:
        return reason
    for word, guess in REASON_WORDS:
        if word in text:
            return guess
    return None


def _parse_command(payload: bytes) -> Event | None:
    """폰(또는 차 쪽 도구) → 차 명령. drive는 속도(앞 +·왼쪽 +·왼쪽 돌기 +), 나머지는 이름만."""
    command = protocol.parse_command(payload)
    if command is None:
        return None
    if command.cmd != "drive":
        return ("command", command.cmd)  # stop: 쉬는 중을 바로, grab: 물어와 중 쉬는 중 가림
    speeds = []
    for key in ("vx", "vy", "wz"):
        value = command.args.get(key, 0.0)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            value = 0.0
        speeds.append(float(value))
    return ("drive", tuple(speeds))


def _parse_arm_cmd(payload: bytes) -> Event | None:
    """차 → 팔 명령 중 release(건네기 시작)와 stop(멈춤)만 본다. 나머지(camera 등)는 None."""
    try:
        message = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(message, dict):
        return None
    cmd_id = message.get("id")
    cmd_id = cmd_id if isinstance(cmd_id, str) else None
    cmd = message.get("cmd")
    if cmd == "release":
        return ("handover", cmd_id)
    if cmd == "grab":
        return ("grab", cmd_id)
    if cmd == "stop":
        return ("arm_stop", None)
    if cmd == "camera" and message.get("source") == "car":
        return _parse_camera(message)
    return None


def _parse_camera(message: dict) -> Event | None:
    """차가 보낸 손목 카메라 켜기·끄기 (protocol.arm_camera). 상황판 켜기(source 없음)는 뺀다.

    녹화·보호자 실시간은 자동 밝기("auto")로 켠다. 노출 숫자를 적은 켜기는 이리 와 빛 찾기라
    사람을 찍어 내보내지 않으므로 녹화 표시를 하지 않는다.
    """
    on = message.get("on")
    if on is False:
        return ("camera", False)
    if on is True and message.get("exposure") == protocol.ARM_EXPOSURE_AUTO:
        return ("camera", True)
    return None


def apply(model: FaceModel, event: Event | None) -> None:
    if event is None:
        return
    kind, value = event
    if kind == "state":
        model.on_state(str(value))
    elif kind == "online":
        model.on_online(bool(value))
    elif kind == "battery" and isinstance(value, int):
        model.on_battery(value)
    elif kind == "handover":
        model.on_handover(value if isinstance(value, str) else None)
    elif kind == "arm_alive":
        model.on_arm_alive()
    elif kind == "arm_done" and isinstance(value, tuple) and len(value) == 2:
        model.on_arm_alive()  # 답도 팔 서비스가 켜져 있다는 소식
        cmd_id, result = value
        model.on_arm_done(cmd_id if isinstance(cmd_id, str) else None, result)
    elif kind == "arm_stop":
        model.on_arm_stop()
    elif kind == "grab":
        model.on_grab(value if isinstance(value, str) else None)
    elif kind == "camera":
        model.on_camera(bool(value))
    elif kind == "fall":
        model.on_fall()
    elif kind == "command":
        model.on_command(str(value))
    elif kind == "drive" and isinstance(value, tuple) and len(value) == 3:
        model.on_drive(*value)


def topics(car_id: str) -> list[tuple[str, int]]:
    """구독할 토픽. online은 retained라서 접속하자마자 차가 켜져 있는지 안다.

    배터리는 10초마다 새로 오므로 qos 0 (car/battery_mqtt_node.py).
    """
    return [
        (protocol.status_topic(car_id), 1),
        (protocol.online_topic(car_id), 1),
        (protocol.battery_topic(car_id), 0),
        (protocol.arm_cmd_topic(car_id), 1),  # 건네기·집기 시작, 멈춤, 손목 카메라
        (protocol.arm_status_topic(car_id), 1),  # 팔이 끝냄
        (protocol.fall_topic(car_id), 1),  # 낙상 신호 (녹화 가르기)
        (protocol.cmd_topic(car_id), 0),  # 명령 이름(멈춤·물어와)·조이스틱 drive 속도
    ]


def report_callback_error(error: BaseException) -> None:
    """콜백에서 난 예외를 남긴다. 메시지 내용은 찍지 않는다 (예외 종류와 글만)."""
    print(f"[OLED] 메시지 처리 중 오류, 계속 듣습니다: {type(error).__name__}: {error}")


# 팔 서보 보드 USB (arm/arm_port.py와 같은 이름): udev 고정 이름 /dev/so_arm, 없으면 일련번호로
# 리눅스가 만든 /dev/serial/by-id/*_<일련번호>-if*. 팔 서비스는 USB를 뽑아도 ready를 계속 보내므로
# (2026-12-17 실물) OLED가 보드가 꽂혀 있는지 직접 본다. 팔을 바꾸면 MOBILE_ARM_SERIAL로 고친다.
ARM_SERIAL = os.environ.get("MOBILE_ARM_SERIAL", "5AAF218605")
ARM_USB_CHECK_S = 1.0  # 이만큼마다 팔 보드가 꽂혀 있는지 본다


def arm_usb_present(serial: str = ARM_SERIAL) -> bool | None:
    """팔 보드가 꽂혀 있나. 리눅스가 아니면(볼 수 없음) None."""
    if not sys.platform.startswith("linux"):
        return None
    if os.path.exists("/dev/so_arm"):
        return True
    return bool(glob.glob(f"/dev/serial/by-id/*_{serial}-if*"))


def run_screen(
    model: FaceModel, screen, stop: threading.Event, clock=time.monotonic, arm_usb=None
) -> None:
    """stop이 켜질 때까지 FPS마다 지금 화면을 만들어 보여 준다.
    arm_usb가 있으면 ARM_USB_CHECK_S마다 불러 팔 보드가 꽂혀 있는지 모델에 알린다."""
    start = clock()
    checked_at: float | None = None
    while not stop.is_set():
        now = clock()
        if arm_usb is not None and (checked_at is None or now - checked_at >= ARM_USB_CHECK_S):
            model.on_arm_usb(arm_usb())
            checked_at = now
        screen.show(model.frame(now - start))
        stop.wait(1 / FPS)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="로봇카 OLED 얼굴: MQTT 상태 → OLED")
    p.add_argument("--id", default="wo-pi", help="차 id (차 노드의 --id와 같게)")
    p.add_argument("--mqtt-host", default="127.0.0.1")
    p.add_argument("--mqtt-port", type=int, default=1883)
    p.add_argument(
        "--driver",
        default="ssd1309",
        choices=["ssd1306", "sh1106", "ssd1309"],
        help="화면 칩: ssd1306(0.96인치), sh1106(1.3인치), ssd1309(2.42인치, 우리 차)",
    )
    p.add_argument(
        "--bus",
        default="bitbang",
        choices=["bitbang", "spi", "i2c"],
        help="연결 방식: bitbang(우리 차, GPIO 직접), spi(하드웨어 SPI0), i2c",
    )
    p.add_argument("--dc", type=int, default=None, help="DC 핀 GPIO (기본 bitbang 16, spi·i2c 24)")
    p.add_argument("--rst", type=int, default=25, help="RST(RES) 핀 GPIO 번호")
    p.add_argument("--sck", type=int, default=26, help="bitbang SCK 핀 GPIO 번호")
    p.add_argument("--sda", type=int, default=6, help="bitbang SDA 핀 GPIO 번호")
    p.add_argument("--cs-pin", type=int, default=5, help="bitbang CS 핀 GPIO 번호")
    p.add_argument("--cs", type=int, default=0, help="spi CS: 0=CE0(GPIO8), 1=CE1(GPIO7)")
    p.add_argument("--rotate", type=int, default=0, choices=[0, 1, 2, 3], help="2 = 180도 뒤집기")
    p.add_argument("--spi-hz", type=int, default=8_000_000, help="spi 속도(Hz). 안 나오면 1000000")
    p.add_argument(
        "--i2c-address", type=lambda s: int(s, 0), default=0x3C, help="I2C 주소 (0x3c 또는 0x3d)"
    )
    args = p.parse_args(argv)

    import paho.mqtt.client as mqtt

    from oled.display import OledScreen

    screen = OledScreen.open(
        args.driver,
        cs=args.cs,
        dc=args.dc,
        rst=args.rst,
        rotate=args.rotate,
        spi_hz=args.spi_hz,
        bus=args.bus,
        i2c_address=args.i2c_address,
        sck=args.sck,
        sda=args.sda,
        cs_pin=args.cs_pin,
    )
    model = FaceModel()
    where = f"{args.mqtt_host}:{args.mqtt_port}"
    korean = "있음" if screen.has_korean else "없음"
    print(f"[OLED] 화면 켬 ({args.driver}, {args.bus}, 한글 글꼴 {korean})")

    def on_connect(client, userdata, flags, reason_code, properties):
        if protocol.connect_failed(reason_code):
            # 거절당하면 "연결됨"이라 하지 않는다. 화면은 계속 "연결 끊김"
            refused = protocol.login_refused(reason_code)
            why = " 아이디·비밀번호 확인 (~/shared/mqtt.env)" if refused else ""
            print(f"[OLED] 접속 거절 ({reason_code}).{why}")
            return
        client.subscribe(topics(args.id))
        model.on_connected(True)
        print(f"[OLED] 연결됨 ({reason_code}): {where}, 차 {args.id}")

    def on_disconnect(client, userdata, flags, reason_code, properties):
        model.on_connected(False)
        print(f"[OLED] 연결 끊김 ({reason_code}). 다시 연결합니다.")

    def on_message(client, userdata, message):
        apply(model, parse_message(message.topic, message.payload, args.id))

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"oled-{args.id}")
    # 콜백 예외로 loop_start 스레드가 죽지 않게 모두 감싼다 (#214, voice와 같은 방식)
    client.on_connect = protocol.guard_callback(on_connect, report_callback_error)
    client.on_disconnect = protocol.guard_callback(on_disconnect, report_callback_error)
    client.on_message = protocol.guard_callback(on_message, report_callback_error)
    protocol.use_mqtt_login(client)  # 환경변수 WATCHOUT_MQTT_USER·PASS가 있으면 (#135)
    client.connect_async(args.mqtt_host, args.mqtt_port, keepalive=30)
    client.loop_start()
    stop = threading.Event()
    # pkill(SIGTERM)로 꺼도 finally가 돌아 화면이 지워지게 한다
    signal.signal(signal.SIGTERM, lambda signum, frame: stop.set())
    try:
        run_screen(model, screen, stop, arm_usb=arm_usb_present)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        client.loop_stop()
        client.disconnect()
        screen.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
