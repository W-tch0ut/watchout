"""안내 음성 파일(<id>.wav)을 한 번에 만든다.

    python -m voice.make_clips --out voice/clips                    (espeak-ng, 로봇카에서)
    python -m voice.make_clips --engine windows --out voice/clips   (윈도우 노트북, Heami 목소리)
    python -m voice.make_clips --list                               (만들 파일 목록만 보기)

espeak-ng 목소리는 로봇 같다. 윈도우 노트북의 한국어 목소리(Microsoft Heami)가 더 자연스러워서,
노트북에서 만든 뒤 로봇카의 voice/clips로 복사해서 쓴다. 둘 다 기기 안에서 글자를 읽는 것이라
인터넷으로 아무것도 보내지 않는다.
목록의 문장을 직접 녹음해서 같은 이름(<id>.wav, 16비트)으로 폴더에 넣어도 된다.
음성 파일은 Git에 올리지 않는다(.gitignore). 팀 공유 드라이브에 둔다.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path

from voice.announcer import all_phrases

WINDOWS_VOICE = "Microsoft Heami Desktop"

# 문장과 파일 경로는 스크립트 글자에 끼워 넣지 않고 환경 변수(JSON)로 넘긴다.
# 그래서 문장에 따옴표 같은 글자가 있어도 PowerShell 명령이 깨지지 않는다.
WINDOWS_TTS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice($env:WO_VOICE)
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(48000,
    [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
foreach ($job in (ConvertFrom-Json $env:WO_CLIPS)) {
    $s.SetOutputToWaveFile($job.path, $fmt)
    $s.Speak($job.text)
    $s.SetOutputToNull()
}
$s.Dispose()
"""


def clip_list() -> list[tuple[str, str]]:
    """(파일 이름, 문장) 목록."""
    return [(f"{p.id}.wav", p.text) for p in all_phrases()]


def make_with_espeak(out: Path) -> int:
    if not shutil.which("espeak-ng"):
        print("espeak-ng가 없습니다. 라즈베리파이: sudo apt install espeak-ng")
        return 1
    for name, text in clip_list():
        path = out / name
        subprocess.run(["espeak-ng", "-v", "ko", "-s", "150", "-w", str(path), text], check=True)
        print(f"만듦: {path}  ({text})")
    return 0


def windows_jobs(out: Path) -> list[dict[str, str]]:
    """PowerShell에 넘길 [{path, text}] 목록. 경로는 절대 경로로 넘긴다."""
    return [{"path": str((out / name).resolve()), "text": text} for name, text in clip_list()]


def make_with_windows(out: Path, voice: str = WINDOWS_VOICE) -> int:
    powershell = shutil.which("powershell")
    if powershell is None:
        print("PowerShell이 없습니다. --engine windows는 윈도우 노트북에서만 쓸 수 있습니다.")
        return 1
    jobs = windows_jobs(out)
    env = {**os.environ, "WO_VOICE": voice, "WO_CLIPS": json.dumps(jobs, ensure_ascii=False)}
    subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-Command", WINDOWS_TTS_SCRIPT],
        check=True,
        env=env,
    )
    for job in jobs:
        print(f"만듦: {job['path']}  ({job['text']})")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="안내 음성 파일 만들기")
    p.add_argument("--out", type=Path, default=Path("voice/clips"))
    p.add_argument(
        "--engine",
        choices=["espeak", "windows"],
        default="espeak",
        help="espeak: espeak-ng(로봇카) / windows: 윈도우 한국어 목소리(노트북)",
    )
    p.add_argument("--list", action="store_true", help="만들 파일 목록만 출력")
    args = p.parse_args(argv)

    if args.list:
        for name, text in clip_list():
            print(f"{name}\t{text}")
        return 0

    args.out.mkdir(parents=True, exist_ok=True)
    if args.engine == "windows":
        return make_with_windows(args.out)
    return make_with_espeak(args.out)


if __name__ == "__main__":
    raise SystemExit(main())
