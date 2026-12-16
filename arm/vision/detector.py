"""YOLO 로 사진 속 사람 · 물체 찾기.

det = make_detector()                 # 설정대로 Hailo 또는 YOLO(CPU) 자동 선택 (+ 내 모델 있으면 함께)
det = Detector()                      # config.MODEL 사용 (CPU)
found = det.detect(frame)             # [{"name": "person", "conf": 0.91, "box": (x1,y1,x2,y2), "area": 0.23, ...}]
"""

import config


class Detector:
    def __init__(self, model_path=None, conf=None, imgsz=None):
        from ultralytics import YOLO  # 무거워서 쓸 때만 불러옴

        self.model_path = str(model_path or config.MODEL)
        self.model = YOLO(self.model_path, task="detect")
        self.names = list(self.model.names.values())  # 이 모델이 아는 이름들
        self.conf = conf or config.CONFIDENCE
        self.imgsz = imgsz or config.IMG_SIZE
        # 물체별 기준선: 기준선을 직접 준 경우(예: 관제 화면의 슬라이더용 0.10)엔 쓰지 않음
        self.class_conf = class_conf(self.names) if conf is None else {}

    def detect(self, frame):
        """사진 한 장 → 찾은 것들의 목록"""
        h, w = frame.shape[:2]
        low = min(
            [self.conf, *self.class_conf.values()]
        )  # 가장 낮은 기준선으로 한 번 찾고 아래에서 물체별로 거름
        r = self.model.predict(frame, conf=low, imgsz=self.imgsz, verbose=False)[0]
        out = []
        for box, cls, cf in zip(
            r.boxes.xyxy.tolist(), r.boxes.cls.tolist(), r.boxes.conf.tolist(), strict=False
        ):
            if cf < self.class_conf.get(r.names[int(cls)], self.conf):
                continue  # 이 물체의 기준선보다 낮음
            x1, y1, x2, y2 = box
            out.append(
                {
                    "name": r.names[int(cls)],  # 무엇인지 (person, cup ...)
                    "conf": round(cf, 2),  # 확신도 0~1
                    "box": (int(x1), int(y1), int(x2), int(y2)),  # 상자 위치 (픽셀)
                    "center": ((x1 + x2) / 2 / w, (y1 + y2) / 2 / h),  # 상자 가운데 (화면 비율 0~1)
                    "area": (x2 - x1)
                    * (y2 - y1)
                    / (w * h),  # 화면에서 차지하는 비율 (클수록 가까움)
                }
            )
        return out


def class_conf(names, hailo=False):
    """물체별 기준선 — '내 물체 모델' 일 때만. hailo=True 면 칩용 표(HAILO_CLASS_CONFIDENCE)
    기본 모델(80가지)에도 cup · remote 같은 이름이 있지만, 그쪽은 사람만 쓰므로 적용하지 않음"""
    if "person" in names:
        return {}
    table = config.HAILO_CLASS_CONFIDENCE if hailo else config.CLASS_CONFIDENCE
    return {n: v for n, v in table.items() if n in names}


def hailo_ready():
    """Hailo 를 쓸 수 있나? → (가능 여부, 이유)"""
    import importlib.util
    from pathlib import Path

    if importlib.util.find_spec("hailo_platform") is None:
        return False, "hailo_platform 라이브러리 없음 (도커 안: install_in_container.sh)"
    if not Path("/dev/hailo0").exists():
        return False, "/dev/hailo0 없음 (Hailo 칩 미연결, 또는 도커에 --device /dev/hailo0 안 줌)"
    if not Path(config.HAILO_HEF).exists():
        return False, f"모델 파일 없음: {config.HAILO_HEF}"
    if config.HAILO_SHARED:  # 서비스 공유 모드: 서비스 소켓이 보여야 함
        sock = config.hailo_service_socket()
        if not Path(sock).exists():
            return False, (
                f"공유 모드인데 hailort 서비스 소켓이 없음: {sock} "
                "(차 본체 설정·HAILORT_SERVICE_ADDRESS 확인, 또는 MOBILE_ARM_HAILO_SHARED=0)"
            )
    return True, "준비됨"


