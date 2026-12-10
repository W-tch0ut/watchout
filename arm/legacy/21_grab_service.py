"""grab 명령 받기 서비스 — 폰이 "컵 가져와" 하면 팔이 찾아서 집어 건네고, 진행 · 결과를 알린다.

    python legacy/21_grab_service.py --sim               가상 세계 + 키보드로 명령 (폰 대신)
    python legacy/21_grab_service.py --sim --mqtt        가상 세계 + 진짜 MQTT 로 명령 받기 (가상 시험 전용 토픽 arm_sim/cmd)
    python legacy/21_grab_service.py --sim --obj-name "cell phone"   가상 물체를 휴대폰으로

키보드 명령 (--sim): grab cup · grab phone · grab medicine · stop · reset(건넨 물체를 바닥에 되돌림) · q(끝)
한 번 건네면 가상 물체는 사람 손에 있어서 바닥에 없다 → 다시 해 보려면 reset
⚠ 가상 세계 시험 전용. 실제 차의 팔은 팔 서비스(scripts/30_arm_service.py, #123)가 맡는다:
   가져오기는 차가 1·2·4단계, 팔 서비스가 3 잡기 · 5 건네기 (CLAUDE.md "팔 서비스").
   이 21 은 찾기부터 건네기까지 혼자 다 하는 예전 방식(#92 초안)이다. --mqtt 는 진짜 arm/cmd 가 아니라
   가상 시험 전용 토픽(arm_sim/cmd · arm_sim/status)만 써서 30 과 같이 켜도 섞이지 않는다 (#219).
   팔 서비스 흐름의 가상 시험은 arm/sim_arm_actions.py.
"""

import argparse
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from arm_skills import ArmSkills  # noqa: E402
from car_link import FakeCar  # noqa: E402
from grab_service import GrabService  # noqa: E402
from mission_fetch import FetchMission  # noqa: E402
from soarm import Robot  # noqa: E402
from vision.locate import Locator  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--sim", action="store_true", help="가상 세계로 시험")
ap.add_argument("--mqtt", action="store_true", help="키보드 대신 MQTT 로 명령 받기 (차 Pi 브로커)")
ap.add_argument(
    "--obj-name", default="cup", help="가상 물체 이름 (카메라 이름: cup, cell phone, remote)"
)
ap.add_argument("--obj", nargs=2, type=float, default=[1.2, 0.6], help="가상 물체 위치 (방 기준 m)")
args = ap.parse_args()
if not args.sim:
    sys.exit(
        "실물은 아직 준비 중입니다 (11_fetch_mission.py 맨 위 ①~④). 지금은 --sim 으로 시험하세요."
    )

from demo_poses import make_demo_poses  # noqa: E402
from sim_world import GRIP_CALIB, SimWorld  # noqa: E402
from vision.grip_align import GripAligner  # noqa: E402

world = SimWorld(obj=(args.obj_name, *args.obj))
bot = Robot("fake")
bot.torque(True)
skills = ArmSkills(
    bot, sim=world, aligner=GripAligner(look=lambda: world.grip_detections(bot), calib=GRIP_CALIB)
)
make_demo_poses(bot, skills.missing_poses())
car = FakeCar(world)


def make_mission(names, on_state, should_quit):
    """grab 하나마다 새 임무: 찾을 이름 · 진행 알림 · 멈춤 확인을 연결"""
    skills.should_quit = should_quit  # stop 이 오면 팔이 움직이는 도중에도 멈춤
    return FetchMission(
        skills,
        car,
        perceive=lambda: (world.detections(), True),
        locator=Locator(),
        targets=names,
        on_state=on_state,
        log=lambda *a: print("   ", *a),
    )


def reset_world():
    """가상 세계를 처음처럼: 물체를 원래 자리 바닥에, 차를 출발점에 (한 번 건네면 물체가 사라지므로)"""
    world.obj.update({"x": args.obj[0], "y": args.obj[1], "held": False})
    world.car = [0.0, 0.0, 0.0]
    world.pull_after = None
    skills.holding = False
    print(f"  ↺ 가상 세계 처음으로: '{args.obj_name}' 를 {args.obj} 바닥에 다시 놓음, 차는 출발점")


def explain(msg):
    """키보드 모드: '물체가 안 보임' 이면 왜 그런지 화면에 설명 (폰에는 안 보냄)"""
    if msg.get("result") == "failed" and "안 보임" in msg.get("msg", ""):
        if world.obj["held"]:
            print(
                f"  ℹ 가상 '{args.obj_name}' 는 이미 건네서 바닥에 없어요 → 'reset' 입력 후 다시 grab"
            )
        else:
            print(
                f"  ℹ 지금 가상 물체는 '{args.obj_name}' 예요 → 그에 맞는 grab 을 쓰거나,"
                f" q 로 끝내고 --obj-name 을 바꿔 다시 켜기"
            )


link = None
if args.mqtt:
    from grab_service import MqttGrabLink

    link = MqttGrabLink()
    publish = link.publish
    print(f"ℹ 가상 시험 전용 토픽만 써요 (팔 서비스 30 과 안 섞임): {link.cmd_topic}")
else:
    publish = explain  # 키보드 모드: 폰 대신 화면에 표시 + 실패 이유 설명
service = GrabService(publish=publish, make_mission=make_mission)
if link:
    link.service = service

print(f"가상 물체: '{args.obj_name}' {args.obj} (방 기준 m)")
print(f"팀 이름 → 카메라 이름: {config.GRAB_TARGETS}")
try:
    if args.mqtt:
        print(f"MQTT 로 명령 기다리는 중: {link.cmd_topic}  (Ctrl+C 로 끝)")
        while True:
            time.sleep(0.5)  # 명령은 MQTT 가 뒤에서 받아 처리
    else:
        print("명령: grab cup · grab phone · grab medicine · stop · reset(물체 되돌리기) · q")
        print("(한 번 끝까지 하는 데 약 1분 걸려요. 팔이 안전하게 천천히 움직여서)")
        while True:
            line = input("> ").strip().split()
            if not line:
                continue
            if line[0] == "q":
                break
            if line[0] == "grab" and len(line) > 1:
                service.handle({"cmd": "grab", "target": line[1], "id": uuid.uuid4().hex[:8]})
            elif line[0] == "stop":
                service.handle({"cmd": "stop"})
            elif line[0] == "reset":
                if service.busy:
                    print("  ! 하는 중에는 reset 못 해요 → stop 먼저")
                else:
                    reset_world()
            else:  # 오타 등: 보내지 않고 쓰는 법 안내
                print(
                    f"  ? '{' '.join(line)}' — 이렇게 써 주세요: grab cup · grab phone · grab remote · stop · reset · q"
                    f"  (지금 가상 물체: '{args.obj_name}')"
                )
except (KeyboardInterrupt, EOFError):
    pass
finally:
    if service.busy:  # 끝낼 때 진행 중인 임무가 있으면 멈춤
        service.handle({"cmd": "stop"})  # (없으면 아무것도 안 보냄 — 차에 쓸데없는 알림 X)
        service.wait(10)
    car.stop()
    bot.close()
    if link:
        link.close()
