"""차 MQTT 브로커 아이디·비밀번호 읽기 (#135). 비밀번호는 코드에 쓰지 않고 환경변수로만 받는다.

    from mqtt_login import use_mqtt_login
    use_mqtt_login(client)      # 접속하기 전에. 없으면 지금처럼 비밀번호 없이 접속

읽는 순서 (짝으로만 읽고, 두 짝을 섞지 않는다)
  1 WATCHOUT_MQTT_USER · WATCHOUT_MQTT_PASS     차의 ~/shared/mqtt.env 와 같은 이름 (차 노드와 같이 씀)
  2 MOBILE_ARM_MQTT_USER · MOBILE_ARM_MQTT_PASS  팔 프로그램 옛 이름 (PC 에서 쓰던 것)
한쪽만 있거나 아이디에 빈칸이 있으면 ValueError — 시작할 때 바로 알린다. 오류 글에 비밀번호는 넣지 않는다.
팀 저장소 demo/protocol.py 의 mqtt_login 과 같은 규칙이다 (팔 폴더는 따로 복사돼서 직접 못 불러옴).
"""

import os

PAIRS = (
    ("WATCHOUT_MQTT_USER", "WATCHOUT_MQTT_PASS"),
    ("MOBILE_ARM_MQTT_USER", "MOBILE_ARM_MQTT_PASS"),
)
# 브로커가 아이디·비밀번호 때문에 거절했을 때의 답 (MQTT 3.1.1 의 4·5, MQTT 5 의 134·135)
LOGIN_REFUSED_CODES = frozenset({4, 5, 134, 135})


def mqtt_login(env=None):
    """(아이디, 비밀번호) 또는 None. 설정이 반쪽이면 ValueError."""
    env = os.environ if env is None else env
    for user_key, pass_key in PAIRS:
        user = env.get(user_key, "")
        password = env.get(pass_key, "")
        if not user and not password:
            continue  # 이 짝은 안 씀 → 다음 짝
        if not user:
            raise ValueError(f"{pass_key} 만 있고 {user_key} 가 없어요")
        if not password:
            raise ValueError(f"{user_key} 만 있고 {pass_key} 가 없어요")
        if any(c.isspace() for c in user):
            raise ValueError(f"{user_key} 에 빈칸이 있어요 (mqtt.env 줄 끝 공백 확인)")
        return user, password
    return None


def use_mqtt_login(client, env=None):
    """아이디·비밀번호가 정해져 있으면 client 에 넣고 True (접속 전에 부른다)."""
    login = mqtt_login(env)
    if login is None:
        return False
    client.username_pw_set(*login)
    return True


def login_refused(reason_code):
    """접속 답이 '아이디·비밀번호가 틀렸거나 허락 안 됨'이면 True."""
    return getattr(reason_code, "value", reason_code) in LOGIN_REFUSED_CODES


def connect_failed(reason_code):
    """접속 답이 실패인지 (paho ReasonCode 면 is_failure, 숫자면 0 이 아니면 실패)."""
    if hasattr(reason_code, "is_failure"):
        return bool(reason_code.is_failure)
    return reason_code != 0
