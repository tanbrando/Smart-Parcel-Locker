"""Decide whether an OpenCV preview window can be opened (X11/MobaXterm or desktop)."""
import os

from edge.config import CAMERA_PREVIEW

try:
    import cv2
except ImportError:
    cv2 = None


def preview_requested() -> bool:
    return os.getenv("CAMERA_PREVIEW", str(CAMERA_PREVIEW)).strip().lower() in ("true", "1", "yes")


def can_show_gui() -> bool:
    """False when there is no display or OpenCV is the headless build."""
    if cv2 is None or (os.name != "nt" and not os.environ.get("DISPLAY")):
        return False
    try:
        ui_framework = getattr(cv2, "currentUIFramework", None)
        return not callable(ui_framework) or bool(ui_framework())
    except Exception:
        return False
