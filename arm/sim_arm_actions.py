"""가상 세계로 팔 서비스(#123) 돌리기 — 실물 팔·차 없이 pose → grab → release 흐름을 시험한다.

실제 차에서 쓰는 팔 동작(scripts/30_arm_service.py 의 RealActions)을 그대로 쓰고,
그 안의 팔(ArmSkills)만 가상 팔 + 가상 세계(sim_world.SimWorld)로 바꿔 끼운다.
그래서 grab 의 좌표 바꾸기 · 닿는지 확인 · 손목 카메라 맞추기 · 건네기 · 접기가 실물과 같은 코드로 돈다.
차가 하는 일(1 찾기 · 2 물건 앞에 가기 · 4 주인한테 가기)은 place_car_at_object() 로 흉내만 낸다.

    service, world = make_sim_service(publish=print)
    place_car_at_object(world)                      # 2단계 끝난 것처럼 차를 물건 앞에
    service.handle(grab_command(world, "cup", "g1"))  # 차가 보내는 것과 같은 grab
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path

import config
from arm_service import ArmService
from arm_skills import ArmSkills
from demo_poses import make_demo_poses
from sim_world import GRIP_CALIB, SimWorld
from soarm import Robot
from vision.grip_align import GripAligner

# 차가 서는 자리: 물건이 팔 받침 앞 27cm, 좌우 가운데 (CLAUDE.md "물건 앞에 가기" #117)
STAND_FRONT_M = 0.27


def _real_actions_class():
    """scripts/30_arm_service.py 의 RealActions 를 불러온다 (파일 이름이 숫자로 시작해 import 문을 못 씀)"""
    path = Path(__file__).resolve().parent / "scripts" / "30_arm_service.py"
    spec = importlib.util.spec_from_file_location("arm_service_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.RealActions


class _NoCamera:
    """가상 세계에는 손목 카메라 화면 보내기가 없다 (camera 명령은 켬/끔만 답함)"""

    def set(self, on):
        pass

    def set_upright(self, rotate_image):
        pass


def make_sim_service(publish, obj=("cup", 1.2, 0.6), log=print, **service_kwargs):
    """가상 팔 + 가상 세계로 ArmService 를 만든다 → (service, world)"""
    world = SimWorld(obj=obj, log=log)
    bot = Robot("fake")
    bot.torque(True)
    service = None
    actions = _real_actions_class()(bot, should_quit=lambda: service.should_quit(), log=log)
    # 팔만 가상 세계 팔로 바꿔 끼움 (손목 카메라 맞추기는 가상 손목 카메라로)
    actions.skills = ArmSkills(
        bot,
        should_quit=lambda: service.should_quit(),
        log=log,
        sim=world,
        aligner=GripAligner(look=lambda: world.grip_detections(bot), calib=GRIP_CALIB),
    )
    make_demo_poses(bot, actions.skills.missing_poses())
    actions.stream = _NoCamera()
    service = ArmService(actions, publish, log=log, **service_kwargs)
    return service, world


def place_car_at_object(world, front_m=STAND_FRONT_M):
    """2단계(물건 앞에 가기)가 끝난 것처럼, 물건이 팔 받침 앞 front_m · 좌우 가운데에 오게 차를 놓는다"""
    ahead = config.ARM_OFFSET_X + front_m  # 차 중심 → 물건 (m)
    world.car = [world.obj["x"] - ahead, world.obj["y"], 0.0]


def grab_command(world, target, cmd_id):
    """차 노드가 보내는 것과 같은 grab 명령 (물건 위치 = 차 중심 기준 cm, 1cm 정도 흔들림 포함)"""
    det = [d for d in world.detections() if d["name"] != "person"]
    if det:
        x, y = det[0]["sim_xy"]
    else:  # 차 카메라에 안 보이면 정답 위치로 (가상 세계 시야 밖 = 너무 가까움)
        cx, cy, th = world.car
        dx, dy = world.obj["x"] - cx, world.obj["y"] - cy
        x = dx * math.cos(-th) - dy * math.sin(-th)
        y = dx * math.sin(-th) + dy * math.cos(-th)
    return {"cmd": "grab", "target": target, "x_cm": x * 100, "y_cm": y * 100, "id": cmd_id}
