"""4x4 matrix keypad with brute-force lockout."""
import logging
import time
from typing import List, Optional

from edge.config import (
    KEYPAD_COL_PINS,
    KEYPAD_LOCKOUT_SECONDS,
    KEYPAD_MAX_ATTEMPTS,
    KEYPAD_ROW_PINS,
    MOCK_HARDWARE,
)
from edge.hardware.gpio import GPIO, RPI_AVAILABLE

logger = logging.getLogger("edge.core.keypad")

# S10 is broken on our board, so digits 1-9 sit on S1-S9 and S11/S14 both map to 0.
KEYPAD_MATRIX = [
    ["1", "2", "3", "4"],
    ["5", "6", "7", "8"],
    ["9", "", "0", "C"],
    ["*", "0", "#", "D"],
]
SUBMIT_KEY = "#"
BACKSPACE_KEY = "*"
MOCK_DEFAULT_PIN = "582194"


class KeypadReader:
    def __init__(self, mock_mode: bool = MOCK_HARDWARE):
        self.mock_mode = mock_mode or not RPI_AVAILABLE
        self.failed_attempts = 0
        self.lockout_until = 0.0
        if self.mock_mode:
            logger.info("KeypadReader in MOCK mode.")
        else:
            for row in KEYPAD_ROW_PINS:
                GPIO.setup(row, GPIO.OUT)
                GPIO.output(row, GPIO.LOW)
            for col in KEYPAD_COL_PINS:
                GPIO.setup(col, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)

    # ------------------------------------------------------------ lockout

    def is_locked_out(self) -> bool:
        now = time.monotonic()
        if self.lockout_until > now:
            return True
        if self.lockout_until > 0.0:
            # Lockout expired: reset attempts so the next single mistake doesn't immediately re-lock.
            self.failed_attempts = 0
            self.lockout_until = 0.0
        return False

    def get_remaining_lockout_seconds(self) -> int:
        return max(0, int(self.lockout_until - time.monotonic()))

    def record_failed_attempt(self) -> None:
        self.is_locked_out()  # clear expired lockout counter first
        self.failed_attempts += 1
        logger.warning("Keypad failed attempt %d/%d", self.failed_attempts, KEYPAD_MAX_ATTEMPTS)
        if self.failed_attempts >= KEYPAD_MAX_ATTEMPTS:
            self.lockout_until = time.monotonic() + KEYPAD_LOCKOUT_SECONDS
            logger.error("Keypad locked out for %d seconds", KEYPAD_LOCKOUT_SECONDS)

    def reset_attempts(self) -> None:
        self.failed_attempts = 0
        self.lockout_until = 0.0

    # ------------------------------------------------------------ scanning

    def scan_single_key(self) -> Optional[str]:
        """Return the pressed key once per physical press (debounced, waits for release)."""
        if self.mock_mode:
            return None
        for r_idx, r_pin in enumerate(KEYPAD_ROW_PINS):
            GPIO.output(r_pin, GPIO.HIGH)
            time.sleep(0.001)
            for c_idx, c_pin in enumerate(KEYPAD_COL_PINS):
                if GPIO.input(c_pin) == GPIO.HIGH:
                    time.sleep(0.05)
                    release_deadline = time.monotonic() + 1.0
                    while GPIO.input(c_pin) == GPIO.HIGH and time.monotonic() < release_deadline:
                        time.sleep(0.01)
                    time.sleep(0.03)
                    GPIO.output(r_pin, GPIO.LOW)
                    return KEYPAD_MATRIX[r_idx][c_idx] or None
            GPIO.output(r_pin, GPIO.LOW)
        return None

    def get_pin_input(
        self,
        timeout: float = 30.0,
        max_digits: int = 6,
        mock_input: Optional[str] = None,
        initial_digits: str = "",
        on_change=None,
    ) -> Optional[str]:
        """Read digits until '#' or `max_digits`; '*' deletes. None on timeout/lockout/empty."""
        if self.is_locked_out():
            return None
        if self.mock_mode:
            return mock_input or initial_digits or MOCK_DEFAULT_PIN

        buffer: List[str] = [ch for ch in initial_digits if ch.isdigit()][:max_digits]
        if on_change and buffer:
            on_change("".join(buffer))
        submitted = len(buffer) >= max_digits
        deadline = time.monotonic() + timeout
        while len(buffer) < max_digits and time.monotonic() < deadline and not self.is_locked_out():
            key = self.scan_single_key()
            if key == SUBMIT_KEY:
                submitted = True
                break
            if key == BACKSPACE_KEY and buffer:
                buffer.pop()
                if on_change:
                    on_change("".join(buffer))
            elif key and key.isdigit():
                buffer.append(key)
                if on_change:
                    on_change("".join(buffer))
                if len(buffer) >= max_digits:
                    submitted = True
                    break
            time.sleep(0.05)
        if not submitted:
            return None
        return "".join(buffer) or None

    def wait_for_close_key(self, timeout: float = 15.0, close_key: str = "C") -> bool:
        if self.mock_mode:
            return True
        deadline = time.monotonic() + max(0.1, timeout)
        while time.monotonic() < deadline:
            if self.scan_single_key() == close_key:
                return True
            time.sleep(0.06)
        return False
