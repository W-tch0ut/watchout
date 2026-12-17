"""실제 OLED 화면 (라즈베리파이 본체). luma.oled로 SSD1306·SH1106·SSD1309 칩을 다룬다.

연결 방식은 세 가지다 (docs/car-oled.md). 핀 번호는 BCM(GPIO) 번호다.
- bitbang (기본, 우리 차): 파이의 SPI 장치 대신 프로그램이 GPIO를 직접 켜고 꺼서 SPI 신호를 만든다.
  SCK GPIO26, SDA GPIO6, CS GPIO5, DC GPIO16, RST GPIO25.
  우리 차는 파이 위아래 보드가 GPIO10(SPI0 MOSI)을 3.3V로 붙잡고 있어서 하드웨어 SPI0를 못 쓴다
  (2026-12-15 실물: `pinctrl set 10 op dl` 해도 hi로 읽힘).
- spi: 하드웨어 SPI0. SCLK GPIO11, MOSI GPIO10, CS GPIO8(CE0), DC GPIO24, RST GPIO25.
- i2c: SCL GPIO3, SDA GPIO2 (버스 1). RST GPIO25는 프로그램이 한 번 눌렀다 떼고(리셋),
  DC GPIO24는 0V로 둬서 주소를 0x3C로 정한다. CS는 GND에 꽂는다. (모듈 뒷면 저항이 I2C일 때)
MAX98357A 앰프(GPIO18·19·21)와 겹치지 않는다.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from oled.draw import draw_frame, find_font, load_font
from oled.face import HEIGHT, WIDTH, Frame

# 0.96인치는 대부분 ssd1306, 1.3인치는 대부분 sh1106, 2.42인치는 대부분 ssd1309
DRIVERS = ("ssd1306", "sh1106", "ssd1309")
BUSES = ("bitbang", "spi", "i2c")
# bitbang 핀: 차에서 0V·3.3V를 말한 대로 따라오는 것을 확인한 빈 핀 (2026-12-15)
BITBANG_SCK = 26  # 37번 핀
BITBANG_SDA = 6  # 31번 핀
BITBANG_CS = 5  # 29번 핀
BITBANG_DC = 16  # 36번 핀 (바로 옆 35번은 앰프)
SPI_DC = 24  # 하드웨어 SPI·I2C 배선의 DC (18번 핀)
# 기본 SPI 속도. 점퍼선이 길면(20cm 넘게) 신호가 깨질 수 있어 --spi-hz로 낮춘다
SPI_SPEED_HZ = 8_000_000
I2C_PORT = 1  # /dev/i2c-1 (GPIO2·3)
I2C_ADDRESS = 0x3C  # DC(주소 선택)를 0V로 두면 0x3C, 3.3V면 0x3D
RESET_PULSE_S = 0.01  # RST를 0V로 누르고 있는 시간


def prepare_i2c_pins(gpio, rst: int | None, dc: int | None, sleep: Callable = time.sleep) -> None:
    """I2C 모드에서 RST·DC 핀을 맞춘다. gpio는 RPi.GPIO 모듈(파이 5는 rpi-lgpio, 테스트는 가짜).

    - DC: I2C에서는 주소 선택 핀이다. 0V(LOW)로 둬서 주소를 0x3C로 정한다.
    - RST: 칩은 RST가 0V면 리셋 상태로 멈춰 있다. 잠깐 0V로 눌렀다가 3.3V로 올려 깨운다.
    핀을 다른 선(GND·3.3V)에 직접 꽂았으면 None을 준다.
    """
    gpio.setwarnings(False)
    gpio.setmode(gpio.BCM)
    if dc is not None:
        gpio.setup(dc, gpio.OUT, initial=gpio.LOW)
    if rst is not None:
        gpio.setup(rst, gpio.OUT, initial=gpio.HIGH)
        gpio.output(rst, gpio.LOW)
        sleep(RESET_PULSE_S)
        gpio.output(rst, gpio.HIGH)
        sleep(RESET_PULSE_S)


# SSD1309 명령: 한 줄(페이지)씩 쓰기 모드, 줄 고르기(0xB0 + 줄 번호), 칸 시작(아래 4비트 / 위 4비트)
SET_MEMORY_MODE = 0x20
PAGE_MODE = 0x02
SET_PAGE = 0xB0
SET_LOW_COLUMN = 0x00
SET_HIGH_COLUMN = 0x10


# 화면 방향·줄 설정 (luma ssd1306 켤 때와 같은 값). 그림을 보낼 때마다 다시 보낸다.
# bitbang 신호가 한 번 튀어 칩 설정이 바뀌면 위아래가 뒤집히고 절반쯤 밀려 보였다(2026-12-15 실물).
# 다시 보내면 다음 그림부터 저절로 바로잡힌다.
# 켤 때 luma가 보낸 나머지 설정(밝기·클럭·충전 시간 등)도 기억해 두었다가 같이 다시 보낸다
# (아래 page_mode, 2026-12-17 실물: 차가 움직이면 화면이 떨리고 밀렸음).
SETUP_COMMANDS = (
    0xA8, 0x3F,  # 줄 수 64
    0xD3, 0x00,  # 세로 밀기 0
    0x40,  # 시작 줄 0
    0xA1,  # 좌우 방향
    0xC8,  # 위아래 방향
    0xDA, 0x12,  # 줄 배선 방식 (128×64)
    0xA4,  # 화면 메모리대로 켜기
    0xA6,  # 흑백 그대로 (뒤집지 않음)
    0xAF,  # 화면 켜기
)  # fmt: skip
# 그림이 그대로여도 이만큼마다 다시 보낸다 (튄 점·설정 바로잡기). 2026-12-17 5초 → 3초(사용자).
# bitbang으로 한 장 보내는 데 수십 ms라 3초에 한 번은 파이에 부담이 거의 없다.
REDRAW_EVERY_S = 3.0
DISPLAY_OFF = 0xAE  # 화면 끄기 (다시 보낼 때는 빼서 깜빡이지 않게)
DISPLAY_ON = 0xAF
SET_CONTRAST = 0x81


def remember_setting(settings: list[tuple[int, ...]], cmd: tuple[int, ...]) -> None:
    """그림 밖에서 보낸 칩 설정 명령 하나를 다시 보낼 목록에 넣는다.

    - 맨 앞 화면 끄기(0xAE)는 뺀다: 다시 보낼 때마다 화면이 꺼졌다 켜지면 깜빡인다.
    - 화면 켜기·끄기만 있는 명령은 넣지 않는다 (켜기는 SETUP_COMMANDS 끝에 있음).
    - 밝기(0x81)는 마지막 값 하나만 둔다.
    """
    if cmd and cmd[0] == DISPLAY_OFF:
        cmd = cmd[1:]
    if not cmd or cmd in ((DISPLAY_ON,), (DISPLAY_OFF,)):
        return
    if cmd[0] == SET_CONTRAST:
        settings[:] = [c for c in settings if c[0] != SET_CONTRAST]
    settings.append(tuple(cmd))


def to_pages(pixels, width: int, height: int) -> bytearray:
    """1비트 그림(왼쪽 위부터 한 줄씩, 0 = 검정) → 화면 메모리 바이트.

    화면 메모리는 세로 8픽셀이 한 바이트다(맨 위 픽셀이 가장 낮은 비트).
    줄(페이지) 0이 맨 위 8픽셀, 바이트 순서는 줄 0의 0~127칸, 줄 1의 0~127칸 ...
    """
    buf = bytearray(width * (height // 8))
    for i, pixel in enumerate(pixels):
        if pixel:
            x, y = i % width, i // width
            buf[(y // 8) * width + x] |= 1 << (y % 8)
    return buf


def page_mode_commands(page: int, colstart: int = 0) -> tuple[int, ...]:
    """줄 하나를 쓰기 전에 보내는 명령: 그 줄의 colstart 칸부터."""
    return (SET_PAGE | page, SET_LOW_COLUMN | (colstart & 0x0F), SET_HIGH_COLUMN | (colstart >> 4))


def page_mode(base):
    """luma 기기 클래스(base)를 '한 줄씩 쓰기'로 그리는 클래스로 바꾼다.

    luma의 ssd1306·ssd1309는 가로로 이어 쓰기(0x20 0x00 + 0x21·0x22 범위)로 1024바이트를
    한 번에 보낸다. 우리 2.42인치 SSD1309에서는 맨 윗줄에만 그림 조각이 덮어써지고 나머지는
    쓰레기 점으로 남았다(2026-12-15 실물). 아두이노 U8g2처럼 줄 8개를 하나씩 골라
    128바이트씩 보내는 한 줄씩 쓰기로 바꾸자 눈·글자가 제대로 나왔다.

    그리고 켤 때 luma가 보낸 칩 설정(클럭·충전 시간·밝기 등)을 기억해 두었다가 그림마다
    SETUP_COMMANDS 앞에 다시 보낸다. 신호가 튀어 어느 설정이 바뀌어도 다음 그림에서 바로잡힌다.
    값을 우리가 정하지 않고 luma가 실제로 보낸 것을 그대로 쓰므로 켤 때와 다르게 바뀌지 않는다.
    """

    class PageMode(base):
        def __init__(self, *args, **kwargs):
            self._settings: list[tuple[int, ...]] = []  # 그림 밖에서 보낸 설정 명령
            self._drawing = False
            super().__init__(*args, **kwargs)

        def command(self, *cmd):
            if not self._drawing:
                remember_setting(self._settings, cmd)
            super().command(*cmd)

        def display(self, image):
            image = self.preprocess(image)  # 화면 돌리기(--rotate) 반영
            buf = to_pages(image.getdata(), self._w, self._h)
            self._drawing = True
            try:
                for cmd in self._settings:
                    self.command(*cmd)
                self.command(*SETUP_COMMANDS)
                self.command(SET_MEMORY_MODE, PAGE_MODE)
                for page in range(self._h // 8):
                    self.command(*page_mode_commands(page, getattr(self, "_colstart", 0)))
                    self.data(list(buf[page * self._w : (page + 1) * self._w]))
            finally:
                self._drawing = False

    PageMode.__name__ = f"{base.__name__}_page_mode"
    return PageMode


def default_dc(bus: str, dc: int | None = None) -> int:
    """DC 핀을 정한다. 주면 그대로, 안 주면 bitbang은 GPIO16, spi·i2c는 GPIO24."""
    if dc is not None:
        return dc
    return BITBANG_DC if bus == "bitbang" else SPI_DC


class OledScreen:
    """OLED 한 대. show(frame)으로 그리고 close()로 끈다."""

    def __init__(
        self, device, font_path: str | None = None, canvas=None, clock=time.monotonic
    ) -> None:
        """device: luma 기기. canvas: 그림판을 여는 함수 (기본은 luma canvas, 테스트는 가짜)."""
        self._device = device
        self._clock = clock
        self._drawn_at = 0.0
        self._canvas = canvas
        self._font, self.has_korean = load_font(font_path or find_font())
        self._last: Frame | None = None

    @classmethod
    def open(
        cls,
        driver: str = "ssd1309",
        port: int = 0,
        cs: int = 0,
        dc: int | None = None,
        rst: int = 25,
        rotate: int = 0,
        contrast: int = 255,
        font_path: str | None = None,
        spi_hz: int = SPI_SPEED_HZ,
        bus: str = "bitbang",
        i2c_address: int = I2C_ADDRESS,
        sck: int = BITBANG_SCK,
        sda: int = BITBANG_SDA,
        cs_pin: int = BITBANG_CS,
    ) -> OledScreen:
        """화면을 연다. dc를 안 주면 bitbang은 GPIO16, spi·i2c는 GPIO24.

        cs는 하드웨어 SPI의 CE 번호(0=GPIO8), cs_pin은 bitbang의 CS GPIO 번호다.
        """
        if driver not in DRIVERS:
            raise ValueError(f"driver는 {DRIVERS} 중 하나: {driver}")
        if bus not in BUSES:
            raise ValueError(f"bus는 {BUSES} 중 하나: {bus}")
        from luma.core.interface import serial as luma_serial
        from luma.oled import device as oled_device

        dc = default_dc(bus, dc)
        if bus == "bitbang":
            serial = luma_serial.bitbang(SCLK=sck, SDA=sda, CE=cs_pin, DC=dc, RST=rst)
        elif bus == "spi":
            serial = luma_serial.spi(
                port=port, device=cs, gpio_DC=dc, gpio_RST=rst, bus_speed_hz=spi_hz
            )
        else:
            import RPi.GPIO as gpio  # 파이 5에서는 rpi-lgpio가 이 이름으로 깔린다

            prepare_i2c_pins(gpio, rst, dc)
            serial = luma_serial.i2c(port=I2C_PORT, address=i2c_address)
        device_class = getattr(oled_device, driver)
        if driver == "ssd1309":
            device_class = page_mode(device_class)  # 한 줄씩 쓰기 (위 page_mode 설명)
        device = device_class(serial, width=WIDTH, height=HEIGHT, rotate=rotate)
        device.contrast(contrast)
        return cls(device, font_path)

    def show(self, frame: Frame) -> bool:
        """화면이 바뀌었거나 REDRAW_EVERY_S가 지났을 때만 다시 그린다. 그렸으면 True."""
        now = self._clock()
        if frame == self._last and now - self._drawn_at < REDRAW_EVERY_S:
            return False
        if self._canvas is None:
            from luma.core.render import canvas

            self._canvas = canvas
        with self._canvas(self._device) as draw:
            draw_frame(draw, frame, self._font, self.has_korean)
        self._last = frame
        self._drawn_at = now
        return True

    def close(self) -> None:
        """화면을 지우고 끈다. 프로그램이 끝나도 마지막 표정이 남아 있지 않게."""
        self._device.clear()
        self._device.hide()
