"""폰의 '집어 와(grab)' 명령을 받아 임무를 실행하고, 진행 · 결과를 알려 주는 창구.

    폰 ──grab──▶ #82 노드 ──ARM_CMD_TOPIC──▶ [이 서비스] → 임무(찾기·다가가기·집기·건네기)
    폰 ◀─────── #82 노드 ◀─ARM_STATUS_TOPIC── 진행(working) · 결과(done)

    service = GrabService(publish=보내는_함수, make_mission=임무_만드는_함수)
    service.handle({"cmd": "grab", "target": "cup", "id": "a1b2c3d4"})   # 받은 명령 넣기
    service.handle({"cmd": "stop"})                                       # 언제든 멈춤 (가장 먼저)

옛 방식 (#92 초안: 찾기부터 건네기까지 팔이 혼자 함). 지금 차에서는 단계를 나눈 팔 서비스
(arm_service.py · scripts/30_arm_service.py, #123)를 쓴다. 이 파일은 가상 세계 시험용으로 남긴다.
안전: 한 번에 grab 하나만. 실행 중 다른 grab 은 거절. stop 은 움직이는 '도중에도' 팔 · 차를 멈춘다.
"""

import json
import threading
import time

import config
from config import camera_names  # noqa: F401  (예전에 여기서 가져가던 코드를 위해 이름을 남김)

KO_NAMES = {
    "phone": "휴대폰",
    "medicine": "약",
    "remote": "리모컨",
    "glasses": "안경",
    "cup": "컵",
}  # 팀 protocol.py 와 같음


def _ko(target):
    word = KO_NAMES.get(target, target)
    last = word[-1]
    josa = ("을" if (ord(last) - ord("가")) % 28 else "를") if "가" <= last <= "힣" else "을(를)"
    return word, word + josa


class GrabService:
    def __init__(self, publish, make_mission, log=print):
        self.publish = publish  # (dict) → 상태 보내기
        self.make_mission = make_mission  # (names, on_state, should_quit) → FetchMission
        self.log = log
        self._stop = threading.Event()  # 폰이 stop 을 보냈나
        self._thread = None
        self.active_id = None  # 지금 하고 있는 grab 의 id

    @property
    def busy(self):
        return self._thread is not None and self._thread.is_alive()

    def _status(self, cmd_id, state, **kw):
        msg = {"id": cmd_id, "state": state, "ts": int(time.time() * 1000), **kw}
        self.publish(msg)
        self.log(f"  → 알림: {json.dumps(msg, ensure_ascii=False)}")

    # ── 받은 명령 처리 ──────────────────────────────────────────────────
    def handle(self, data):
        if not isinstance(data, dict):
            return
        cmd = data.get("cmd")
        if cmd == "stop":  # 언제나 가장 먼저
            self._stop.set()
            self.log("■ stop 받음 → 멈춤")
            if not self.busy:
                self._status(data.get("id"), "done", result="stopped", msg="멈췄어요")
            return  # 실행 중이면 임무 쪽에서 'stopped' 로 끝을 알림
        if cmd != "grab":
            self._status(
                data.get("id"), "done", result="failed", msg=f"팔이 모르는 명령이에요 ({cmd})"
            )
            return
        cmd_id, target = data.get("id"), data.get("target")
        if self.busy:
            self._status(cmd_id, "done", result="failed", msg="다른 물건을 가져오는 중이에요")
            return
        names = camera_names(target)
        word, obj = _ko(target or "?")
        if not names:
            self._status(
                cmd_id, "done", result="failed", msg=f"아직 {obj} 알아보지 못해요 (학습 필요)"
            )
            return
        self._stop.clear()
        self.active_id = cmd_id
        self._thread = threading.Thread(target=self._run, args=(cmd_id, target, names), daemon=True)
        self._thread.start()

    # ── 임무 실행 (뒤에서) ─────────────────────────────────────────────
    def _run(self, cmd_id, target, names):
        from arm_skills import Stopped

        word, obj = _ko(target)
        self.log(f"▶ grab {target} (카메라 이름 {names})")
        mission = None
        try:

            def on_state(
                step,
            ):  # 진행 중인 단계만 '진행' 으로 알림 (끝 · 실패 · 중단은 아래 '결과' 한 번만)
                if not (step in ("끝", "중단") or step.startswith("실패")):
                    self._status(cmd_id, "working", step=step)

            mission = self.make_mission(names, on_state, self._stop.is_set)
            final = mission.run(max_seconds=config.GRAB_TIMEOUT_S, should_stop=self._stop.is_set)
        except Stopped:
            final = "중단"
        except Exception as e:  # 예상 못 한 오류도 폰에 알림 (조용히 죽지 않게)
            self.log(f"✗ 오류: {e!r}")
            final = "실패: 팔 프로그램 오류"
        finally:
            if mission is not None:
                try:
                    mission.car.stop()  # 무슨 일이 있어도 차는 멈춤
                except Exception:
                    pass
        holding = bool(mission and mission.skills.holding)
        if final == "끝":
            self._status(cmd_id, "done", result="handed", msg=f"{obj} 건넸어요")
        elif final == "중단":
            self._status(
                cmd_id,
                "done",
                result="stopped",
                msg=f"멈췄어요{f' ({word} 들고 있음)' if holding else ''}",
            )
        elif holding:
            self._status(
                cmd_id,
                "done",
                result="holding",
                msg=f"{obj} 들고 있어요 ({final.removeprefix('실패: ')})",
            )
        else:
            self._status(cmd_id, "done", result="failed", msg=final.removeprefix("실패: "))
        self.active_id = None

    def wait(self, timeout=None):
        if self._thread:
            self._thread.join(timeout)


class MqttGrabLink:
    """GrabService 를 MQTT 에 연결 (차 Pi 컨테이너의 paho-mqtt).

    가상 시험 전용 토픽(ARM_SIM_CMD_TOPIC 을 듣고 ARM_SIM_STATUS_TOPIC 으로 보냄)만 쓴다 (#219).
    진짜 arm/cmd·arm/status 는 팔 서비스(30) 것이라, 같이 켜면 가짜 결과가 차 노드를 헷갈리게 한다."""

    def __init__(self, log=print):
        import paho.mqtt.client as mqtt

        self.log = log
        self.cmd_topic = config.ARM_SIM_CMD_TOPIC  # 진짜 팔 토픽과 겹치지 않게
        self.status_topic = config.ARM_SIM_STATUS_TOPIC
        self.service = None
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="mobile_arm_grab")
        from mqtt_login import use_mqtt_login

        use_mqtt_login(self.client)  # 브로커에 비밀번호를 걸었으면 (환경변수에서만 읽음, #135)
        self.client.on_message = self._on_message
        self.client.connect(config.CAR_MQTT_HOST, config.CAR_MQTT_PORT, keepalive=30)
        self.client.subscribe(self.cmd_topic, qos=1)
        self.client.loop_start()

    def publish(self, msg):
        self.client.publish(self.status_topic, json.dumps(msg, ensure_ascii=False), qos=1)

    def _on_message(self, client, userdata, msg):
        try:
            data = json.loads(msg.payload)
        except ValueError:
            self.log("모르는 메시지 (JSON 아님) → 무시")
            return
        if self.service:
            self.service.handle(data)

    def close(self):
        self.client.loop_stop()
        self.client.disconnect()
