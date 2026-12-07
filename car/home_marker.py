"""하우스(집) 마커를 찾아 차 기준 위치·방향으로 바꾼다 (하우스 복귀).

하우스 안쪽 뒷벽에 인쇄한 ArUco 마커(4x4_50, id 0, 한 변 17cm, A4 한 장)를 붙인다.
차 앞 컬러 카메라 사진에서 마커 네 꼭짓점을 찾고(OpenCV aruco), 한 변 길이를 알고 있으니
solvePnP로 "카메라에서 마커까지의 위치·기울기"를 구한다. 그 값을 차 기준
(차 중심, x 앞 +, y 왼쪽 +, 회전 왼쪽 +)으로 바꿔 MarkerSighting으로 돌려준다.

- 계산(카메라 좌표 → 차 좌표)은 numpy만 쓴다 → 차 없이 테스트한다.
- OpenCV는 MarkerDetector를 만들 때 불러온다. 차 컨테이너는 OpenCV 4.5.4(옛 aruco 함수),
  PC는 4.7 이상(새 ArucoDetector)이라 둘 다 부를 수 있게 했다.
- 사진은 저장하지 않고, 찾은 숫자(위치·방향)만 쓴다.

마커 인쇄용 그림 만들기 (PC, demo/requirements.txt의 opencv-python):

    python -m car.home_marker --make home_marker.png
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from car.depth_obstacle import CameraIntrinsics

MARKER_DICT = "DICT_4X4_50"
DEFAULT_MARKER_ID = 0
# 인쇄한 마커의 검은 테두리 바깥 한 변. A4 한 장을 꽉 채운 크기(tools/make_home_marker_sheet.py).
# 8cm는 약 1.5m까지만 읽혀(2026-12-04 실제 차) 4m × 4m 방 어디서든 보이게 키웠다
# (가상 카메라 640×480 시험: 약 3~4m). 돌기 지점(렌즈에서 약 0.41m)에서도 화면에 다 들어온다.
DEFAULT_MARKER_SIZE_M = 0.17


@dataclass(frozen=True)
class MarkerSighting:
    """차 기준 마커 위치와 방향.

    x_m, y_m: 차 중심에서 마커 가운데까지 (앞 +, 왼쪽 +).
    heading_rad: 마커를 정면으로 바라보는 방향(= 집 안쪽 방향)이 차 정면에서 왼쪽으로 몇 rad인지.
                 0이면 차가 집 입구를 똑바로 보고 있다.
    """

    x_m: float
    y_m: float
    heading_rad: float
    stamp: float

    @property
    def distance_m(self) -> float:
        return math.hypot(self.x_m, self.y_m)


def sighting_from_camera(
    rotation: np.ndarray,
    translation: np.ndarray,
    *,
    lens_x_m: float,
    camera_pitch_deg: float,
    stamp: float,
) -> MarkerSighting:
    """solvePnP 결과(마커 → 카메라 광학 좌표) → 차 기준 MarkerSighting.

    광학 좌표: x 오른쪽, y 아래, z 렌즈 정면. 카메라가 아래로 pitch만큼 숙여져 있으면
    앞 = z·cos(p) − y·sin(p) (car/depth_obstacle.py와 같은 식), 왼쪽 = −x.
    마커 좌표의 z축은 마커 면에서 카메라 쪽으로 나온다. 그 반대(−z)가 집 안쪽 방향이다.
    """
    pitch = math.radians(camera_pitch_deg)
    c, s = math.cos(pitch), math.sin(pitch)

    def to_car(v: np.ndarray) -> tuple[float, float]:
        x, y, z = (float(v[0]), float(v[1]), float(v[2]))
        return z * c - y * s, -x

    t = np.asarray(translation, dtype=float).reshape(3)
    forward, left = to_car(t)
    normal = np.asarray(rotation, dtype=float).reshape(3, 3)[:, 2]
    nf, nl = to_car(-normal)
    return MarkerSighting(
        x_m=forward + lens_x_m,
        y_m=left,
        heading_rad=math.atan2(nl, nf),
        stamp=stamp,
    )


def marker_corners_3d(size_m: float) -> np.ndarray:
    """마커 네 꼭짓점의 마커 좌표 (aruco 순서: 왼위, 오른위, 오른아래, 왼아래)."""
    h = size_m / 2
    return np.array([[-h, h, 0.0], [h, h, 0.0], [h, -h, 0.0], [-h, -h, 0.0]], dtype=np.float64)


@dataclass
class MarkerLookStats:
    """집에 한 번 가는 동안 마커를 어떻게 찾았는지 센다 → 못 찾았을 때 폰에 까닭을 보여 준다.

    사진 내용은 담지 않고 숫자·마커 번호만 센다.
    """

    frames: int = 0  # 마커를 찾아본 사진 수
    no_info: int = 0  # camera_info가 없어 못 찾아본 사진 수
    errors: int = 0  # 사진을 못 읽은 수
    last_error: str = ""
    found: int = 0  # 집 마커를 찾은 사진 수
    mirrored: int = 0  # 좌우를 뒤집어야 찾은 사진 수
    other_ids: set[int] = field(default_factory=set)

    def reset(self) -> None:
        self.__init__()

    def summary(self) -> str:
        """못 찾은 까닭 한 줄 (폰·로그)."""
        if self.frames == 0 and self.errors == 0:
            if self.no_info:
                return "컬러 카메라 정보(camera_info)가 안 와요"
            return "컬러 카메라 사진이 안 와요"
        if self.errors and self.frames == 0:
            return f"카메라 사진을 못 읽어요: {self.last_error}"
        if self.mirrored:
            return "카메라 사진 좌우가 뒤집혀 있어요"
        if self.other_ids:
            ids = ", ".join(str(i) for i in sorted(self.other_ids))
            return f"다른 마커(id {ids})만 보였어요"
        if self.found:
            return f"사진 {self.frames}장 중 {self.found}장에서만 마커를 봤어요"
        return f"사진 {self.frames}장에서 마커가 안 보였어요"


class MarkerDetector:
    """컬러 사진에서 집 마커를 찾는다 (차에서만 쓴다, OpenCV 필요)."""

    def __init__(
        self,
        *,
        marker_id: int = DEFAULT_MARKER_ID,
        marker_size_m: float = DEFAULT_MARKER_SIZE_M,
        lens_x_m: float,
        camera_pitch_deg: float,
    ) -> None:
        import cv2  # 차 컨테이너·PC에만 있다. 테스트에서는 이 클래스를 쓰지 않는다.

        if not hasattr(cv2, "aruco"):
            raise RuntimeError("OpenCV에 aruco가 없습니다 (opencv-contrib 필요)")
        if marker_size_m <= 0:
            raise ValueError("marker_size_m must be positive")
        self._cv2 = cv2
        self._marker_id = marker_id
        self._corners_3d = marker_corners_3d(marker_size_m)
        self._lens_x_m = lens_x_m
        self._pitch_deg = camera_pitch_deg
        self._find = _make_finder(cv2)
        # 마지막 detect()에서 본 것 (못 찾은 까닭을 알려 주려고)
        self.seen_ids: tuple[int, ...] = ()
        self.seen_mirrored = False
        # 네모처럼 생겼지만 마커로 못 읽은 것 수 (흐림·작음·다른 종류 마커), 사진 밝기(0~255)·크기
        self.seen_rejected = 0
        self.seen_brightness = 0.0
        self.seen_size = (0, 0)

    @property
    def marker_id(self) -> int:
        return self._marker_id

    def detect(
        self, frame_bgr: np.ndarray, intrinsics: CameraIntrinsics, stamp: float
    ) -> MarkerSighting | None:
        """마커가 보이면 차 기준 위치·방향, 안 보이면 None."""
        cv2 = self._cv2
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        corners, ids, rejected = self._find(gray)
        self.seen_rejected = len(rejected) if rejected is not None else 0
        self.seen_brightness = float(gray.mean())
        self.seen_size = (int(gray.shape[1]), int(gray.shape[0]))
        self.seen_ids = () if ids is None else tuple(int(i) for i in np.asarray(ids).reshape(-1))
        self.seen_mirrored = False
        if self._marker_id not in self.seen_ids:
            # 카메라가 좌우 뒤집힌 사진을 보내면 마커를 못 읽는다 → 뒤집어 보고 알려만 준다
            _, flipped, _ = self._find(cv2.flip(gray, 1))
            if flipped is not None:
                self.seen_mirrored = self._marker_id in np.asarray(flipped).reshape(-1)
            return None
        for found_corners, found_id in zip(corners, np.asarray(ids).reshape(-1), strict=False):
            if int(found_id) != self._marker_id:
                continue
            camera = np.array(
                [
                    [intrinsics.fx, 0.0, intrinsics.cx],
                    [0.0, intrinsics.fy, intrinsics.cy],
                    [0.0, 0.0, 1.0],
                ]
            )
            image_points = np.asarray(found_corners, dtype=np.float64).reshape(4, 2)
            ok, rvec, tvec = cv2.solvePnP(
                self._corners_3d,
                image_points,
                camera,
                np.zeros(5),
                flags=cv2.SOLVEPNP_IPPE_SQUARE,
            )
            if not ok:
                return None
            rotation, _ = cv2.Rodrigues(rvec)
            return sighting_from_camera(
                rotation,
                tvec,
                lens_x_m=self._lens_x_m,
                camera_pitch_deg=self._pitch_deg,
                stamp=stamp,
            )
        return None


def _make_finder(cv2: Any):
    """OpenCV 버전에 맞는 마커 찾기 함수. 돌려주는 함수: gray → (corners, ids, rejected)."""
    aruco = cv2.aruco
    if hasattr(aruco, "ArucoDetector"):  # OpenCV 4.7 이상
        dictionary = aruco.getPredefinedDictionary(getattr(aruco, MARKER_DICT))
        detector = aruco.ArucoDetector(dictionary, aruco.DetectorParameters())

        def find_new(gray: np.ndarray):
            return detector.detectMarkers(gray)

        return find_new
    # OpenCV 4.5.x (차 컨테이너)
    dictionary = aruco.Dictionary_get(getattr(aruco, MARKER_DICT))
    params = aruco.DetectorParameters_create()

    def find_old(gray: np.ndarray):
        return aruco.detectMarkers(gray, dictionary, parameters=params)

    return find_old


def make_marker_image(path: str, marker_id: int = DEFAULT_MARKER_ID, pixels: int = 800) -> None:
    """인쇄용 마커 그림. 흰 여백을 둘러야 잘 찾는다 (여백 = 한 칸 크기 이상)."""
    import cv2

    aruco = cv2.aruco
    if hasattr(aruco, "generateImageMarker"):
        dictionary = aruco.getPredefinedDictionary(getattr(aruco, MARKER_DICT))
        image = aruco.generateImageMarker(dictionary, marker_id, pixels)
    else:
        dictionary = aruco.Dictionary_get(getattr(aruco, MARKER_DICT))
        image = aruco.drawMarker(dictionary, marker_id, pixels)
    margin = pixels // 6
    image = cv2.copyMakeBorder(
        image, margin, margin, margin, margin, cv2.BORDER_CONSTANT, value=255
    )
    if not cv2.imwrite(path, image):
        raise RuntimeError(f"could not write {path}")


def main() -> None:
    p = argparse.ArgumentParser(description="하우스 마커 인쇄용 그림 만들기")
    p.add_argument("--make", metavar="PNG", required=True, help="저장할 그림 파일")
    p.add_argument("--id", type=int, default=DEFAULT_MARKER_ID)
    args = p.parse_args()
    make_marker_image(args.make, args.id)
    print(f"saved {args.make}: {MARKER_DICT} id {args.id}")
    print(f"검은 사각형 한 변이 {DEFAULT_MARKER_SIZE_M * 100:g}cm가 되게 인쇄하세요.")


if __name__ == "__main__":
    main()
