"""카메라를 뒤에서 계속 읽어 '가장 최근 사진' 을 들고 있는 일꾼 (윈도우 · 라즈베리파이 공통).

cam = Camera("0").start()
frame, t = cam.latest()     # 사진, 찍힌 시각
cam.stop()
"""

import sys
import threading
import time

import cv2


def windows_camera_index(name):
    """윈도우: 이름에 name 이 들어간 카메라의 번호 (OpenCV DSHOW 번호와 같은 순서). 못 찾으면 RuntimeError.
    2026-12-10: 노트북 카메라와 손목 카메라(icspring) 순서가 바뀌어 1번이 노트북 카메라가 됨 → 번호 대신 이름으로"""
    import re
    import shutil
    import subprocess

    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError(
            "카메라를 이름으로 찾으려면 ffmpeg 가 필요해요 (MOBILE_ARM_CAMERA 에 번호를 직접 넣어도 됨)"
        )
    r = subprocess.run(
        [exe, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
        capture_output=True,
        timeout=15,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    text = (r.stdout + r.stderr).decode("utf-8", "replace")
    names = re.findall(r'"([^"]+)" \(video\)', text)  # 영상 장치만, 나오는 순서 = 번호
    for i, n in enumerate(names):
        if name.lower() in n.lower():
            return i
    raise RuntimeError(f"'{name}' 카메라가 안 보여요 (꽂혀 있나요?). 지금 보이는 카메라: {names}")


def open_capture(source, size=(640, 480)):
    """카메라 열기. 숫자면 카메라 번호, 'name:이름' 이면 그 이름의 카메라(윈도우), 그 밖은 장치 경로/영상 파일"""
    if str(source).startswith("name:"):
        source = str(windows_camera_index(str(source)[5:]))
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

    FAIL_REOPEN_S = 1.0  # 이만큼 계속 사진을 못 읽으면 '끊김' 으로 보고 카메라를 닫았다 다시 연다
    REOPEN_EVERY_S = (
        2.0  # 다시 열기에 실패하면 이 간격으로 계속 시도 (A팀 튜토리얼: 2초 뒤 자동으로 다시 열림)
    )

    def __init__(self, source="0", size=(640, 480), rotate=None, log=print):
        import config

        self.source, self.size, self.log = (
            source,
            size,
            log,
        )  # 다시 열 때 같은 설정으로 열기 위해 기억
        self.cap = open_capture(source, size)
        self.reconnects = 0  # 몇 번 다시 연결했나 (기록 · 화면 표시용)
        self.connected = True  # 지금 사진이 들어오는 중인가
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
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        t0 = time.time()
        while self._frame is None and time.time() - t0 < 5:  # 첫 사진 올 때까지 최대 5초
            time.sleep(0.05)
        if self._frame is None:
            raise RuntimeError("카메라에서 사진이 오지 않습니다")
        return self

    def _loop(self):
        fail_since = None  # 사진 읽기가 처음 실패한 시각 (성공하면 None)
        while self._running:
            if self.cap is None:  # 끊긴 상태 → 2초마다 다시 열어 보기
                self._try_reopen()
                continue
            while self._exposure_req:  # 읽기와 설정이 동시에 일어나지 않게 같은 일꾼이 처리
                self._apply_exposure(self._exposure_req.pop(0))
            ok, frame = self.cap.read()
            if ok:
                fail_since = None
                if self.rotate is not None:
                    frame = cv2.rotate(frame, self.rotate)
                with self._lock:
                    self._frame, self._time = (
                        frame,
                        time.time(),
                    )  # 시각 = 사진을 '받은' 시각 (오래됨 판단 기준)
                continue
            now = time.time()
            fail_since = fail_since or now
            if now - fail_since < self.FAIL_REOPEN_S:
                time.sleep(0.05)  # 잠깐 실패는 흔함 → 쉬고 다시 (시각은 안 바뀜 → '오래됨')
                continue
            self.log(
                f"⚠ 카메라 {self.source}: {self.FAIL_REOPEN_S:.0f}초 넘게 사진이 안 옴 → 닫고 다시 연결합니다"
            )
            self.connected = False
            self.cap.release()
            self.cap = None
            fail_since = None

    def _try_reopen(self):
        try:
            cap = open_capture(self.source, self.size)
        except RuntimeError:
            cap = None
        if cap is None:
            end = time.time() + self.REOPEN_EVERY_S  # 잘게 나눠 쉬기 → stop() 이 오래 기다리지 않게
            while self._running and time.time() < end:
                time.sleep(0.1)
            return
        self.cap = cap
        if self.exposure is not None:  # 새로 연 카메라는 자동 밝기 → 고정해 둔 밝기 다시 걸기
            self._apply_exposure(self.exposure)
        self.reconnects += 1
        self.connected = True
        self.log(
            f"✓ 카메라 {self.source} 다시 연결됨 ({self.reconnects}번째). 끊기기 전 사진은 '오래됨' 으로 남음"
        )

    def latest(self, max_age=None):
        """(사진, 받은 시각). max_age(초)를 주면 그보다 오래된 사진은 None 으로 돌려준다
        (카메라가 끊겨도 마지막 사진은 남아 있으므로, 위치를 잴 때는 max_age 를 꼭 줄 것)"""
        with self._lock:
            if self._frame is None or (max_age is not None and time.time() - self._time > max_age):
                return None, self._time
            return self._frame.copy(), self._time

    def stop(self):
        self._running = False
        thread = getattr(self, "_thread", None)
        if thread:
            thread.join(timeout=3)  # 읽는 일꾼이 끝난 뒤 닫기 (읽는 중에 닫으면 멈출 수 있음)
            if thread.is_alive():  # 사진 읽기에서 멈춰 버림 (드물게 USB 가 빠질 때) → 닫지 않고 둠
                self.log(
                    f"⚠ 카메라 {self.source}: 읽기가 멈춰 있어 닫지 않고 둡니다 (프로그램이 끝나면 풀림)"
                )
                return
        if self.cap is None:
            return
        if self.exposure is not None:  # 어둡게 고정했으면 자동으로 되돌리고 끄기
            self._apply_exposure(None)  # (리눅스는 카메라를 닫아도 설정이 남음)
        self.cap.release()
