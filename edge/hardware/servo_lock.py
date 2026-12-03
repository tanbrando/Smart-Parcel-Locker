"""Servo door latches (PWM 50 Hz) and reed-switch door sensors."""
import logging
import time
from typing import Any, Dict, List, Optional

from contracts.schemas import LockDecision, LockState
from edge.config import (
    ACTIVE_LOCKER_IDS,
    DOOR_SWITCH_CLOSED_ACTIVE_LOW,
    DOOR_SWITCH_PINS,
    ENABLE_DOOR_SWITCH,
    LOCKER_SERVO_PINS,
    MOCK_HARDWARE,
    SERVO_LOCKED_ANGLE,
    SERVO_PWM_FREQUENCY,
    SERVO_STEP_DEG,
    SERVO_STEP_DELAY_SEC,
    SERVO_UNLOCKED_ANGLE,
)
from edge.hardware.gpio import GPIO, RPI_AVAILABLE
from edge.hardware.ultrasonic_sensor import UltrasonicSensor, get_ultrasonic_sensor

logger = logging.getLogger("edge.hardware.servo_lock")

CLOSE_KEY = "C"


def angle_to_duty_cycle(angle: float) -> float:
    """0..180 deg -> 2.5..12.5 % duty at 50 Hz."""
    return 2.5 + max(0.0, min(180.0, float(angle))) / 180.0 * 10.0


