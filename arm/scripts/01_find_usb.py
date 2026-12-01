"""1단계-①: 꽂혀 있는 USB 장치를 모두 보여 준다 (아무것도 움직이지 않음).

    python scripts/01_find_usb.py

자동차 Pi에서 실행하면, 자동차 보드 / 라이다 / 로봇팔 보드가 각각 어느 포트인지,
그리고 서로 구분할 수 있는 '일련번호(serial)'가 있는지 알려 준다.
그 값으로 udev/99-mobile-arm.rules 를 채운다.
"""

import os

from serial.tools import list_ports

# 이미 아는 칩 (VID, PID) → 이름. 1a86 = WCH 회사 칩 (CH340/CH343 등)
KNOWN = {
    (0x1A86, 0x55D4): "CH9102/CH343 — 자동차 확장보드가 쓰는 칩 (팔 보드일 수도 있음!)",
    (0x1A86, 0x55D3): "CH343 — 로봇팔 서보 보드에서 흔한 칩",
    (0x1A86, 0x7523): "CH340 — 라이다(LD19) 어댑터에서 흔한 칩",
    (0x10C4, 0xEA60): "CP210x",
}

ports = list(list_ports.comports())  # 컴퓨터가 아는 모든 시리얼 포트
if not ports:
    print("시리얼 포트가 하나도 없습니다. USB 케이블을 확인하세요.")

seen = {}  # (VID, PID) → 몇 개 있나 (같은 칩이 두 개면 위험)
for p in ports:
    if p.vid is None:
        continue  # USB 가 아닌 포트(내장 시리얼)는 건너뜀
    key = (p.vid, p.pid)
    seen[key] = seen.get(key, 0) + 1
    links = [
        f"/dev/{n}"
        for n in ("rrc", "ldlidar", "so_arm")
        if os.path.exists(f"/dev/{n}")
        and os.path.realpath(f"/dev/{n}") == os.path.realpath(p.device)
    ]
    print(f"\n■ {p.device}  {' = '.join(links)}")
    print(f"   칩      : {p.vid:04x}:{p.pid:04x}  {KNOWN.get(key, '모르는 칩')}")
    print(f"   설명    : {p.description}")
    print(f"   일련번호: {p.serial_number or '없음'}")
    print(
        f"   꽂힌 자리: {p.location or '알 수 없음'}"
    )  # USB 구멍 위치 (일련번호가 없을 때 구분용)

dups = [k for k, n in seen.items() if n > 1]
if dups:
    print("\n⚠ 같은 칩이 두 개 이상 있습니다:", ", ".join(f"{v:04x}:{p:04x}" for v, p in dups))
    print(
        "  → 칩 번호만으로는 구분이 안 됩니다. '일련번호' 또는 '꽂힌 자리'로 udev 규칙을 만드세요."
    )
    print(
        "  → 기존 자동차 규칙(99-ttyACM0.rules)이 팔 보드까지 /dev/rrc 로 잡을 수 있으니 꼭 확인하세요."
    )
