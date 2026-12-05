"""Capture one face image at the locker and ask the server for 1:N (or 1:1) pickup verification."""
import base64
from contextlib import ExitStack
import time
from typing import Optional

from contracts.schemas import OtpVerificationResponse
from edge.config import (
    CAMERA_INDEX,
    FACE_DEVICE_KEY,
    FACE_SFACE_PATH,
    FACE_YUNET_PATH,
    USE_CSI_CAMERA,
)
from edge.core.api_client import EdgeApiClient
from edge.cv.face_verify import FaceCamera, PiCapture, cv2
from edge.cv.gui import can_show_gui, preview_requested

FACE_FRAME_SIZE = (640, 480)
JPEG_QUALITY = 92
CAMERA_WARMUP_SEC = 0.6

_cached_model: Optional[FaceCamera] = None
_cached_model_paths = None

_LCD_HINTS = (
    ("No face", "Look at camera"),
    ("exactly one face", "One face only"),
    ("closer", "Move closer"),
    ("whole face", "Center face"),
    ("eyes, nose", "Show full face"),
    ("more directly", "Face camera"),
    ("lighting", "Adjust light"),
    ("blurred", "Hold still"),
    ("Hold still", "Hold still..."),
)


def _get_face_camera() -> FaceCamera:
    global _cached_model, _cached_model_paths
    paths = (str(FACE_YUNET_PATH), str(FACE_SFACE_PATH))
    if _cached_model is None or _cached_model_paths != paths:
        _cached_model = FaceCamera(FACE_YUNET_PATH, FACE_SFACE_PATH)
        _cached_model_paths = paths
    return _cached_model


def _lcd_hint(status: str) -> str:
    for needle, hint in _LCD_HINTS:
        if needle in status:
            return hint
    return "Look at camera"


def _open_camera(stack: ExitStack):
    if USE_CSI_CAMERA:
        from picamera2 import Picamera2

        picam = stack.enter_context(Picamera2(CAMERA_INDEX))
        picam.configure(picam.create_preview_configuration(main={"size": FACE_FRAME_SIZE, "format": "RGB888"}))
        picam.start()
        try:
            # AfMode=2 (Continuous) for Pi Camera Module 3; ignored on fixed-focus modules.
            picam.set_controls({"AfMode": 2})
        except Exception:
            pass
        time.sleep(CAMERA_WARMUP_SEC)
        return PiCapture(picam)
    camera = cv2.VideoCapture(CAMERA_INDEX)
    stack.callback(camera.release)
    if not camera.isOpened():
        raise ValueError("Cannot open camera")
    return camera


def verify_pickup(api: EdgeApiClient, user_id: Optional[int] = None, indicators=None) -> OtpVerificationResponse:
    if not FACE_DEVICE_KEY:
        raise RuntimeError("FACE_DEVICE_KEY is not configured. Run ./setup.sh to generate keys.")
    if not FACE_YUNET_PATH.is_file() or not FACE_SFACE_PATH.is_file():
        raise RuntimeError("Face ONNX models missing. Run ./setup.sh to download YuNet & SFace.")

    model = _get_face_camera()
    preview = preview_requested() and can_show_gui()
    frames = []
    last_hint = {"text": ""}

    def _on_status(status: str) -> None:
        if indicators is None:
            return
        hint = _lcd_hint(status)
        if hint != last_hint["text"]:
            last_hint["text"] = hint
            indicators.display_message("Face ID Pickup", hint)

    with ExitStack() as stack:
        if preview:
            stack.callback(cv2.destroyAllWindows)
        camera = _open_camera(stack)
        if indicators is not None:
            indicators.display_message("Face ID Pickup", "Look at camera")
        model.capture(
            camera,
            required_pose=None,
            preview=preview,
            frame_count=1,
            on_capture=frames.append,
            relaxed=True,
            on_status=_on_status,
        )

    ok, jpeg = cv2.imencode(".jpg", frames[0], [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise ValueError("Could not encode camera image")
    data_url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
    return api.verify_face(data_url, FACE_DEVICE_KEY, user_id)
