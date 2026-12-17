"""폰 ↔ 로봇카 MQTT 메시지 규약 (Python 쪽, #34).

토픽 이름, 메시지 만들기·읽기를 한곳에 모은다. PC 데모카(demo/car.py)와 실제 차(car/), 소리 안내
(voice/)가 같이 쓴다. 폰 쪽 android/gesture/.../CarProtocol.kt, CLAUDE.md "명령 메시지 형식" 표와
같은 내용이다. **한쪽을 바꾸면 다른 쪽과 표도 같이 바꾼다.**

- watchout/cars/{id}/cmd (폰 → 차)
    {"cmd": "approach", "target": "user", "source": "gesture", "gesture": "부르기", "ts": ...}
    앞부분(cmd와 값)은 워치 음성 명령(#71 RobotCommand)·CLAUDE.md 예시와 같은 형식이다.
    {"cmd": "stop"}  {"cmd": "grab", "target": "phone"}  {"cmd": "turn", "angle_deg": 90}
    {"cmd": "move", "dist_cm": 30}  {"cmd": "follow", "target": "user"}
    {"cmd": "strafe", "dist_cm": 3, "source": "arm", "id": "a1"}  (옆걸음, 왼쪽 +, #122)
    {"cmd": "drive", "vx": 0.2, "vy": 0, "wz": 0, "source": "button", "ts": ...}
      조이스틱 조종 (#205). vx 앞 + m/s, vy 왼쪽 + m/s, wz 왼쪽 + rad/s.
      차는 그 속도로 0.5초만 간다.
      폰은 손가락이 닿아 있는 동안 0.15초마다 다시 보내고(QoS 0), 손을 떼면 stop(QoS 1).
      앞이 막히면 차는 state "stopped" + DRIVE_BLOCKED_MSG로 답한다.
    {"cmd": "show", "name": "dance", "source": "button", ...}
      재롱잔치 (#252). name: "dance"(재롱 1) · "dance2"(재롱 2). 없으면 dance.
      (예전 "trick"(묘기, 차가 무작위로 고름)은 재롱 2로 받는다. 2026-12-15 사용자 결정)
      차는 하는 동안 state "show"(펫 소리 신호), 끝나면 idle로 답한다. 순서는 car/show.py.
- watchout/cars/{id}/status (차 → 폰)
    {"state": "moving", "msg": "사용자에게 가는 중"}
    명령에 id가 있었으면 그 명령의 답에 같은 id를 넣는다 {"state": "idle", "id": "a1", ...}
- watchout/cars/{id}/arm/cmd (차 → 팔), watchout/cars/{id}/arm/status (팔 → 차, #92·#122)
    {"id": "...", "state": "working"|"done", "result": "picked"|"failed"|..., "msg": "..."}
    팔이 잡는 동안 몇 초마다 working을 보낸다. 차는 그동안 팔(source "arm")의 이동 부탁만 받는다.
- watchout/cars/{id}/fall (폰 → 차)
    {"event": "fall_suspected", "ts": ..., "impact_g": 3.1, "source": "sensor"}
- watchout/cars/{id}/fall/result (차 → 폰)
    {"confirmed": true, "msg": "...", "ts": ..., "impact_g": 3.1,
     "moving": false, "photo_b64": "..."}
    ts·impact_g는 받은 낙상 의심 값을 그대로 돌려준다 (폰은 자기가 보낸 것과 맞는 결과만 받는다).
    moving·photo_b64(작은 JPEG, Base64)는 쓰러짐이 확정됐을 때만 넣는다 (#78).
    카메라로 판단하지 못했으면(비전 없음·확인하다 오류) "checked": false를 넣는다 (#257).
    "아님"이 아니라 "모름"이라서, 폰은 로봇카가 못 간 낙상 의심(#224)처럼 보호자에게 알린다.
    없으면 판단한 것으로 본다.
    보호자 알림·문자는 폰이 보낸다 (CLAUDE.md 팀 결정). 로봇카는 문자를 보내지 않는다.
- watchout/cars/{id}/online (차 → 폰, retained, #126)
    {"online": true}  차 프로그램이 브로커에 접속하면 붙여 둔다 (출생 신고).
    {"online": false} 차 프로그램이 끝날 때 붙인다. 갑자기 죽으면 브로커가 유언(Last Will)으로
    대신 붙인다. retained라서 폰이 나중에 접속해도 지금 차가 살아 있는지 바로 안다.
- watchout/cars/{id}/at_owner (차 → 폰, retained, #297)
    {"at_owner": true}  이리 와로 주인 앞에 선 자리에서 거의 안 움직였다
    (car/owner_call.py still_at_owner).
    바뀔 때만 붙인다. 폰·워치는 true면 가져와·물어와(grab) 때 빛 신호를 켜지 않는다.
- watchout/cars/{id}/ping/{폰 client id} (폰 → 폰, #126)
    {"ts": ..., "every_ms": 1000}  폰이 1초마다 자기한테 보내는 확인 편지 (브로커 길이 살아 있는지
    폰이 확인). 차 노드도 같이 듣고, 끊기면 스스로 멈춘다 (car/link_guard.py, parse_ping_every_s).

로봇카 찾기: 차가 UDP 방송(포트 47474)으로 1초마다 자기를 알린다.
"""

