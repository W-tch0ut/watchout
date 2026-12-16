"""팔 손목 카메라를 누가 쓰는지 모아 켜고 끌 때를 정한다 (#199 출동 영상, #200 실시간 영상).

손목 카메라는 팔 서비스가 `camera` `on`을 받은 동안만 화면을 보낸다. 차 노드에서 쓰는 쪽은 셋이다.
- 출동 영상 녹화: 낙상 신호부터 녹화가 끝날 때까지
- 보호자 실시간 영상: 보호자가 📹를 켠 동안 (최대 3분)
- 낙상 확인·따라 보기 (#46 --vision pose): 둘러보기부터 확정 뒤 따라 보기가 끝날 때까지

한쪽이 끝나도 다른 쪽이 쓰고 있으면 카메라를 끄지 않는다. 예전에는 녹화가 끝나면 무조건 껐다.
그래서 녹화가 끝난 뒤 보호자가 보는 중이면 화면이 끊겼다.
"""

from __future__ import annotations


class CameraSwitch:
    """녹화·실시간이 각각 카메라를 원하는지 기억하고, 켜짐/꺼짐이 바뀔 때만 알려 준다."""

    def __init__(self) -> None:
        self._recording = False
        self._watching = False
        self._checking = False

    @property
    def on(self) -> bool:
        """하나라도 쓰면 켜 둔다."""
        return self._recording or self._watching or self._checking

    def set_recording(self, wanted: bool) -> bool | None:
        """녹화가 카메라를 원하는지 바꾼다. 켜짐이 바뀌면 새 상태(True/False), 그대로면 None."""
        before = self.on
        self._recording = wanted
        return self._changed(before)

    def set_watching(self, wanted: bool) -> bool | None:
        """보호자 실시간 영상이 카메라를 원하는지 바꾼다. 돌려주는 값은 [set_recording]과 같다."""
        before = self.on
        self._watching = wanted
        return self._changed(before)

    def set_checking(self, wanted: bool) -> bool | None:
        """낙상 확인·따라 보기가 카메라를 원하는지 바꾼다. 돌려주는 값은 [set_recording]과 같다."""
        before = self.on
        self._checking = wanted
        return self._changed(before)

    def _changed(self, before: bool) -> bool | None:
        after = self.on
        return after if after != before else None
