"""HC-SR04 ultrasonic sensor and servo lock (mock mode): filtering, occupancy, lock decisions, pinout."""
from contracts.schemas import LockState, LockDecision, OccupancyResult
from edge.hardware.ultrasonic_sensor import UltrasonicSensor, measure_distance_cm, is_locker_occupied
from edge.hardware.servo_lock import ServoLockController, unlock_door, lock_door, is_door_closed, get_lock_state


def test_ultrasonic_mock_distance_and_filtering():
    sensor = UltrasonicSensor(mock_mode=True, baseline_empty_cm=35.0, occupied_margin_cm=5.0)
    sensor.set_mock_distance(18.5, locker_id=1)
    dist = sensor.measure_distance_cm(locker_id=1, samples=5)
    assert dist == 18.5

    # Test sensor timeout / error handling
    sensor.set_mock_distance(None, locker_id=1, error="SENSOR_TIMEOUT")
    res = sensor.is_locker_occupied(locker_id=1)
    assert res.occupied is False
    assert res.error == "SENSOR_TIMEOUT"
    assert res.confidence == 0.0


def test_ultrasonic_occupancy_decision():
    sensor = UltrasonicSensor(mock_mode=True, baseline_empty_cm=35.0, occupied_margin_cm=5.0)

    # 1. Parcel placed: 18.0cm < (35.0 - 5.0 = 30.0cm) -> Occupied = True
    sensor.set_mock_distance(18.0, locker_id=1)
    occ = sensor.is_locker_occupied(locker_id=1)
    assert isinstance(occ, OccupancyResult)
    assert occ.occupied is True
    assert occ.distance_cm == 18.0
    assert occ.confidence >= 0.9

    # 2. Empty locker: 35.0cm >= 30.0cm -> Occupied = False
    sensor.set_mock_distance(34.5, locker_id=1)
    empty_occ = sensor.is_locker_occupied(locker_id=1)
    assert empty_occ.occupied is False


def test_ultrasonic_baseline_calibration():
    sensor = UltrasonicSensor(mock_mode=True, baseline_empty_cm=30.0)
    sensor.set_mock_distance(38.2, locker_id=1)
    new_baseline = sensor.calibrate_empty_baseline(locker_id=1, samples=5)
    assert new_baseline == 38.2
    assert sensor.baseline_empty_cm == 38.2


def test_servo_lock_state_transitions():
    lock = ServoLockController(mock_mode=True)
    # Default state is LOCKED (0 deg) for security
    assert lock.get_lock_state(1) == LockState.LOCKED

    # Unlock door
    assert lock.unlock_door(1) is True
    assert lock.get_lock_state(1) == LockState.UNLOCKED

    # Lock door
    assert lock.lock_door(1) is True
    assert lock.get_lock_state(1) == LockState.LOCKED


def test_lock_if_occupied_logic():
    lock = ServoLockController(mock_mode=True)
    sensor = UltrasonicSensor(mock_mode=True, baseline_empty_cm=35.0, occupied_margin_cm=1.0)

    # --- Case 1: Door is physically OPEN ---
    lock.unlock_door(1)
    lock.set_mock_door_closed(False, locker_id=1)
    sensor.set_mock_distance(15.0, locker_id=1)  # Parcel is inside but door is open
    decision = lock.lock_if_occupied(locker_id=1, sensor=sensor)
    assert decision == LockDecision.DOOR_OPEN
    assert lock.get_lock_state(1) == LockState.UNLOCKED

    # --- Case 2: Door CLOSED + Parcel PRESENT (delta >= 1.0cm) -> LOCK ---
    lock.set_mock_door_closed(True, locker_id=1)
    sensor.set_mock_distance(33.8, locker_id=1)  # 1.2cm delta >= 1.0cm
    decision = lock.lock_if_occupied(locker_id=1, sensor=sensor)
    assert decision == LockDecision.LOCKED
    assert lock.get_lock_state(1) == LockState.LOCKED

    # --- Case 3: Door CLOSED + EMPTY (No Parcel) -> REMAIN UNLOCKED ---
    lock.set_mock_door_closed(True, locker_id=1)
    sensor.set_mock_distance(34.6, locker_id=1)  # 0.4cm delta < 1.0cm -> Empty
    decision = lock.lock_if_occupied(locker_id=1, sensor=sensor)
    assert decision == LockDecision.EMPTY_NOT_LOCKED
    assert lock.get_lock_state(1) == LockState.UNLOCKED