from __future__ import annotations

import base64
import json
import math
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

# ── 설정 ──────────────────────────────────────────────

DISCOVERY_PORT = 47474
DISCOVERY_TYPE = "watchout_car"

# 응급 사진 최대 크기. 폰이 Firestore 알림 문서에 넣는 한도(500KB)와 같다.
MAX_PHOTO_BYTES = 500 * 1024

# 물건 이름(target) → 한국어 (워치 #71 GrabTarget과 같은 id)
GRAB_TARGETS: dict[str, str] = {
    "phone": "휴대폰",
    "medicine": "약",
    "remote": "리모컨",
    "glasses": "안경",
    "cup": "컵",
}

# 명령의 값이 아닌 꼬리표 필드 (어디서 왔는지, 언제).
# id(#122)는 차 노드가 args에서 읽어 답에 다시 넣으므로 args에 남긴다.
# 읽을 때는 Command.cmd_id를 쓴다
_META_FIELDS = {"cmd", "source", "gesture", "ts"}


# ── 토픽 ──────────────────────────────────────────────


def cmd_topic(car_id: str) -> str:
    return f"watchout/cars/{car_id}/cmd"


def status_topic(car_id: str) -> str:
    return f"watchout/cars/{car_id}/status"


def arm_cmd_topic(car_id: str) -> str:
    """차 → 팔 (grab, release, pose, stop …). 형식은 arm/arm_service.py (#123)."""
    return f"watchout/cars/{car_id}/arm/cmd"


def arm_status_topic(car_id: str) -> str:
    """팔 → 차 (working, done)."""
    return f"watchout/cars/{car_id}/arm/status"


def fall_topic(car_id: str) -> str:
    return f"watchout/cars/{car_id}/fall"


def fall_result_topic(car_id: str) -> str:
    return f"watchout/cars/{car_id}/fall/result"


def online_topic(car_id: str) -> str:
    """차 프로그램이 살아 있는지 (retained, #126)."""
    return f"watchout/cars/{car_id}/online"


def at_owner_topic(car_id: str) -> str:
    """차가 주인 앞인지 (retained, 바뀔 때만, #297). 폰은 true면 가져와·물어와 빛을 켜지 않는다."""
    return f"watchout/cars/{car_id}/at_owner"


def ping_topic(car_id: str, client_id: str) -> str:
    """폰 → 폰 확인 편지 (#126, QoS 0). 차 노드도 들어서 폰이 붙어 있는지 본다 ("+"로 모든 폰)."""
    return f"watchout/cars/{car_id}/ping/{client_id}"


def ping_prefix(car_id: str) -> str:
    return f"watchout/cars/{car_id}/ping/"


# 확인 편지 간격으로 믿는 가장 긴 값. 폰은 1초(예전 5초)마다 보낸다 (#126)
MAX_PING_EVERY_MS = 10_000


def parse_ping_every_s(payload: bytes | str) -> float | None:
    """확인 편지 {"ts":…,"every_ms":1000} → 간격(초). 없거나 이상하면 None (예전 폰 앱)."""
    data = _load(payload)
    value = finite_float(None if data is None else data.get("every_ms"))
    # 너무 큰 간격을 믿으면 차의 연결 끊김 멈춤이 사실상 꺼진다 (#262) → 예전 폰 앱처럼 본다
    if value is None or value <= 0 or value > MAX_PING_EVERY_MS:
        return None
    return value / 1000.0


def battery_topic(car_id: str) -> str:
    """차 배터리 (차 → OLED 등). 10초마다, retained 아님: 안 오면 모르는 것으로 본다."""
    return f"watchout/cars/{car_id}/battery"


def speaker_topic(car_id: str) -> str:
    """폰 → 차 소리 안내: 앱 🔊/🔇 버튼 (QoS 1, retained). {"on": true/false}."""
    return f"watchout/cars/{car_id}/speaker"


