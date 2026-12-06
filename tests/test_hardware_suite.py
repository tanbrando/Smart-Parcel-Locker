"""Unit tests for scripts/test_hardware.py (keypad-driven servo, HC-SR04, door toggle, camera preview, LCD)."""
from unittest.mock import MagicMock, patch

import numpy as np

from contracts.schemas import LockState
from edge.core.keypad import KeypadReader
from edge.hardware.indicators import IndicatorController
from edge.hardware.servo_lock import ServoLockController
from edge.hardware.ultrasonic_sensor import UltrasonicSensor


def _make_suite(preview=True):
    from scripts.test_hardware import HardwareTestSuite

    lock = ServoLockController(mock_mode=True, active_lockers=[1, 2, 3, 4])
    sensor = UltrasonicSensor(mock_mode=True, baseline_empty_cm=30.0, occupied_margin_cm=2.0)
    keypad = KeypadReader(mock_mode=True)
    indicators = IndicatorController(mock_mode=True)
    displayed = []
    orig_display = indicators.display_message

    def record(line1, line2=""):
        displayed.append((line1, line2))
        orig_display(line1, line2)

    indicators.display_message = record
    suite = HardwareTestSuite(
        lock=lock,
        sensor=sensor,
        keypad=keypad,
        indicators=indicators,
        locker_ids=[1, 2, 3, 4],
        preview=preview,
        mock_mode=True,
    )
    return suite, displayed


def test_key_1_to_4_toggles_individual_door_and_updates_lcd():
    suite, displayed = _make_suite()
    assert suite.lock.get_lock_state(2) == LockState.LOCKED

    suite.handle_key("2")
    assert suite.lock.get_lock_state(2) == LockState.UNLOCKED
    assert any("Locker 2: OPEN" in l1 for l1, _ in displayed)

    displayed.clear()
    suite.handle_key("2")
    assert suite.lock.get_lock_state(2) == LockState.LOCKED
    assert any("Locker 2: LOCK" in l1 for l1, _ in displayed)


def test_key_star_runs_sequential_servo_test_across_lockers():
    suite, displayed = _make_suite()
    with patch("time.sleep", return_value=None):
        suite.handle_key("*")

    for lid in (1, 2, 3, 4):
        assert any(f"Test Servo #{lid}" in l1 for l1, _ in displayed)
        assert suite.lock.get_lock_state(lid) == LockState.LOCKED


def test_key_hash_runs_sequential_ultrasonic_test_and_displays_lcd():
    suite, displayed = _make_suite()
    suite.sensor.set_mock_distance(14.5, locker_id=1)
    suite.sensor.set_mock_distance(29.8, locker_id=2)
    suite.sensor.set_mock_distance(10.0, locker_id=3)
    suite.sensor.set_mock_distance(None, locker_id=4, error=None)

    with patch("time.sleep", return_value=None):
        suite.handle_key("#")

    assert any("HC-SR04 #1" in l1 and "OCCUPIED" in l2 for l1, l2 in displayed)
    assert any("HC-SR04 #2" in l1 and "EMPTY" in l2 for l1, l2 in displayed)
    assert any("HC-SR04 #3" in l1 and "OCCUPIED" in l2 for l1, l2 in displayed)
    assert any("HC-SR04 #4" in l1 and "TIMEOUT" in l2 for l1, l2 in displayed)


def test_key_c_toggles_all_doors_open_and_close():
    suite, displayed = _make_suite()
    # Initially all locked -> C opens all
    suite.handle_key("C")
    assert all(suite.lock.get_lock_state(lid) == LockState.UNLOCKED for lid in (1, 2, 3, 4))
    assert any("All Doors OPEN" in l1 for l1, _ in displayed)

    # Now some/all unlocked -> C locks all
    displayed.clear()
    suite.handle_key("C")
    assert all(suite.lock.get_lock_state(lid) == LockState.LOCKED for lid in (1, 2, 3, 4))
    assert any("All Doors LOCK" in l1 for l1, _ in displayed)


def test_key_d_camera_test_handles_preview_and_headless_gracefully():
    suite, displayed = _make_suite(preview=True)
    dummy_frame = np.zeros((240, 320, 3), dtype=np.uint8)
    fake_cap = MagicMock()
    fake_cap.read.return_value = (True, dummy_frame)

    with patch.object(suite, "_open_camera", return_value=(fake_cap, lambda: None)), patch(
        "scripts.test_hardware.can_show_gui", return_value=False
    ), patch("time.sleep", return_value=None):
        res = suite.handle_key("D")

    assert res == "camera_ok"
    assert any("Camera Test" in l1 for l1, _ in displayed)
    assert any("Camera OK" in l1 for l1, _ in displayed)


def test_key_0_tests_lcd_and_buzzer():
    suite, displayed = _make_suite()
    with patch("time.sleep", return_value=None):
        suite.handle_key("0")
    assert any("LCD & Buzzer OK" in l1 for l1, _ in displayed)
