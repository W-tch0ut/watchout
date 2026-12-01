"""비컨 거리 실험 — 깜빡이는 워치(또는 폰)를 2m·3m·4m 에 두고 팔 카메라로 보이는지 확인.

    .venv\\Scripts\\python.exe scripts/24_beacon_range.py                     (카메라 = config.CAMERA)
    .venv\\Scripts\\python.exe scripts/24_beacon_range.py --camera 1 --rotate 90 --hfov 52

화면: 왼쪽 = 카메라 (찾은 점에 초록 원), 오른쪽 = 깜빡임 지도 (밝을수록 많이 바뀌는 곳, 초록 = 2Hz 통과)
키:
  2 3 4 5   지금 거리(m) 표시 → 그때부터 결과를 그 거리로 기록      0  기록 멈춤
  e         밝기 자동 ↔ 고정 바꾸기       [ ]  고정 밝기 어둡게 / 밝게
  r         해상도 바꾸기 (640×480 ↔ 1280×720)
  s         찾은 점 주변만 작게 잘라 저장 (data/beacon_test/, 사람 얼굴 등이 안 찍히게 점 주변만)
  q / Esc   끝 → 거리별 결과 표를 터미널에 보여 주고 data/beacon_range_results.csv 에 저장
팔은 움직이지 않는다 (카메라만 씀). 영상은 메모리에서만 보고, s 를 누를 때만 작은 조각을 PC 에 저장.
"""

import argparse
import csv
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402  (화면에 한글 쓰기)

import config  # noqa: E402
from vision.beacon import BeaconConfig, find_beacon  # noqa: E402
from vision.camera import Camera  # noqa: E402
from vision.imgio import save_image  # noqa: E402

SIZES = [(640, 480), (1280, 720)]
OUT_DIR = config.DATA_DIR / "beacon_test"
CSV_PATH = config.DATA_DIR / "beacon_range_results.csv"
VIEW_H = 480  # 화면에 보이는 높이
WIN = sys.platform.startswith("win")
# 고정 밝기 시작값: 윈도우 -6 (1/64초), 리눅스 50 (5ms)
EXPO_START = -6 if WIN else 50


def load_font(size):
    for p in (
        "C:/Windows/Fonts/malgun.ttf",
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    ):
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return None  # 한글 글꼴 없음 → 영어 대신 터미널에만


FONT = load_font(18)


def draw_lines(img, lines, xy=(8, 8), color=(255, 255, 255)):
    """사진 위에 한글 여러 줄 쓰기 (검은 테두리로 잘 보이게)"""
    if FONT is None:
        return img
    pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    d = ImageDraw.Draw(pil)
    x, y = xy
    for line in lines:
        d.text((x, y), line, font=FONT, fill=color[::-1], stroke_width=2, stroke_fill=(0, 0, 0))
        y += 24
    return cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)


def expo_step(value, up):
    if WIN:
        return value + (1 if up else -1)  # 한 칸 = 2배 밝게/어둡게
    return max(1, int(value * (2 if up else 0.5)))


