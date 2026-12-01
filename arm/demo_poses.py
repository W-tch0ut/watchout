"""가상 팔(fake) 연습용 고정 자세 만들기. 실물 팔에는 쓰지 않는다 (실물은 04_teach_poses.py 로 직접 가르침).
가상 팔 자세는 data/poses_fake.json 에 따로 저장되므로 실물 자세와 섞이지 않는다.
"""

# 서보 각도(도): base, shoulder, elbow, wrist_pitch, wrist_roll
DEMO = {
    "drive_fold": {1: 0, 2: -96, 3: 88, 4: -90, 5: 0},  # 빈손 주행: 최대한 접음
    "carry": {1: 0, 2: -80, 3: 75, 4: -40, 5: 0},  # 물건 들고 주행: 몸 쪽으로 붙임
    "look": {1: 0, 2: -70, 3: 60, 4: -30, 5: 0},  # 손목 카메라로 앞 바닥 보기
    "handover": {1: 0, 2: -40, 3: 30, 4: 10, 5: 0},  # 사람 쪽으로 앞으로 뻗기 (가슴 높이)
}


def make_demo_poses(bot, names):
    if bot.real:
        raise RuntimeError("연습용 자세는 가상 팔에서만 만듭니다")
    for name in names:
        bot.move_all(DEMO[name], speed=0)  # 가상 팔에서 바로 도착
        bot.wait_until_settled(timeout=2)
        bot.save_pose(name)