class MultiDetector:
    """인식기 여러 개의 결과를 합침. 첫 번째 = 사람 감지(안전)용 기본 모델, 다음 = 내 물체 모델.
    기본 모델은 80가지를 다 알지만 여기서는 '사람' 만 남긴다
    (안 그러면 기본 모델의 cell phone · suitcase · cup 같은 상자가 섞여서 팔이 엉뚱한 것을 집으러 감).
    하나라도 오류가 나면 오류를 그대로 올려 보냄 → watcher 가 '위험' 으로 보고 팔을 멈춤"""

    BASE_KEEP = ("person",)  # 기본 모델에서 남길 이름

    def __init__(self, detectors, owner=None):
        self.detectors = detectors
        self.owner = owner  # 모델들이 같이 쓰는 칩 연결 (HailoChip) — 마지막에 닫음
        self.names = list(self.BASE_KEEP) + [n for d in detectors[1:] for n in d.names]

    def detect(self, frame):
        found = [
            f for f in self.detectors[0].detect(frame) if f["name"] in self.BASE_KEEP
        ]  # 기본 모델: 사람만
        for d in self.detectors[1:]:  # 내 모델: 전부
            found += d.detect(frame)
        return found

    def close(self):
        try:
            for d in self.detectors:  # 모델(스트림) 먼저 닫고
                if hasattr(d, "close"):
                    d.close()
        finally:
            if self.owner is not None:  # 칩 연결은 맨 마지막에 한 번만 반납
                self.owner.close()


def load_my_labels():
    """내 모델 이름 목록 (models/my_best.labels.json)"""
    import json

    return json.loads(config.MY_LABELS.read_text(encoding="utf-8"))["names"]


def make_detector():
    """설정(config.DETECTOR)에 따라 Hailo 또는 YOLO(CPU) 인식기를 만든다.
    내 모델(my_best)이 있으면 기본 모델과 '함께' 돌린다 (사람 감지가 빠지지 않게)."""
    choice = config.DETECTOR.lower()
    use_hailo = False
    if choice in ("auto", "hailo"):
        use_hailo, why = hailo_ready()
        if not use_hailo and choice == "hailo":
            raise RuntimeError("Hailo 를 쓸 수 없습니다: " + why)
        if not use_hailo:
            print(f"Hailo 안 씀: {why}")

    if use_hailo:
        from vision.hailo_detector import HailoChip, HailoDetector

        if config.MY_MODEL_HEF.exists() and config.MY_LABELS.exists():
            # 모델 2개가 칩 연결 하나를 번갈아 씀.
            # HAILO_SHARED=1 → 서비스 경유(팀 사람 노드와도 동시에) / 0 → 이 프로그램 안에서만(칩을 잠깐 혼자 잡음)
            chip = HailoChip(service=config.HAILO_SHARED)
            how = "서비스 공유" if chip.service else "이 프로그램만"
            print(
                f"인식기: Hailo-8 × 2, {how}  (사람: {config.HAILO_HEF} + 내 모델: {config.MY_MODEL_HEF})"
            )
            base = HailoDetector(device=chip)
            mine = HailoDetector(hef_path=config.MY_MODEL_HEF, names=load_my_labels(), device=chip)
            det = MultiDetector([base, mine], owner=chip)
        else:
            print(f"인식기: Hailo-8 ({config.HAILO_HEF})")
            det = base = HailoDetector()
    else:
        base = Detector()
        if config.MY_MODEL_PT.exists():
            print(f"인식기: YOLO/CPU × 2  (사람: {config.MODEL} + 내 모델: {config.MY_MODEL_PT})")
            det = MultiDetector([base, Detector(model_path=config.MY_MODEL_PT)])
        else:
            print(f"인식기: YOLO/CPU ({config.MODEL})")
            det = base

    if "person" not in base.names:  # 안전 확인: 기본 모델이 사람을 모르면 시작하지 않음
        raise RuntimeError(
            "기본 모델이 'person'(사람)을 모릅니다 → 사람 감지 안전 기능이 꺼지므로 시작하지 않습니다. "
            "내 모델은 models/my_best.pt 로 넣으세요 (기본 모델과 함께 돌아감)"
        )
    return det


def person_danger(found):
    """사람 때문에 멈춰야 하나? (config 의 규칙대로)"""
    people = [f for f in found if f["name"] == "person"]
    if config.PERSON_STOP_ANY:
        return bool(people)
    return any(p["area"] >= config.PERSON_NEAR_AREA for p in people)


def draw(frame, found, danger=False):
    """사진 위에 상자와 이름을 그림 (화면 확인용)"""
    import cv2

    for f in found:
        x1, y1, x2, y2 = f["box"]
        color = (
            (0, 0, 255) if f["name"] == "person" else (0, 200, 0)
        )  # 사람 = 빨강, 물체 = 초록 (BGR)
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
        cv2.putText(
            frame,
            f"{f['name']} {f['conf']:.2f}",
            (x1, max(15, y1 - 5)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            color,
            2,
        )
    if danger:
        cv2.putText(
            frame, "PERSON - ARM STOP", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 3
        )
    return frame
