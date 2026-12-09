"""SFace embeddings for enrollment/pickup and single-frame YuNet pose checks for the web HUD."""
import base64
import binascii
import hashlib
import math
import threading
from typing import Optional, Sequence

from server.core.config import settings

FACE_MATCH_THRESHOLD = 0.39  # cosine similarity for pickup matching (SFace default: 0.363)
FACE_ENROLL_SAME_PERSON_THRESHOLD = 0.25  # looser threshold when comparing front vs left/right/up/down poses

POSE_LABELS_VI = {
    "front": "Nhìn thẳng",
    "left": "Quay trái",
    "right": "Quay phải",
    "up": "Ngẩng lên",
    "down": "Cúi xuống",
}

_camera_lock = threading.Lock()
_cached_camera_key = None
_cached_camera = None
_cached_model_id_key = None
_cached_model_id = None


def get_expected_model_id() -> str:
    """Return SHA-256 of the configured SFace ONNX model without loading OpenCV."""
    global _cached_model_id_key, _cached_model_id
    sface_path = settings.resolve_path(settings.FACE_SFACE)
    key = str(sface_path)
    with _camera_lock:
        if _cached_model_id is not None and _cached_model_id_key == key:
            return _cached_model_id
        if not sface_path.is_file():
            raise RuntimeError(
                "Chưa có model Face ID (YuNet/SFace). Hãy chạy ./scripts/setup.sh trên Pi để tự động tải model."
            )
        digest = hashlib.sha256(sface_path.read_bytes()).hexdigest()
        _cached_model_id = digest
        _cached_model_id_key = key
        return digest


def validate_probe_embedding(embedding: Sequence[float], model_id: Optional[str]):
    """Validate a 128-D SFace embedding pre-extracted by Edge (avoids double inference on Pi)."""
    import numpy as np

    expected = get_expected_model_id()
    if not model_id or model_id != expected:
        raise ValueError("Model Face ID trên tủ không khớp với Server.")
    if not isinstance(embedding, Sequence) or len(embedding) != 128:
        raise ValueError("Vector khuôn mặt không hợp lệ (cần đúng 128 chiều).")
    if any(not isinstance(v, (int, float)) or not math.isfinite(float(v)) for v in embedding):
        raise ValueError("Vector khuôn mặt chứa giá trị không hợp lệ.")
    vec = np.asarray(embedding, dtype=np.float32).reshape(128)
    norm = float(np.linalg.norm(vec))
    if not math.isfinite(norm) or norm <= 0.0:
        raise ValueError("Vector khuôn mặt không hợp lệ.")
    return expected, vec / norm


def _get_face_camera():
    """Returns a cached FaceCamera instance (avoids reloading the 38MB SFace ONNX on every frame)."""
    global _cached_camera_key, _cached_camera
    from edge.cv.face_verify import FaceCamera, cv2

    yunet_path = settings.resolve_path(settings.FACE_YUNET)
    sface_path = settings.resolve_path(settings.FACE_SFACE)
    key = (str(yunet_path), str(sface_path))

    with _camera_lock:
        if _cached_camera is not None and _cached_camera_key == key:
            return _cached_camera
        try:
            if not yunet_path.is_file() or not sface_path.is_file():
                raise FileNotFoundError(f"Missing ONNX models: {yunet_path}, {sface_path}")
            cam = FaceCamera(yunet_path, sface_path)
        except (KeyError, OSError, cv2.error) as exc:
            raise RuntimeError(
                "Chưa có model Face ID (YuNet/SFace). Hãy chạy ./scripts/setup.sh trên Pi để tự động tải model."
            ) from exc
        _cached_camera = cam
        _cached_camera_key = key
        return cam


def _decode_jpeg_data_url(image: str, pose: str):
    from edge.cv.face_verify import cv2, np

    label = POSE_LABELS_VI.get(pose, pose)
    if not isinstance(image, str) or len(image) > 1_400_000 or not image.startswith("data:image/jpeg;base64,"):
        raise ValueError(f"{label}: định dạng ảnh JPEG không hợp lệ.")
    try:
        encoded = base64.b64decode(image.split(",", 1)[1], validate=True)
        frame = cv2.imdecode(np.frombuffer(encoded, np.uint8), cv2.IMREAD_COLOR)
    except (binascii.Error, cv2.error) as exc:
        raise ValueError(f"{label}: không thể giải mã ảnh camera.") from exc
    if frame is None:
        raise ValueError(f"{label}: ảnh camera bị trống.")
    return frame


def _translate_reason_vi(reason: str, required_pose: str) -> str:
    """Translates FaceCamera._inspect English messages into actionable Vietnamese guidance."""
    if not reason:
        return f"Đã khớp góc {POSE_LABELS_VI.get(required_pose, required_pose)}!"
    if "No face detected" in reason:
        return "Không tìm thấy khuôn mặt trong khung hình"
    if "exactly one face" in reason:
        return "Đưa đúng 1 khuôn mặt vào giữa khung"
    if "more directly" in reason:
        return "Hãy nhìn thẳng về phía camera hơn một chút"
    if "Move a little closer" in reason:
        return "Đưa mặt lại gần camera hơn một chút"
    if "whole face in the frame" in reason:
        return "Giữ toàn bộ khuôn mặt nằm gọn trong khung"
    if "eyes, nose and mouth" in reason:
        return "Giữ rõ 2 mắt, mũi và miệng"
    if "without turning sideways" in reason:
        return "Giữ mặt hướng thẳng, không quay ngang"
    if "closer to neutral" in reason:
        return "Nghiêng nhẹ lại một chút (hơi quá góc)"
    if "Raise your chin" in reason:
        return "Ngẩng cằm lên cao hơn một chút"
    if "Lower your chin" in reason:
        return "Cúi cằm xuống thấp hơn một chút"
    if "Adjust the lighting" in reason:
        return "Điều chỉnh ánh sáng trên khuôn mặt (tránh quá tối/chói)"
    if "Image blurred" in reason:
        return "Ảnh hơi mờ — hãy giữ yên đầu"
    if reason.startswith("Detected pose:"):
        target_hints = {
            "front": "Hãy nhìn thẳng trực diện vào camera",
            "left": "Hãy quay mặt sang TRÁI thêm một chút",
            "right": "Hãy quay mặt sang PHẢI thêm một chút",
            "up": "Hãy ngẩng nhẹ cằm LÊN TRÊN",
            "down": "Hãy cúi nhẹ cằm XUỐNG DƯỚI",
        }
        return target_hints.get(required_pose, reason)
    return reason


