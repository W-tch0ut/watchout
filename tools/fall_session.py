"""낙상 실험 진행기와 자르기 도구 (#163).

워치 낙상 모델을 우리 워치 데이터로 시험하려고, 정해 둔 동작(낙상 흉내·헷갈리는 일상 동작)을
순서대로 시키고 "지금!" 시각을 기록한다. 워치는 "삼성 제스처 수집" 화면을 띄워 두면
센서 원본을 실제 시각과 함께 `session__*.csv`에 쓴다. 끝나면 두 기록을 시각으로 맞춰 자른다.

    # 1) 진행: PC 스피커로 안내하고, 시각을 data/fall_sessions/labels__<시각>.csv 에 쓴다
    python -m tools.fall_session run
    python -m tools.fall_session run --only F1,D2 --reps 2     # 일부만

    # 2) 워치 기록 가져오기 (adb)
    adb pull /sdcard/Android/data/com.watchout.mobile/files/sessions data/fall_sessions/watch

    # 3) 자르기: 시도마다 50Hz `timestamp_ms,ax,ay,az,gx,gy,gz` CSV (GestureRecording과 같은 형식)
    python -m tools.fall_session cut --session data/fall_sessions/watch/session__X.csv \
        --labels data/fall_sessions/labels__Y.csv --out data/fall_sessions/trials

    # PC 없이 폰 메모로 시각만 적었을 때 (한 줄에 "21:05:30 F1"). 몇 초 어긋나도 되게 넓게 자른다
    python -m tools.fall_session cut --session data/fall_sessions/watch/session__X.csv \
        --memo data/fall_sessions/memo.txt

넘어지는 동작은 반드시 매트리스·두꺼운 이불·소파처럼 푹신한 곳에서 한다.
센서 원본과 자른 파일은 data/ 아래(Git 제외)에 두고, 공유는 공유 드라이브로 한다.
서버로 보내지 않는다.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from tools.samsung_gesture_labeler import Sample, parse_session

RATE_HZ = 50
STEP_MS = 1000 // RATE_HZ
BEFORE_GO_MS = 3000  # "지금!" 앞으로 자를 길이. PC와 워치 시계 차이(보통 1초 안)도 덮는다
MEMO_SLACK_MS = 8000  # 폰 메모 시각은 손으로 적어서 몇 초 어긋난다. 앞뒤로 이만큼 더 자른다


@dataclass(frozen=True)
class Activity:
    """실험 동작 하나. kind는 "fall"(낙상 흉내) 또는 "adl"(일상 동작)."""

    id: str
    name: str
    kind: str
    how: str
    action_s: float = 4.0
    still_s: float = 0.0  # 동작 뒤 가만히 있는 시간 (낙상 뒤 누워 있기)
    reps: int = 3


PROTOCOL: list[Activity] = [
    Activity(
        "F1", "앞으로 넘어지기", "fall", "무릎을 꿇으며 손을 짚고 앞으로 엎어져요", still_s=15
    ),
    Activity("F2", "뒤로 넘어지기", "fall", "뒤로 주저앉으며 등을 대고 누워요", still_s=15),
    Activity("F3", "옆으로 쓰러지기", "fall", "옆으로 쓰러져 누워요", still_s=15),
    Activity(
        "F4",
        "미끄러져 주저앉기",
        "fall",
        "소파나 의자에서 미끄러져 바닥에 앉아요. 천천히",
        still_s=15,
    ),
    Activity(
        "F5",
        "기절하듯 주저앉기",
        "fall",
        "서 있다가 무릎이 꺾이듯 천천히 주저앉아 누워요",
        still_s=15,
    ),
    Activity("D1", "책상 치기", "adl", "책상을 손으로 세게 쳐요"),
    Activity("D2", "박수", "adl", "박수를 세게 몇 번 쳐요"),
    Activity("D3", "바닥 치기", "adl", "바닥에 앉아서 바닥을 손으로 쳐요"),
    Activity("D4", "소파에 털썩 앉기", "adl", "소파에 털썩 앉아요", still_s=5),
    Activity("D5", "침대에 털썩 눕기", "adl", "침대에 털썩 누워요", still_s=5),
    Activity("D6", "손목 털기", "adl", "손목을 털고 팔을 휘둘러요"),
    Activity("D7", "물건 줍기", "adl", "허리를 숙여 바닥의 물건을 주워요"),
    Activity("D8", "타자 치기", "adl", "2분 동안 타자를 쳐요", action_s=120, reps=1),
]


@dataclass(frozen=True)
class Trial:
    """한 번 한 동작과 그 "지금!" 시각 (epoch ms)."""

    trial: int
    activity: Activity
    rep: int
    go_ms: int


LABEL_FIELDS = ["trial", "activity", "name", "kind", "rep", "go_epoch_ms", "action_ms", "still_ms"]


def select(protocol: list[Activity], only: list[str] | None, reps: int | None) -> list[Activity]:
    """--only 로 고른 동작만, --reps 로 횟수를 바꾼다(한 번만 하는 동작은 그대로)."""
    chosen = [a for a in protocol if not only or a.id in only]
    if only:
        unknown = set(only) - {a.id for a in protocol}
        if unknown:
            raise ValueError(f"모르는 동작: {', '.join(sorted(unknown))}")
    if reps is None:
        return chosen
    return [Activity(**{**a.__dict__, "reps": reps}) if a.reps > 1 else a for a in chosen]


def run_session(
    activities: list[Activity],
    say: Callable[[str], None],
    beep: Callable[[bool], None],
    sleep: Callable[[float], None],
    now_ms: Callable[[], int],
    on_trial: Callable[[Trial], None],
    prep_s: float = 4.0,
    rest_s: float = 8.0,
) -> list[Trial]:
    """동작을 순서대로 안내하고 "지금!" 시각을 기록한다.

    시도마다 [on_trial]을 바로 부른다(중간에 멈춰도 남게).
    """
    trials: list[Trial] = []
    for act in activities:
        say(f"{act.id}, {act.name}. {act.how}.")
        sleep(rest_s)
        for rep in range(1, act.reps + 1):
            say(
                f"{act.name} {rep}번째. 서서 준비하세요."
                if act.kind == "fall"
                else f"{act.name} {rep}번째. 준비."
            )
            sleep(prep_s)
            for _ in range(3):
                beep(False)
                sleep(1.0)
            beep(True)
            trial = Trial(len(trials) + 1, act, rep, now_ms())
            trials.append(trial)
            on_trial(trial)
            sleep(act.action_s)
            if act.still_s:
                say("그대로 가만히 있어요.")
                sleep(act.still_s)
            say("끝. 일어나서 쉬세요." if act.kind == "fall" else "끝.")
            sleep(rest_s)
    say("실험이 모두 끝났어요. 워치에서 기록 화면을 밀어서 나가 주세요.")
    return trials


def label_row(t: Trial) -> dict[str, object]:
    a = t.activity
    return {
        "trial": t.trial,
        "activity": a.id,
        "name": a.name,
        "kind": a.kind,
        "rep": t.rep,
        "go_epoch_ms": t.go_ms,
        "action_ms": int(a.action_s * 1000),
        "still_ms": int(a.still_s * 1000),
    }


def read_labels(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def memo_labels(
    lines: list[str], day: date, protocol: list[Activity] = PROTOCOL
) -> list[dict[str, str]]:
    """폰 메모("21:05:30 F1" 또는 "21:05 F1", 한 줄에 하나)를 이름표로 바꾼다.

    날짜는 [day](워치 기록 첫 시각의 날짜). 앞 줄보다 12시간 넘게 이르면 다음 날로 본다.
    동작 길이는 [protocol]의 값을 쓴다. 모르는 동작 id는 ValueError. `#` 뒤는 메모로 무시한다.
    """
    by_id = {a.id: a for a in protocol}
    out: list[dict[str, str]] = []
    reps: dict[str, int] = {}
    prev: datetime | None = None
    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        clock, _, act_id = line.partition(" ")
        act_id = act_id.strip().upper()
        if act_id not in by_id:
            raise ValueError(f"모르는 동작: {line!r}")
        fmt = "%H:%M:%S" if clock.count(":") == 2 else "%H:%M"
        at = datetime.combine(day, datetime.strptime(clock, fmt).time())
        while prev is not None and at < prev - timedelta(hours=12):
            at += timedelta(days=1)
        prev = at
        reps[act_id] = reps.get(act_id, 0) + 1
        trial = Trial(len(out) + 1, by_id[act_id], reps[act_id], int(at.timestamp() * 1000))
        out.append({k: str(v) for k, v in label_row(trial).items()})
    return out


def read_hand(lines: list[str]) -> str:
    """세션 파일 첫 `#` 줄의 hand=… 값. 없으면 "?"."""
    for line in lines:
        if line.startswith("#"):
            for part in line[1:].strip().split(","):
                key, _, value = part.partition("=")
                if key.strip() == "hand":
                    return value.strip()
        elif line.strip():
            break
    return "?"


def resample(samples: list[Sample], times_ms: list[int]) -> list[tuple[float, ...]] | None:
    """시각 [times_ms]마다 직선으로 이어 값을 만든다. 기록이 0.2초보다 크게 비면 None."""
    if not samples:
        return None
    ts = [s[0] for s in samples]
    out: list[tuple[float, ...]] = []
    for t in times_ms:
        i = bisect.bisect_left(ts, t)
        if i == 0 or i == len(ts):
            if (i == 0 and ts[0] - t > 200) or (i == len(ts) and t - ts[-1] > 200):
                return None
            out.append(samples[0 if i == 0 else -1][1])
            continue
        (t0, v0), (t1, v1) = samples[i - 1], samples[i]
        if t1 - t0 > 200:
            return None
        k = (t - t0) / (t1 - t0) if t1 != t0 else 0.0
        out.append(tuple(a + (b - a) * k for a, b in zip(v0, v1, strict=True)))
    return out


def cut_trial(
    session: dict[str, list[Sample]],
    label: dict[str, str],
    before_ms: int = BEFORE_GO_MS,
    after_extra_ms: int = 3000,
) -> list[tuple[int, tuple[float, ...]]] | None:
    """시도 하나를 50Hz로 자른다.

    시각은 "지금!" − before_ms 를 0으로 한 상대 ms. 기록이 모자라면 None.
    """
    go = int(label["go_epoch_ms"])
    end = go + int(label["action_ms"]) + int(label["still_ms"]) + after_extra_ms
    times = list(range(go - before_ms, end + 1, STEP_MS))
    acc = resample(session.get("acc", []), times)
    gyr = resample(session.get("gyr", []), times)
    if acc is None or gyr is None:
        return None
    return [(t - times[0], a[:3] + g[:3]) for t, a, g in zip(times, acc, gyr, strict=True)]


def write_trial(
    path: Path,
    label: dict[str, str],
    hand: str,
    rows: list[tuple[int, tuple[float, ...]]],
    before_ms: int = BEFORE_GO_MS,
) -> None:
    info = (
        f"# label={label['activity']},kind={label['kind']},rep={label['rep']},hand={hand},"
        f"rate_hz={RATE_HZ},go_ms={before_ms},go_epoch_ms={label['go_epoch_ms']}"
    )
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write(info + "\n")
        f.write("timestamp_ms,ax,ay,az,gx,gy,gz\n")
        for t, v in rows:
            f.write(f"{t}," + ",".join(f"{x:.5f}" for x in v) + "\n")


def cut_all(
    session_path: Path,
    out_dir: Path,
    labels_path: Path | None = None,
    memo_path: Path | None = None,
) -> tuple[int, list[str]]:
    """진행기 이름표(labels CSV) 또는 폰 메모로 세션 파일을 자른다.

    @return (저장한 수, 기록이 모자라 건너뛴 시도 이름들)
    """
    lines = session_path.read_text(encoding="utf-8").splitlines()
    session = parse_session(lines)
    hand = read_hand(lines)
    if memo_path is not None:
        first = min((s[0][0] for s in session.values() if s), default=0)
        memo = memo_path.read_text(encoding="utf-8").splitlines()
        labels = memo_labels(memo, datetime.fromtimestamp(first / 1000).date())
        before, extra = BEFORE_GO_MS + MEMO_SLACK_MS, 3000 + MEMO_SLACK_MS
    elif labels_path is not None:
        labels = read_labels(labels_path)
        before, extra = BEFORE_GO_MS, 3000
    else:
        raise ValueError("labels_path나 memo_path 중 하나가 필요하다")
    out_dir.mkdir(parents=True, exist_ok=True)
    saved, skipped = 0, []
    for label in labels:
        rows = cut_trial(session, label, before, extra)
        name = f"{label['activity']}_{int(label['rep']):02d}__t{int(label['trial']):03d}"
        if rows is None:
            skipped.append(name)
            continue
        write_trial(out_dir / f"{name}.csv", label, hand, rows, before)
        saved += 1
    return saved, skipped


# ---------- PC 소리 ----------


def _say(text: str) -> None:
    """윈도 음성(한국어)으로 말한다. 기다리지 않는다. 음성이 없으면 화면에만 쓴다."""
    print(f"🔈 {text}", flush=True)
    if sys.platform != "win32":
        return
    safe = text.replace("'", "")
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "try { $s.SelectVoiceByHints('NotSet', 'NotSet', 0, "
        "[Globalization.CultureInfo]'ko-KR') } catch {}; "
        f"$s.Speak('{safe}')"
    )
    subprocess.Popen(
        ["powershell", "-NoProfile", "-Command", script],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _beep(go: bool) -> None:
    print("▶ 지금!" if go else "·", flush=True)
    if sys.platform == "win32":
        import winsound

        winsound.Beep(1200 if go else 800, 500 if go else 150)
    else:
        print("\a", end="", flush=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="낙상 실험 진행기·자르기 (#163)")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="동작을 소리로 안내하고 시각을 기록")
    r.add_argument("--only", help="쉼표로 고른 동작 id (예: F1,D2)")
    r.add_argument("--reps", type=int, help="동작마다 횟수 (기본 3, 타자는 1)")
    r.add_argument("--out", type=Path, default=Path("data/fall_sessions"))
    r.add_argument("--list", action="store_true", help="동작 목록만 보기")
    c = sub.add_parser("cut", help="워치 세션 파일을 시도마다 50Hz로 자르기")
    c.add_argument("--session", type=Path, required=True)
    src = c.add_mutually_exclusive_group(required=True)
    src.add_argument("--labels", type=Path, help="진행기가 만든 labels__*.csv")
    src.add_argument("--memo", type=Path, help='폰 메모 (한 줄에 "21:05:30 F1")')
    c.add_argument("--out", type=Path, default=Path("data/fall_sessions/trials"))
    args = p.parse_args(argv)

    if args.cmd == "cut":
        saved, skipped = cut_all(args.session, args.out, args.labels, args.memo)
        print(f"저장 {saved}개 → {args.out}")
        if skipped:
            print(f"기록이 모자라 건너뜀 {len(skipped)}개: {', '.join(skipped)}")
        return 0

    acts = select(PROTOCOL, args.only.split(",") if args.only else None, args.reps)
    total_s = sum(a.reps * (4 + 3 + a.action_s + a.still_s + 8) + 8 for a in acts)
    for a in acts:
        print(f"{a.id} {a.name} ×{a.reps} — {a.how}")
    print(f"예상 시간 약 {total_s / 60:.0f}분")
    if args.list:
        return 0
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"labels__{datetime.now():%Y%m%d-%H%M%S}.csv"
    input("워치에서 '삼성 제스처 수집'을 켜고 숫자가 올라가는지 확인했으면 Enter… ")
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LABEL_FIELDS)
        w.writeheader()

        def on_trial(t: Trial) -> None:
            w.writerow(label_row(t))
            f.flush()

        try:
            run_session(acts, _say, _beep, time.sleep, lambda: int(time.time() * 1000), on_trial)
        except KeyboardInterrupt:
            print("\n중간에 멈췄어요. 여기까지 한 기록은 남았어요.")
    print(f"이름표 → {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
