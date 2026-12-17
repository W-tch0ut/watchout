"""차 시험 도구용 MQTT 접속 (차에만 둠).

mqtt.env의 아이디·비밀번호(WATCHOUT_MQTT_USER·PASS)로 접속하고, 거절되거나 답이 없으면
오류를 찍고 바로 끝낸다. 전에는 거절돼도 아무 말 없이 신호만 기다려 원인을 알기 어려웠다.
비밀번호는 어디에도 찍지 않는다.
"""

from __future__ import annotations

import sys
import time

from demo.protocol import mqtt_login

HOST = "127.0.0.1"
PORT = 1883
CONNECT_WAIT_S = 5.0
ENV_HINT = "켜기 전에: set -a; . /home/ubuntu/shared/mqtt.env; set +a"


def connect(client, host: str = HOST, port: int = PORT) -> None:
    """client를 접속시키고 브로커가 받아 줄 때까지 기다린다. 실패하면 프로그램을 끝낸다.

    client의 on_connect가 있으면 접속에 성공할 때마다(다시 붙을 때 포함) 그대로 부른다.
    loop_start()·loop_forever()보다 먼저 불러야 한다.
    """
    try:
        login = mqtt_login()
    except ValueError as e:
        sys.exit(f"MQTT 설정 오류: {e}")
    if login:
        client.username_pw_set(*login)

    result = {}
    user_on_connect = client.on_connect

    def on_connect(c, userdata, flags, reason_code, properties=None):
        result["rc"] = reason_code
        if not reason_code.is_failure and user_on_connect is not None:
            user_on_connect(c, userdata, flags, reason_code, properties)

    client.on_connect = on_connect
    try:
        client.connect(host, port)
    except OSError as e:
        sys.exit(f"MQTT 브로커({host}:{port})에 붙지 못했어요: {e}")

    deadline = time.monotonic() + CONNECT_WAIT_S
    while "rc" not in result and time.monotonic() < deadline:
        client.loop(timeout=0.1)
    rc = result.get("rc")
    if rc is None:
        sys.exit(f"MQTT 브로커가 {CONNECT_WAIT_S:.0f}초 안에 답하지 않았어요")
    if rc.is_failure:
        hint = "" if login else f"\n비밀번호 없이 접속했어요. {ENV_HINT}"
        sys.exit(f"MQTT 접속 거절: {rc}{hint}")