def test_auto_baseline_1cm_delta_and_close_all_open_doors():
    """Verifies dynamic pre-deposit baseline (1cm delta) and key-'C' lock_all_open_doors()."""
    sensor = UltrasonicSensor(mock_mode=True, baseline_empty_cm=35.0, occupied_margin_cm=1.0)
    # Locker 3 physical height is actually 24.0 cm (not hardcoded 35 cm)
    sensor.set_mock_distance(24.0, locker_id=3)
    ref_cm = sensor.capture_reference_baseline(locker_id=3, force_measure=True)
    assert ref_cm == 24.0

    # Place a thin 1.2 cm parcel -> distance becomes 22.8 cm -> detected!
    sensor.set_mock_distance(22.8, locker_id=3)
    occ = sensor.is_locker_occupied(locker_id=3, reference_cm=ref_cm)
    assert occ.occupied is True
    assert occ.distance_cm == 22.8
    assert occ.baseline_cm == 24.0

    # Test key 'C' manual close locks all currently open lockers
    lock = ServoLockController(mock_mode=True, active_lockers=[1, 2, 3, 4])
    lock.unlock_door(2)
    lock.unlock_door(4)
    closed = lock.lock_all_open_doors()
    assert closed == [2, 4]
    assert lock.get_lock_state(2) == LockState.LOCKED
    assert lock.get_lock_state(4) == LockState.LOCKED


def test_module_level_convenience_functions():
    assert unlock_door(1) is True
    assert get_lock_state(1) == LockState.UNLOCKED
    assert lock_door(1) is True
    assert get_lock_state(1) == LockState.LOCKED
    assert is_door_closed(1) is True

    # Test ultrasonic functions
    import edge.hardware.ultrasonic_sensor as us_mod
    sensor = us_mod.get_ultrasonic_sensor()
    sensor.set_mock_distance(20.0, locker_id=1)
    assert measure_distance_cm(1) == 20.0
    occ = is_locker_occupied(1)
    assert occ.occupied is True


def test_four_lockers_supported():
    lock = ServoLockController(mock_mode=True)
    sensor = UltrasonicSensor(mock_mode=True, baseline_empty_cm=35.0, occupied_margin_cm=5.0)
    assert sorted(lock.servo_pins.keys()) == [1, 2, 3, 4]
    assert sorted(lock.door_switch_pins.keys()) == [1, 2, 3, 4]
    assert isinstance(sensor.trig_pin, int)  # one shared TRIG pin
    assert sorted(sensor.echo_pins.keys()) == [1, 2, 3, 4]

    # Verify locker 4 works end-to-end
    assert lock.unlock_door(4) is True
    assert lock.get_lock_state(4) == LockState.UNLOCKED
    assert lock.lock_door(4) is True
    assert lock.get_lock_state(4) == LockState.LOCKED
    sensor.set_mock_distance(15.0, locker_id=4)
    assert sensor.is_locker_occupied(locker_id=4).occupied is True


def test_no_gpio_pin_conflicts():
    """Ensures Raspberry Pi 4B GPIO pinout has zero conflicts across all peripherals."""
    from edge.config import validate_gpio_pinout

    conflicts = validate_gpio_pinout()
    assert conflicts == [], f"GPIO pin conflicts detected: {conflicts}"


def test_fsm_sends_ultrasonic_distance_to_server():
    """Ensures FSM passes real HC-SR04 distance_cm and empty_distance_cm to confirm_deposit."""
    from unittest.mock import MagicMock, patch
    from contracts.schemas import DepositConfirmationResponse, OrderStatus, PackageVerificationResponse
    from edge.core.api_client import EdgeApiClient
    from edge.core.fsm import LockerStateMachine

    sensor = UltrasonicSensor(mock_mode=True, baseline_empty_cm=35.0, occupied_margin_cm=5.0)
    sensor.set_mock_distance(13.5, locker_id=2)
    lock = ServoLockController(mock_mode=True)
    lock.set_mock_door_closed(True, locker_id=2)

    mock_api = MagicMock(spec=EdgeApiClient)
    mock_api.request_door_unlock.return_value = PackageVerificationResponse(
        action="UNLOCK_DOOR", locker_number=2, order_id=99
    )
    mock_api.confirm_deposit.return_value = DepositConfirmationResponse(
        success=True,
        status=OrderStatus.STORED,
        otp_generated="123456",
        distance_cm=13.5,
        parcel_detected=True,
    )

    fsm = LockerStateMachine(ultrasonic=sensor, lock=lock, api_client=mock_api)
    with patch("time.sleep", return_value=None):
        assert fsm.handle_courier_deposit() is True

    mock_api.confirm_deposit.assert_called_once_with(
        order_id=99,
        locker_number=2,
        distance_cm=13.5,
        empty_distance_cm=35.0,
    )


