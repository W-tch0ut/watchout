"""draw·display 테스트: 가짜 그림판·가짜 화면으로 확인한다 (Pillow·luma 없이)."""

import sys
import types
from contextlib import contextmanager

import pytest

from oled import display
from oled.draw import LABEL_CENTER, draw_frame, find_font
from oled.face import BLACK, STATE_LOOKS, Shape, make_frame


class FakeDraw:
    """Pillow ImageDraw 대신 불린 함수를 적어 둔다."""

    def __init__(self):
        self.calls = []

    def line(self, xy, **kw):
        self.calls.append(("line", xy, kw))

    def ellipse(self, xy, **kw):
        self.calls.append(("ellipse", xy, kw))

    def rectangle(self, xy, **kw):
        self.calls.append(("rect", xy, kw))

    def polygon(self, xy, **kw):
        self.calls.append(("polygon", xy, kw))

    def text(self, xy, text, **kw):
        self.calls.append(("text", xy, text, kw))


def test_find_font_picks_first_existing():
    found = {"/b.ttf", "/c.ttf"}
    assert find_font(["/a.ttf", "/b.ttf", "/c.ttf"], found.__contains__) == "/b.ttf"


def test_find_font_none_when_missing():
    assert find_font(["/a.ttf"], lambda p: False) is None


def test_draw_frame_draws_shapes_then_label():
    frame = make_frame(STATE_LOOKS["searching"], 1.0)  # 눈 2개 + 검은 눈꺼풀 2개
    draw = FakeDraw()
    draw_frame(draw, frame, font="F", has_korean=True)
    kinds = [c[0] for c in draw.calls]
    assert kinds == ["ellipse", "rect", "ellipse", "rect", "text"]
    _, xy, text, kw = draw.calls[-1]
    assert (xy, text, kw["anchor"], kw["font"]) == (LABEL_CENTER, "찾는 중", "mm", "F")


def test_english_label_without_korean_font():
    draw = FakeDraw()
    draw_frame(draw, make_frame(STATE_LOOKS["checking"], 1.0), font=None, has_korean=False)
    assert draw.calls[-1][2] == "are you ok?"


def test_black_shape_erases():
    draw = FakeDraw()
    frame = make_frame(STATE_LOOKS["searching"], 1.0)
    draw_frame(draw, frame, font=None, has_korean=False)
    rect = next(c for c in draw.calls if c[0] == "rect")
    assert rect[2]["fill"] == "black"
    assert any(s.color == BLACK for s in frame.shapes)


def test_outline_only_shape():
    from oled.draw import draw_shape

    draw = FakeDraw()
    draw_shape(draw, Shape("ellipse", (0, 0, 10, 10), filled=False, width=2))
    assert draw.calls[0][2] == {"fill": None, "outline": "white", "width": 2}


class FakeDevice:
    def __init__(self):
        self.cleared = self.hidden = False

    def clear(self):
        self.cleared = True

    def hide(self):
        self.hidden = True


@pytest.fixture
def screen(monkeypatch):
    monkeypatch.setattr(display, "load_font", lambda path: (None, True))
    draws = []

    @contextmanager
    def fake_canvas(device):
        draw = FakeDraw()
        draws.append(draw)
        yield draw

    s = display.OledScreen(FakeDevice(), font_path="/x.ttf", canvas=fake_canvas)
    s.draws = draws
    return s


def test_screen_redraws_only_when_changed(screen):
    idle = make_frame(STATE_LOOKS["idle"], 1.0)
    assert screen.show(idle) is True
    assert screen.show(idle) is False  # 같은 그림은 다시 보내지 않는다
    assert screen.show(make_frame(STATE_LOOKS["moving"], 1.0)) is True
    assert len(screen.draws) == 2


def test_screen_close_clears(screen):
    screen.close()
    assert screen._device.cleared and screen._device.hidden


def test_known_drivers():
    assert display.DRIVERS == ("ssd1306", "sh1106", "ssd1309")


def test_unknown_driver_rejected():
    with pytest.raises(ValueError):
        display.OledScreen.open("ssd9999")


def test_unknown_bus_rejected():
    with pytest.raises(ValueError):
        display.OledScreen.open("ssd1309", bus="uart")


class FakeGpio:
    """RPi.GPIO 대신 핀에 한 일을 순서대로 적어 둔다."""

    BCM = "BCM"
    OUT = "OUT"
    LOW = 0
    HIGH = 1

    def __init__(self):
        self.log = []

    def setwarnings(self, flag):
        pass

    def setmode(self, mode):
        self.log.append(("mode", mode))

    def setup(self, pin, direction, initial):
        self.log.append(("setup", pin, initial))

    def output(self, pin, value):
        self.log.append(("out", pin, value))