def inspect_single_angle(pose: str, image: str, neutral_pitch: Optional[float] = None) -> dict:
    """Validates a single camera frame against YuNet + pose rules and returns mirrored HUD nose coordinates."""
    from edge.cv.face_verify import POSE_PROMPTS, classify_pose, pose_geometry

    if pose not in POSE_PROMPTS:
        raise ValueError("Góc chụp không hợp lệ (cần: front, left, right, up, down).")

    frame = _decode_jpeg_data_url(image, pose)
    camera = _get_face_camera()
    height, width = frame.shape[:2]

    nose_x = None
    nose_y = None
    detected_pose = None
    computed_pitch = neutral_pitch

    # Run detection + inspection inside lock (cv2.FaceDetectorYN is not thread-safe)
    with _camera_lock:
        camera.detector.setInputSize((width, height))
        _, faces = camera.detector.detect(frame)
        if faces is not None and len(faces) == 1:
            face = faces[0]
            # Landmark index 2 is nose tip (x=face[8], y=face[9]); mirror X for selfie HUD (400x300)
            nose_x = round(400.0 - (float(face[8]) / max(1, width)) * 400.0, 1)
            nose_y = round((float(face[9]) / max(1, height)) * 300.0, 1)
            geom = pose_geometry(face[4:14].reshape(5, 2))
            if geom is not None:
                detected_pose = classify_pose(geom[0], geom[1], neutral_pitch)

        sample, reason = camera._inspect(frame, pose, neutral_pitch)

    if sample is not None:
        matched_pose, _, pitch = sample
        if pose == "front":
            computed_pitch = float(pitch)
        return {
            "valid": True,
            "pose": pose,
            "detected_pose": matched_pose,
            "neutral_pitch": computed_pitch,
            "nose_x": nose_x,
            "nose_y": nose_y,
            "message": f"Đã khớp góc {POSE_LABELS_VI.get(pose, pose)}!",
        }

    return {
        "valid": False,
        "pose": pose,
        "detected_pose": detected_pose,
        "neutral_pitch": computed_pitch,
        "nose_x": nose_x,
        "nose_y": nose_y,
        "message": _translate_reason_vi(reason, pose),
    }


def extract_probe_vector(image: str):
    """Extracts a single SFace unit embedding from a locker pickup camera image (single-look)."""
    frame = _decode_jpeg_data_url(image, "front")
    camera = _get_face_camera()
    with _camera_lock:
        sample, reason = camera._inspect(frame, required_pose=None, neutral_pitch=None, relaxed=True)
    if sample is None:
        raise ValueError(_translate_reason_vi(reason, "front"))
    _, vector, _ = sample
    return camera.model_id, vector


def score_against_enrolled(enrolled_data: dict, model_id: str, probe_vectors) -> float:
    """Computes best cosine similarity between probe vector(s) and a user's multi-angle enrolled gallery + centroid."""
    from edge.cv.face_verify import np, unit

    if not isinstance(enrolled_data, dict) or not probe_vectors:
        return -1.0

    gallery = []
    for entry in enrolled_data.values():
        if not isinstance(entry, dict):
            continue
        if entry.get("model_id") != model_id:
            continue
        emb = entry.get("embedding")
        if emb is None:
            continue
        try:
            gallery.append(unit(emb))
        except ValueError:
            continue

    if not gallery:
        return -1.0

    candidates = list(gallery)
    if len(gallery) > 1:
        try:
            candidates.append(unit(np.mean(gallery, axis=0)))
        except ValueError:
            pass

    probe_scores = [
        max(float(candidate @ probe) for candidate in candidates)
        for probe in probe_vectors
    ]
    return float(min(probe_scores)) if len(probe_scores) > 1 else float(probe_scores[0])


def extract_templates(angles):
    from edge.cv.face_verify import POSE_PROMPTS

    if set(angles) != set(POSE_PROMPTS):
        raise ValueError("Vui lòng cung cấp đủ 5 góc: Nhìn thẳng, Quay trái, Quay phải, Ngẩng lên, Cúi xuống.")
    camera = _get_face_camera()
    neutral_pitch = None
    templates = {}
    with _camera_lock:
        for pose in POSE_PROMPTS:
            frame = _decode_jpeg_data_url(angles[pose], pose)
            sample, reason = camera._inspect(frame, pose, neutral_pitch)
            if sample is None:
                label = POSE_LABELS_VI.get(pose, pose)
                raise ValueError(f"Góc {label}: {_translate_reason_vi(reason, pose)}")
            _, vector, pitch = sample
            if pose == "front":
                neutral_pitch = pitch
            templates[pose] = vector
    return camera.model_id, templates
