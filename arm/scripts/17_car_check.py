"""차 연결 점검 (자동차 Pi 도커 h1-car 안에서, ROS_DOMAIN_ID=2)

    python scripts/17_car_check.py --watch            읽기만: odom · IMU 값과 '멈췄나' 를 1초마다 (차 안 움직임)
    python scripts/17_car_check.py --nudge 0.10       앞으로 10cm 살짝 (뒤로는 -0.10). 확인 후에만 움직임

--watch 로 하는 일: 차를 가만히 둔 채 → 손으로 살짝 밀어 보며 '최대 회전 · 흔들림' 숫자를 보고
                     config.py 의 IMU_QUIET_GYRO · IMU_QUIET_ACC_STD 를 정한다 (가만히 있을 때보다 조금 크게)
--nudge 전에 꼭: ① 팀원 시험 노드 · #82 바퀴 노드 끄기 (이 스크립트도 확인함)
                 ② 차 앞뒤 50cm 비우기 ③ 차를 바로 들 수 있게 옆에 있기
⚠ 차는 마지막 속도를 계속 유지한다 → 이 스크립트는 끝날 때 · 오류 · Ctrl+C 때 0 속도를 보낸다.
   그래도 안 멈추면: 차 전원 스위치 / 팀원에게 `ros2 topic pub --once controller/cmd_vel geometry_msgs/msg/Twist "{}"`
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from car_link import Ros2Car  # noqa: E402

args = sys.argv[1:]
if "--watch" in args:
    car = Ros2Car(allow_drive=False)  # 읽기만 → 아무것도 보내지 않음
    print(f"읽는 중 (ROS_DOMAIN_ID={config.ROS_DOMAIN_ID}) — Ctrl+C 로 끝\n")
    try:
        while True:
            now = time.time()
            o = car.odom
            odom = (
                "odom 없음"
                if o is None
                else f"odom 속도 ({o[1]:+.3f}, {o[2]:+.3f}) m/s, 회전 {o[3]:+.3f} rad/s"
            )
            quiet, why, g, std = car.imu.status(now)
            imu = (
                why if g is None else f"IMU 최대 회전 {g:.3f} rad/s · 흔들림 {std:.3f} m/s² ({why})"
            )
            ok, reason = car.stop_status()
            print(
                f"[{'멈춤' if ok else '아님'}: {reason}]  {odom}  |  {imu}  |  다른 cmd_vel 보내는 곳 {car.other_publishers()}개"
            )
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        car.close()

elif "--nudge" in args:
    dx = float(args[args.index("--nudge") + 1])
    if not 0.01 <= abs(dx) <= 0.15:
        sys.exit("움직일 거리는 1~15cm 사이로 (예: --nudge 0.10, 뒤로는 --nudge -0.10)")
    if config.CAR_MODE != "direct":
        sys.exit("지금은 direct(직접 보내기) 시험만 됩니다. request 모드는 팀원과 형식 확정 후")
    car = Ros2Car(allow_drive=True)
    try:
        others = car.other_publishers()
        names = ", ".join(car.publisher_names()) or "없음"
        print(
            f"{config.CAR_CMD_TOPIC} 에 보내는 노드: {names}  (감시 프로그램 {config.CAR_IGNORE_PUBLISHERS} 는 괜찮음)"
        )
        if others:
            sys.exit(
                f"✗ 다른 프로그램이 {others}개 있습니다 → 팀원 시험 노드 · #82 노드를 끄고 다시"
            )
        ok, why = car.stop_status()
        print(f"지금 차 상태: {'멈춤' if ok else '확인 안 됨'} ({why})")
        speed = 0.05
        print(
            f"계획: {'앞' if dx > 0 else '뒤'}으로 {abs(dx) * 100:.0f}cm = {speed} m/s × {abs(dx) / speed:.1f}초"
        )
        input("차 앞뒤 50cm 를 비웠고, 차 옆에 있으면 Enter (Ctrl+C = 취소): ")
        car.drive(speed if dx > 0 else -speed, 0.0, 0.0, abs(dx) / speed)
        print("0 속도 보냄. 멈췄는지 확인 중...")
        t0 = time.time()
        while time.time() - t0 < 5:
            ok, why = car.stop_status()
            if ok:
                break
            time.sleep(0.1)
        print(
            f"{'✓ 멈춤 확인' if ok else '⚠ 멈춤 확인 안 됨'} ({why}, {time.time() - t0:.1f}초)  ← 자로 실제 거리도 재 보기"
        )
    except KeyboardInterrupt:
        print("\n취소 → 0 속도 보냄")
    except (RuntimeError, PermissionError) as e:
        print("✗", e)
    finally:
        car.close()  # 움직였으면 0 을 한 번 더 보내고 정리
else:
    sys.exit(__doc__)