def video_auth_topic(car_id: str) -> str:
    """폰 → 차: 보호자 응급 영상 토큰 (#200, QoS 1, retained 아님). 형식: docs/guardian-video.md."""
    return f"watchout/cars/{car_id}/video/auth"


# ── 명령 (폰 → 차) ────────────────────────────────────


@dataclass(frozen=True)
class Command:
    cmd: str
    source: str
    gesture: str | None
    ts: int
    args: dict = field(default_factory=dict)  # target, angle_deg, dist_cm 등

    @property
    def description(self) -> str:
        return describe(self.cmd, self.args)

    @property
    def cmd_id(self) -> str | None:
        """명령에 붙은 id (#122, 답에 같은 id를 넣는다). 없거나 글자가 아니면 None."""
        value = self.args.get("id")
        return value if isinstance(value, str) else None


def parse_command(payload: bytes | str) -> Command | None:
    """명령 메시지를 읽는다. 형식이 틀리면 None (차는 모르는 메시지를 무시한다).

    꼬리표(ts 등) 값이 이상해도 명령은 버리지 않는다: `{"cmd":"stop","ts":null}`도 멈춤이다.
    여기서 예외가 나면 MQTT 받는 스레드가 죽어 그 뒤 멈춤을 못 받는다 (#214).
    """
    data = _load(payload)
    if not data or not isinstance(data.get("cmd"), str):
        return None
    return Command(
        cmd=data["cmd"],
        source=_as_str(data.get("source")),
        gesture=data["gesture"] if isinstance(data.get("gesture"), str) else None,
        ts=_as_int(data.get("ts")),
        args={k: v for k, v in data.items() if k not in _META_FIELDS},
    )


# 🛑 강제 정지: 멈춤 명령에 붙이는 꼬리표. 모르는 차도 stop으로 멈춘다 (모르는 필드 무시)
EMERGENCY_FIELD = "emergency"


def emergency_stop(source: str = "button", ts: int = 0) -> str:
    """강제 정지 명령. 폰 CarProtocol.emergencyStop과 같은 모양."""
    data = {"cmd": "stop", EMERGENCY_FIELD: True, "source": source, "ts": ts}
    return json.dumps(data, ensure_ascii=False)


def is_emergency_stop(cmd: Command) -> bool:
    return cmd.cmd == "stop" and cmd.args.get(EMERGENCY_FIELD) is True


# 보호자 상황 종료·직접 신고(#275): go_home에 붙이면 팔을 접은 뒤에만 집으로 간다.
# 폰 RobotCommand.GoHomeFoldArm과 같은 모양. 모르는 차는 그냥 집으로 간다 (모르는 필드 무시)
FOLD_ARM_FIELD = "fold_arm"


def wants_fold_arm(cmd: Command) -> bool:
    """팔을 접고 집으로 가라는 go_home인가. 값이 true가 아니면(없음·"yes" 등) 보통 집 가기."""
    return cmd.cmd == "go_home" and cmd.args.get(FOLD_ARM_FIELD) is True


DRIVE_CMD = "drive"
# 조이스틱으로 앞으로 가다 막혔을 때 차가 보내는 말 (#205).
# 폰은 state "stopped"를 보고 알림을 띄운다
DRIVE_BLOCKED_MSG = "🚧 앞에 장애물이 있어 앞으로 못 가요"


def drive(vx: float, vy: float, wz: float, source: str = "button", ts: int = 0) -> str:
    """조이스틱 조종 명령 (#205). 폰 CarProtocol.drive와 같은 모양 (테스트·데모용)."""
    data = {"cmd": DRIVE_CMD, "vx": vx, "vy": vy, "wz": wz, "source": source, "ts": ts}
    return json.dumps(data, ensure_ascii=False)


SHOW_CMD = "show"
# 재롱잔치 하는 동안 차가 보내는 상태. 소리 안내는 이 상태마다 재롱 펫 소리를 하나 고른다 (#252)
SHOW_STATE = "show"
SHOW_DANCE = "dance"
SHOW_DANCE2 = "dance2"
# 예전 이름 → 지금 이름 (옛 앱이 보내도 받는다)
SHOW_ALIASES: dict[str, str] = {"trick": SHOW_DANCE2}
# 재롱잔치 중에 다른 명령을 받지 않았을 때의 답 (state "show").
# 소리 안내는 이 답에는 소리를 내지 않는다
SHOW_BUSY_MSG = "재롱잔치 중이에요. 멈춰를 누르면 끝나요"
SHOW_DONE_MSG = "🎉 재롱잔치 끝!"
# 재롱 이름 → 한국어 (폰 RobotCommand ShowKind와 같은 id)
SHOW_NAMES: dict[str, str] = {SHOW_DANCE: "재롱 1", SHOW_DANCE2: "재롱 2"}


