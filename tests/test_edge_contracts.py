"""Edge modules produce/consume the shared contracts (all hardware in mock mode)."""
from unittest.mock import MagicMock, patch

import numpy as np

from contracts.schemas import (
    DepositConfirmationResponse,
    OccupancyResult,
    OrderStatus,
    OtpVerificationResponse,
    PackageVerificationResponse,
    ScanResult,
    SystemState,
)
from edge.core.api_client import EdgeApiClient
from edge.core.fsm import LockerStateMachine
from edge.core.keypad import KEYPAD_MATRIX, KeypadReader
from edge.cv import gui, ocr_utils
from edge.cv.ocr_utils import extract_tracking_number, extract_weight_grams
from edge.cv.scanner import PackageScanner
from edge.hardware.indicators import IndicatorController
from edge.hardware.servo_lock import ServoLockController
from edge.hardware.ultrasonic_sensor import UltrasonicSensor, get_ultrasonic_sensor, is_locker_occupied


def test_tracking_regex_parsers():
    assert extract_tracking_number("SPX038472918VN") == "SPX038472918VN"
    assert extract_tracking_number("Text before SPXVN09812456 text after") == "SPXVN09812456"
    assert extract_tracking_number("Don hang GHN78921820") == "GHN78921820"
    assert extract_tracking_number("") is None
    assert extract_tracking_number("random plain text without codes") is None


def test_weight_regex_parsers():
    assert extract_weight_grams("Khoi luong: 450g") == 450.0
    assert extract_weight_grams("Weight: 1.2 kg") == 1200.0
    assert extract_weight_grams("Trọng lượng: 0.75kg") == 750.0
    assert extract_weight_grams("No weight specified") is None


def test_package_scanner_mock_contract():
    res = PackageScanner(mock_mode=True).scan_package_label(timeout=1.0)
    assert isinstance(res, ScanResult)
    assert res.tracking_number
    assert res.success is True


def test_scan_result_success_property():
    assert ScanResult(tracking_number="SPX123").success is True
    assert ScanResult(error_code="TIMEOUT").success is False


def test_ultrasonic_controller_mock_contract():
    sensor = UltrasonicSensor(mock_mode=True, baseline_empty_cm=35.0, occupied_margin_cm=5.0)
    sensor.set_mock_distance(18.0, locker_id=1)
    occ = sensor.is_locker_occupied(locker_id=1)
    assert isinstance(occ, OccupancyResult)
    assert occ.occupied is True
    assert occ.distance_cm == 18.0


def test_module_level_occupancy_function():
    get_ultrasonic_sensor().set_mock_distance(16.0, locker_id=2)
    assert is_locker_occupied(locker_id=2).occupied is True


def test_servo_lock_mock_contract():
    lock = ServoLockController(mock_mode=True)
    assert lock.unlock_door(1) is True
    assert lock.lock_door(1) is True
    assert lock.unlock_door(999) is False
    assert lock.wait_for_door_closed(locker_id=1, timeout_seconds=0.05) is True


def test_indicator_controller_lcd_i2c_and_buzzer():
    written = []

    class DummyI2CBus:
        def write_byte(self, addr, val):
            written.append((addr, val))

    indicators = IndicatorController(mock_mode=True, i2c_bus=DummyI2CBus(), lcd_addr=0x27)
    assert written, "HD44780 4-bit init sequence expected"

    written.clear()
    indicators.display_message("Locker 1 Open", "Insert Parcel")
    assert indicators.last_displayed[0].startswith("Locker 1 Open")
    assert indicators.last_displayed[1].startswith("Insert Parcel")
    assert len(written) > 60

    indicators.success_sound()
    indicators.error_sound()
    indicators.alarm_sound(cycles=2)
    indicators.clear()
    assert indicators.last_displayed[0].strip() == ""


