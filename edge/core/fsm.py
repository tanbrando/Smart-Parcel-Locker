"""Locker state machine: orchestrates scanner, sensors, servo locks, keypad and server API."""
import logging
import time
from typing import Callable, Dict, Optional

from contracts.schemas import OtpVerificationResponse, SystemState
from edge.core.api_client import EdgeApiClient
from edge.core.keypad import KeypadReader
from edge.cv.scanner import PackageScanner
from edge.hardware.indicators import IndicatorController
from edge.hardware.servo_lock import CLOSE_KEY, ServoLockController, get_servo_lock
from edge.hardware.ultrasonic_sensor import UltrasonicSensor, get_ultrasonic_sensor

logger = logging.getLogger("edge.core.fsm")

PIN_TIMEOUT_SEC = 20.0
PICKUP_CLOSE_TIMEOUT_SEC = 15.0
PICKUP_RETRY_TIMEOUT_SEC = 10.0
IDLE_SCREEN = ("Smart Locker", "*In #OTP C:Lock")


class LockerStateMachine:
    def __init__(
        self,
        scanner: Optional[PackageScanner] = None,
        ultrasonic: Optional[UltrasonicSensor] = None,
        lock: Optional[ServoLockController] = None,
        indicators: Optional[IndicatorController] = None,
        keypad: Optional[KeypadReader] = None,
        api_client: Optional[EdgeApiClient] = None,
    ):
        self.state = SystemState.IDLE
        self.scanner = scanner or PackageScanner()
        self.ultrasonic = ultrasonic or get_ultrasonic_sensor()
        self.lock = lock or get_servo_lock()
        self.indicators = indicators or IndicatorController()
        self.keypad = keypad or KeypadReader()
        self.api_client = api_client or EdgeApiClient()
        self._baselines_synced = False

    # ------------------------------------------------------------ helpers

    def transition_to(self, new_state: SystemState) -> None:
        logger.info("FSM %s -> %s", self.state.value, new_state.value)
        self.state = new_state

    def sync_baselines_from_server(self) -> Dict[int, float]:
        """Load per-locker empty_distance_cm from the server DB into the ultrasonic sensor."""
        lockers = self.api_client.fetch_lockers()
        if not lockers:
            logger.warning("Could not sync locker baselines from server; using configured fallback.")
            return {}
        synced: Dict[int, float] = {}
        for locker in lockers:
            if locker.empty_distance_cm is not None and self.ultrasonic.set_baseline(
                locker.locker_number, locker.empty_distance_cm
            ):
                synced[locker.locker_number] = self.ultrasonic.baselines_cm[locker.locker_number]
        if synced:
            self._baselines_synced = True
            logger.info("Synced empty baselines from server DB: %s", synced)
        return synced

    def reset_to_idle(self) -> None:
        self.transition_to(SystemState.IDLE)
        self.indicators.display_message(*IDLE_SCREEN)

    def _fail(self, line1: str, line2: str, delay: float = 2.0, sound: Optional[Callable] = None) -> bool:
        (sound or self.indicators.error_sound)()
        self.indicators.display_message(line1, line2[:16])
        self.transition_to(SystemState.ERROR)
        time.sleep(delay)
        self.transition_to(SystemState.IDLE)
        return False

    def _show_locked_out(self) -> bool:
        self.indicators.error_sound()
        self.indicators.display_message("Locked Out", f"Wait {self.keypad.get_remaining_lockout_seconds()}s")
        return False

    def _release_to_recipient(self, locker_number: int, order_id: Optional[int] = None) -> bool:
        """Open locker, wait for C (or timeout), verify parcel removal via HC-SR04, relock, and confirm."""
        self.keypad.reset_attempts()
        if not self._baselines_synced:
            self.sync_baselines_from_server()
        self.transition_to(SystemState.RETRIEVING)
        if not self.lock.unlock_door(locker_number):
            return self._fail("Open failed", f"Locker {locker_number}")
        self.indicators.success_sound()
        self.indicators.display_message(f"Locker {locker_number} Open", "Take & Press C")
        closed = self.keypad.wait_for_close_key(timeout=PICKUP_CLOSE_TIMEOUT_SEC, close_key=CLOSE_KEY)
        if not closed:
            self.indicators.error_sound()
            self.indicators.display_message("Pickup Timeout!", "Checking locker")
            time.sleep(1.0)

        self.transition_to(SystemState.CHECKING_OCCUPANCY)
        self.indicators.display_message("Checking Locker", "Please wait...")
        occupancy = self.ultrasonic.is_locker_occupied(locker_number)

        if not occupancy.error and occupancy.occupied:
            self.indicators.alarm_sound()
            self.indicators.display_message("Parcel Inside!", "Take & Press C")
            retry_closed = self.keypad.wait_for_close_key(timeout=PICKUP_RETRY_TIMEOUT_SEC, close_key=CLOSE_KEY)
            if not retry_closed:
                self.indicators.error_sound()
                self.indicators.display_message("Pickup Timeout!", "Checking locker")
                time.sleep(1.0)
            self.indicators.display_message("Checking Locker", "Please wait...")
            occupancy = self.ultrasonic.is_locker_occupied(locker_number)

        self.lock.lock_door(locker_number)
        if occupancy.error or occupancy.occupied:
            if order_id is not None:
                self.api_client.confirm_pickup(
                    order_id=order_id,
                    locker_number=locker_number,
                    parcel_taken=False,
                    distance_cm=occupancy.distance_cm,
                    empty_distance_cm=occupancy.baseline_cm,
                )
            if occupancy.error:
                return self._fail("Sensor Error", occupancy.error)
            return self._fail("Not Collected", "Parcel Remains", sound=self.indicators.alarm_sound)

        if order_id is not None:
            confirm = self.api_client.confirm_pickup(
                order_id=order_id,
                locker_number=locker_number,
                parcel_taken=True,
                distance_cm=occupancy.distance_cm,
                empty_distance_cm=occupancy.baseline_cm,
            )
            if not confirm.success:
                return self._fail("Confirm Error", "Pickup failed", delay=2.0)

        self.indicators.success_sound()
        self.indicators.display_message("Pickup Success!", "Thank you!")
        time.sleep(1.5)
        self.transition_to(SystemState.IDLE)
        return True

    def _handle_pickup_result(self, result: OtpVerificationResponse, fail_title: str) -> bool:
        if result.valid and result.locker_number is not None:
            return self._release_to_recipient(result.locker_number, result.order_id)
        if result.message in ("SERVER_TIMEOUT", "NETWORK_ERROR"):
            return self._fail("Server Timeout", "Check network")
        logger.info("Pickup rejected: %s", result.message)
        if result.is_locked:
            self.keypad.record_failed_attempt()
            return self._fail("Locked Out", "Try again later")
        self.keypad.record_failed_attempt()
        return self._fail(fail_title, "Access Denied")

    # ------------------------------------------------------------ flows

    def handle_courier_deposit(self) -> bool:
        """Scan -> server authorises locker -> unlock -> courier presses C -> ultrasonic check -> lock -> confirm."""
        self.transition_to(SystemState.SCANNING)
        self.indicators.display_message("Courier Deposit", "Show barcode/QR")
        scan = self.scanner.scan_package_label()
        if not scan.tracking_number:
            if scan.error_code == "TIMEOUT":
                return self._fail("Scan Timeout", "Try again")
            return self._fail("Scan Failed", "No barcode found")

        self.transition_to(SystemState.VERIFYING)
        self.indicators.display_message("Verifying...", scan.tracking_number)
        auth = self.api_client.request_door_unlock(scan)
        if not auth.is_allowed:
            if auth.reason == "SERVER_TIMEOUT":
                return self._fail("Server Timeout", "Check network", delay=2.5)
            return self._fail("Rejected", auth.reason or "Not authorized", delay=2.5)
        locker = auth.locker_number
        if not self._baselines_synced:
            self.sync_baselines_from_server()

        reference_cm = self.ultrasonic.capture_reference_baseline(locker)
        self.transition_to(SystemState.UNLOCKED_DEPOSIT)
        if not self.lock.unlock_door(locker):
            return self._fail("Open failed", f"Locker {locker}")
        self.indicators.success_sound()
        self.indicators.display_message(f"Locker {locker} Open", "Put & Press C")
        if not self.lock.wait_for_door_closed(locker, keypad=self.keypad):
            return self._fail("Deposit Timeout", "Door not closed", delay=2.0)

        self.transition_to(SystemState.CHECKING_OCCUPANCY)
        self.indicators.display_message("Checking Locker", "Please wait...")
        occupancy = self.ultrasonic.is_locker_occupied(locker, reference_cm=reference_cm)
        if occupancy.error or not occupancy.occupied:
            # Fail-safe: never lock a locker we could not confirm holds a parcel.
            self.lock.unlock_door(locker)
            if occupancy.error:
                return self._fail("Sensor Error", occupancy.error)
            return self._fail("Deposit Error", "No parcel found", sound=self.indicators.alarm_sound)

        if auth.order_id is None:
            self.lock.unlock_door(locker)
            return self._fail("Confirm Error", "Missing order ID", delay=2.5)
        self.lock.lock_door(locker)
        self.transition_to(SystemState.DEPOSIT_CONFIRMED)
        confirm = self.api_client.confirm_deposit(
            order_id=auth.order_id,
            locker_number=locker,
            distance_cm=occupancy.distance_cm,
            empty_distance_cm=occupancy.baseline_cm,
        )
        if not confirm.success:
            # Fail-safe: never trap a parcel inside without an OTP on the server.
            self.lock.unlock_door(locker)
            return self._fail("Confirm Error", "Deposit failed", delay=2.5)

        self.indicators.success_sound()
        self.indicators.display_message("Deposit Success!", f"Locker {locker} OK")
        logger.info("Order #%s stored in locker %d", auth.order_id, locker)
        time.sleep(2.5)
        self.transition_to(SystemState.IDLE)
        return True

    def handle_recipient_pickup(self, otp_input: Optional[str] = None, initial_digit: Optional[str] = None) -> bool:
        if self.keypad.is_locked_out():
            return self._show_locked_out()

        self.transition_to(SystemState.KEYPAD_INPUT)
        self.indicators.display_message("Enter 6-dig OTP", "Press # to enter")
        pin = self.keypad.get_pin_input(
            timeout=PIN_TIMEOUT_SEC,
            mock_input=otp_input,
            initial_digits=initial_digit or "",
            on_change=lambda cur: self.indicators.display_message("Enter 6-dig OTP", f"PIN: {cur:<6} (#)"),
        )
        if not pin:
            return self._fail("OTP Timeout", "Returning home", delay=1.5)

        self.transition_to(SystemState.VERIFYING)
        self.indicators.display_message("Checking OTP...", pin)
        return self._handle_pickup_result(self.api_client.verify_otp(pin), "Invalid OTP")

    def handle_face_pickup(self, account_id: Optional[int] = None) -> bool:
        if self.keypad.is_locked_out():
            return self._show_locked_out()

        self.transition_to(SystemState.VERIFYING)
        try:
            from edge.core.face_pickup import verify_pickup

            result = verify_pickup(self.api_client, account_id, self.indicators)
        except TimeoutError as exc:
            logger.warning("Face pickup timed out: %s", exc)
            return self._fail("Face ID Timeout", "Try again")
        except Exception as exc:
            logger.warning("Face pickup hardware/setup error: %s", exc)
            return self._fail("Face ID Error", str(exc) or "Try again")
        return self._handle_pickup_result(result, "Face ID failed")

    def handle_manual_close(self) -> bool:
        """Key C on the idle screen: lock every locker left open."""
        closed = self.lock.lock_all_open_doors()
        if closed:
            self.indicators.success_sound()
            self.indicators.display_message("Locker Closed", f"Locked: {','.join(map(str, closed))}")
        else:
            self.indicators.beep(duration=0.06, count=1)
            self.indicators.display_message("All Locked", "No open door")
        time.sleep(1.0)
        return bool(closed)