def test_keypad_preserves_initial_digit():
    """Ensures pressing the first OTP digit from IDLE does not drop that digit."""
    from edge.core.keypad import KeypadReader

    keypad = KeypadReader(mock_mode=True)
    assert keypad.get_pin_input(initial_digits="5") == "5"
    assert keypad.get_pin_input(mock_input="582194", initial_digits="5") == "582194"


def test_partial_hardware_mode_ultrasonic_disabled_and_active_lockers():
    """Verifies ENABLE_ULTRASONIC=false simulates occupied (14cm) and active_lockers filters servos."""
    sensor = UltrasonicSensor(mock_mode=False, baseline_empty_cm=35.0, occupied_margin_cm=5.0, enabled=False)
    occ = sensor.is_locker_occupied(locker_id=3)
    assert occ.occupied is True
    assert occ.distance_cm == 14.0
    assert occ.error is None

    lock = ServoLockController(mock_mode=True, active_lockers=[3, 4])
    assert lock.active_lockers == [3, 4]
    assert lock.unlock_door(3) is True
    assert lock.lock_door(4) is True


def test_sync_baselines_from_server_and_fallback():
    """Startup sync loads per-locker empty_distance_cm from server and keeps fallback on failure."""
    from datetime import datetime, timezone
    from unittest.mock import MagicMock
    from contracts.schemas import LockerInfo, LockerStatus
    from edge.core.api_client import EdgeApiClient
    from edge.core.fsm import LockerStateMachine

    sensor = UltrasonicSensor(mock_mode=True, baseline_empty_cm=35.0)
    mock_api = MagicMock(spec=EdgeApiClient)
    now = datetime.now(timezone.utc)
    mock_api.fetch_lockers.return_value = [
        LockerInfo(id=1, locker_number=1, empty_distance_cm=28.5, status=LockerStatus.EMPTY, updated_at=now),
        LockerInfo(id=2, locker_number=2, empty_distance_cm=42.0, status=LockerStatus.OCCUPIED, updated_at=now),
    ]

    fsm = LockerStateMachine(ultrasonic=sensor, lock=ServoLockController(mock_mode=True), api_client=mock_api)
    synced = fsm.sync_baselines_from_server()
    assert synced == {1: 28.5, 2: 42.0}
    assert sensor.baselines_cm[1] == 28.5
    assert sensor.baselines_cm[2] == 42.0
    assert sensor.baselines_cm[3] == 35.0  # Unchanged fallback

    # Out-of-range and non-finite baselines are rejected safely; boundaries (2.0, 400.0) are accepted
    for bad in (0.0, 1.9, 400.1, float("nan"), float("inf")):
        assert sensor.set_baseline(1, bad) is False
    assert sensor.baselines_cm[1] == 28.5
    assert sensor.set_baseline(1, 2.0) is True
    assert sensor.set_baseline(1, 400.0) is True

    # Server unreachable / None keeps existing baselines untouched
    mock_api.fetch_lockers.return_value = None
    assert fsm.sync_baselines_from_server() == {}
    assert sensor.baselines_cm[1] == 400.0


def test_edge_api_client_fetch_lockers():
    """EdgeApiClient.fetch_lockers parses valid LockerInfo lists and handles HTTP/JSON/item errors."""
    from unittest.mock import MagicMock, patch
    import requests
    from edge.core.api_client import EdgeApiClient

    client = EdgeApiClient(base_url="http://localhost:8000")
    ok_resp = MagicMock()
    ok_resp.json.return_value = [
        {
            "id": 1,
            "locker_number": 1,
            "current_distance_cm": 35.0,
            "empty_distance_cm": 31.4,
            "fill_percent": 0,
            "status": "EMPTY",
            "updated_at": "2026-12-05T10:00:00Z",
        },
        {"invalid": "item"},
    ]
    with patch("edge.core.api_client.requests.get", return_value=ok_resp):
        lockers = client.fetch_lockers()
    assert lockers is not None and len(lockers) == 1
    assert lockers[0].locker_number == 1
    assert lockers[0].empty_distance_cm == 31.4

    with patch("edge.core.api_client.requests.get", side_effect=requests.RequestException("down")):
        assert client.fetch_lockers() is None

    http_err_resp = MagicMock()
    http_err_resp.raise_for_status.side_effect = requests.HTTPError("500")
    with patch("edge.core.api_client.requests.get", return_value=http_err_resp):
        assert client.fetch_lockers() is None

    bad_json_resp = MagicMock()
    bad_json_resp.json.side_effect = ValueError("invalid json")
    with patch("edge.core.api_client.requests.get", return_value=bad_json_resp):
        assert client.fetch_lockers() is None

    bad_resp = MagicMock()
    bad_resp.json.return_value = {"unexpected": "dict"}
    with patch("edge.core.api_client.requests.get", return_value=bad_resp):
        assert client.fetch_lockers() is None
