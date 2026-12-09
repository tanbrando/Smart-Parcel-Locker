"""HC-SR04 occupancy sensor: median-filtered distance, per-locker baseline, debounced decision."""
import logging
import math
import statistics
import time
from typing import Dict, List, Optional

from contracts.schemas import OccupancyResult
from edge.config import (
    BASELINE_EMPTY_CM,
    ENABLE_ULTRASONIC,
    MOCK_HARDWARE,
    OCCUPIED_MARGIN_CM,
    ULTRASONIC_DEBOUNCE_COUNT,
    ULTRASONIC_ECHO_PINS,
    ULTRASONIC_SAMPLE_COUNT,
    ULTRASONIC_TIMEOUT_SEC,
    ULTRASONIC_TRIG_PIN,
)
from edge.hardware.gpio import GPIO, RPI_AVAILABLE

logger = logging.getLogger("edge.hardware.ultrasonic")

SOUND_CM_PER_SEC_HALF = 17150.0  # 34300 cm/s round trip / 2
VALID_RANGE_CM = (2.0, 400.0)
DISABLED_SENSOR_DISTANCE_CM = 14.0  # reported when ENABLE_ULTRASONIC=false so flows still "see" a parcel


class UltrasonicSensor:
    def __init__(
        self,
        mock_mode: bool = MOCK_HARDWARE,
        baseline_empty_cm: float = BASELINE_EMPTY_CM,
        occupied_margin_cm: float = OCCUPIED_MARGIN_CM,
        enabled: bool = ENABLE_ULTRASONIC,
    ):
        self.enabled = enabled
        self.mock_mode = mock_mode or not RPI_AVAILABLE or not enabled
        self.baseline_empty_cm = baseline_empty_cm
        self.occupied_margin_cm = occupied_margin_cm
        self.trig_pin = ULTRASONIC_TRIG_PIN
        self.echo_pins: Dict[int, int] = dict(ULTRASONIC_ECHO_PINS)
        self.baselines_cm: Dict[int, float] = {lid: baseline_empty_cm for lid in self.echo_pins}

        mock_default = DISABLED_SENSOR_DISTANCE_CM if not enabled else baseline_empty_cm
        self._mock_distance_cm: Dict[int, Optional[float]] = {lid: mock_default for lid in self.echo_pins}
        self._mock_error: Optional[str] = None

        if not self.mock_mode:
            self._setup_hardware()
        elif not enabled:
            logger.info("Ultrasonic disabled: simulating a parcel at %.1f cm.", DISABLED_SENSOR_DISTANCE_CM)
        else:
            logger.info("UltrasonicSensor in MOCK mode.")

    def _setup_hardware(self) -> None:
        GPIO.setup(self.trig_pin, GPIO.OUT)
        GPIO.output(self.trig_pin, False)
        for pin in self.echo_pins.values():
            GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
        logger.info("Ultrasonic TRIG=%d, ECHO=%s", self.trig_pin, self.echo_pins)
        time.sleep(0.05)

    def set_mock_distance(self, distance_cm: Optional[float], locker_id: int = 1, error: Optional[str] = None):
        self._mock_distance_cm[locker_id] = distance_cm
        self._mock_error = error

    def _wait_echo(self, pin: int, level: int, deadline: float) -> Optional[float]:
        """Busy-wait until ECHO leaves `level`; returns the timestamp or None on timeout."""
        now = time.perf_counter()
        while GPIO.input(pin) == level:
            now = time.perf_counter()
            if now > deadline:
                return None
        return now

    def _read_raw_cm(self, locker_id: int) -> Optional[float]:
        if self.mock_mode:
            return None if self._mock_error else self._mock_distance_cm.get(locker_id, self.baseline_empty_cm)

        echo = self.echo_pins.get(locker_id)
        if echo is None:
            logger.error("No ECHO pin for locker %d", locker_id)
            return None

        # Ensure ECHO line is LOW before triggering (avoid reading a stale/floating pulse)
        if GPIO.input(echo) == 1:
            if self._wait_echo(echo, 1, time.perf_counter() + ULTRASONIC_TIMEOUT_SEC) is None:
                logger.warning("Ultrasonic ECHO stuck HIGH on locker %d", locker_id)
                return None

        GPIO.output(self.trig_pin, True)
        time.sleep(0.00001)
        GPIO.output(self.trig_pin, False)

        start = self._wait_echo(echo, 0, time.perf_counter() + ULTRASONIC_TIMEOUT_SEC)
        end = self._wait_echo(echo, 1, start + ULTRASONIC_TIMEOUT_SEC) if start is not None else None
        if start is None or end is None:
            logger.warning("Ultrasonic echo timeout on locker %d", locker_id)
            return None

        distance = (end - start) * SOUND_CM_PER_SEC_HALF
        low, high = VALID_RANGE_CM
        return round(distance, 2) if low <= distance <= high else None

    def measure_distance_cm(
        self, locker_id: int = 1, samples: int = ULTRASONIC_SAMPLE_COUNT, sample_delay_sec: float = 0.06
    ) -> Optional[float]:
        """Median of `samples` readings, or None if every reading failed."""
        readings: List[float] = []
        for _ in range(max(1, samples)):
            value = self._read_raw_cm(locker_id)
            if value is not None:
                readings.append(value)
            if sample_delay_sec > 0 and not self.mock_mode:
                time.sleep(sample_delay_sec)
        if not readings:
            logger.warning("No valid ultrasonic readings for locker %d", locker_id)
            return None
        return round(statistics.median(readings), 2)

    def set_baseline(self, locker_id: int, baseline_cm: float) -> bool:
        """Update the empty reference distance (cm) for a locker if within valid sensor range."""
        low, high = VALID_RANGE_CM
        if not math.isfinite(baseline_cm) or not (low <= baseline_cm <= high):
            logger.warning("Ignoring out-of-range baseline %r cm for locker %d", baseline_cm, locker_id)
            return False
        self.baselines_cm[locker_id] = round(float(baseline_cm), 2)
        return True

    def calibrate_empty_baseline(self, locker_id: int = 1, samples: int = 20) -> float:
        distance = self.measure_distance_cm(locker_id, samples=samples, sample_delay_sec=0.03)
        if distance:
            self.baselines_cm[locker_id] = distance
            self.baseline_empty_cm = distance
            logger.info("Calibrated baseline for locker %d: %.2f cm", locker_id, distance)
            return distance
        fallback = self.baselines_cm.get(locker_id, self.baseline_empty_cm)
        logger.warning("Calibration failed for locker %d, keeping %.2f cm", locker_id, fallback)
        return fallback

    def capture_reference_baseline(self, locker_id: int = 1, samples: int = 5, force_measure: bool = False) -> float:
        """Measure just before opening the door so a stacked parcel is detected by difference.
        Does NOT overwrite the persistent empty locker baseline in `self.baselines_cm`."""
        fallback = self.baselines_cm.get(locker_id, self.baseline_empty_cm)
        if self.mock_mode and not force_measure:
            return fallback
        distance = self.measure_distance_cm(locker_id, samples=samples)
        if distance:
            return distance
        return fallback

    def is_locker_occupied(
        self,
        locker_id: int = 1,
        debounce_count: int = ULTRASONIC_DEBOUNCE_COUNT,
        reference_cm: Optional[float] = None,
    ) -> OccupancyResult:
        """Occupied when (reference - distance) >= margin on the majority of debounce rounds."""
        baseline = reference_cm if reference_cm is not None else self.baselines_cm.get(locker_id, self.baseline_empty_cm)
        votes: List[bool] = []
        last_distance: Optional[float] = None

        for _ in range(max(1, debounce_count)):
            distance = self.measure_distance_cm(locker_id)
            if distance is None:
                return OccupancyResult(
                    occupied=False, baseline_cm=baseline, confidence=0.0, error="SENSOR_TIMEOUT"
                )
            last_distance = distance
            votes.append(baseline - distance >= self.occupied_margin_cm)
            time.sleep(0.01)

        occupied_votes = sum(votes)
        occupied = occupied_votes > len(votes) / 2
        agreeing = occupied_votes if occupied else len(votes) - occupied_votes
        confidence = round(agreeing / len(votes), 2)
        logger.info(
            "Locker %d occupied=%s dist=%.2f baseline=%.2f conf=%.2f",
            locker_id, occupied, last_distance, baseline, confidence,
        )
        return OccupancyResult(
            occupied=occupied, distance_cm=last_distance, baseline_cm=baseline, confidence=confidence
        )


_default_sensor: Optional[UltrasonicSensor] = None


def get_ultrasonic_sensor() -> UltrasonicSensor:
    global _default_sensor
    if _default_sensor is None:
        _default_sensor = UltrasonicSensor()
    return _default_sensor


def measure_distance_cm(locker_id: int = 1, samples: int = ULTRASONIC_SAMPLE_COUNT) -> Optional[float]:
    return get_ultrasonic_sensor().measure_distance_cm(locker_id, samples=samples)


def calibrate_empty_baseline(locker_id: int = 1, samples: int = 20) -> float:
    return get_ultrasonic_sensor().calibrate_empty_baseline(locker_id, samples=samples)


def is_locker_occupied(locker_id: int = 1) -> OccupancyResult:
    return get_ultrasonic_sensor().is_locker_occupied(locker_id)