def show(name: str = SHOW_DANCE, source: str = "button", ts: int = 0) -> str:
    """재롱잔치 명령 (#252). 폰 CarProtocol.command(RobotCommand.Show)와 같은 모양 (테스트용)"""
    data = {"cmd": SHOW_CMD, "name": name, "source": source, "ts": ts}
    return json.dumps(data, ensure_ascii=False)


def show_name(args: Mapping[str, object]) -> str | None:
    """show 명령의 name. 없으면 dance, 옛 이름은 지금 이름으로, 모르는 이름이면 None
    (차는 "모르는 재롱"으로 답한다)."""
    name = args.get("name", SHOW_DANCE)
    if not isinstance(name, str):
        return None
    name = SHOW_ALIASES.get(name, name)
    return name if name in SHOW_NAMES else None


def describe(cmd: str, args: dict) -> str:
    """명령 → 데모 로봇카가 화면에 보여줄 설명 (실제 차에서는 HW팀이 주행 코드로 바꾼다)"""
    if cmd == "stop":
        return "멈춥니다"
    if cmd == "approach" and args.get("target") == "object":
        return "물건 앞으로 갑니다"  # 가져오기 2단계 (#169), 차 쪽 도구만 보낸다
    if cmd == "approach":
        return "사용자 쪽으로 다가갑니다"
    if cmd == "follow":
        return "사용자를 따라갑니다"
    if cmd == "go_home":
        return "제자리로 돌아갑니다"
    if cmd == DRIVE_CMD:
        return "🎮 조종 중"
    if cmd == RETRY_CMD:
        return "멈춘 일을 다시 합니다"
    if cmd == SHOW_CMD:
        name = show_name(args)
        return f"🎉 {SHOW_NAMES[name]} 보여 줘요" if name else "모르는 재롱이에요"
    if cmd == "grab":
        target = args.get("target")
        name = GRAB_TARGETS.get(str(target), str(target))
        return f"로봇팔로 {name}{_object_particle(name)} 집어 옵니다"
    if cmd == "turn" and isinstance(args.get("angle_deg"), int | float):
        a = args["angle_deg"]
        return f"{'왼쪽' if a > 0 else '오른쪽'}으로 {abs(a):g}° 돕니다"
    if cmd == "move" and isinstance(args.get("dist_cm"), int | float):
        d = args["dist_cm"]
        return f"{'앞으로' if d > 0 else '뒤로'} {abs(d):g}cm 갑니다"
    if cmd == "strafe" and isinstance(args.get("dist_cm"), int | float):
        d = args["dist_cm"]
        return f"{'왼쪽' if d > 0 else '오른쪽'}으로 {abs(d):g}cm 옆걸음합니다"
    return f"모르는 명령({cmd})"


def _object_particle(word: str) -> str:
    """받침이 있으면 '을', 없으면 '를' (휴대폰을, 리모컨을, 컵을 / 약을 / 안경을)"""
    last = word[-1:] if word else ""
    if "가" <= last <= "힣":
        return "을" if (ord(last) - ord("가")) % 28 else "를"
    return "을(를)"


# ── 상태 (차 → 폰) ────────────────────────────────────


# 멈춘 까닭 (#269, 초안: 차 쪽과 이름을 맞춘다). 폰은 아는 이름이면 짧은 글자를 붙이고,
# 모르는 이름이면 msg만 보여 준다 (이름을 늘려도 폰이 깨지지 않음).
# 사람이 누른 ✋ 멈춰는 까닭을 보내지 않는다 (카드를 띄우지 않음, PR #270 차 쪽 검토)
STOP_REASONS = (
    "obstacle",  # 장애물 (비켜 가도 막힘 포함)
    "link_lost",  # 폰과 연결 끊김, 차 와이파이 끊김
    "timeout",  # 시간 초과, 보낸 거리 상한
    "lost_person",  # 사람(주인)을 놓침
    "beacon_not_found",  # 이리 와: 워치·폰 빛을 못 찾음
    "lost_object",  # 물건을 못 찾음·놓침
    "out_of_reach",  # 물건이 팔이 닿는 자리에서 벗어남
    "marker_not_found",  # 집 마커를 놓침·집 앞에 똑바로 못 섬
    "sensor_unavailable",  # 사람 찾기 칩·/odom 같은 차 센서를 못 씀 (대개 잠깐)
    "arm_no_reply",  # 팔 응답 없음 (팔 전원 빠짐 등)
    "grab_failed",  # 팔이 물건을 못 잡음
    "stop_unconfirmed",  # 팔이 멈췄는지 확인 안 됨 (팔 답 reason과 같은 이름)
    "estop",  # 🛑 강제 정지
    "fall_check",  # 낙상 확인 중·응급 (state는 checking)
    "wheel_stuck",  # 바퀴가 막힘 (이름만 정해 둠: 지금 차는 알지 못해 보내지 않음)
)

