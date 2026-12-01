"""make_clips 테스트: 실제 음성 프로그램(espeak-ng, PowerShell)은 부르지 않고 흉내 낸다."""

import json

from voice import make_clips
from voice.announcer import all_phrases


def test_clip_list_has_every_phrase():
    names = [name for name, _ in make_clips.clip_list()]
    assert names == [f"{p.id}.wav" for p in all_phrases()]


def test_windows_jobs_use_absolute_paths(tmp_path):
    jobs = make_clips.windows_jobs(tmp_path)
    assert len(jobs) == len(all_phrases())
    assert all(job["path"].startswith(str(tmp_path.resolve())) for job in jobs)
    assert {job["text"] for job in jobs} == {p.text for p in all_phrases()}


def test_windows_engine_passes_text_by_env_not_script(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(make_clips.shutil, "which", lambda name: "powershell.exe")
    monkeypatch.setattr(
        make_clips.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw["env"]))
    )

    assert make_clips.main(["--engine", "windows", "--out", str(tmp_path)]) == 0

    assert len(calls) == 1  # PowerShell은 한 번만 켜서 모든 파일을 만든다
    cmd, env = calls[0]
    assert cmd[-1] == make_clips.WINDOWS_TTS_SCRIPT  # 문장을 스크립트에 끼워 넣지 않는다
    assert env["WO_VOICE"] == make_clips.WINDOWS_VOICE
    assert json.loads(env["WO_CLIPS"]) == make_clips.windows_jobs(tmp_path)


def test_windows_engine_needs_powershell(tmp_path, monkeypatch):
    monkeypatch.setattr(make_clips.shutil, "which", lambda name: None)
    assert make_clips.main(["--engine", "windows", "--out", str(tmp_path)]) == 1


def test_espeak_engine_needs_espeak(tmp_path, monkeypatch):
    monkeypatch.setattr(make_clips.shutil, "which", lambda name: None)
    assert make_clips.main(["--out", str(tmp_path)]) == 1
