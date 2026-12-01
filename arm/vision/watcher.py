"""항상 켜져 있는 'AI 눈': 카메라 사진을 계속 AI 에 넣고, 위험한지 판단해 둔다.

    w = Watcher().start()
    w.unsafe()        # True 면 팔을 멈춰야 함
    w.targets()       # 지금 보이는 집을 물체들
    w.stop()

안전 원칙 (모르면 멈춘다):
  - 인식 결과가 오래되면(카메라 · AI 멈춤) → 위험
  - 사람이 사라져도 RESUME_DELAY 초 동안 계속 안 보여야 → 안전
"""

import threading
import time

import config
from vision.camera import Camera
from vision.detector import make_detector, person_danger


class Watcher:
    def __init__(self, camera=None, detector=None):
        self.camera = camera or Camera(config.CAMERA, config.CAMERA_SIZE)
        self.detector = detector or make_detector()  # Hailo(자동차 Pi) 또는 YOLO(CPU)
        self.found, self.frame = [], None
        self.result_time = 0.0  # 마지막 인식 결과 시각
        self.last_person_time = 0.0  # 마지막으로 사람이 위험하게 보인 시각
        self.fps = 0.0  # 1초에 몇 번 인식하나
        self._running = False
        self._thread = None

    def start(self):
        self.camera.start()
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def _loop(self):
        try:
            self._watch()
        finally:
            close = getattr(self.detector, "close", None)  # Hailo 칩 놓아주기 (연 일꾼이 직접 닫음)
            if close:
                close()

    def _watch(self):
        while self._running:
            frame, t = self.camera.latest()
            if frame is None or time.time() - t > config.DETECTION_MAX_AGE:
                time.sleep(0.05)  # 사진이 오래됨 → 결과를 갱신하지 않음 → unsafe() 가 True 가 됨
                continue
            t0 = time.time()
            try:
                found = self.detector.detect(frame)
            except Exception as e:  # AI 오류 → 결과 갱신 안 함 (= 위험으로 처리됨)
                print("인식 오류:", e)
                time.sleep(0.5)
                continue
            if person_danger(found):
                self.last_person_time = time.time()
            self.found, self.frame, self.result_time = found, frame, time.time()
            self.fps = 0.8 * self.fps + 0.2 / max(1e-3, time.time() - t0)

    def stale(self):
        """인식 결과가 너무 오래됨 (카메라 빠짐 · AI 멈춤)"""
        return time.time() - self.result_time > config.DETECTION_MAX_AGE

    def unsafe(self):
        if self.stale():
            return True
        return time.time() - self.last_person_time < config.RESUME_DELAY

    def reason(self):
        if self.stale():
            return "카메라/AI 응답 없음"
        if self.unsafe():
            return "사람 감지"
        return "안전"

    def targets(self):
        return [f for f in self.found if f["name"] in config.TARGET_CLASSES]

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=3)  # 인식 일꾼이 Hailo 를 닫을 때까지 기다림
        self.camera.stop()