# 차가 늘 retry:false로 보내는 까닭: 사람이 확인해야 하거나 응급이라
# 버튼 한 번으로 다시 하면 안 된다
NO_RETRY_REASONS = frozenset({"estop", "stop_unconfirmed", "fall_check", "wheel_stuck"})

# 폰 [🔁 다시 하기] (#269): 멈춘 일을 처음부터 다시.
# 차가 다시 할 수 없으면 status(retry=False)로 답한다
RETRY_CMD = "retry"
# 다시 하기는 멈춘 뒤 이만큼만 받는다 (폰 카드도 이만큼 뒤 닫힘, CarProtocol.RETRY_VALID_MS).
# 오래 지나면 사람·물건 자리가 바뀌어 "처음부터"가 엉뚱한 일이 될 수 있다
RETRY_VALID_S = 60.0


def retry(source: str = "button", ts: int = 0) -> str:
    """다시 하기 명령. 폰 CarProtocol.retry와 같은 모양."""
    return json.dumps({"cmd": RETRY_CMD, "source": source, "ts": ts}, ensure_ascii=False)


def status(
    state: str,
    msg: str,
    cmd_id: str | None = None,
    reason: str | None = None,
    retry: bool | None = None,
) -> str:
    """차 상태. 어떤 명령에 대한 답이면 그 명령의 id를 넣는다 (#122).

    하던 일을 멈췄으면 까닭(`reason`, STOP_REASONS)과 다시 할 수 있는지(`retry`)를 넣는다 (#269).
    둘 다 없으면 예전과 같은 모양이다.
    """
    data: dict = {"state": state, "msg": msg}
    if cmd_id is not None:
        data["id"] = cmd_id
    if reason is not None:
        data["reason"] = reason
    if retry is not None:
        data["retry"] = retry
    return json.dumps(data, ensure_ascii=False)


# ── 팔 (차 ↔ 팔, #92·#122) ────────────────────────────


@dataclass(frozen=True)
class ArmStatus:
    state: str
    """working(잡는 중) · done(끝남)"""
    result: str
    """done일 때 결과 (picked, failed, released, holding, stopped, measured …). 없으면 빈 문자열."""
    cmd_id: str | None
    angle_deg: float | None = None
    """손목 카메라로 잰 물건 돌아감 (도, 차 위에서 보아 반시계 +, #305). 못 쟀으면 None."""
    offset_cm: tuple[float, float] | None = None
    """가르친 집기 자리 기준 [앞 +, 왼쪽 +] cm (#305). 못 쟀으면 None. 0은 잰 값이다."""


def arm_stop() -> str:
    """차 → 팔 멈춤 (폰·워치의 stop을 잡는 중인 팔에 넘길 때)."""
    return json.dumps({"cmd": "stop", "source": "car"}, ensure_ascii=False)


# 빛 찾기 동안 손목 카메라 노출 (0.1ms 단위 = 5ms, #208). 자동 밝기는 어두운 방에서 노출이 길어
# 워치 빛이 계속 하얗게 번져 깜빡임이 안 찍혔다 (2026-12-10 실측: 자동 0/22 · 5ms 19/22)
ARM_BEACON_EXPOSURE = 50
ARM_EXPOSURE_AUTO = "auto"


def arm_camera(on: bool, exposure: int | None = None) -> str:
    """차 → 팔 손목 카메라 켜기·끄기 (출동 영상 녹화, #199). 켜 있는 동안 ROS2로 화면을 보낸다.

    exposure: 노출 고정 (0.1ms 단위, 빛 찾기). None이면 자동 밝기("auto").
    켤 때는 늘 노출을 적어 보낸다: 팔 서비스는 노출이 없는 켜기(상황판)를 받으면 지금 노출을
    그대로 두므로, 녹화가 빛 찾기의 어두운 노출을 물려받지 않게 한다.
    """
    msg: dict[str, object] = {"cmd": "camera", "on": on, "source": "car"}
    if on:
        msg["exposure"] = ARM_EXPOSURE_AUTO if exposure is None else exposure
    return json.dumps(msg, ensure_ascii=False)


