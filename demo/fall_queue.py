"""낙상 확인 중에 온 낙상 의심을 버리지 않고 하나 기다려 두기 (PC 데모카, 이슈 초안 1번).

로봇카가 낙상을 확인하는 동안(예: "보러 오기" check) 다른 낙상 의심(예: 5초 뒤 samsung)이 오면
전에는 버렸다. 그러면 폰은 결과를 기다리기만 하고, 진짜 낙상이 확인되지 않을 수 있다.
그래서 **하나만** 기다려 두고, 지금 확인이 끝나면 그것을 확인한다.

- 진짜 낙상 의심(check가 아닌 것)이 check보다 앞선다
- 같은 종류끼리는 새것으로 바꾼다 (최근 일이 더 중요)

실제 차(car/watchout_car_node.py)는 최소리 담당이라 고치지 않았다. 같은 규칙을 쓰면 된다.
"""

from __future__ import annotations

from demo.protocol import FallEvent

CHECK = "check"


def is_real(event: FallEvent) -> bool:
    """check(묻지 않고 보러 오기)가 아닌 낙상 의심"""
    return event.source != CHECK


def keep_waiting(waiting: FallEvent | None, new: FallEvent) -> FallEvent:
    """확인 중에 [new]가 왔다. 기다려 둘 하나를 고른다"""
    if waiting is None:
        return new
    if is_real(waiting) and not is_real(new):
        return waiting  # 진짜 낙상 의심을 check로 바꾸지 않는다
    return new
