"""출동 영상 올리기 (#200, docs/guardian-video.md "출동 영상").

차 녹화기(car/dispatch_recorder.py, #199)가 확정된 영상을 outbox에 `dispatch_YYYYmmdd-HHMMSS.mp4`
(한국 시간, 녹화 시작 시각)로 넣는다. 여기서는
- 그 낙상 의심(ts)과 맞는 영상을 고르고 (녹화 시작이 ts 앞 15초 ~ 뒤 5분 안, 가장 가까운 것)
- Storage `dispatch/{환자}/{알림}.mp4`에 올리고, 올리면 차에서 지운다.
"""

from __future__ import annotations

import logging
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cloud.auth import FirebaseSession

log = logging.getLogger(__name__)

# 녹화기 clip_name과 같은 모양 (car/dispatch_recorder.py, car/video_stamp.KST)
KST = timezone(timedelta(hours=9), "KST")
CLIP_PATTERN = re.compile(r"^dispatch_(\d{8}-\d{6})\.mp4$")
CLIP_TIME_FORMAT = "%Y%m%d-%H%M%S"

BEFORE_S = 15.0  # 녹화 시작이 낙상 의심보다 이만큼 앞이어도 그 영상으로 본다 (차·폰 시계 차이)
# 더 넓으면 바로 앞 낙상의 영상을 이번 것으로 잘못 고른다 (2026-12-09 데모: 54초 앞 영상을 골랐음)
AFTER_S = 5 * 60.0  # 낙상 의심 뒤 이만큼 안에 시작한 영상까지
MAX_CLIP_BYTES = 30 * 1024 * 1024  # storage.rules와 같음
UPLOAD_TIMEOUT_S = 180.0
UPLOAD_URL = "https://firebasestorage.googleapis.com/v0/b/{bucket}/o?uploadType=media&name="


def clip_start_s(path: Path) -> float | None:
    """파일 이름의 녹화 시작 시각 (epoch 초). 모르는 이름이면 None."""
    match = CLIP_PATTERN.match(path.name)
    if match is None:
        return None
    try:
        started = datetime.strptime(match.group(1), CLIP_TIME_FORMAT).replace(tzinfo=KST)
    except ValueError:
        return None
    return started.timestamp()


def find_clip(outbox_dir: Path, fall_ts_ms: int) -> Path | None:
    """낙상 의심(ts, epoch ms)과 맞는 영상. 없으면 None."""
    if fall_ts_ms <= 0:
        return None
    fall_s = fall_ts_ms / 1000.0
    best: tuple[float, Path] | None = None
    try:
        paths = list(Path(outbox_dir).glob("dispatch_*.mp4"))
    except OSError:
        return None
    for path in paths:
        started = clip_start_s(path)
        if started is None:
            continue
        delta = started - fall_s
        if -BEFORE_S <= delta <= AFTER_S and (best is None or abs(delta) < best[0]):
            best = (abs(delta), path)
    return best[1] if best else None


def storage_name(patient: str, alert: str) -> str:
    return f"dispatch/{patient}/{alert}.mp4"


def upload_url(bucket: str, patient: str, alert: str) -> str:
    name = urllib.parse.quote(storage_name(patient, alert), safe="")
    return UPLOAD_URL.format(bucket=urllib.parse.quote(bucket, safe="")) + name


def upload_clip(session: FirebaseSession, path: Path) -> bool:
    """영상 하나를 올리고, 올리면 차에서 지운다. 예외를 내지 않는다."""
    auth = session.auth
    try:
        size = path.stat().st_size
        if size <= 0 or size > MAX_CLIP_BYTES:
            log.warning("clip upload: bad size %d bytes (alert %s)", size, auth.short_alert)
            return False
        data = path.read_bytes()
    except OSError:
        log.warning("clip upload: cannot read clip (alert %s)", auth.short_alert)
        return False
    token = session.id_token()
    if token is None:
        log.warning("clip upload: no token (alert %s)", auth.short_alert)
        return False
    status, _ = session.http(
        "POST",
        upload_url(auth.bucket, auth.patient, auth.alert),
        {"Authorization": "Firebase " + token, "Content-Type": "video/mp4"},
        data,
        UPLOAD_TIMEOUT_S,
    )
    if status != 200:
        log.warning("clip upload: failed (status %s, alert %s)", status, auth.short_alert)
        return False
    try:
        path.unlink()
    except OSError:
        log.warning("clip upload: uploaded but cannot delete local clip")
    log.info("clip upload: done %d bytes (alert %s)", size, auth.short_alert)
    return True
