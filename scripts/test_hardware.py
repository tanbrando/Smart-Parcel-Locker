#!/usr/bin/env python3
"""
Unified Interactive Hardware Test Suite for Smart Parcel Locker (Keypad + Servo + HC-SR04 + Camera + LCD + Buzzer).

Keypad controls:
  1..4 : Toggle individual locker door OPEN (90°) <-> LOCK (0°)
  *    : Sequential Servo test across all configured lockers (OPEN -> LOCK)
  #    : Sequential HC-SR04 ultrasonic test across all configured lockers
  C    : Toggle ALL doors (lock all if any open; otherwise open all)
  D    : Camera test (live preview over MobaXterm X11 when --preview is active; Q/Esc to exit)
  0    : Test LCD 1602 & Buzzer

Usage:
  python scripts/test_hardware.py [--preview] [--lockers 1,2,3,4] [--camera-index 0] [--usb] [--mock]
"""
import argparse
import sys
import time
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from contracts.schemas import LockState
from edge.config import (
    ACTIVE_LOCKER_IDS,
    BASELINE_EMPTY_CM,
    CAMERA_INDEX,
    LOCKER_SERVO_PINS,
    MOCK_HARDWARE,
    OCCUPIED_MARGIN_CM,
    ULTRASONIC_ECHO_PINS,
    USE_CSI_CAMERA,
)
from edge.core.keypad import KeypadReader
from edge.cv.gui import can_show_gui
from edge.hardware.gpio import GPIO
from edge.hardware.indicators import IndicatorController
from edge.hardware.servo_lock import ServoLockController
from edge.hardware.ultrasonic_sensor import UltrasonicSensor

PREVIEW_WINDOW = "Smart Parcel Locker - Camera Test (Q/Esc to exit)"
IDLE_LCD = ("Hardware Test", "*Srv #US D:Cam")
CAMERA_TEST_TIMEOUT_SEC = 20.0


def _parse_locker_ids(raw: str) -> List[int]:
    ids: List[int] = []
    for tok in raw.split(","):
        tok = tok.strip()
        if tok.isdigit():
            lid = int(tok)
            if lid in LOCKER_SERVO_PINS and lid not in ids:
                ids.append(lid)
    return ids or list(ACTIVE_LOCKER_IDS)


