"""팔의 물체 인식기 (cup · glasses · phone · remote) — 차에선 Hailo 칩, PC 에선 CPU 를 알아서 고른다.

    finder = ObjectFinder()                  # 차 Pi(칩 있음) → models/my_best.hef / 그 밖 → models/my_best.pt
    with finder.session():                   # ← 이 구간 동안만 칩을 잡음 (찾기 · 위치 맞춤)
        found = finder.detect(frame)         # 결과 모양은 detector.Detector 와 같음
    # 구간이 끝나면 칩을 돌려줌 → 팀의 사람 인식 노드가 칩을 쓸 수 있음

팀 역할 나눔 (2026-12-09 결정 D): 차 = 사람 인식, 팔 = 물체 인식, 칩 하나는 '차례로' 쓴다.
  - 팔은 '물체 모델만' 칩에 올린다 (사람 모델은 올리지 않음 → 41ms)
  - 칩을 다른 프로그램이 쓰고 있으면 몇 번 다시 해 보고, 그래도 안 되면 ChipBusy → 팔을 움직이지 않는다
"""

import contextlib
import importlib.util
import time
from pathlib import Path

import config


class ChipBusy(RuntimeError):
    """Hailo 칩을 다른 프로그램(팀 사람 인식 노드 등)이 쓰고 있어서 못 엶"""


def pick_backend(choice=None):
    """'hailo' 또는 'cpu' 고르기. choice: auto(기본) · hailo · cpu (환경변수 MOBILE_ARM_ARM_DETECTOR)"""
    choice = (choice or config.ARM_DETECTOR).lower()
    if choice in ("hailo", "cpu"):
        return choice
    has_chip = (
        importlib.util.find_spec("hailo_platform") is not None
        and Path("/dev/hailo0").exists()
        and config.MY_MODEL_HEF.exists()
    )
    return "hailo" if has_chip else "cpu"


class ObjectFinder:
    def __init__(self, backend=None, retries=None, retry_wait=None, make_hailo=None, make_cpu=None):
        self.backend = pick_backend(backend)
        self.retries = config.CHIP_OPEN_RETRIES if retries is None else retries
        self.retry_wait = config.CHIP_OPEN_WAIT if retry_wait is None else retry_wait
        self._in_session = False
        if self.backend == "hailo":
            from vision.detector import load_my_labels

            self.names = load_my_labels()  # 이름 목록은 칩을 안 열어도 알 수 있음
            if make_hailo is None:
                from vision.hailo_detector import HailoDetector

                # 혼자 쓰기(shared=False) + 칩 전용 물체별 기준선(HAILO_CLASS_CONFIDENCE). 여는 건 session() 에서
                def make_hailo():
                    return HailoDetector(
                        hef_path=config.MY_MODEL_HEF, names=self.names, shared=False
                    )  # noqa: E731

            self._det = make_hailo()
            print(f"물체 인식기: Hailo 칩 ({config.MY_MODEL_HEF.name})")
        else:
            if make_cpu is None:
                from vision.detector import Detector

                make_cpu = lambda: Detector(model_path=config.MY_MODEL_PT)  # noqa: E731
            self._det = make_cpu()
            self.names = self._det.names
            print(f"물체 인식기: CPU ({config.MY_MODEL_PT.name})")

    # ── 칩 잡기 · 돌려주기 ──────────────────────────────────────────────
    def _open_chip(self):
        """칩 열기. 다른 프로그램이 쓰고 있으면 retry_wait 초 쉬고 다시 (총 retries 번)"""
        last = None
        for i in range(max(1, self.retries)):
            try:
                self._det.open()
                return
            except Exception as e:  # 칩 사용 중 · 연결 오류 → 잠깐 뒤 다시
                last = e
                self._det.close()  # 반쯤 열린 것 정리
                if i + 1 < self.retries:
                    print(
                        f"  칩을 못 엶 ({i + 1}/{self.retries}) — 다른 프로그램이 쓰는 중일 수 있음, {self.retry_wait}초 뒤 다시"
                    )
                    time.sleep(self.retry_wait)
        raise ChipBusy(
            f"Hailo 칩을 {self.retries}번 시도했지만 못 열었습니다 (다른 프로그램이 쓰는 중?): {last}"
        )

    @contextlib.contextmanager
    def session(self):
        """이 구간 동안만 칩을 잡고, 끝나면(오류가 나도) 돌려준다. CPU 면 아무 일도 안 함.
        구간 시작에서 칩을 바로 열어 봄 → 못 열면 ChipBusy (팔이 움직이기 전에 알 수 있게)"""
        if (
            self.backend != "hailo" or self._in_session
        ):  # CPU, 또는 이미 구간 안 (겹쳐 불러도 한 번만)
            yield self
            return
        self._open_chip()
        self._in_session = True
        try:
            yield self
        finally:
            self._in_session = False
            self._det.close()  # 칩 돌려주기

    # ── 사진 한 장 → 찾은 것들 ─────────────────────────────────────────
    def detect(self, frame):
        if (
            self.backend == "hailo" and not self._in_session
        ):  # 구간 밖에서 부르면 이 한 번만 열고 닫음
            with self.session():
                return self._det.detect(frame)
        return self._det.detect(frame)

    def close(self):
        if hasattr(self._det, "close"):
            self._det.close()
