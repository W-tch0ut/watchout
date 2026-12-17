"""낙상 신호 때 팔이 든 물건을 바닥에 내려놓기 (시연: 물어와 도중 낙상).

물어와·가져와로 물건을 든 채 낙상 신호가 오면, 차 노드는 팔을 멈추고 물건을 차 옆 바닥에
내려놓은 뒤 낙상 확인(둘러보기)을 시작한다. 팔 서비스의 place는 들고 있지 않으면 움직이지 않고
바로 placed(held:false)라서, 무엇을 들었는지 몰라도 늘 보내도 된다 (arm/arm_service.py).
내려놓기가 실패해도 낙상 확인은 그대로 이어 간다 (2026-12-09 팀원과 합의).

모터·MQTT에는 접근하지 않는다. 팔 명령 보내기·기다리기는 받은 함수로만 한다.
"""

from __future__ import annotations

from collections.abc import Callable

# 차 옆 바닥 (팔 받침 앞 14cm·옆 19cm). 물어와 도중이면 주인이 차 앞에 있어 옆이 안전하다.
PLACE_COMMAND = {"cmd": "place", "where": "side", "dir": "left"}
PLACE_TIMEOUT_S = 25.0  # 팔 place 최대 20초 (#255) + 여유
STOP_SETTLE_S = 1.2  # 팔 멈춤은 최대 약 1초 (#219). 하던 잡기·건네기를 먼저 멈춘다
QUICK_FAIL_S = 2.0  # 이보다 빨리 failed면 아직 멈추는 중(busy)으로 보고 한 번 더 보낸다
RETRY_WAIT_S = 1.0


def put_down(
    call: Callable[[dict, float], str | None],
    stop_arm: Callable[[], None],
    sleep: Callable[[float], None],
    now: Callable[[], float],
    log: Callable[[str], None],
) -> str | None:
    """팔을 멈추고 든 물건을 내려놓는다. 팔의 끝 답(placed·failed…)을, 답이 없으면 None을 준다.

    call(명령, 최대 시간)은 팔 명령 하나를 보내고 끝 답의 result를 돌려준다.
    """
    stop_arm()
    sleep(STOP_SETTLE_S)
    result = None
    for attempt in range(2):
        started = now()
        result = call(dict(PLACE_COMMAND), PLACE_TIMEOUT_S)
        quick_fail = result == "failed" and now() - started < QUICK_FAIL_S
        if quick_fail and attempt == 0:
            log("fall put down: arm still busy → try again")
            sleep(RETRY_WAIT_S)
            continue
        break
    log(f"fall put down: {result or 'no reply'}")
    return result
