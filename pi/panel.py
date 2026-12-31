"""Display HAT Mini hardware: ST7789 screen, backlight, RGB LED and buttons.

With the HAT the usual way up, the panel is upside down relative to its own
coordinates, so everything has to be turned 180 degrees on the way out. For a
partial update that means turning the pixels *and* moving the window to the
opposite corner; `encode` does both. FLIPPED is for a Pi mounted the other way up
(USB at the top): then the panel is already the right way round, and it is the
buttons that swap corners.

Pins and setup values are from Pimoroni's displayhatmini and st7789 libraries.
"""

import time

WIDTH, HEIGHT = 320, 240
SPI_PORT, SPI_CS, SPI_HZ = 0, 1, 60_000_000
PIN_DC, PIN_BACKLIGHT = 9, 13
PIN_LED = (17, 27, 22)
FLIPPED = True

# Where each button is when you look at the screen (A, B, X, Y are printed on it)
if FLIPPED:
    PIN_BUTTONS = {"bottom_right": 5, "top_right": 6, "bottom_left": 16, "top_left": 24}
else:
    PIN_BUTTONS = {"top_left": 5, "bottom_left": 6, "top_right": 16, "bottom_right": 24}

CASET, RASET, RAMWR = 0x2A, 0x2B, 0x2C

SETUP = (
    (0x36, (0x70,)),                            # landscape
    (0xB2, (0x0C, 0x0C, 0x00, 0x33, 0x33)),
    (0x3A, (0x05,)),                            # 16-bit colour
    (0xB7, (0x14,)),
    (0xBB, (0x37,)),
    (0xC0, (0x2C,)),
    (0xC2, (0x01,)),
    (0xC3, (0x12,)),
    (0xC4, (0x20,)),
    (0xD0, (0xA4, 0xA1)),
    (0xC6, (0x0F,)),
    (0xE0, (0xD0, 0x04, 0x0D, 0x11, 0x13, 0x2B, 0x3F, 0x54, 0x4C, 0x18, 0x0D, 0x0B,
            0x1F, 0x23)),
    (0xE1, (0xD0, 0x04, 0x0C, 0x11, 0x13, 0x2C, 0x3F, 0x44, 0x51, 0x2F, 0x1F, 0x1F,
            0x20, 0x23)),
    (0x21, ()),                                 # inverted colours, as this panel needs
    (0x11, ()),                                 # wake
    (0x29, ()),                                 # display on
)


def encode(fb, area, flipped=FLIPPED):
    """Turn an (x, y, w, h) area of the frame into a panel window and its bytes.

    Returns ((x0, y0, x1, y1), pixels) in panel coordinates, ends inclusive.
    """
    x, y, w, h = area
    if flipped:
        return (x, y, x + w - 1, y + h - 1), fb[y:y + h, x:x + w].byteswap().tobytes()
    window = (WIDTH - x - w, HEIGHT - y - h, WIDTH - x - 1, HEIGHT - y - 1)
    pixels = fb[y:y + h, x:x + w][::-1, ::-1].byteswap()
    return window, pixels.tobytes()


class Panel:
    def __init__(self, on_button):
        """`on_button(position, pressed)` is called from another thread."""
        import spidev
        from gpiozero import Button, DigitalOutputDevice, PWMLED

        self._spi = spidev.SpiDev(SPI_PORT, SPI_CS)
        self._spi.mode = 0
        self._spi.max_speed_hz = SPI_HZ
        # After SPI: this pin doubles as MISO, which the screen doesn't use.
        self._dc = DigitalOutputDevice(PIN_DC)
        self._backlight = PWMLED(PIN_BACKLIGHT, frequency=500)
        self._led = [PWMLED(pin, active_high=False) for pin in PIN_LED]
        self._led_now = None
        self._light_now = None

        self._command(0x01)                     # reset
        time.sleep(0.15)
        for code, data in SETUP:
            self._command(code, data)
        time.sleep(0.12)

        self._buttons = []
        for name, pin in PIN_BUTTONS.items():
            button = Button(pin, pull_up=True, bounce_time=0.02)
            button.when_pressed = lambda name=name: on_button(name, True)
            button.when_released = lambda name=name: on_button(name, False)
            self._buttons.append(button)

    def _command(self, code, data=()):
        self._dc.off()
        self._spi.writebytes((code,))
        if len(data):
            self._dc.on()
            self._spi.writebytes2(data)

    def show(self, fb, areas):
        """Send just these areas of the frame."""
        for area in areas:
            (x0, y0, x1, y1), pixels = encode(fb, area)
            self._command(CASET, (x0 >> 8, x0 & 255, x1 >> 8, x1 & 255))
            self._command(RASET, (y0 >> 8, y0 & 255, y1 >> 8, y1 & 255))
            self._command(RAMWR, pixels)

    def set_backlight(self, level):
        if level != self._light_now:
            self._backlight.value = self._light_now = level

    def set_led(self, colour):
        """Red, green and blue, each 0 to 1."""
        colour = tuple(round(c * 32) / 32 for c in colour)
        if colour != self._led_now:
            for led, value in zip(self._led, colour):
                led.value = value
            self._led_now = colour

    def close(self):
        self.set_led((0, 0, 0))
        self.set_backlight(0)
        self._spi.close()