def test_keypad_rate_limiter_and_lockout():
    keypad = KeypadReader(mock_mode=True)
    assert keypad.is_locked_out() is False
    for _ in range(3):
        keypad.record_failed_attempt()
    assert keypad.is_locked_out() is True
    assert keypad.get_remaining_lockout_seconds() > 0
    keypad.reset_attempts()
    assert keypad.is_locked_out() is False


def test_custom_keypad_matrix_layout():
    flat = [k for row in KEYPAD_MATRIX for k in row]
    assert flat[:9] == list("123456789")
    assert flat[9] == ""  # S10 unused
    assert {"0", "*", "#"} <= set(flat)


def test_fsm_initial_state():
    fsm = LockerStateMachine()
    assert fsm.state == SystemState.IDLE
    fsm.reset_to_idle()
    assert fsm.state == SystemState.IDLE


def test_package_verification_is_allowed():
    assert PackageVerificationResponse(action="UNLOCK_DOOR", locker_number=2).is_allowed is True
    assert PackageVerificationResponse(action="UNLOCK_DOOR").is_allowed is False
    assert PackageVerificationResponse(action="REJECT", locker_number=2).is_allowed is False


def test_edge_api_client_and_fsm_full_workflow():
    from contracts.schemas import PickupConfirmationResponse

    mock_api = MagicMock(spec=EdgeApiClient)
    mock_api.fetch_lockers.return_value = []
    mock_api.request_door_unlock.return_value = PackageVerificationResponse(
        action="UNLOCK_DOOR", locker_number=1, order_id=42
    )
    mock_api.confirm_deposit.return_value = DepositConfirmationResponse(
        success=True, status=OrderStatus.STORED, otp_generated="654321"
    )
    mock_api.verify_otp.return_value = OtpVerificationResponse(
        valid=True, locker_number=1, order_id=42, message="Authorized"
    )
    mock_api.confirm_pickup.return_value = PickupConfirmationResponse(
        success=True, status=OrderStatus.COLLECTED, parcel_taken=True, distance_cm=35.0
    )

    fsm = LockerStateMachine(api_client=mock_api)
    fsm.ultrasonic.set_mock_distance(18.0, locker_id=1)

    with patch("time.sleep", return_value=None):
        assert fsm.handle_courier_deposit() is True
        assert fsm.state == SystemState.IDLE
        mock_api.request_door_unlock.assert_called_once()
        mock_api.confirm_deposit.assert_called_once()

        # Simulate user removing the parcel before pressing C
        fsm.ultrasonic.set_mock_distance(35.0, locker_id=1)
        assert fsm.handle_recipient_pickup(otp_input="654321") is True
        assert fsm.state == SystemState.IDLE
        mock_api.verify_otp.assert_called_once_with("654321")
        mock_api.confirm_pickup.assert_called_once()


def test_fsm_rejects_deposit_when_locker_empty():
    mock_api = MagicMock(spec=EdgeApiClient)
    mock_api.request_door_unlock.return_value = PackageVerificationResponse(
        action="UNLOCK_DOOR", locker_number=3, order_id=7
    )
    fsm = LockerStateMachine(api_client=mock_api)
    fsm.ultrasonic.set_mock_distance(35.0, locker_id=3)

    with patch("time.sleep", return_value=None):
        assert fsm.handle_courier_deposit() is False
    mock_api.confirm_deposit.assert_not_called()
    assert fsm.state == SystemState.IDLE


def test_api_client_validates_otp_locally():
    result = EdgeApiClient().verify_otp("12ab")
    assert result.valid is False
    assert "6 digits" in result.message


def test_request_door_unlock_without_tracking_number():
    result = EdgeApiClient().request_door_unlock(ScanResult())
    assert result.is_allowed is False
    assert result.reason == "NO_TRACKING_NUMBER"


