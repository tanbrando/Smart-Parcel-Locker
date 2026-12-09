"""Edge controller entry point: keypad event loop on the Pi, interactive menu in mock mode."""
import logging
import signal
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from edge.config import MOCK_HARDWARE, SERVER_API_URL, validate_gpio_pinout  # noqa: E402
from edge.core.fsm import LockerStateMachine  # noqa: E402
from edge.hardware.gpio import GPIO  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] (%(name)s) %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("edge.main")

MOCK_MENU = """
  1  courier deposit (scan -> verify -> unlock -> C -> ultrasonic -> lock)
  2  recipient pickup by OTP
  3  server health check
  4  recipient pickup by Face ID
  c  close & lock open lockers
  q  quit"""


def install_signal_handlers() -> None:
    """Raise KeyboardInterrupt on SIGTERM/SIGINT so cleanup runs safely on the main thread."""
    def _request_shutdown(_sig, _frame):
        raise KeyboardInterrupt()

    signal.signal(signal.SIGINT, _request_shutdown)
    signal.signal(signal.SIGTERM, _request_shutdown)


def cleanup_hardware(fsm: LockerStateMachine) -> None:
    logger.info("Releasing hardware resources...")
    try:
        fsm.indicators.cleanup()
        fsm.lock.cleanup()
        if GPIO is not None and not MOCK_HARDWARE:
            GPIO.cleanup()
    except Exception as exc:
        logger.warning("GPIO cleanup error: %s", exc)


def run_mock_menu(fsm: LockerStateMachine) -> None:
    print(MOCK_MENU)
    actions = {
        "1": fsm.handle_courier_deposit,
        "2": lambda: fsm.handle_recipient_pickup(otp_input=input("OTP (Enter = mock default): ").strip() or None),
        "3": lambda: print("Server:", "ONLINE" if fsm.api_client.check_health() else "OFFLINE"),
        "4": fsm.handle_face_pickup,
        "c": fsm.handle_manual_close,
    }
    while True:
        try:
            choice = input("Edge Command > ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            return
        if choice in ("q", "quit", "exit"):
            return
        action = actions.get(choice)
        if action is None:
            print("Unknown command.", MOCK_MENU)
            continue
        action()
        fsm.reset_to_idle()


def run_keypad_loop(fsm: LockerStateMachine) -> None:
    """* deposit, # or a digit -> OTP pickup, C close all, D Face ID."""
    logger.info("Listening for keypad: * deposit | # OTP | C close | D Face ID")
    while True:
        try:
            key = fsm.keypad.scan_single_key()
            if key == "*":
                fsm.handle_courier_deposit()
            elif key == "C":
                fsm.handle_manual_close()
            elif key == "D":
                fsm.handle_face_pickup()
            elif key == "#" or (key and key.isdigit()):
                fsm.handle_recipient_pickup(initial_digit=key if key.isdigit() else None)
            else:
                time.sleep(0.08)
                continue
            fsm.reset_to_idle()
        except (KeyboardInterrupt, SystemExit):
            return
        except Exception as exc:
            logger.error("Keypad loop error: %s", exc)
            time.sleep(1.0)


def main() -> None:
    logger.info("Smart Parcel Locker edge | mode=%s | server=%s", "MOCK" if MOCK_HARDWARE else "PI", SERVER_API_URL)
    if not MOCK_HARDWARE:
        validate_gpio_pinout()
    install_signal_handlers()
    fsm = LockerStateMachine()
    try:
        if fsm.api_client.check_health():
            fsm.sync_baselines_from_server()
        else:
            logger.warning("Server unreachable at %s; using fallback BASELINE_EMPTY_CM.", SERVER_API_URL)
        fsm.reset_to_idle()
        (run_mock_menu if MOCK_HARDWARE else run_keypad_loop)(fsm)
    finally:
        cleanup_hardware(fsm)


if __name__ == "__main__":
    main()