class ServoLockController:
    def __init__(self, mock_mode: bool = MOCK_HARDWARE, active_lockers: Optional[List[int]] = None):
        self.mock_mode = mock_mode or not RPI_AVAILABLE
        self.servo_pins: Dict[int, int] = dict(LOCKER_SERVO_PINS)
        self.door_switch_pins: Dict[int, int] = dict(DOOR_SWITCH_PINS)
        self.active_lockers: List[int] = list(active_lockers if active_lockers is not None else ACTIVE_LOCKER_IDS)
        self.lock_states: Dict[int, LockState] = {lid: LockState.LOCKED for lid in self.servo_pins}
        self.current_angles: Dict[int, float] = {lid: SERVO_LOCKED_ANGLE for lid in self.servo_pins}
        self._mock_door_closed: Dict[int, bool] = {lid: True for lid in self.servo_pins}
        self.pwm_instances: Dict[int, Any] = {}

        if self.mock_mode:
            logger.info("ServoLockController in MOCK mode (all locked).")
        else:
            self._setup_hardware()

    def _setup_hardware(self) -> None:
        for lid in self.active_lockers:
            pin = self.servo_pins.get(lid)
            if pin is None:
                continue
            GPIO.setup(pin, GPIO.OUT)
            pwm = GPIO.PWM(pin, SERVO_PWM_FREQUENCY)
            pwm.start(angle_to_duty_cycle(SERVO_LOCKED_ANGLE))
            time.sleep(0.3)
            pwm.ChangeDutyCycle(0)  # detach to avoid jitter/heat
            self.pwm_instances[lid] = pwm
            if ENABLE_DOOR_SWITCH and lid in self.door_switch_pins:
                GPIO.setup(self.door_switch_pins[lid], GPIO.IN, pull_up_down=GPIO.PUD_UP)
        logger.info("Servos ready on lockers %s (door switch: %s)", self.active_lockers, ENABLE_DOOR_SWITCH)

    # ------------------------------------------------------------ door sensor

    def set_mock_door_closed(self, closed: bool, locker_id: int = 1) -> None:
        self._mock_door_closed[locker_id] = closed

    def is_door_closed(self, locker_id: int = 1) -> bool:
        if self.mock_mode:
            return self._mock_door_closed.get(locker_id, True)
        pin = self.door_switch_pins.get(locker_id)
        if not ENABLE_DOOR_SWITCH or pin is None:
            return True
        level = GPIO.input(pin)
        return level == 0 if DOOR_SWITCH_CLOSED_ACTIVE_LOW else level == 1

    def wait_for_door_closed(
        self,
        locker_id: int = 1,
        timeout_seconds: float = 30.0,
        poll_interval: float = 0.08,
        keypad: Optional[Any] = None,
    ) -> bool:
        """Wait for the close key on the keypad or the reed switch. Without a switch, timeout counts as closed."""
        if self.mock_mode:
            return self.is_door_closed(locker_id)

        deadline = time.time() + max(0.1, timeout_seconds)
        while time.time() < deadline:
            if keypad is not None and keypad.scan_single_key() == CLOSE_KEY:
                return True
            if ENABLE_DOOR_SWITCH and self.is_door_closed(locker_id):
                return True
            time.sleep(poll_interval)
        return True if not ENABLE_DOOR_SWITCH else self.is_door_closed(locker_id)

    # ------------------------------------------------------------ servo

    def _rotate_servo(self, locker_id: int, angle: float, settle_time: float = 0.25) -> None:
        start = self.current_angles.get(locker_id, angle)
        target = max(0.0, min(180.0, float(angle)))
        self.current_angles[locker_id] = target

        pwm = self.pwm_instances.get(locker_id)
        if self.mock_mode or pwm is None:
            return

        step = max(0.5, abs(SERVO_STEP_DEG))
        if SERVO_STEP_DELAY_SEC > 0 and abs(target - start) > step:
            direction = 1.0 if target > start else -1.0
            current = start
            while (target - current) * direction > 0:
                current = min(current + step, target) if direction > 0 else max(current - step, target)
                pwm.ChangeDutyCycle(angle_to_duty_cycle(current))
                time.sleep(SERVO_STEP_DELAY_SEC)
        else:
            pwm.ChangeDutyCycle(angle_to_duty_cycle(target))
        time.sleep(settle_time)
        pwm.ChangeDutyCycle(0)

    def _set_state(self, locker_id: int, state: LockState) -> bool:
        if locker_id not in self.servo_pins:
            logger.error("Invalid locker_id %d (available: %s)", locker_id, list(self.servo_pins))
            return False
        angle = SERVO_UNLOCKED_ANGLE if state == LockState.UNLOCKED else SERVO_LOCKED_ANGLE
        logger.info("%s locker %d (servo -> %.0f deg)", state.value, locker_id, angle)
        self._rotate_servo(locker_id, angle)
        self.lock_states[locker_id] = state
        return True

    def unlock_door(self, locker_id: int = 1) -> bool:
        return self._set_state(locker_id, LockState.UNLOCKED)

    def lock_door(self, locker_id: int = 1) -> bool:
        return self._set_state(locker_id, LockState.LOCKED)

    def get_lock_state(self, locker_id: int = 1) -> LockState:
        return self.lock_states.get(locker_id, LockState.LOCKED)

    def lock_all_open_doors(self) -> List[int]:
        closed = [lid for lid in sorted(self.active_lockers) if self.get_lock_state(lid) == LockState.UNLOCKED]
        for lid in closed:
            self.lock_door(lid)
        return closed

    def lock_if_occupied(self, locker_id: int = 1, sensor: Optional[UltrasonicSensor] = None) -> LockDecision:
        """Lock only when the door is closed and a parcel is detected; otherwise stay unlocked."""
        if not self.is_door_closed(locker_id):
            return LockDecision.DOOR_OPEN
        occupancy = (sensor or get_ultrasonic_sensor()).is_locker_occupied(locker_id)
        if occupancy.occupied:
            self.lock_door(locker_id)
            return LockDecision.LOCKED
        self.unlock_door(locker_id)
        return LockDecision.EMPTY_NOT_LOCKED

    def cleanup(self) -> None:
        for pwm in self.pwm_instances.values():
            try:
                pwm.stop()
            except Exception as exc:
                logger.warning("Error stopping PWM: %s", exc)
        self.pwm_instances.clear()


_default_lock: Optional[ServoLockController] = None


def get_servo_lock() -> ServoLockController:
    global _default_lock
    if _default_lock is None:
        _default_lock = ServoLockController()
    return _default_lock


def unlock_door(locker_id: int = 1) -> bool:
    return get_servo_lock().unlock_door(locker_id)


def lock_door(locker_id: int = 1) -> bool:
    return get_servo_lock().lock_door(locker_id)


def is_door_closed(locker_id: int = 1) -> bool:
    return get_servo_lock().is_door_closed(locker_id)


def get_lock_state(locker_id: int = 1) -> LockState:
    return get_servo_lock().get_lock_state(locker_id)


def lock_if_occupied(locker_id: int = 1) -> LockDecision:
    return get_servo_lock().lock_if_occupied(locker_id)
