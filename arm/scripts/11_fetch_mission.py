"""임무 실행: 물체를 찾아 집어서 사람에게 건네기

    python scripts/11_fetch_mission.py --sim                      가상 세계 (가짜 팔 + 가짜 차 + 가상 물체 · 사람)
    python scripts/11_fetch_mission.py --sim --obj 1.5 -0.8       물체 위치를 바꿔서 (방 기준 m)
    python scripts/11_fetch_mission.py --sim --seed 3             흔들림을 다르게

실물(팔 + 카메라 + 자동차) 실행은 아래가 다 준비되면 연다:
  ① 고정 자세 (04_teach_poses.py)  ② 깊이 카메라 위치 실측(config) + 손목 카메라 보정 (16_grip_cam_calib.py)
  ③ 자동차 Pi 연결 (car_link.Ros2Car)  ④ 좌표 정확도 확인 (05_reach_test.py)
멈추기: Ctrl+C
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arm_skills import ArmSkills, Stopped  # noqa: E402
from car_link import FakeCar  # noqa: E402
from mission_fetch import FetchMission  # noqa: E402
from soarm import Robot  # noqa: E402
from vision.locate import Locator  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--sim", action="store_true", help="가상 세계로 시험")
ap.add_argument("--obj", nargs=2, type=float, default=[1.2, 0.6], help="물체 위치 (방 기준 x y, m)")
ap.add_argument(
    "--person", nargs=2, type=float, default=[-0.5, -1.5], help="사람 위치 (방 기준 x y, m)"
)
ap.add_argument("--seed", type=int, default=1)
ap.add_argument(
    "--bias",
    nargs=2,
    type=float,
    default=[0.0, 0.0],
    help="깊이 카메라 위치 오차 흉내 (앞 왼쪽, m). 예) --bias 0.04 -0.03",
)
ap.add_argument("--no-align", action="store_true", help="손목 카메라 위치 맞춤 끄기 (비교용)")
args = ap.parse_args()

if not args.sim:
    sys.exit("실물 임무는 아직 준비 중입니다 (파일 맨 위 ①~④). 지금은 --sim 으로 시험하세요.")

from demo_poses import make_demo_poses  # noqa: E402
from sim_world import GRIP_CALIB, SimWorld  # noqa: E402
from vision.grip_align import GripAligner  # noqa: E402

world = SimWorld(
    obj=("cup", *args.obj), person=tuple(args.person), seed=args.seed, locate_bias=tuple(args.bias)
)
bot = Robot("fake")
bot.torque(True)
aligner = (
    None
    if args.no_align
    else GripAligner(look=lambda: world.grip_detections(bot), calib=GRIP_CALIB)
)
skills = ArmSkills(bot, sim=world, aligner=aligner)
make_demo_poses(bot, skills.missing_poses())
car = FakeCar(world)
mission = FetchMission(skills, car, perceive=lambda: (world.detections(), True), locator=Locator())

print(f"가상 세계: 물체 {args.obj} · 사람 {args.person} (방 기준 m), 차는 (0, 0) 에서 앞을 봄\n")
try:
    result = mission.run()
except (KeyboardInterrupt, Stopped):
    bot.stop()
    car.stop()
    result = "중단"
finally:
    bot.close()
cx, cy, th = world.car
print(f"\n결과: {result}")
print(
    f"차 최종 위치 ({cx:.2f}, {cy:.2f}) m, 사람까지 {world.person_dist():.2f} m, 물체 {'건넴' if not skills.holding and world.obj['held'] else ('들고 있음' if skills.holding else '못 집음')}"
)
