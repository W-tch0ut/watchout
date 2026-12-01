"""비컨 찾기 판단 시험 — 진짜 카메라 대신 숫자로 만든 가짜 화면을 씀.

.venv\\Scripts\\python.exe -m pytest tests/test_beacon.py -q
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vision.beacon import BeaconConfig, find_beacon, pixel_to_angle  # noqa: E402

W, H, FPS = 640, 480, 30


def make_frames(lights, seconds=1.0, fps=FPS, noise=3, phase=0.0, shake=False, seed=0):
    """가짜 화면 만들기. lights = [(x, y, 크기, 빠르기Hz 또는 0(계속 켜짐) 또는 'tv'), ...]"""
    rng = np.random.default_rng(seed)
    n = int(seconds * fps)
    times = [i / fps for i in range(n)]
    frames = []
    for i, t in enumerate(times):
        f = rng.normal(30, noise, (H, W)).clip(0, 255)  # 어두운 방 + 잡음
        for x, y, size, hz in lights:
            if hz == "tv":
                on = rng.random() > 0.5  # 제멋대로 바뀌는 화면
            elif hz == 0:
                on = True  # 전등
            else:
                on = ((t + phase) * hz) % 1.0 < 0.5  # 반은 켜짐, 반은 꺼짐
            if on:
                r = size // 2
                f[max(y - r, 0) : y + r + 1, max(x - r, 0) : x + r + 1] = 230
        if shake:  # 흔들림: 무늬가 매 화면 옆으로 밀림
            f[:, :] = 30 + 200 * ((np.arange(W)[None, :] + i * 7) // 20 % 2)
        frames.append(f.astype(np.uint8))
    return frames, times


def test_finds_2hz_blink_and_angle():
    frames, times = make_frames([(500, 240, 6, 2.0)])
    r = find_beacon(frames, times, hfov_deg=60)
    assert r.found, r.reason
    assert abs(r.x_px - 500) < 2
    assert abs(r.hz - 2.0) < 0.3
    assert r.angle_deg < 0  # 오른쪽에 있으면 음수 (왼쪽 +)
    assert abs(r.angle_deg - pixel_to_angle(500, W, 60)) < 0.3


def test_tiny_point_far_away():
    """4m 쯤: 3픽셀짜리 점도 칸 최대값 덕분에 찾아야 함"""
    frames, times = make_frames([(100, 100, 3, 2.0)])
    r = find_beacon(frames, times)
    assert r.found, r.reason
    assert r.angle_deg > 0  # 왼쪽 → 양수
    assert r.size_px < 6


def test_any_phase_works():
    for ph in (0.0, 0.1, 0.2, 0.37):
        frames, times = make_frames([(320, 240, 6, 2.0)], phase=ph)
        r = find_beacon(frames, times)
        assert r.found, (ph, r.reason)


def test_ignores_steady_lamp():
    frames, times = make_frames([(200, 200, 20, 0)])
    assert not find_beacon(frames, times).found


def test_ignores_wrong_speed():
    for hz in (1.0, 4.0):
        frames, times = make_frames([(200, 200, 8, hz)], seconds=1.5)
        assert not find_beacon(frames, times).found, hz


def test_ignores_tv_flicker():
    frames, times = make_frames([(200, 200, 30, "tv")])
    assert not find_beacon(frames, times).found


def test_picks_beacon_among_lamp_and_tv():
    frames, times = make_frames([(100, 100, 20, 0), (300, 300, 30, "tv"), (550, 240, 5, 2.0)])
    r = find_beacon(frames, times)
    assert r.found, r.reason
    assert abs(r.x_px - 550) < 2


def test_shaking_camera_is_rejected():
    frames, times = make_frames([(320, 240, 6, 2.0)], shake=True)
    r = find_beacon(frames, times)
    assert not r.found
    assert "흔들림" in r.reason


def test_too_few_frames():
    frames, times = make_frames([(320, 240, 6, 2.0)], fps=5)
    assert not find_beacon(frames, times).found


def test_slow_camera_15fps():
    frames, times = make_frames([(320, 240, 6, 2.0)], fps=15)
    assert find_beacon(frames, times).found


def test_color_frames():
    frames, times = make_frames([(320, 240, 6, 2.0)])
    color = [np.stack([f, f // 2, f // 3], axis=2) for f in frames]  # 빨간빛 화면
    assert find_beacon(color, times).found


def test_center_is_zero_degrees():
    assert abs(pixel_to_angle(W / 2, W, 60)) < 1e-9
    assert abs(pixel_to_angle(0, W, 60) - 30) < 1e-6  # 왼쪽 끝 = 화각의 반


def test_custom_speed():
    frames, times = make_frames([(320, 240, 6, 3.0)])
    assert find_beacon(frames, times, cfg=BeaconConfig(blink_hz=3.0)).found


# ── 실제 카메라에서 나온 가짜 발견 (2026-12-01: 손 · 의자를 비컨으로 잡음) ─────────────
def make_scene(kind, seed, fps=FPS, seconds=1.0, beacon=None):
    """의자 같은 밝은 물체가 있는 방. kind: still / hand(손 흔들기) / vibe(카메라 떨림) / expo(자동 밝기 출렁임)"""
    rng = np.random.default_rng(seed)
    base = np.full((H, W), 25.0)
    base[100:400, 150:300] = 180  # 밝은 의자
    base[200:260, 400:600] = 120
    hand_hz = rng.uniform(1.5, 2.5)
    frames, times = [], []
    for i in range(int(fps * seconds)):
        t = i / fps
        f = base.copy()
        if beacon and (t * 2.0) % 1.0 < 0.5:
            bx, by = beacon
            f[by - 2 : by + 3, bx - 2 : bx + 3] = 230
        if kind == "hand":
            x = int(320 + 150 * np.sin(2 * np.pi * hand_hz * t))
            f[150:330, x - 40 : x + 40] = 200
        elif kind == "vibe":
            f = np.roll(f, int(rng.integers(-2, 3)), axis=1)
        elif kind == "expo":
            f = f * (1 + 0.3 * np.sin(2 * np.pi * 2 * t))  # 마침 2Hz 로 출렁이는 최악의 경우
        f = f + rng.normal(0, 6, f.shape)
        frames.append(f.clip(0, 255).astype(np.uint8))
        times.append(t)
    return frames, times


def test_no_false_alarm_in_room():
    for kind in ("still", "hand", "vibe", "expo"):
        hits = sum(find_beacon(*make_scene(kind, s)).found for s in range(20))
        assert hits == 0, (kind, hits)


def test_beacon_still_found_while_exposure_swings():
    frames, times = make_scene("expo", 0, beacon=(560, 80))
    r = find_beacon(frames, times)
    assert r.found, r.reason
    assert abs(r.x_px - 560) < 2


def test_real_camera_glitches():
    """실제 카메라처럼: 켜지고 꺼지는 순간 반쯤 밝은 화면 + 가끔 한 장짜리 튐 + 화면 간격 들쭉날쭉"""
    found = 0
    for seed in range(20):
        rng = np.random.default_rng(seed)
        t, frames, times = 0.0, [], []
        while t < 1.0:
            f = rng.normal(30, 4, (H, W))
            phase = (t * 2.0) % 1.0
            if phase < 0.5:
                level = 230
            else:
                level = 30
            if min(abs(phase), abs(phase - 0.5), abs(phase - 1.0)) < 0.03:
                level = 130  # 바뀌는 순간 반쯤 찍힘
            if rng.random() < 0.05:
                level = 260 - level  # 한 장짜리 튐
            f[300:306, 200:206] = level
            frames.append(f.clip(0, 255).astype(np.uint8))
            times.append(t)
            t += rng.uniform(0.028, 0.040)  # 약 25~35장/초
        found += find_beacon(frames, times).found
    assert found >= 18, found
