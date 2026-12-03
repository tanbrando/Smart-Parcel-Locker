"""Edge (Raspberry Pi 4B) configuration: env overrides, BCM pinout and tuning constants."""
import os
from pathlib import Path
from typing import Dict, List

EDGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = EDGE_DIR.parent

try:
    from dotenv import load_dotenv

    load_dotenv(EDGE_DIR / ".env")
    load_dotenv(REPO_ROOT / ".env")
except ImportError:
    pass


def _env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("true", "1", "yes")


def _env_float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


def _env_path(name: str, default: Path) -> Path:
    raw = os.getenv(name, "").strip()
    path = Path(raw) if raw else default
    return path if path.is_absolute() else REPO_ROOT / path


# --- Server
SERVER_API_URL: str = os.getenv("SERVER_API_URL", "http://127.0.0.1:8000").rstrip("/")
API_TIMEOUT_SECONDS: float = _env_float("API_TIMEOUT_SECONDS", 15.0)

# --- Mode (auto-mock when RPi.GPIO is unavailable)
try:
    import RPi.GPIO  # noqa: F401
    _ON_PI = True
except (ImportError, RuntimeError):
    _ON_PI = False

MOCK_HARDWARE: bool = _env_bool("MOCK_HARDWARE", not _ON_PI)

# --- Camera
CAMERA_MODE: str = os.getenv("CAMERA_MODE", "test" if MOCK_HARDWARE else "raspberry").lower()
CAMERA_INDEX: int = int(os.getenv("CAMERA_INDEX", "0"))
USE_CSI_CAMERA: bool = _env_bool("USE_CSI_CAMERA", True)
CAMERA_PREVIEW: bool = _env_bool("CAMERA_PREVIEW", False)
CAMERA_FRAME_WIDTH: int = 1280
CAMERA_FRAME_HEIGHT: int = 720
SCAN_TIMEOUT_SECONDS: float = 12.0

DEFAULT_TEST_CAMERA_IMAGE: str = os.getenv("TEST_CAMERA_IMAGE", str(EDGE_DIR / "test" / "cameras" / "shopee.jpg"))
DEFAULT_TEST_SCREENSHOT_IMAGE: str = os.getenv(
    "TEST_SCREENSHOT_IMAGE", str(EDGE_DIR / "test" / "screenshots" / "shopee.jpg")
)

# --- Models
MODELS_DIR: str = os.getenv("PADDLE_PDX_CACHE_HOME", str(EDGE_DIR / "models" / "paddlex"))
os.environ["PADDLE_PDX_CACHE_HOME"] = MODELS_DIR

FACE_MODELS_DIR = EDGE_DIR / "models" / "face"
FACE_YUNET_PATH: Path = _env_path("FACE_YUNET", FACE_MODELS_DIR / "face_detection_yunet_2023mar.onnx")
FACE_SFACE_PATH: Path = _env_path("FACE_SFACE", FACE_MODELS_DIR / "face_recognition_sface_2021dec.onnx")
FACE_DEVICE_KEY: str = os.getenv("FACE_DEVICE_KEY", "").strip()

# --- Lockers in use (servos/sensors are only initialised for these)
ACTIVE_LOCKER_IDS: List[int] = [
    int(tok) for tok in os.getenv("ACTIVE_LOCKER_IDS", "1,2,3,4").split(",") if tok.strip().isdigit()
] or [1, 2, 3, 4]

# --- Servo locks (SG90 / MG996R, 50 Hz)
LOCKER_SERVO_PINS: Dict[int, int] = {1: 17, 2: 27, 3: 22, 4: 4}
SERVO_PWM_FREQUENCY: int = 50
SERVO_LOCKED_ANGLE: float = 0.0
SERVO_UNLOCKED_ANGLE: float = 90.0
SERVO_STEP_DEG: float = _env_float("SERVO_STEP_DEG", 2.0)
SERVO_STEP_DELAY_SEC: float = _env_float("SERVO_STEP_DELAY_SEC", 0.025)

# --- Door reed switches (active LOW: closed door pulls the pin to GND)
ENABLE_DOOR_SWITCH: bool = _env_bool("ENABLE_DOOR_SWITCH", True)
DOOR_SWITCH_PINS: Dict[int, int] = {1: 7, 2: 8, 3: 9, 4: 11}
DOOR_SWITCH_CLOSED_ACTIVE_LOW: bool = True

# --- HC-SR04 ultrasonic: shared TRIG, one ECHO per locker (ECHO needs a 1k/2k divider)
ENABLE_ULTRASONIC: bool = _env_bool("ENABLE_ULTRASONIC", True)
ULTRASONIC_TRIG_PIN: int = 5
ULTRASONIC_ECHO_PINS: Dict[int, int] = {1: 6, 2: 13, 3: 19, 4: 26}
BASELINE_EMPTY_CM: float = _env_float("BASELINE_EMPTY_CM", 35.0)
OCCUPIED_MARGIN_CM: float = _env_float("OCCUPIED_MARGIN_CM", 1.0)
ULTRASONIC_TIMEOUT_SEC: float = 0.03
ULTRASONIC_SAMPLE_COUNT: int = 5
ULTRASONIC_DEBOUNCE_COUNT: int = 3

# --- 4x4 keypad
KEYPAD_ROW_PINS: List[int] = [18, 23, 24, 25]
KEYPAD_COL_PINS: List[int] = [12, 16, 20, 21]
KEYPAD_MAX_ATTEMPTS: int = 3
KEYPAD_LOCKOUT_SECONDS: int = 60

# --- LCD 1602 (I2C, GPIO 2/3) & buzzer
LCD_I2C_ADDR: int = 0x27
LCD_I2C_BUS: int = 1
LCD_COLS: int = 16
LCD_ROWS: int = 2
BUZZER_PIN: int = 10
BUZZER_ACTIVE_HIGH: bool = True


def validate_gpio_pinout() -> List[str]:
    """Return GPIO conflicts across peripherals (empty list = valid)."""
    owners: Dict[int, str] = {2: "I2C_SDA", 3: "I2C_SCL"}
    conflicts: List[str] = []

    def claim(pin: int, owner: str) -> None:
        if pin in owners:
            conflicts.append(f"GPIO {pin} conflict: {owners[pin]} vs {owner}")
        else:
            owners[pin] = owner

    for lid, pin in LOCKER_SERVO_PINS.items():
        claim(pin, f"SERVO_{lid}")
    claim(ULTRASONIC_TRIG_PIN, "ULTRASONIC_TRIG")
    for lid, pin in ULTRASONIC_ECHO_PINS.items():
        claim(pin, f"ULTRASONIC_ECHO_{lid}")
    for lid, pin in DOOR_SWITCH_PINS.items():
        claim(pin, f"DOOR_SWITCH_{lid}")
    for idx, pin in enumerate(KEYPAD_ROW_PINS, 1):
        claim(pin, f"KEYPAD_ROW_{idx}")
    for idx, pin in enumerate(KEYPAD_COL_PINS, 1):
        claim(pin, f"KEYPAD_COL_{idx}")
    claim(BUZZER_PIN, "BUZZER")
    return conflicts