def test_ocr_isolated_resilience_and_off_mode():
    dummy_img = np.zeros((32, 32, 3), dtype=np.uint8)
    with patch.dict("os.environ", {"OCR_ENGINE": "off"}):
        assert ocr_utils.run_ocr_lines(dummy_img) == []

    ocr_utils._PADDLE_CRASHED = False
    crashed = MagicMock(returncode=-11, stdout="", stderr="Segmentation fault")
    with patch("subprocess.run", return_value=crashed):
        assert ocr_utils._run_paddle_lines_isolated(dummy_img) == []
        assert ocr_utils._PADDLE_CRASHED is True
    ocr_utils._PADDLE_CRASHED = False


def test_camera_preview_flag_and_headless_fallback():
    with patch.dict("os.environ", {"CAMERA_PREVIEW": "true"}):
        assert PackageScanner(mock_mode=True).show_preview is True
    with patch.dict("os.environ", {"CAMERA_PREVIEW": "false"}):
        assert PackageScanner(mock_mode=True).show_preview is False
        assert gui.preview_requested() is False

    with patch.object(gui.cv2, "currentUIFramework", return_value="", create=True):
        assert gui.can_show_gui() is False


def test_api_client_reuses_http_session_and_distinguishes_timeout():
    import requests

    client = EdgeApiClient(base_url="http://localhost:8000")
    assert hasattr(client, "session") and isinstance(client.session, requests.Session)

    with patch.object(client.session, "post", side_effect=requests.Timeout("timed out")):
        res = client.verify_otp("123456")
    assert res.valid is False
    assert res.message == "SERVER_TIMEOUT"


def test_fsm_pickup_verifies_parcel_removed_via_ultrasonic():
    from contracts.schemas import PickupConfirmationResponse

    mock_api = MagicMock(spec=EdgeApiClient)
    mock_api.fetch_lockers.return_value = []
    mock_api.verify_otp.return_value = OtpVerificationResponse(
        valid=True, locker_number=1, order_id=42, message="Authorized"
    )
    mock_api.confirm_pickup.return_value = PickupConfirmationResponse(
        success=True, status=OrderStatus.COLLECTED, parcel_taken=True, distance_cm=35.0
    )

    fsm = LockerStateMachine(api_client=mock_api)
    fsm.ultrasonic.set_baseline(1, 35.0)
    fsm.ultrasonic.set_mock_distance(35.0, locker_id=1)  # Locker is now empty -> parcel taken!

    with patch("time.sleep", return_value=None):
        assert fsm.handle_recipient_pickup(otp_input="654321") is True

    mock_api.confirm_pickup.assert_called_once_with(
        order_id=42, locker_number=1, parcel_taken=True, distance_cm=35.0, empty_distance_cm=35.0
    )


def test_fsm_pickup_detects_parcel_still_inside_and_keeps_stored():
    from contracts.schemas import PickupConfirmationResponse

    mock_api = MagicMock(spec=EdgeApiClient)
    mock_api.fetch_lockers.return_value = []
    mock_api.verify_otp.return_value = OtpVerificationResponse(
        valid=True, locker_number=1, order_id=42, message="Authorized"
    )
    mock_api.confirm_pickup.return_value = PickupConfirmationResponse(
        success=False, status=OrderStatus.STORED, parcel_taken=False, distance_cm=15.0
    )

    fsm = LockerStateMachine(api_client=mock_api)
    fsm.ultrasonic.set_baseline(1, 35.0)
    fsm.ultrasonic.set_mock_distance(15.0, locker_id=1)  # Parcel still inside!

    with patch("time.sleep", return_value=None):
        assert fsm.handle_recipient_pickup(otp_input="654321") is False

    mock_api.confirm_pickup.assert_called_once_with(
        order_id=42, locker_number=1, parcel_taken=False, distance_cm=15.0, empty_distance_cm=35.0
    )
    # Must NOT overwrite the empty baseline with the parcel's 15.0 cm distance!
    assert fsm.ultrasonic.baselines_cm[1] == 35.0