def test_i2c_pins_set_address_and_reset():
    gpio = FakeGpio()
    sleeps = []
    display.prepare_i2c_pins(gpio, rst=25, dc=24, sleep=sleeps.append)
    assert gpio.log == [
        ("mode", "BCM"),
        ("setup", 24, 0),  # DC 0V → 주소 0x3C
        ("setup", 25, 1),  # RST는 3.3V로 시작
        ("out", 25, 0),  # 리셋 누르기
        ("out", 25, 1),  # 떼기 → 칩이 깨어남
    ]
    assert sleeps == [display.RESET_PULSE_S, display.RESET_PULSE_S]


def test_i2c_pins_skip_unwired():
    gpio = FakeGpio()
    display.prepare_i2c_pins(gpio, rst=None, dc=None, sleep=lambda s: None)
    assert gpio.log == [("mode", "BCM")]


def test_buses_default_bitbang():
    assert display.BUSES == ("bitbang", "spi", "i2c")


def test_default_dc_by_bus():
    assert display.default_dc("bitbang") == 16
    assert display.default_dc("spi") == 24
    assert display.default_dc("i2c") == 24
    assert display.default_dc("bitbang", 24) == 24  # 주면 그대로


def test_bitbang_pins_avoid_amp_and_blocked_mosi():
    pins = {
        display.BITBANG_SCK,
        display.BITBANG_SDA,
        display.BITBANG_CS,
        display.BITBANG_DC,
        25,  # RST
    }
    assert len(pins) == 5  # 서로 겹치지 않는다
    assert not pins & {18, 19, 21}  # MAX98357A 앰프
    assert 10 not in pins  # 우리 차는 GPIO10을 다른 보드가 붙잡고 있다


class FakeLumaDevice(FakeDevice):
    def __init__(self, serial, width, height, rotate):
        super().__init__()
        self.serial = serial
        self.size = (width, height, rotate)
        self.level = None

    def contrast(self, level):
        self.level = level


