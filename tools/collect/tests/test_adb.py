"""adb 출력 읽기·명령 만들기 테스트 (#236). 진짜 adb·워치는 쓰지 않는다."""

import shlex

import pytest

from tools.collect import adb as A

OUT_OK = (
    "Broadcasting: Intent { act=com.watchout.collect.STATUS flg=0x400000 "
    "cmp=com.watchout.mobile.tools/com.watchout.wear.collect.CollectReceiver }\n"
    'Broadcast completed: result=0, data="{"recording":true,"kind":"fall",'
    '"file":"collect__fall__20261210-141530.csv","started_ms":1796000000000,"marks":3,'
    '"last":"앞으로 \\"쿵\\" 넘어짐"}"\n'
)


def test_parse_broadcast_with_korean_and_quotes():
    b = A.parse_broadcast(OUT_OK)
    assert b.code == 0
    assert b.data["recording"] is True and b.data["marks"] == 3
    assert b.data["last"] == '앞으로 "쿵" 넘어짐'


def test_parse_broadcast_error_and_missing_data():
    b = A.parse_broadcast('Broadcast completed: result=1, data="{"error":"이미 기록 중"}"')
    assert b.code == 1 and b.data == {"error": "이미 기록 중"}
    b = A.parse_broadcast("Broadcasting: Intent { }\nBroadcast completed: result=0\n")
    assert b.code == 0 and b.data is None
    assert A.parse_broadcast("error: device offline").code is None
    # 셸이 따옴표 앞에 \ 를 붙여 준 경우도 읽는다
    b = A.parse_broadcast('Broadcast completed: result=0, data="{\\"recording\\":false}"')
    assert b.data == {"recording": False}


def test_parse_devices_and_pick_watch():
    out = (
        "List of devices attached\n"
        "R3CW10ABCDE    device usb:1-1 product:x model:SM_S921N device:e1q transport_id:1\n"
        "192.168.0.7:41235 device product:y model:SM_R935N device:fresh7 transport_id:3\n"
        "RFAX123  unauthorized usb:1-2 transport_id:4\n"
    )
    ds = A.parse_devices(out)
    assert [d.serial for d in ds] == ["R3CW10ABCDE", "192.168.0.7:41235", "RFAX123"]
    assert [d.is_watch for d in ds] == [False, True, False]
    assert A.pick_watch(ds).serial == "192.168.0.7:41235"
    assert A.pick_watch(ds, "R3CW10ABCDE").serial == "R3CW10ABCDE"  # 직접 고르면 그것
    assert A.pick_watch(ds[:1]) is None
    assert A.Device("x", "device", "SM-L705F").is_watch


def test_clean_label_and_shell_quote():
    assert A.clean_label("  앞으로,\n넘어짐\t") == "앞으로 넘어짐"
    assert len(A.clean_label("가" * 300)) == 200
    with pytest.raises(A.AdbError):
        A.clean_label(" \n ")
    for s in ["앞으로 넘어짐", "it's", "a'b\"c $HOME `x` \\n; rm -rf /", "'"]:
        q = A.shell_quote(s)
        assert shlex.split(q) == [s]  # 셸이 한 덩어리 그대로 받는다
    assert A.shell_quote("it's") == "'it'\\''s'"


def test_newest_file():
    names = [
        "collect__daily__20261210-090000.csv",
        "collect__fall__20261210-141530.csv",
        "collect__fall__20261209-235959.csv",
        "session__x.csv",
    ]
    assert A.newest_file(names) == "collect__fall__20261210-141530.csv"
    assert A.newest_file(names, "daily") == "collect__daily__20261210-090000.csv"
    assert A.newest_file([]) is None


