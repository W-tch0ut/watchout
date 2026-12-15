"""로봇카 OLED 얼굴을 MQTT 방송에 붙인다. 라즈베리파이 **본체**(도커 밖)에서 실행한다.

    python -m oled.mqtt_face            # 우리 차: 2.42인치 SSD1309, bitbang 핀

voice/mqtt_listener.py와 같은 방식이다. 차 노드(도커 안)가 보내는 상태(watchout/cars/{id}/status)와
살아 있음(.../online), 배터리(.../battery, car/battery_mqtt_node.py)를 따로 듣고 화면만
바꾼다. 그래서
- 주행 코드를 고치지 않고, 도커에 SPI·GPIO 장치를 넘기지 않아도 된다.
- 이 프로그램이 멈추거나 화면이 고장 나도 주행에는 영향이 없다.

명령(cmd)은 듣지 않는다: 표정은 차가 실제로 하고 있는 일(상태)을 따른다.
받은 메시지 내용은 로그에 출력하지 않는다.
"""

from __future__ import annotations

import argparse
import json
import signal
import threading
import time

from demo import protocol
from oled.face import DOCKED, FaceModel

FPS = 10  # 화면을 확인하는 횟수(초당). 바뀐 때만 실제로 그린다.

Event = tuple[str, object]  # ("state", "moving"), ("online", True), ("battery", 64)

# 차 노드는 이리 와·물어와의 주인 찾기, 집 마커 찾기 동안에도 state를 "moving"으로 보내고
# msg("주인을 찾는 중이에요" 등)로만 알린다. 이 글자가 있으면 "찾는 중" 표정을 보인다
# (2026-12-15 사용자: 사람 찾을 때 "가는 중"이 떴음). 차 노드·폰은 바꾸지 않는다.
SEARCH_WORD = "찾"
# 집 가기가 끝나 집에 들어가 서면 차 노드가 보내는 말 (car/home_return.py finish_message("docked"))
DOCKED_WORDS = "집에 도착"


def parse_message(topic: str, payload: bytes, car_id: str) -> Event | None:
    """MQTT 메시지 하나 → 사건. 다른 차, 깨진 JSON, 모르는 토픽은 None."""
    if topic == protocol.battery_topic(car_id):
        percent = protocol.parse_battery(payload)
        return None if percent is None else ("battery", percent)
    if topic == protocol.online_topic(car_id):
        online = protocol.parse_online(payload)
        return None if online is None else ("online", online)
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
    if state == "moving" and isinstance(text, str) and SEARCH_WORD in text:
        return ("state", "searching")
    if state == "arrived" and isinstance(text, str) and DOCKED_WORDS in text:
        return ("state", DOCKED)  # 잠깐 "도착!" 뒤 쉬는 중 (FaceModel.look)
    return ("state", state)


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


def topics(car_id: str) -> list[tuple[str, int]]:
    """구독할 토픽. online은 retained라서 접속하자마자 차가 켜져 있는지 안다.

    배터리는 10초마다 새로 오므로 qos 0 (car/battery_mqtt_node.py).
    """
    return [
        (protocol.status_topic(car_id), 1),
        (protocol.online_topic(car_id), 1),
        (protocol.battery_topic(car_id), 0),
    ]


def report_callback_error(error: BaseException) -> None:
    """콜백에서 난 예외를 남긴다. 메시지 내용은 찍지 않는다 (예외 종류와 글만)."""
    print(f"[OLED] 메시지 처리 중 오류, 계속 듣습니다: {type(error).__name__}: {error}")


def run_screen(model: FaceModel, screen, stop: threading.Event, clock=time.monotonic) -> None:
    """stop이 켜질 때까지 FPS마다 지금 화면을 만들어 보여 준다."""
    start = clock()
    while not stop.is_set():
        screen.show(model.frame(clock() - start))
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
        run_screen(model, screen, stop)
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