def open_camera(args, size, exposure):
    cam = Camera(args.camera, size, rotate=args.rotate).start()
    if exposure is not None:
        cam.set_exposure(exposure)
    return cam


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", default=config.CAMERA)
    ap.add_argument("--rotate", type=int, default=config.CAMERA_ROTATE)
    ap.add_argument("--hfov", type=float, default=60.0, help="가로 화각(°). 보정 전에는 대략값")
    ap.add_argument(
        "--window", type=float, default=1.0, help="한 번 판단에 쓰는 시간(초) — 차가 멈추는 시간"
    )
    ap.add_argument("--hz", type=float, default=2.0, help="워치 깜빡임 빠르기")
    args = ap.parse_args()
    cfg = BeaconConfig(blink_hz=args.hz)

    size_i, exposure = 0, None
    cam = open_camera(args, SIZES[size_i], exposure)
    buf = deque()  # (시각, 흑백 화면) 최근 window 초
    last_t, next_check, next_log = 0.0, 0.0, 0.0
    res, dist = None, None
    stats = {}  # (거리, 해상도, 밝기) → 기록
    fps_hist = deque(maxlen=60)
    print("거리 실험 시작. 거리 키(2~5)를 눌러 기록하세요. 끝내려면 q")

    try:
        while True:
            frame, t = cam.latest()
            if frame is None or t == last_t:
                if cv2.waitKey(5) & 0xFF in (ord("q"), 27):
                    break
                continue
            if last_t:
                fps_hist.append(t - last_t)
            last_t = t
            gray = frame.max(axis=2)  # 비컨 판단과 같은 흑백 (R·G·B 중 최대)
            buf.append((t, gray))
            while buf and t - buf[0][0] > args.window:
                buf.popleft()

            if t >= next_check and len(buf) >= 2:  # 0.25초마다 판단
                next_check = t + 0.25
                res = find_beacon([g for _, g in buf], [ts for ts, _ in buf], args.hfov, cfg)
                if t >= next_log:  # 1초마다 판단 근거를 터미널(기록 파일)에 남김
                    next_log = t + 1.0
                    print(
                        f"[{time.strftime('%H:%M:%S')}] {'찾음 ' + format(res.angle_deg, '+.1f') + '°' if res.found else res.reason}"
                        f" | {res.debug}",
                        flush=True,
                    )
                if dist is not None:
                    key = (
                        dist,
                        f"{frame.shape[1]}x{frame.shape[0]}",
                        "자동" if exposure is None else str(exposure),
                    )
                    s = stats.setdefault(
                        key, {"tries": 0, "found": 0, "size": [], "contrast": [], "hz": []}
                    )
                    s["tries"] += 1
                    if res.found:
                        s["found"] += 1
                        s["size"].append(res.size_px)
                        s["contrast"].append(res.contrast)
                        s["hz"].append(res.hz)

            # ── 화면 그리기 ──
            scale = VIEW_H / frame.shape[0]
            view = cv2.resize(frame, None, fx=scale, fy=scale)
            if res is not None and res.contrast_map is not None:
                cmap = np.clip(res.contrast_map * 2, 0, 255).astype(np.uint8)
                heat = cv2.applyColorMap(cmap, cv2.COLORMAP_INFERNO)
                heat[res.pass_map] = (0, 255, 0)
                heat = cv2.resize(
                    heat,
                    (int(heat.shape[1] * VIEW_H / heat.shape[0]), VIEW_H),
                    interpolation=cv2.INTER_NEAREST,
                )
            else:
                heat = np.zeros((VIEW_H, view.shape[1], 3), np.uint8)
            if res is not None and res.found:
                c = (int(res.x_px * scale), int(res.y_px * scale))
                cv2.circle(view, c, max(12, int(res.size_px * scale)), (0, 255, 0), 2)
            fps = 1 / np.mean(fps_hist) if fps_hist else 0
            lines = [
                f"{frame.shape[1]}×{frame.shape[0]}  {fps:.0f}장/초  "
                f"밝기 {'자동' if exposure is None else '고정 ' + str(exposure)}",
                f"거리 표시: {'-' if dist is None else str(dist) + 'm'}",
            ]
            if res is not None:
                if res.found:
                    lines += [
                        f"찾음!  각도 {res.angle_deg:+.1f}°  빠르기 {res.hz:.1f}Hz",
                        f"점 크기 {res.size_px:.1f}픽셀  밝기 차이 {res.contrast:.0f}  또렷함 {res.separation:.1f}  후보 {res.candidates}",
                    ]
                else:
                    lines += [f"못 찾음: {res.reason}"]
            out = np.hstack([draw_lines(view, lines), heat])
            cv2.imshow("beacon range test", out)

            k = cv2.waitKey(1) & 0xFF
            if k in (ord("q"), 27):
                break
            elif k in (ord("2"), ord("3"), ord("4"), ord("5")):
                dist = int(chr(k))
                print(f"  → 거리 {dist}m 기록 중")
            elif k == ord("0"):
                dist = None
                print("  → 기록 멈춤")
            elif k == ord("e"):
                exposure = EXPO_START if exposure is None else None
                cam.set_exposure(exposure)
                buf.clear()  # 밝기가 바뀌는 동안의 화면은 버림
            elif k in (ord("["), ord("]")) and exposure is not None:
                exposure = expo_step(exposure, k == ord("]"))
                cam.set_exposure(exposure)
                buf.clear()
            elif k == ord("r"):
                cam.stop()
                size_i = 1 - size_i
                cam = open_camera(args, SIZES[size_i], exposure)
                buf.clear()
                last_t, res = 0.0, None
            elif k == ord("s") and res is not None and res.found:
                OUT_DIR.mkdir(parents=True, exist_ok=True)
                x, y, r = int(res.x_px), int(res.y_px), 32
                crop = frame[max(y - r, 0) : y + r, max(x - r, 0) : x + r]
                crop = cv2.resize(crop, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST)
                name = OUT_DIR / f"beacon_{dist or 0}m_{datetime.now():%H%M%S}.png"
                save_image(name, crop)
                print(f"  → 점 주변 저장: {name}")
    finally:
        cam.stop()  # 고정 밝기였으면 자동으로 되돌림
        cv2.destroyAllWindows()

    if not stats:
        print("기록된 결과 없음 (거리 키 2~5 를 누르면 기록됩니다)")
        return
    rows = []
    print("\n거리   해상도      밝기   찾은 비율   점 크기(픽셀)   밝기 차이   빠르기")
    for (d, sz, ex), s in sorted(stats.items()):
        rate = s["found"] / s["tries"]
        med = lambda v: float(np.median(v)) if v else 0.0  # noqa: E731
        row = [
            d,
            sz,
            ex,
            s["tries"],
            s["found"],
            round(rate, 2),
            round(med(s["size"]), 1),
            round(med(s["contrast"])),
            round(med(s["hz"]), 2),
        ]
        rows.append(row)
        print(
            f"{d}m    {sz:10s}  {ex:5s}  {rate:6.0%} ({s['found']}/{s['tries']})"
            f"   {row[6]:8.1f}        {row[7]:5}      {row[8]:.2f}Hz"
        )
    new = not CSV_PATH.exists()
    with open(CSV_PATH, "a", newline="", encoding="utf-8-sig") as f:  # 엑셀에서 한글 안 깨지게
        w = csv.writer(f)
        if new:
            w.writerow(
                [
                    "거리m",
                    "해상도",
                    "밝기",
                    "판단횟수",
                    "찾은횟수",
                    "찾은비율",
                    "점크기px",
                    "밝기차이",
                    "빠르기Hz",
                ]
            )
        w.writerows(rows)
    print(f"\n저장: {CSV_PATH}")


if __name__ == "__main__":
    main()
