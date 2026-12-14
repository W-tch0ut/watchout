"""차 노드가 쓰는 보호자 응급 영상 창구 (#200, docs/guardian-video.md "차 노드가 할 일").

    video = VideoService(outbox_dir=recorder.outbox_dir)  # 차 노드 시작 때
    client.message_callback_add(protocol.video_auth_topic(car_id),
                                lambda c, u, m: video.on_auth(m.payload))
    video.start()                     # 요청 확인·올리기 스레드
    video.on_clip_kept(outcome.path)  # 남긴 영상이 outbox에 들어오면
    if video.wants_camera: ...        # 팔 카메라 켜기
    video.offer_frame(frame)          # BGR ndarray 또는 JPEG bytes (알아서 초당 5장)
    # 보호자 조이스틱 (#205): on_drive=로 넘기면 보는 동안 drive 명령(JSON 글)을 넘겨 준다
    #   VideoService(..., on_drive=lambda payload: handle(protocol.parse_command(payload)))
    video.watching                    # "보호자가 보고 있어요" 안내용
    video.close()                     # 끝낼 때

- 모든 공개 메서드는 예외를 밖으로 내지 않는다 (차 노드·MQTT 스레드를 죽이지 않는다).
- 스레드 두 개: 실시간(1초마다 request 읽기 + 프레임 보내기)과
  올리기(오래 걸려도 실시간을 막지 않게).
  on_drive가 있으면 보호자 조이스틱 듣기(cloud.remote_drive)가 하나 더.
- offer_frame은 가장 최근 프레임 하나만 맡아 두고 바로 돌아온다 (줄이기·보내기는 실시간 스레드가).
- 로그에 토큰·uid를 남기지 않는다 (알림 id 앞 4글자까지만).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from cloud.auth import FirebaseSession, Http, parse_video_auth, urllib_http
from cloud.clip_upload import find_clip, upload_clip
from cloud.live_relay import MIN_INTERVAL_S, LiveRelay, encode_frame
from cloud.remote_drive import Opener, RemoteDrive, urllib_stream

log = logging.getLogger(__name__)

UPLOAD_RETRY_S = 30.0  # 올리기에 실패하면 이만큼 뒤에 다시
UPLOAD_MAX_TRIES = 5
CLIP_WAIT_S = (
    6 * 60.0
)  # 아직 녹화 중이면 outbox에 들어올 때까지 이만큼 기다린다 (녹화 최대 5분 + 여유)
JOIN_TIMEOUT_S = 5.0
DRIVE_IDLE_S = 0.5  # 아무도 안 볼 때 조이스틱 듣기를 시작할지 이만큼마다 본다
DRIVE_RETRY_S = 2.0  # 조이스틱 듣기가 끊기면 이만큼 뒤에 다시 잇는다


@dataclass
class _UploadJob:
    session: FirebaseSession
    ts_ms: int
    wait_until: float
    tries: int = 0
    next_try_at: float = 0.0


class VideoService:
    def __init__(
        self,
        outbox_dir: Path | str,
        http: Http | None = None,
        clock: Callable[[], float] = time.time,
        poll_s: float = 1.0,
        on_drive: Callable[[str], None] | None = None,
        drive_opener: Opener = urllib_stream,
    ) -> None:
        self._outbox = Path(outbox_dir)
        self._http = http or urllib_http
        self._clock = clock
        self._poll_s = poll_s
        self._lock = threading.Lock()
        self._live_wake = threading.Event()
        self._upload_wake = threading.Event()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._session: FirebaseSession | None = None
        self._relay: LiveRelay | None = None
        self._retired: list[LiveRelay] = []  # 새 토큰으로 바뀐 칸 (남은 장면을 지운다)
        self._jobs: list[_UploadJob] = []
        self._clip_dirs: list[Path] = [self._outbox]
        self._frame: object | None = None
        self._next_poll = 0.0
        self._on_drive = on_drive
        self._drive_opener = drive_opener

    # ── 차 노드가 부르는 것 ─────────────────────────────

    def on_auth(self, payload: bytes | str) -> bool:
        """MQTT `video/auth`. 받아들였으면 True."""
        try:
            return self._on_auth(payload)
        except Exception:  # noqa: BLE001
            log.warning("video: on_auth failed", exc_info=True)
            return False

    def start(self) -> None:
        """실시간·올리기 스레드를 켠다 (여러 번 불러도 한 번만)."""
        try:
            with self._lock:
                if self._threads or self._stop.is_set():
                    return
                self._threads = [
                    threading.Thread(target=self._live_loop, name="video-live", daemon=True),
                    threading.Thread(target=self._upload_loop, name="video-upload", daemon=True),
                ]
                if self._on_drive is not None:
                    self._threads.append(
                        threading.Thread(target=self._drive_loop, name="video-drive", daemon=True)
                    )
                for thread in self._threads:
                    thread.start()
        except Exception:  # noqa: BLE001
            log.warning("video: start failed", exc_info=True)

    def on_clip_kept(self, path: Path | str | None) -> None:
        """녹화기가 확정 영상을 outbox에 넣었다 → 기다리던 올리기를 깨운다."""
        try:
            if path is not None:
                folder = Path(path).parent
                with self._lock:
                    if folder not in self._clip_dirs:
                        self._clip_dirs.append(folder)
            self._upload_wake.set()
        except Exception:  # noqa: BLE001
            log.warning("video: on_clip_kept failed", exc_info=True)

    @property
    def wants_camera(self) -> bool:
        """보호자가 실시간 영상을 보고 있다 → 팔 카메라를 켜고 프레임을 넘긴다."""
        try:
            relay = self._relay
            return relay is not None and relay.active
        except Exception:  # noqa: BLE001
            return False

    @property
    def watching(self) -> bool:
        """ "보호자가 보고 있어요" 안내용 (지금은 wants_camera와 같다)."""
        return self.wants_camera

    @property
    def viewer_name(self) -> str | None:
        """보고 있는 보호자 이름 (없으면 None)."""
        try:
            relay = self._relay
            return relay.viewer_name if relay is not None else None
        except Exception:  # noqa: BLE001
            return None

    def offer_frame(self, frame: object) -> bool:
        """BGR ndarray 또는 JPEG bytes. 보는 중이면 맡아 두고 True (가장 최근 하나만 보낸다)."""
        try:
            if not self.wants_camera or frame is None:
                return False
            with self._lock:
                self._frame = frame
            self._live_wake.set()
            return True
        except Exception:  # noqa: BLE001
            return False

    def close(self) -> None:
        """스레드를 멈추고, 남은 장면을 지우고, 토큰을 버린다."""
        try:
            self._stop.set()
            self._live_wake.set()
            self._upload_wake.set()
            for thread in self._threads:
                thread.join(JOIN_TIMEOUT_S)
            with self._lock:
                relays = [r for r in [self._relay, *self._retired] if r is not None]
                sessions = {id(j.session): j.session for j in self._jobs}
                if self._session is not None:
                    sessions[id(self._session)] = self._session
                self._relay, self._retired, self._jobs, self._frame = None, [], [], None
                self._session = None
            for relay in relays:
                relay.clear()
            for session in sessions.values():
                session.forget()
        except Exception:  # noqa: BLE001
            log.warning("video: close failed", exc_info=True)

    # ── 한 걸음씩 (스레드가 부르고, 테스트도 직접 부른다) ──

    def live_step(self) -> None:
        """request를 읽을 때가 됐으면 읽고, 맡아 둔 프레임이 있으면 줄여서 보낸다."""
        with self._lock:
            relay, session = self._relay, self._session
            retired, self._retired = self._retired, []
        for old in retired:
            old.clear()
        if relay is None or session is None:
            return
        if session.expired:
            log.info("video: token kept 24h, dropped (alert %s)", session.auth.short_alert)
            relay.clear()
            with self._lock:
                if self._relay is relay:
                    self._relay, self._session, self._frame = None, None, None
            return
        now = self._clock()
        if now >= self._next_poll:
            self._next_poll = now + self._poll_s
            relay.poll()
        if not relay.active:
            with self._lock:
                self._frame = None
            return
        if not relay.ready_for_frame():
            return
        with self._lock:
            frame, self._frame = self._frame, None
        if frame is None:
            return
        jpeg = encode_frame(frame)
        if jpeg is not None:
            relay.offer_frame(jpeg)

    def upload_step(self) -> None:
        """기다리는 올리기를 한 번씩 본다 (영상이 있으면 올리고, 실패하면 30초 뒤 다시)."""
        now = self._clock()
        with self._lock:
            jobs = list(self._jobs)
            folders = list(self._clip_dirs)
        for job in jobs:
            short = job.session.auth.short_alert
            if job.session.expired:
                self._drop(job)
                continue
            if now < job.next_try_at:
                continue
            clip = None
            for folder in folders:
                clip = find_clip(folder, job.ts_ms)
                if clip is not None:
                    break
            if clip is None:
                if now >= job.wait_until:
                    log.warning("video: no clip for alert %s, give up", short)
                    self._drop(job)
                continue
            job.tries += 1
            if upload_clip(job.session, clip):
                self._drop(job)
            elif job.tries >= UPLOAD_MAX_TRIES:
                log.warning("video: upload gave up after %d tries (alert %s)", job.tries, short)
                self._drop(job)
            else:
                job.next_try_at = now + UPLOAD_RETRY_S

    def drive_step(self) -> str | None:
        """보는 중이면 보호자 조이스틱 칸에 한 번 이어 끊길 때까지 듣는다. 안 들었으면 None."""
        if self._on_drive is None:
            return None
        with self._lock:
            relay, session = self._relay, self._session
        if relay is None or session is None or session.expired or not relay.active:
            return None

        def watching() -> bool:
            return relay.active and not self._stop.is_set() and self._relay is relay

        return RemoteDrive(
            session, self._on_drive, watching, self._drive_opener, clock=self._clock
        ).run()

    @property
    def pending_uploads(self) -> int:
        with self._lock:
            return len(self._jobs)

    # ── 속 ──────────────────────────────────────────────

    def _on_auth(self, payload: bytes | str) -> bool:
        auth = parse_video_auth(payload)
        if auth is None:
            log.warning("video: bad video/auth message, ignored")
            return False
        with self._lock:
            current = self._session
            if current is not None and current.auth == auth and not current.expired:
                return True  # 같은 메시지가 또 옴 (QoS 1)
            session = FirebaseSession(auth, http=self._http, clock=self._clock)
            if self._relay is not None:
                self._retired.append(self._relay)
            self._session = session
            self._relay = LiveRelay(session, clock=self._clock)
            self._next_poll = 0.0
            same_alert = [j for j in self._jobs if j.session.auth.alert == auth.alert]
            for job in same_alert:  # 같은 알림에 새 토큰 → 기다리던 올리기가 새 토큰을 쓴다
                job.session = session
            if not same_alert:
                if auth.ts > 0:
                    wait_until = self._clock() + CLIP_WAIT_S
                    self._jobs.append(_UploadJob(session, auth.ts, wait_until))
                else:
                    log.warning(
                        "video: no fall ts, clip upload skipped (alert %s)", auth.short_alert
                    )
        log.info("video: auth received (alert %s)", auth.short_alert)
        self._live_wake.set()
        self._upload_wake.set()
        return True

    def _drop(self, job: _UploadJob) -> None:
        with self._lock:
            if job in self._jobs:
                self._jobs.remove(job)

    def _live_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.live_step()
            except Exception:  # noqa: BLE001
                log.warning("video: live step failed", exc_info=True)
            with self._lock:
                has_frame = self._frame is not None
            wait = MIN_INTERVAL_S / 2 if has_frame else self._poll_s
            self._live_wake.wait(wait)
            self._live_wake.clear()

    def _drive_loop(self) -> None:
        while not self._stop.is_set():
            try:
                reason = self.drive_step()
            except Exception:  # noqa: BLE001
                log.warning("video: drive step failed", exc_info=True)
                reason = "error"
            if reason is None or reason == "not_watching":
                self._stop.wait(DRIVE_IDLE_S)
            else:
                log.info("video: guardian drive stream ended (%s)", reason)
                self._stop.wait(DRIVE_RETRY_S)

    def _upload_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.upload_step()
            except Exception:  # noqa: BLE001
                log.warning("video: upload step failed", exc_info=True)
            self._upload_wake.wait(self._poll_s)
            self._upload_wake.clear()