@pytest.fixture
def fake_luma(monkeypatch):
    """luma가 없는 PC에서도 open()이 무엇을 부르는지 보려고 가짜 luma 모듈을 끼운다."""
    serial = types.ModuleType("luma.core.interface.serial")
    serial.bitbang = lambda **kw: ("bitbang", kw)
    serial.spi = lambda **kw: ("spi", kw)
    device = types.ModuleType("luma.oled.device")
    device.ssd1309 = FakeLumaDevice
    interface = types.ModuleType("luma.core.interface")
    interface.serial = serial
    oled = types.ModuleType("luma.oled")
    oled.device = device
    for name, module in {
        "luma": types.ModuleType("luma"),
        "luma.core": types.ModuleType("luma.core"),
        "luma.core.interface": interface,
        "luma.core.interface.serial": serial,
        "luma.oled": oled,
        "luma.oled.device": device,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(display, "load_font", lambda path: (None, True))


def test_open_bitbang_uses_team_pins(fake_luma):
    s = display.OledScreen.open(font_path="/x.ttf")  # 기본: ssd1309 + bitbang
    kind, pins = s._device.serial
    assert kind == "bitbang"
    assert pins == {"SCLK": 26, "SDA": 6, "CE": 5, "DC": 16, "RST": 25}
    assert s._device.size == (128, 64, 0)
    assert type(s._device).__name__ == "FakeLumaDevice_page_mode"  # ssd1309는 한 줄씩 쓰기
    assert s._device.level == 255


def test_open_spi_keeps_old_pins(fake_luma):
    s = display.OledScreen.open("ssd1309", bus="spi", font_path="/x.ttf")
    kind, kw = s._device.serial
    assert kind == "spi"
    assert kw["gpio_DC"] == 24 and kw["gpio_RST"] == 25 and kw["device"] == 0


def test_to_pages_packs_8_rows_per_byte():
    w, h = 4, 16
    pixels = [0] * (w * h)
    pixels[0] = 1  # (0,0) → 줄 0, 칸 0, 비트 0
    pixels[7 * w + 1] = 1  # (1,7) → 줄 0, 칸 1, 비트 7
    pixels[8 * w + 2] = 1  # (2,8) → 줄 1, 칸 2, 비트 0
    assert display.to_pages(pixels, w, h) == bytearray([0x01, 0x80, 0, 0, 0, 0, 0x01, 0])


def test_page_mode_commands():
    assert display.page_mode_commands(0) == (0xB0, 0x00, 0x10)
    assert display.page_mode_commands(7, colstart=2) == (0xB7, 0x02, 0x10)


class FakeImage:
    def __init__(self, pixels):
        self.pixels = pixels

    def getdata(self):
        return self.pixels


class RecordingBase:
    def __init__(self):
        self._w, self._h = 4, 16
        self.sent = []

    def preprocess(self, image):
        return image

    def command(self, *cmd):
        self.sent.append(("cmd", cmd))

    def data(self, data):
        self.sent.append(("data", list(data)))


def test_page_mode_writes_each_page_separately():
    dev = display.page_mode(RecordingBase)()
    dev.display(FakeImage([1] * 4 + [0] * 60))  # 맨 윗줄(y=0)만 흰색
    assert dev.sent == [
        ("cmd", display.SETUP_COMMANDS),  # 방향·줄 설정을 매번 다시 (튄 설정 바로잡기)
        ("cmd", (0x20, 0x02)),  # 한 줄씩 쓰기
        ("cmd", (0xB0, 0x00, 0x10)),
        ("data", [0x01] * 4),
        ("cmd", (0xB1, 0x00, 0x10)),
        ("data", [0x00] * 4),
    ]


class InitSendingBase(RecordingBase):
    """luma처럼 켤 때 설정을 보내는 가짜 기기 (끄기 → 설정들, 화면 켜기, 밝기)."""

    def __init__(self):
        super().__init__()
        self.command(0xAE, 0xD5, 0x80, 0xA8, 0x3F, 0x8D, 0x14, 0xD9, 0xF1)
        self.command(0xAF)
        self.command(0x81, 0xCF)

    def contrast(self, level):
        self.command(0x81, level)


def test_page_mode_resends_settings_sent_at_start():
    dev = display.page_mode(InitSendingBase)()
    dev.contrast(255)  # 켠 뒤 밝기를 바꾸면 마지막 값만 다시 보낸다
    dev.sent.clear()
    dev.display(FakeImage([0] * 64))
    assert dev.sent[:3] == [
        ("cmd", (0xD5, 0x80, 0xA8, 0x3F, 0x8D, 0x14, 0xD9, 0xF1)),  # 끄기(0xAE)는 빼서 안 깜빡임
        ("cmd", (0x81, 255)),
        ("cmd", display.SETUP_COMMANDS),
    ]
    assert ("cmd", (0xAF,)) not in dev.sent  # 켜기는 SETUP_COMMANDS 끝에 있음
    dev.sent.clear()
    dev.display(FakeImage([0] * 64))
    assert dev.sent[:3][0] == ("cmd", (0xD5, 0x80, 0xA8, 0x3F, 0x8D, 0x14, 0xD9, 0xF1))
    # 그림을 보내는 동안의 명령(줄 고르기 등)은 설정으로 기억하지 않는다
    assert dev._settings == [(0xD5, 0x80, 0xA8, 0x3F, 0x8D, 0x14, 0xD9, 0xF1), (0x81, 255)]


def test_remember_setting_skips_on_off():
    settings = []
    display.remember_setting(settings, (0xAE,))
    display.remember_setting(settings, (0xAF,))
    display.remember_setting(settings, ())
    assert settings == []
    display.remember_setting(settings, (0x81, 10))
    display.remember_setting(settings, (0xA1,))
    display.remember_setting(settings, (0x81, 20))
    assert settings == [(0xA1,), (0x81, 20)]


def test_redraw_every_three_seconds():
    assert display.REDRAW_EVERY_S == 3.0


def test_setup_commands_fix_orientation_and_offset():
    cmds = display.SETUP_COMMANDS
    assert 0xC8 in cmds and 0xA1 in cmds  # 위아래·좌우 방향 (luma 켤 때와 같음)
    assert cmds[cmds.index(0xD3) + 1] == 0x00  # 세로 밀기 0
    assert 0x40 in cmds and cmds[-1] == 0xAF  # 시작 줄 0, 화면 켜기


def test_same_frame_redrawn_every_few_seconds(monkeypatch):
    # CI에는 Pillow가 없으니 글꼴 읽기를 가짜로 바꾼다
    monkeypatch.setattr(display, "load_font", lambda path: (None, False))
    now = [0.0]
    opened = []

    class Canvas:
        def __init__(self, device):
            opened.append(device)

        def __enter__(self):
            return FakeDraw()

        def __exit__(self, *exc):
            return False

    screen = display.OledScreen(object(), canvas=Canvas, clock=lambda: now[0])
    frame = make_frame(STATE_LOOKS["stopped"], 1.0)
    assert screen.show(frame) is True
    now[0] = display.REDRAW_EVERY_S - 0.1
    assert screen.show(frame) is False
    now[0] = display.REDRAW_EVERY_S + 0.1
    assert screen.show(frame) is True  # 그대로여도 다시 보내 화면을 바로잡는다
    assert len(opened) == 2


def test_polygon_is_filled():
    from oled.draw import draw_shape
    from oled.face import Shape

    draw = FakeDraw()
    draw_shape(draw, Shape("polygon", (0, 0, 4, 0, 2, 4)))
    assert draw.calls == [("polygon", (0, 0, 4, 0, 2, 4), {"fill": "white"})]
