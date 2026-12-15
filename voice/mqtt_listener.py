"""로봇카 소리 안내를 MQTT 방송에 붙인다. 라즈베리파이 **본체**(도커 밖)에서 실행한다.

    python -m voice.mqtt_listener --speaker-device 0

로봇카 주행 노드(car/watchout_car_node.py)는 도커 상자 안에서 돌고, MQTT 방송국(mosquitto)은
본체에 있다. 이 프로그램은 같은 방송의 명령(watchout/cars/{id}/cmd)과 상태(.../status)를
따로 듣고 스피커로 소리만 낸다. 그래서
- 주행 코드를 고치지 않고, 도커에 소리 장치(/dev/snd)를 넘기지 않아도 된다.
- 멈춤은 주행 노드가 먼저 처리하고, 여기서는 그 뒤에 소리만 낸다.
- 이 프로그램이 멈추거나 스피커에 문제가 생겨도 주행에는 영향이 없다.

받은 메시지 내용은 로그에 출력하지 않는다.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from demo import protocol
from voice.announcer import Announcer
from voice.run import Event, dispatch, parse_device

# 차 노드가 조이스틱으로 움직이기 시작할 때 보내는 status msg (car/motion.py DRIVE_LABEL과 같아야
# 함. 소리 안내는 도커 밖에서 돌아 car 모듈을 읽지 않는다. 테스트가 같은지 확인한다)
JOYSTICK_STATUS_MSG = "🎮 조종 중"
# 재롱잔치 중 다른 명령을 거절한 답 (#252). state는 show지만 재롱 신호가 아니라 소리를 내지 않는다.
# 차 본체의 옛 demo/protocol.py에 없을 수 있어 글자로도 둔다 (테스트가 같은지 확인한다)
SHOW_BUSY_STATUS_MSG = "재롱잔치 중이에요. 멈춰를 누르면 끝나요"


def parse_message(topic: str, payload: bytes, car_id: str) -> Event | None:
    """MQTT 메시지 하나 → 사건. 다른 차의 메시지, 깨진 JSON, 모르는 토픽은 None."""
    try:
        message = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(message, dict):
        return None
    if topic == protocol.cmd_topic(car_id) and "cmd" in message:
        return ("command", message)
    if topic == protocol.status_topic(car_id) and isinstance(message.get("state"), str):
        if message.get("msg") == JOYSTICK_STATUS_MSG:
            # 보호자 조이스틱은 Firebase로 와서 cmd 토픽에 drive가 안 보인다. 차가 "조종 중"이라고
            # 알리면 조이스틱 drive를 받은 것으로 본다 (조이스틱은 소리 없음, 2026-12-10).
            # 글자로 쓴다: 차 본체의 옛 demo/protocol.py에는 DRIVE_CMD가 없다
            return ("command", {"cmd": "drive"})
        if message.get("msg") == SHOW_BUSY_STATUS_MSG:
            return None  # 재롱잔치 중 거절 답: 소리 없음
        return ("state", message["state"])
    if topic == protocol.speaker_topic(car_id):
        # 켜기·끄기 + 소리 크기(%, 없으면 None = 그대로). 옛 폰 앱은 크기를 보내지 않는다
        on = protocol.parse_speaker(payload)
        return None if on is None else ("speaker", (on, protocol.parse_speaker_volume(payload)))
    return None


def topics(car_id: str) -> list[tuple[str, int]]:
    """구독할 토픽 (qos 1). 낙상 토픽은 듣지 않는다: 차가 확인을 시작하면 상태 checking을 보낸다.
    speaker: 앱 🔊/🔇 (retained라 켜질 때 마지막 설정을 바로 받는다)."""
    return [
        (protocol.cmd_topic(car_id), 1),
        (protocol.status_topic(car_id), 1),
        (protocol.speaker_topic(car_id), 1),
    ]


def report_callback_error(error: BaseException) -> None:
    """콜백에서 난 예외를 남긴다. 메시지 내용은 찍지 않는다 (예외 종류와 글만)."""
    print(f"[소리 안내] 메시지 처리 중 오류, 계속 듣습니다: {type(error).__name__}: {error}")


def message_handler(announcer: Announcer, car_id: str, on_error=report_callback_error):
    """MQTT on_message 콜백. 예외가 나도 밖으로 내지 않는다 (protocol.guard_callback, #214).

    paho 2.x는 콜백 예외를 다시 던져 loop_forever를 끝내고, 이 프로그램은 스스로 다시 켜지지
    않는다. 메시지 하나(또는 스피커 오류) 때문에 그 뒤 안내가 모두 끊기지 않게 한다.
    """

    def on_message(client, userdata, message):
        dispatch(announcer, parse_message(message.topic, message.payload, car_id))

    return protocol.guard_callback(on_message, on_error)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="로봇카 소리 안내: MQTT 명령·상태 → 스피커 (#68)")
    p.add_argument("--id", default="wo-pi", help="차 id (차 노드의 --id와 같게)")
    p.add_argument("--mqtt-host", default="127.0.0.1")
    p.add_argument("--mqtt-port", type=int, default=1883)
    p.add_argument("--clips", type=Path, default=Path("voice/clips"), help="안내 소리 파일 폴더")
    p.add_argument("--volume", type=float, default=0.6, help="소리 크기 0~0.8 (스피커 보호)")
    p.add_argument("--speaker-device", help="스피커 장치 번호나 이름 (python -m sounddevice)")
    args = p.parse_args(argv)

    import paho.mqtt.client as mqtt

    from voice.audio import ClipSpeaker

    speaker = ClipSpeaker(args.clips, args.volume, parse_device(args.speaker_device))
    announcer = Announcer(speaker, time.monotonic)

    def on_connect(client, userdata, flags, reason_code, properties):
        if protocol.connect_failed(reason_code):
            refused = protocol.login_refused(reason_code)
            why = " 아이디·비밀번호 확인 (~/shared/mqtt.env)" if refused else ""
            print(f"[소리 안내] 접속 거절 ({reason_code}).{why}")
            return
        client.subscribe(topics(args.id))
        where = f"{args.mqtt_host}:{args.mqtt_port}"
        print(f"[소리 안내] 연결됨 ({reason_code}): {where}, 차 {args.id}")

    def on_disconnect(client, userdata, flags, reason_code, properties):
        print(f"[소리 안내] 연결 끊김 ({reason_code}). 다시 연결합니다.")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"voice-{args.id}")
    # 콜백 예외로 loop_forever가 끝나지 않게 모두 감싼다 (#214, demo/car.py와 같은 방식)
    client.on_connect = protocol.guard_callback(on_connect, report_callback_error)
    client.on_disconnect = protocol.guard_callback(on_disconnect, report_callback_error)
    client.on_message = message_handler(announcer, args.id)
    protocol.use_mqtt_login(client)  # 환경변수 WATCHOUT_MQTT_USER·PASS가 있으면 (#135)
    client.connect_async(args.mqtt_host, args.mqtt_port, keepalive=30)
    try:
        client.loop_forever(retry_first_connection=True)  # 방송국이 늦게 켜져도 계속 다시 시도
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
