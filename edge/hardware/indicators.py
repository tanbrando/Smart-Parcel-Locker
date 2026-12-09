"""LCD 1602 (HD44780 over I2C PCF8574, 4-bit mode) and buzzer feedback."""
import time
import logging
import unicodedata
from typing import Any, Optional

from edge.config import (
    BUZZER_PIN,
    BUZZER_ACTIVE_HIGH,
    LCD_I2C_ADDR,
    LCD_I2C_BUS,
    LCD_COLS,
    LCD_ROWS,
    MOCK_HARDWARE,
)
from edge.hardware.gpio import GPIO, RPI_AVAILABLE as RPI_GPIO_AVAILABLE

logger = logging.getLogger("edge.hardware.indicators")

try:
    import smbus2
    SMBUS_AVAILABLE = True
except (ImportError, RuntimeError):
    SMBUS_AVAILABLE = False

HARDWARE_AVAILABLE = RPI_GPIO_AVAILABLE or SMBUS_AVAILABLE

LCD_CHR = 1           # RS=1: character data
LCD_CMD = 0           # RS=0: command
LCD_LINE_1 = 0x80
LCD_LINE_2 = 0xC0
LCD_BACKLIGHT = 0x08
LCD_ENABLE = 0x04
E_PULSE_SEC: float = 0.0005
E_DELAY_SEC: float = 0.0005


class IndicatorController:
    def __init__(
        self,
        mock_mode: bool = MOCK_HARDWARE,
        i2c_bus: Optional[Any] = None,
        lcd_addr: int = LCD_I2C_ADDR,
    ):
        self.mock_mode = mock_mode or not HARDWARE_AVAILABLE
        self.lcd_addr = lcd_addr
        self.backlight_mask: int = LCD_BACKLIGHT
        self._bus: Optional[Any] = i2c_bus
        self.last_displayed: tuple[str, str] = ("", "")

        if self.mock_mode and self._bus is None:
            logger.info("IndicatorController initialized in MOCK mode.")
        else:
            self._setup_hardware()

    def _setup_hardware(self):
        if RPI_GPIO_AVAILABLE and not self.mock_mode:
            GPIO.setup(BUZZER_PIN, GPIO.OUT)
            GPIO.output(BUZZER_PIN, GPIO.LOW if BUZZER_ACTIVE_HIGH else GPIO.HIGH)

        if self._bus is None and SMBUS_AVAILABLE and not self.mock_mode:
            try:
                self._bus = smbus2.SMBus(LCD_I2C_BUS)
                logger.info("LCD I2C bus %d connected at 0x%02X", LCD_I2C_BUS, self.lcd_addr)
            except Exception as exc:
                logger.warning("Could not open I2C bus for LCD (%s). Using console fallback.", exc)
                self._bus = None

        if self._bus is not None:
            try:
                self._init_lcd()
            except Exception as exc:
                logger.warning("LCD I2C initialization failed (%s). Disabling I2C writes.", exc)
                self._bus = None

    def _init_lcd(self):
        # HD44780 4-bit initialization with power-on settle delays (>4.1ms after 0x33)
        self._write_byte(0x33, LCD_CMD)
        time.sleep(0.005)
        self._write_byte(0x32, LCD_CMD)
        time.sleep(0.001)
        for cmd in (0x06, 0x0C, 0x28, 0x01):
            self._write_byte(cmd, LCD_CMD)
        time.sleep(0.002)

    def _write_byte(self, bits: int, mode: int):
        """Send one byte as high then low nibble."""
        if self._bus is None:
            return
        for nibble in (bits & 0xF0, (bits << 4) & 0xF0):
            value = mode | nibble | self.backlight_mask
            self._bus.write_byte(self.lcd_addr, value)
            self._toggle_enable(value)

    def _toggle_enable(self, bits: int):
        if self._bus is None:
            return
        time.sleep(E_DELAY_SEC)
        self._bus.write_byte(self.lcd_addr, bits | LCD_ENABLE)
        time.sleep(E_PULSE_SEC)
        self._bus.write_byte(self.lcd_addr, bits & ~LCD_ENABLE)
        time.sleep(E_DELAY_SEC)

    def beep(self, duration: float = 0.1, count: int = 1, pause: float = 0.05):
        if self.mock_mode or not RPI_GPIO_AVAILABLE:
            return

        high_val = GPIO.HIGH if BUZZER_ACTIVE_HIGH else GPIO.LOW
        low_val = GPIO.LOW if BUZZER_ACTIVE_HIGH else GPIO.HIGH

        for i in range(max(1, count)):
            GPIO.output(BUZZER_PIN, high_val)
            time.sleep(max(0.0, duration))
            GPIO.output(BUZZER_PIN, low_val)
            if i < count - 1 and pause > 0:
                time.sleep(pause)

    def success_sound(self):
        self.beep(duration=0.08, count=2, pause=0.05)

    def error_sound(self):
        self.beep(duration=0.35, count=1)

    def alarm_sound(self, cycles: int = 6):
        logger.warning("Buzzer ALARM triggered (%d cycles)!", cycles)
        self.beep(duration=0.12, count=cycles, pause=0.06)

    @staticmethod
    def _to_lcd_ascii(text: str) -> str:
        """Convert Vietnamese/Unicode strings to printable ASCII for HD44780 LCD."""
        replaced = (text or "").replace("đ", "d").replace("Đ", "D")
        normalized = unicodedata.normalize("NFKD", replaced)
        return "".join(ch if 32 <= ord(ch) <= 126 else "" for ch in normalized)

    def display_message(self, line1: str, line2: str = ""):
        l1 = (self._to_lcd_ascii(line1)[:LCD_COLS]).ljust(LCD_COLS)
        l2 = (self._to_lcd_ascii(line2)[:LCD_COLS]).ljust(LCD_COLS)
        self.last_displayed = (l1, l2)

        logger.info("[LCD Display] | %s | %s |", l1.strip(), l2.strip())

        if self._bus is None:
            return

        try:
            self._write_byte(LCD_LINE_1, LCD_CMD)
            for ch in l1:
                self._write_byte(ord(ch), LCD_CHR)

            if LCD_ROWS >= 2:
                self._write_byte(LCD_LINE_2, LCD_CMD)
                for ch in l2:
                    self._write_byte(ord(ch), LCD_CHR)
        except Exception as exc:
            logger.error("Failed writing to LCD over I2C: %s", exc)

    def set_backlight(self, enabled: bool = True):
        self.backlight_mask = LCD_BACKLIGHT if enabled else 0x00
        if self._bus is not None:
            try:
                self._bus.write_byte(self.lcd_addr, self.backlight_mask)
            except Exception as exc:
                logger.error("Failed setting LCD backlight: %s", exc)

    def clear(self):
        self.last_displayed = (" " * LCD_COLS, " " * LCD_COLS)
        logger.info("[LCD Display] | <CLEARED> |")
        if self._bus is not None:
            try:
                self._write_byte(0x01, LCD_CMD)
                time.sleep(0.002)
            except Exception as exc:
                logger.error("Failed clearing LCD over I2C: %s", exc)

    def cleanup(self):
        if not self.mock_mode and RPI_GPIO_AVAILABLE:
            GPIO.output(BUZZER_PIN, GPIO.LOW if BUZZER_ACTIVE_HIGH else GPIO.HIGH)
        self.clear()
        if self._bus is not None:
            close_fn = getattr(self._bus, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass
            self._bus = None