def parse_arm_status(payload: bytes | str) -> ArmStatus | None:
    """팔 상태를 읽는다. 형식이 틀리면 None."""
    data = _load(payload)
    if not data or not isinstance(data.get("state"), str):
        return None
    cmd_id = data.get("id")
    return ArmStatus(
        state=data["state"],
        result=_as_str(data.get("result")),
        cmd_id=cmd_id if isinstance(cmd_id, str) else None,
        angle_deg=_opt_float(data.get("angle")),
        offset_cm=_opt_pair(data.get("offset_cm")),
    )


def _opt_float(value: object) -> float | None:
    """있으면 실수, 없거나 이상하면 None (선택 항목: 0은 잰 값이라 그대로 둔다)."""
    if value is None:
        return None
    number = _as_float(value, math.nan)
    return number if math.isfinite(number) else None


def _opt_pair(value: object) -> tuple[float, float] | None:
    """[앞, 왼] 두 숫자면 튜플, 아니면 None."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    first, second = _opt_float(value[0]), _opt_float(value[1])
    if first is None or second is None:
        return None
    return first, second


# ── 낙상 (폰 → 차 → 폰) ──────────────────────────────


@dataclass(frozen=True)
class FallEvent:
    ts: int
    impact_g: float
    source: str


def parse_fall(payload: bytes | str) -> FallEvent | None:
    """낙상 의심 메시지를 읽는다. 형식이 틀리면 None.

    ts·impact_g 값이 이상해도 버리지 않고 0으로 읽는다 (낙상 확인은 해야 하므로, #214).
    """
    data = _load(payload)
    if not data or data.get("event") != "fall_suspected":
        return None
    return FallEvent(
        ts=_as_int(data.get("ts")),
        impact_g=_as_float(data.get("impact_g")),
        source=_as_str(data.get("source")),
    )


def fall_result(
    confirmed: bool,
    msg: str,
    *,
    event: FallEvent | None = None,
    moving: bool | None = None,
    photo_jpeg: bytes | None = None,
    checked: bool = True,
) -> str:
    """낙상 확인 결과. 사진·움직임은 쓰러짐이 확정됐을 때만 넣는다.

    checked=False는 카메라로 판단하지 못했다는 뜻이다(#257). 그때는 확정일 수 없다.
    """
    if not checked:
        confirmed = False
    data: dict = {"confirmed": confirmed, "msg": msg}
    if not checked:
        data["checked"] = False
    if event is not None:
        data["ts"] = event.ts
        data["impact_g"] = event.impact_g
    if confirmed:
        if moving is not None:
            data["moving"] = moving
        photo = encode_photo(photo_jpeg)
        if photo is not None:
            data["photo_b64"] = photo
    return json.dumps(data, ensure_ascii=False)


def encode_photo(jpeg: bytes | None) -> str | None:
    """사진을 메시지에 넣을 글자(Base64)로 바꾼다. 없거나 너무 크면 None (사진 없이 보낸다)."""
    if not jpeg or len(jpeg) > MAX_PHOTO_BYTES:
        return None
    return base64.b64encode(jpeg).decode("ascii")


# ── 살아 있음 (online, #126) ──────────────────────────


def online(is_online: bool) -> str:
    return json.dumps({"online": is_online})


def parse_online(payload: bytes | str) -> bool | None:
    """{"online": true/false} → True/False. 형식이 틀리면 None."""
    data = _load(payload)
    if data is None or not isinstance(data.get("online"), bool):
        return None
    return data["online"]


# ── 주인 앞 (at_owner, #297) ──────────────────────


def at_owner(value: bool) -> str:
    return json.dumps({"at_owner": bool(value)})


def parse_at_owner(payload: bytes | str) -> bool | None:
    """{"at_owner": true/false} → True/False. 형식이 틀리면 None."""
    data = _load(payload)
    if data is None or not isinstance(data.get("at_owner"), bool):
        return None
    return data["at_owner"]


def publish_at_owner(client, car_id: str, value: bool):
    """주인 앞 여부를 붙여 둔다 (QoS 1, retained). 늦게 붙은 폰도 바로 안다."""
    return client.publish(at_owner_topic(car_id), at_owner(value), qos=1, retain=True)


# ── 배터리 (OLED 얼굴) ──────────────────────────


def battery(mv: int, percent: int) -> str:
    return json.dumps({"mv": int(mv), "percent": int(percent)})


def parse_battery(payload: bytes | str) -> int | None:
    """{"percent": 0~100} → 퍼센트(0~100으로 자름). 형식이 틀리면 None."""
    data = _load(payload)
    if data is None:
        return None
    value = finite_float(data.get("percent"))
    if value is None:
        return None
    return max(0, min(100, round(value)))


# 앱 🔊 소리 크기 (#254): 차가 낼 수 있는 가장 큰 소리(voice/audio.py MAX_VOLUME 0.8)의
# 몇 %인지 0~100.
# 앱 기본 50% = 0.4배로, 지금 차 소리 안내(--volume 0.4)와 같다. 재롱 음악은 이 값 이상에서
# 스피커 보호 한계로 튼다 (voice/audio.py MUSIC_FULL_AT_PERCENT와 같아야 함, 테스트가 확인).
SPEAKER_VOLUME_DEFAULT = 50


def speaker(on: bool, volume: int | None = None) -> str:
    data: dict[str, object] = {"on": on}
    if volume is not None:
        data["volume"] = volume
    return json.dumps(data)


def parse_speaker(payload: bytes | str) -> bool | None:
    """{"on": true/false} → True/False. 형식이 틀리면 None (그러면 소리 설정을 바꾸지 않는다)."""
    data = _load(payload)
    if data is None or not isinstance(data.get("on"), bool):
        return None
    return data["on"]


def parse_speaker_volume(payload: bytes | str) -> int | None:
    """{"volume": 0~100} → 정수 %. 없거나 숫자가 아니면 None (그러면 소리 크기를 바꾸지 않는다).

    범위 밖 값은 0~100으로 자른다: 차는 어떤 값을 받아도 MAX_VOLUME을 넘지 않는다.
    """
    data = _load(payload)
    value = None if data is None else data.get("volume")
    if isinstance(value, bool) or not isinstance(value, int | float) or value != value:  # NaN
        return None
    return int(round(max(0.0, min(100.0, float(value)))))


# ── 브로커 아이디·비밀번호 (#135) ─────────────────────
# 비밀번호는 코드·깃허브에 적지 않고 환경변수로만 받는다.
# 차에서는 커밋하지 않는 ~/shared/mqtt.env(권한 600)에 둔다.
MQTT_USER_ENV = "WATCHOUT_MQTT_USER"
MQTT_PASS_ENV = "WATCHOUT_MQTT_PASS"
# 브로커가 아이디·비밀번호 때문에 거절했을 때의 답 (MQTT 3.1.1의 4·5, MQTT 5의 134·135)
LOGIN_REFUSED_CODES = frozenset({4, 5, 134, 135})


def mqtt_login(env: Mapping[str, str] | None = None) -> tuple[str, str] | None:
    """환경변수에서 아이디·비밀번호를 읽는다. 둘 다 없으면 None(지금처럼 비밀번호 없이 접속).

    하나만 있거나 아이디에 빈칸이 있으면 ValueError — 시작할 때 바로 알리려고.
    오류 글에는 비밀번호를 넣지 않는다.
    """
    env = os.environ if env is None else env
    user = env.get(MQTT_USER_ENV, "")
    password = env.get(MQTT_PASS_ENV, "")
    if not user and not password:
        return None
    if not user:
        raise ValueError(f"{MQTT_PASS_ENV}만 있고 {MQTT_USER_ENV}가 없어요")
    if not password:
        raise ValueError(f"{MQTT_USER_ENV}만 있고 {MQTT_PASS_ENV}가 없어요")
    if user != user.strip() or any(c.isspace() for c in user):
        raise ValueError(f"{MQTT_USER_ENV}에 빈칸이 있어요 (mqtt.env 줄 끝 공백 확인)")
    return user, password


def use_mqtt_login(client, env: Mapping[str, str] | None = None) -> bool:
    """접속하기 **전에** 부른다: 아이디·비밀번호가 정해져 있으면 client에 넣고 True."""
    login = mqtt_login(env)
    if login is None:
        return False
    client.username_pw_set(*login)
    return True


def login_refused(reason_code) -> bool:
    """접속 답(reason_code)이 '아이디·비밀번호가 틀렸거나 허락 안 됨'이면 True."""
    return getattr(reason_code, "value", reason_code) in LOGIN_REFUSED_CODES


def connect_failed(reason_code) -> bool:
    """접속 답이 실패인지 (paho ReasonCode면 is_failure, 숫자면 0이 아니면 실패)."""
    if hasattr(reason_code, "is_failure"):
        return bool(reason_code.is_failure)
    return reason_code != 0


def set_online_will(client, car_id: str) -> None:
    """접속하기 **전에** 부른다: 차 프로그램이 갑자기 죽으면 브로커가 {"online": false}를 붙인다.

    client는 paho.mqtt.client.Client (테스트에서는 가짜). 유언은 QoS 1, retained.
    """
    client.will_set(online_topic(car_id), online(False), qos=1, retain=True)


def publish_online(client, car_id: str, is_online: bool):
    """출생·사망 신고: 접속하면 True, 스스로 끝낼 때는 False (정상 종료에는 유언이 안 나가서)."""
    return client.publish(online_topic(car_id), online(is_online), qos=1, retain=True)


def announce_offline(client, car_id: str, timeout_s: float = 1.0) -> bool:
    """스스로 끝내기 직전에 부른다: {"online": false}를 붙이고 최대 timeout_s초 기다린다.

    이미 끊겨 있으면 보내지 못해도 괜찮다 (그때는 브로커가 유언을 붙인다). 끝내기를 막지 않도록
    paho가 내는 오류는 삼키고, 보냈으면 True를 돌려준다.
    """
    try:
        publish_online(client, car_id, False).wait_for_publish(timeout_s)
    except (RuntimeError, ValueError):
        return False
    return True


# ── 로봇카 찾기 (UDP 방송) ────────────────────────────


def discovery(car_id: str, name: str, host: str, port: int) -> str:
    """1초마다 방송할 '나 여기 있어요' 패킷."""
    return json.dumps(
        {"type": DISCOVERY_TYPE, "id": car_id, "name": name, "host": host, "port": port},
        ensure_ascii=False,
    )


def default_car_name(host: str) -> str:
    """데모카 기본 이름. 주소 끝자리를 붙여 같은 Wi-Fi의 여러 데모카를 구분한다 (#126).

    "192.168.0.68" → "데모 로봇카(PC .68)". IPv4가 아니면 주소를 그대로 붙인다.
    PC 이름(hostname)은 쓰지 않는다: 사람 이름이 들어 있을 수 있는데 방송은 Wi-Fi 전체에 퍼진다.
    """
    parts = host.split(".")
    tail = f".{parts[-1]}" if len(parts) == 4 and all(p.isdigit() for p in parts) else host
    return f"데모 로봇카(PC {tail})"


# ── 내부 도우미 ───────────────────────────────────────


def guard_callback(
    handler: Callable[..., None], on_error: Callable[[BaseException], None]
) -> Callable[..., None]:
    """MQTT 콜백을 감싸 예외가 밖으로 나가지 않게 한다 (#214).

    paho 2.x는 콜백 예외를 다시 던져 `loop_start` 스레드를 끝낸다. 연결은 살아 있어
    `on_disconnect`(스스로 멈춤)도 불리지 않고, 그 뒤로 `stop`을 못 받는다.
    예외는 [on_error]에 넘기고(로그용) 다음 메시지를 계속 받는다.
    """

    def guarded(*args: object, **kwargs: object) -> None:
        try:
            handler(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 — 어떤 예외든 받는 스레드는 살아야 한다
            on_error(e)

    return guarded


def finite_float(value: object) -> float | None:
    """JSON 숫자 → 실수. 숫자가 아니거나(bool·글자 포함) 무한·NaN·실수 범위 밖이면 None.

    JSON 정수는 자릿수 제한이 없어 `1`뒤에 0이 400개 같은 값이 온다. 그런 정수는 float()·
    math.isfinite()가 OverflowError를 내서, MQTT 받는 스레드가 끝날 수 있다 (#262).
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _as_str(value: object, default: str = "") -> str:
    """JSON 값 → 글자. 글자가 아니면(null·숫자 등) default.

    `str(None)`은 "None"이 되어 진짜 값처럼 보이므로 쓰지 않는다.
    """
    return value if isinstance(value, str) else default


def _as_int(value: object, default: int = 0) -> int:
    """JSON 값 → 정수. 숫자(또는 숫자 글자)가 아니거나 무한·NaN이면 default. 예외를 내지 않는다."""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    try:
        number = float(value)  # type: ignore[arg-type]  # "123", 1.5 등
    except (TypeError, ValueError, OverflowError):  # 아주 긴 숫자 글자 (#262)
        return default
    return int(number) if math.isfinite(number) else default


def _as_float(value: object, default: float = 0.0) -> float:
    """JSON 값 → 실수. 숫자(또는 숫자 글자)가 아니거나 무한·NaN이면 default. 예외를 내지 않는다."""
    if isinstance(value, bool):
        return default
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):  # 실수 범위 밖 정수 (#262)
        return default
    return number if math.isfinite(number) else default


def _load(payload: bytes | str) -> dict | None:
    """JSON 객체로 읽는다. 글자가 깨졌거나 JSON 객체가 아니면 None."""
    try:
        text = payload.decode("utf-8") if isinstance(payload, bytes) else payload
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return None
    return data if isinstance(data, dict) else None
