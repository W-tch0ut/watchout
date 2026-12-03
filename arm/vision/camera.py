"""카메라를 뒤에서 계속 읽어 '가장 최근 사진' 을 들고 있는 일꾼 (윈도우 · 라즈베리파이 공통).

cam = Camera("0").start()
frame, t = cam.latest()     # 사진, 찍힌 시각
cam.stop()
"""

import sys
import threading
import time

import cv2


def open_capture(source, size=(640, 480)):
    """카메라 열기. 숫자면 카메라 번호, 글자면 장치 경로/영상 파일"""
    src = int(source) if str(source).isdigit() else source
    if sys.platform.startswith("win") and isinstance(src, int):
        cap = cv2.VideoCapture(src, cv2.CAP_DSHOW)  # 윈도우: 빨리 열리는 방식
    elif sys.platform.startswith("linux") and (
        isinstance(src, int) or str(src).startswith("/dev/")
    ):
        cap = cv2.VideoCapture(
            src, cv2.CAP_V4L2
        )  # 라즈베리파이(USB 카메라, 번호 · /dev 경로) — GStreamer 경고 없이 바로
    else:
        cap = cv2.VideoCapture(src)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, size[0])
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, size[1])
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # 오래된 사진이 쌓이지 않게
    if not cap.isOpened():
        raise RuntimeError(
            f"카메라 {source} 를 열 수 없습니다 (번호 확인, 다른 프로그램이 쓰는지 확인)"
        )
    return cap


class Camera:
    _ROT = {
        90: cv2.ROTATE_90_COUNTERCLOCKWISE,
        -90: cv2.ROTATE_90_CLOCKWISE,
        270: cv2.ROTATE_90_CLOCKWISE,
        180: cv2.ROTATE_180,
    }

    def __init__(self, source="0", size=(640, 480), rotate=None):
        import config

        self.cap = open_capture(source, size)
        self.rotate = self._ROT.get(
            config.CAMERA_ROTATE if rotate is None else rotate
        )  # 누운 카메라 바로 세우기
        self._frame, self._time = None, 0.0
        self._lock = threading.Lock()  # 두 일꾼이 동시에 사진을 건드리지 않게
        self._running = False
        self._exposure_req = []  # 밝기(노출) 바꾸기 요청 → 사진 읽는 일꾼이 처리
        self.exposure = None  # None = 자동 밝기, 숫자 = 고정 값

    def set_exposure(self, value):
        """밝기 고정(숫자) 또는 자동(None). 값 단위는 운영체제마다 다름:
        윈도우 = 2의 거듭제곱 초 (-6 = 1/64초, 작을수록 어두움), 리눅스(Pi) = 0.1ms 단위 (50 = 5ms)
        비컨 찾을 때만 어둡게 하고, 끝나면 꼭 set_exposure(None) 으로 되돌린다 (물건 찾기는 자동 밝기)"""
        self.exposure = value
        self._exposure_req.append(value)

    def _apply_exposure(self, value):
        win = sys.platform.startswith("win")
        if value is None:  # 자동으로 되돌리기
            self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.75 if win else 3)
        else:  # 수동 고정
            self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25 if win else 1)
            self.cap.set(cv2.CAP_PROP_EXPOSURE, value)

    def start(self):
        self._running = True
        threading.Thread(target=self._loop, daemon=True).start()
        t0 = time.time()
        while self._frame is None and time.time() - t0 < 5:  # 첫 사진 올 때까지 최대 5초
            time.sleep(0.05)
        if self._frame is None:
            raise RuntimeError("카메라에서 사진이 오지 않습니다")
        return self

    def _loop(self):
        while self._running:
            while self._exposure_req:  # 읽기와 설정이 동시에 일어나지 않게 같은 일꾼이 처리
                self._apply_exposure(self._exposure_req.pop(0))
            ok, frame = self.cap.read()
            if ok:
                if self.rotate is not None:
                    frame = cv2.rotate(frame, self.rotate)
                with self._lock:
                    self._frame, self._time = frame, time.time()
            else:
                time.sleep(0.05)  # 실패하면 잠깐 쉬고 다시 (시각은 안 바뀜 → '오래됨')

    def latest(self):
        with self._lock:
            return (None if self._frame is None else self._frame.copy()), self._time

    def stop(self):
        self._running = False
        time.sleep(0.1)
        if self.exposure is not None:  # 어둡게 고정했으면 자동으로 되돌리고 끄기
            self._apply_exposure(None)  # (리눅스는 카메라를 닫아도 설정이 남음)
        self.cap.release()