def test_keypad_pin_input_returns_none_on_partial_timeout():
    """Partial PIN digits followed by timeout must return None so FSM shows Timeout instead of Invalid OTP."""
    keypad = KeypadReader(mock_mode=True)
    keypad.mock_mode = False
    keys = iter(["1", "2"])

    with patch.object(keypad, "scan_single_key", side_effect=lambda: next(keys, None)):
        pin = keypad.get_pin_input(timeout=0.08, max_digits=6)
    assert pin is None


def test_fsm_displays_timeout_on_lcd_for_all_flows():
    from contracts.schemas import PickupConfirmationResponse

    displayed = []
    indicators = IndicatorController(mock_mode=True)
    orig_display = indicators.display_message

    def record_display(l1, l2=""):
        displayed.append((l1, l2))
        orig_display(l1, l2)

    indicators.display_message = record_display

    # 1. Scan timeout
    mock_api = MagicMock(spec=EdgeApiClient)
    mock_scanner = MagicMock(spec=PackageScanner)
    mock_scanner.scan_package_label.return_value = ScanResult(error_code="TIMEOUT")
    fsm = LockerStateMachine(scanner=mock_scanner, indicators=indicators, api_client=mock_api)
    with patch("time.sleep", return_value=None):
        assert fsm.handle_courier_deposit() is False
    assert any("Scan Timeout" in l1 for l1, _ in displayed)

    # 2. Deposit close-door timeout
    displayed.clear()
    mock_scanner.scan_package_label.return_value = ScanResult(tracking_number="SPX123")
    mock_api.fetch_lockers.return_value = []
    mock_api.request_door_unlock.return_value = PackageVerificationResponse(
        action="UNLOCK_DOOR", locker_number=1, order_id=10
    )
    with patch.object(fsm.lock, "wait_for_door_closed", return_value=False), patch("time.sleep", return_value=None):
        assert fsm.handle_courier_deposit() is False
    assert any("Deposit Timeout" in l1 for l1, _ in displayed)

    # 3. OTP input timeout
    displayed.clear()
    with patch.object(fsm.keypad, "get_pin_input", return_value=None), patch("time.sleep", return_value=None):
        assert fsm.handle_recipient_pickup() is False
    assert any("OTP Timeout" in l1 for l1, _ in displayed)

    # 4. Pickup close-key timeout
    displayed.clear()
    mock_api.verify_otp.return_value = OtpVerificationResponse(valid=True, locker_number=1, order_id=10)
    mock_api.confirm_pickup.return_value = PickupConfirmationResponse(
        success=True, status=OrderStatus.COLLECTED, parcel_taken=True, distance_cm=35.0
    )
    fsm.ultrasonic.set_baseline(1, 35.0)
    fsm.ultrasonic.set_mock_distance(35.0, locker_id=1)
    with patch.object(fsm.keypad, "wait_for_close_key", return_value=False), patch("time.sleep", return_value=None):
        assert fsm.handle_recipient_pickup(otp_input="123456") is True
    assert any("Pickup Timeout!" in l1 for l1, _ in displayed)

    # 5. Face ID timeout (must NOT increment failed_attempts)
    displayed.clear()
    fsm.keypad.reset_attempts()
    with patch("edge.core.face_pickup.verify_pickup", side_effect=TimeoutError("No stable face")), patch(
        "time.sleep", return_value=None
    ):
        assert fsm.handle_face_pickup() is False
    assert any("Face ID Timeout" in l1 for l1, _ in displayed)
    assert fsm.keypad.failed_attempts == 0

    # 6. Server timeout on OTP (must NOT increment failed_attempts)
    displayed.clear()
    fsm.keypad.reset_attempts()
    mock_api.verify_otp.return_value = OtpVerificationResponse(valid=False, message="SERVER_TIMEOUT")
    with patch("time.sleep", return_value=None):
        assert fsm.handle_recipient_pickup(otp_input="123456") is False
    assert any("Server Timeout" in l1 for l1, _ in displayed)
    assert fsm.keypad.failed_attempts == 0