class HardwareTestSuite:
    def __init__(
        self,
        lock: ServoLockController,
        sensor: UltrasonicSensor,
        keypad: KeypadReader,
        indicators: IndicatorController,
        locker_ids: Sequence[int] = (1, 2, 3, 4),
        use_csi: bool = USE_CSI_CAMERA,
        camera_index: int = CAMERA_INDEX,
        preview: bool = True,
        mock_mode: bool = MOCK_HARDWARE,
    ):
        self.lock = lock
        self.sensor = sensor
        self.keypad = keypad
        self.indicators = indicators
        self.locker_ids = list(locker_ids)
        self.use_csi = use_csi
        self.camera_index = camera_index
        self.preview = preview
        self.mock_mode = mock_mode

    def show_idle(self) -> None:
        self.indicators.display_message(*IDLE_LCD)

    # ------------------------------------------------------------ individual actions

    def toggle_door(self, locker_id: int) -> str:
        if locker_id not in self.locker_ids:
            self.indicators.error_sound()
            self.indicators.display_message("Invalid Locker", f"ID {locker_id} inactive")
            return "invalid_locker"

        if self.lock.get_lock_state(locker_id) == LockState.UNLOCKED:
            self.lock.lock_door(locker_id)
            self.indicators.beep(duration=0.06, count=1)
            self.indicators.display_message(f"Locker {locker_id}: LOCK", "Servo 0 deg")
            print(f"  [Servo #{locker_id}] -> LOCKED (0°)")
            return "locked"

        self.lock.unlock_door(locker_id)
        self.indicators.success_sound()
        self.indicators.display_message(f"Locker {locker_id}: OPEN", "Servo 90 deg")
        print(f"  [Servo #{locker_id}] -> UNLOCKED (90°)")
        return "unlocked"

    def toggle_all_doors(self) -> str:
        any_open = any(self.lock.get_lock_state(lid) == LockState.UNLOCKED for lid in self.locker_ids)
        if any_open:
            for lid in self.locker_ids:
                self.lock.lock_door(lid)
            self.indicators.beep(duration=0.08, count=1)
            self.indicators.display_message("All Doors LOCK", f"Lockers {self.locker_ids}")
            print(f"  [All Servos] -> LOCKED {self.locker_ids}")
            return "all_locked"

        for lid in self.locker_ids:
            self.lock.unlock_door(lid)
        self.indicators.success_sound()
        self.indicators.display_message("All Doors OPEN", f"Lockers {self.locker_ids}")
        print(f"  [All Servos] -> UNLOCKED {self.locker_ids}")
        return "all_unlocked"

    def test_servos_sequential(self) -> str:
        print("\n=== TEST TUẦN TỰ SERVO (CỬA) ===")
        for lid in self.locker_ids:
            self.indicators.display_message(f"Test Servo #{lid}", "OPEN -> 90 deg")
            self.lock.unlock_door(lid)
            print(f"  Servo #{lid}: OPEN (90°)")
            time.sleep(0.8)

            self.indicators.display_message(f"Test Servo #{lid}", "LOCK -> 0 deg")
            self.lock.lock_door(lid)
            print(f"  Servo #{lid}: LOCK (0°)")
            time.sleep(0.5)

        self.indicators.success_sound()
        self.indicators.display_message("Servo Test OK", f"Checked {len(self.locker_ids)} doors")
        time.sleep(0.8)
        return "servos_ok"

    def test_ultrasonic_sequential(self) -> str:
        print("\n=== TEST TUẦN TỰ HC-SR04 (SIÊU ÂM) ===")
        print(f"{'Ngăn':<7} {'ECHO GPIO':<12} {'Khoảng cách':<14} {'Baseline':<12} {'Trạng thái'}")
        print("-" * 62)

        for lid in self.locker_ids:
            dist = self.sensor.measure_distance_cm(locker_id=lid, samples=5, sample_delay_sec=0.015)
            base = self.sensor.baselines_cm.get(lid, BASELINE_EMPTY_CM)
            echo_pin = ULTRASONIC_ECHO_PINS.get(lid, -1)

            if dist is None:
                status = "TIMEOUT"
                self.indicators.display_message(f"HC-SR04 #{lid}", "SENSOR TIMEOUT")
                print(f"#{lid:<6} GPIO {echo_pin:<7} {'TIMEOUT':<14} {base:>6.1f} cm    LỖI / KHÔNG PHẢN HỒI")
            else:
                occupied = (base - dist) >= self.sensor.occupied_margin_cm
                status = "OCCUPIED" if occupied else "EMPTY"
                self.indicators.display_message(f"HC-SR04 #{lid}", f"{dist:.1f}cm {status}")
                print(f"#{lid:<6} GPIO {echo_pin:<7} {dist:>6.2f} cm      {base:>6.1f} cm    {status}")

            # 60ms quiet gap between shared-TRIG measurements to avoid acoustic crosstalk
            time.sleep(0.06)
            time.sleep(0.9)

        self.indicators.success_sound()
        return "ultrasonic_ok"

    def _open_camera(self) -> Tuple[object, Callable[[], None]]:
        if self.use_csi and not self.mock_mode:
            from picamera2 import Picamera2
            from edge.cv.face_verify import PiCapture

            picam = Picamera2(self.camera_index)
            picam.configure(picam.create_preview_configuration(main={"size": (640, 480), "format": "RGB888"}))
            picam.start()
            try:
                picam.set_controls({"AfMode": 2})
            except Exception:
                pass
            time.sleep(0.35)
            return PiCapture(picam), lambda: (picam.stop(), picam.close())

        import cv2

        cap = cv2.VideoCapture(self.camera_index)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"Cannot open camera index {self.camera_index}")
        return cap, cap.release

    def test_camera(self) -> str:
        print("\n=== TEST CAMERA (PREVIEW QUA MOBAXTERM X11) ===")
        self.indicators.display_message("Camera Test", "Opening cam...")
        try:
            import cv2
        except ImportError as exc:
            self.indicators.error_sound()
            self.indicators.display_message("Camera Error", "No OpenCV")
            print(f"  [Camera] OpenCV unavailable: {exc}")
            return "camera_error"

        try:
            cap, release = self._open_camera()
        except Exception as exc:
            self.indicators.error_sound()
            self.indicators.display_message("Camera Error", "Cannot open")
            print(f"  [Camera] Lỗi mở camera: {exc}")
            return "camera_error"

        show_gui = self.preview and can_show_gui()
        try:
            if not show_gui:
                ok, frame = cap.read()
                if not ok or frame is None:
                    self.indicators.error_sound()
                    self.indicators.display_message("Camera Error", "No frame read")
                    print("  [Camera] Không đọc được khung hình.")
                    return "camera_error"
                h, w = frame.shape[:2]
                self.indicators.success_sound()
                self.indicators.display_message("Camera OK", f"{w}x{h} Headless")
                print(
                    f"  [Camera] Đọc frame thành công ({w}x{h}). "
                    "Bật X11 Forwarding trên MobaXterm + chạy với --preview để xem live."
                )
                time.sleep(1.0)
                return "camera_ok"

            self.indicators.display_message("Camera Test", "Live Preview...")
            print("  [Camera] Đang hiển thị cửa sổ live preview. Nhấn Q hoặc Esc trên cửa sổ để thoát.")
            try:
                from pyzbar import pyzbar as _pyzbar
            except ImportError:
                _pyzbar = None

            deadline = time.monotonic() + CAMERA_TEST_TIMEOUT_SEC
            last_code = ""
            while time.monotonic() < deadline:
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.05)
                    continue
                if _pyzbar is not None:
                    for obj in _pyzbar.decode(frame):
                        code = obj.data.decode("utf-8", errors="ignore").strip()
                        if code and code != last_code:
                            last_code = code
                            print(f"  [Camera QR/Barcode] {obj.type}: {code}")
                            self.indicators.display_message("Code Detected", code[:16])
                overlay = frame.copy()
                h, w = overlay.shape[:2]
                cv2.rectangle(overlay, (0, 0), (w, 34), (20, 20, 20), -1)
                cv2.putText(
                    overlay,
                    f"Camera Test | {w}x{h} | Q/Esc to exit" + (f" | Code: {last_code[:18]}" if last_code else ""),
                    (10, 23),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    (100, 255, 140),
                    1,
                    cv2.LINE_AA,
                )
                cv2.imshow(PREVIEW_WINDOW, overlay)
                key = cv2.waitKey(1) & 0xFF
                if key in (27, ord("q"), ord("Q")) or cv2.getWindowProperty(PREVIEW_WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                    break

            cv2.destroyAllWindows()
            self.indicators.success_sound()
            self.indicators.display_message("Camera OK", "Preview closed")
            time.sleep(0.8)
            return "camera_ok"
        finally:
            try:
                release()
            except Exception:
                pass

    def test_lcd_and_buzzer(self) -> str:
        self.indicators.display_message("LCD & Buzzer OK", "0123456789ABCDEF")
        self.indicators.success_sound()
        print("  [LCD & Buzzer] Đã hiển thị test pattern 16x2 và phát âm báo.")
        time.sleep(1.0)
        return "lcd_ok"

    # ------------------------------------------------------------ dispatcher

    def handle_key(self, key: str) -> str:
        k = key.strip().upper()
        if k in ("1", "2", "3", "4"):
            return self.toggle_door(int(k))
        if k == "*":
            return self.test_servos_sequential()
        if k == "#":
            return self.test_ultrasonic_sequential()
        if k == "C":
            return self.toggle_all_doors()
        if k == "D":
            return self.test_camera()
        if k == "0":
            return self.test_lcd_and_buzzer()
        self.indicators.display_message("Unknown Key", f"Key: {k[:10]}")
        print(f"  Phím '{k}' chưa gán chức năng test.")
        return "unknown"

    def run_interactive(self) -> None:
        print("==================================================================")
        print("🔧 SMART PARCEL LOCKER — TEST TOÀN BỘ SENSOR & ACTUATOR")
        print(f"   • Chế độ    : {'MOCK' if self.mock_mode else 'PHẦN CỨNG THẬT (Raspberry Pi)'}")
        print(f"   • Ngăn tủ   : {self.locker_ids}")
        print(f"   • Preview   : {'BẬT (MobaXterm X11)' if self.preview else 'TẮT (Headless)'}")
        print("------------------------------------------------------------------")
        print("👉 Bảng phím điều khiển trên Keypad 4x4:")
        print("   [1..4] : Đóng / Mở cửa ngăn tương ứng (0° <-> 90°)")
        print("   [*]    : Test tuần tự toàn bộ Servo (cửa 1 -> 4)")
        print("   [#]    : Test tuần tự toàn bộ cảm biến HC-SR04 (ngăn 1 -> 4)")
        print("   [C]    : Đóng / Mở TẤT CẢ các cửa")
        print("   [D]    : Test Camera (live preview qua MobaXterm + đọc QR/Barcode)")
        print("   [0]    : Test màn hình LCD 1602 & Buzzer")
        print("   Ctrl+C : Thoát và dọn dẹp GPIO an toàn")
        print("==================================================================")
        self.show_idle()

        try:
            if self.mock_mode:
                while True:
                    cmd = input("Test Key (1-4, *, #, C, D, 0, q) > ").strip()
                    if cmd.lower() in ("q", "quit", "exit"):
                        break
                    if cmd:
                        self.handle_key(cmd)
                        self.show_idle()
            else:
                while True:
                    key = self.keypad.scan_single_key()
                    if key:
                        print(f"\n⌨️  Nhấn phím: '{key}'")
                        self.handle_key(key)
                        self.show_idle()
                    time.sleep(0.05)
        except (KeyboardInterrupt, EOFError):
            print("\n🛑 Đang dừng và dọn dẹp phần cứng...")
        finally:
            self.indicators.cleanup()
            self.lock.cleanup()
            if GPIO is not None and not self.mock_mode:
                try:
                    GPIO.cleanup()
                except Exception:
                    pass
            print("✅ Đã dọn dẹp GPIO & LCD sạch sẽ.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Unified hardware test via 4x4 Keypad and LCD 1602")
    parser.add_argument("--lockers", default="1,2,3,4", help="Danh sách ngăn cần test (VD: 1,2,3,4)")
    parser.add_argument("--camera-index", type=int, default=CAMERA_INDEX, help="Chỉ số camera (mặc định: 0)")
    parser.add_argument("--usb", action="store_true", help="Dùng USB webcam thay vì CSI Picamera2")
    parser.add_argument("--preview", dest="preview", action="store_true", default=True, help="Hiện cửa sổ camera qua X11")
    parser.add_argument("--no-preview", dest="preview", action="store_false", help="Tắt cửa sổ preview camera")
    parser.add_argument("--mock", action="store_true", help="Chạy giả lập trên máy tính không cần Pi")
    args = parser.parse_args()

    use_mock = args.mock or MOCK_HARDWARE
    locker_ids = _parse_locker_ids(args.lockers)

    suite = HardwareTestSuite(
        lock=ServoLockController(mock_mode=use_mock, active_lockers=locker_ids),
        sensor=UltrasonicSensor(
            mock_mode=use_mock,
            baseline_empty_cm=BASELINE_EMPTY_CM,
            occupied_margin_cm=OCCUPIED_MARGIN_CM,
            enabled=True,
        ),
        keypad=KeypadReader(mock_mode=use_mock),
        indicators=IndicatorController(mock_mode=use_mock),
        locker_ids=locker_ids,
        use_csi=not args.usb and USE_CSI_CAMERA,
        camera_index=args.camera_index,
        preview=args.preview,
        mock_mode=use_mock,
    )
    suite.run_interactive()


if __name__ == "__main__":
    main()
