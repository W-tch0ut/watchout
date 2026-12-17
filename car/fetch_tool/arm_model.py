"""성완님이 손목 카메라 사진으로 학습한 모델(my_best.hef)로 물건 찾기 (차 전용, 2026-12-15).

fetch_run의 찾기·가까이서 다시 보기가 쓰는 ObjectDetector(COCO)와 같은 모양으로 쓴다:
open() / close() / detect_objects(bgr) → [(이름, 점수, (x0, y0, x1, y1)), ...]
이름은 성완님 모델 이름 그대로(cup·glasses·phone·remote·teddy), 기준 점수도 성완님이 정한
HAILO_CLASS_CONFIDENCE(리모컨·폰·컵 0.60, 안경 0.55)를 성완님 코드가 그대로 적용한다.
사람은 모르는 모델이라 사람 찾기(빛 가진 사람 등)에는 쓰지 않는다.

칩(Hailo)은 한 프로그램만 연다(성완님 ObjectFinder는 혼자 쓰기). 팔이 잡는 동안은 팔이 같은
모델로 칩을 써야 하니 fetch_run이 잡기 전에 close(), 끝난 뒤 다시 open()한다.
성완님 파일은 고치지 않고 불러 쓰기만 한다.
"""

import sys
from pathlib import Path

ARM_DIR = (
    Path(__file__).resolve().parent.parent / "mobile_arm"
)  # 컨테이너 /home/ubuntu/shared/mobile_arm


class ArmModelDetector:
    def __init__(self):
        if str(ARM_DIR) not in sys.path:
            sys.path.insert(0, str(ARM_DIR))
        from vision.object_finder import ObjectFinder

        self._finder = ObjectFinder(backend="hailo")
        self._session = None

    @property
    def names(self):
        return list(self._finder.names)

    def open(self):
        if self._session is None:
            session = self._finder.session()
            session.__enter__()  # 칩을 잡는다 (못 열면 ChipBusy)
            self._session = session

    def close(self):
        if self._session is not None:
            session, self._session = self._session, None
            session.__exit__(None, None, None)  # 칩을 돌려준다

    def detect_objects(self, bgr):
        return [(d["name"], float(d["conf"]), tuple(d["box"])) for d in self._finder.detect(bgr)]

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()
        return False