def test_find_adb_order():
    env = {"ANDROID_HOME": "/sdk", "LOCALAPPDATA": "/loc"}
    seen = []

    def exists(p):
        seen.append(p.replace("\\", "/"))
        return "/loc/" in p.replace("\\", "/")

    got = A.find_adb(env, exists=exists, which=lambda _: None)
    assert got and "/loc/" in got.replace("\\", "/")
    assert seen[0].startswith("/sdk/platform-tools/")
    assert A.find_adb({}, exists=lambda p: False, which=lambda _: "/usr/bin/adb") == "/usr/bin/adb"


class FakeRunner:
    def __init__(self, reply, installed=True):
        self.calls = []
        self.reply = reply
        self.installed = installed

    def __call__(self, argv, timeout):
        self.calls.append(argv)
        cmd = argv[-1]
        if cmd.startswith("pm list packages"):
            return 0, ("package:com.watchout.mobile.tools\n" if self.installed else ""), ""
        return 0, self.reply, ""


def test_mark_sends_quoted_label():
    run = FakeRunner(OUT_OK)
    data = A.Adb("adb", run).mark("R1", "it's 넘어짐, 앞으로")
    assert data["kind"] == "fall"
    argv = run.calls[0]
    assert argv[:4] == ["adb", "-s", "R1", "shell"]
    words = shlex.split(argv[4])
    assert words[:6] == ["am", "broadcast", "--include-stopped-packages", "-n", A.RECEIVER, "-a"]
    assert words[6] == A.ACTION_MARK
    assert words[7:] == ["--es", "text", "it's 넘어짐 앞으로"]
    assert argv[4].endswith(" --es text " + A.shell_quote("it's 넘어짐 앞으로"))
    assert A.shell_quote("it's") == "'it'" + "\\'" + "'s'"  # 워치 셸용 작은따옴표


def test_start_rejects_unknown_kind_and_reports_missing_app():
    with pytest.raises(A.AdbError):
        A.Adb("adb", FakeRunner(OUT_OK)).start("R1", "sleep")
    no_data = "Broadcast completed: result=0\n"
    with pytest.raises(A.AdbError, match="도구 앱이 없어요"):
        A.Adb("adb", FakeRunner(no_data, installed=False)).status("R1")
    with pytest.raises(A.AdbError, match="받는 곳이 없어요"):
        A.Adb("adb", FakeRunner(no_data, installed=True)).status("R1")
    err = 'Broadcast completed: result=1, data="{"error":"기록 중이 아니에요"}"'
    with pytest.raises(A.AdbError, match="기록 중이 아니에요") as e:
        A.Adb("adb", FakeRunner(err)).mark("R1", "박수")
    assert e.value.fix is None


def test_start_while_recording_other_kind_and_background_block():
    busy = 'Broadcast completed: result=0, data="{"recording":true,"kind":"fall","marks":0}"'
    assert A.Adb("adb", FakeRunner(busy)).start("R1", "fall")["recording"]
    with pytest.raises(A.AdbError, match="이미 fall 기록 중"):
        A.Adb("adb", FakeRunner(busy)).start("R1", "daily")
    bg = 'Broadcast completed: result=1, data="{"error":"백그라운드라 기록 서비스를 못 켰어요"}"'
    with pytest.raises(A.BackgroundBlocked) as e:
        A.Adb("adb", FakeRunner(bg)).start("R1", "daily")
    assert e.value.fix == "whitelist" and A.WHITELIST_CMD in str(e.value)
    run = FakeRunner("Added: x")
    A.Adb("adb", run).whitelist("R1")
    assert run.calls[-1][-1] == "dumpsys deviceidle whitelist +com.watchout.mobile.tools"


def test_no_adb_and_adb_failure():
    with pytest.raises(A.AdbError, match="adb를 찾지 못했어요"):
        A.Adb(None, FakeRunner(""), find=lambda: None).devices()

    def bad(argv, timeout):
        return 1, "", "error: device 'R1' not found\n"

    with pytest.raises(A.AdbError, match="not found"):
        A.Adb("adb", bad).status("R1")
