"""Login, session lookup and 5-angle Face ID enrollment."""
import json
from typing import Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from contracts.schemas import (
    AccessAction,
    FaceCheckAngleRequest,
    FaceCheckAngleResponse,
    FaceEnrollMultiAngleRequest,
    FaceEnrollResponse,
    FaceToggleRequest,
    LoginRequest,
    LoginResponse,
    UserResponse,
    UserRole,
)
from server.core.deps import ensure_self, read_session
from server.core.security import create_session_token, verify_password
from server.db.models import AccessLog, User
from server.db.session import get_db
from server.services.face import FACE_ENROLL_SAME_PERSON_THRESHOLD, extract_templates, inspect_single_angle

router = APIRouter(prefix="/auth", tags=["Authentication & Face ID"])

REQUIRED_FACE_ANGLES = ("front", "left", "right", "up", "down")


def _serialize_user(user: User) -> UserResponse:
    return UserResponse.model_validate(user).model_copy(update={
        "role": UserRole.ADMIN if user.role == UserRole.ADMIN.value else UserRole.USER,
        "face_auth_enabled": bool(user.face_auth_enabled),
        "face_registered": bool(user.face_registered),
    })


def _face_status(user: User, message: str) -> FaceEnrollResponse:
    return FaceEnrollResponse(
        success=True,
        user_id=user.id,
        face_auth_enabled=bool(user.face_auth_enabled),
        face_registered=bool(user.face_registered),
        enrolled_angles=user.face_angles_enrolled,
        message=message,
    )


def _get_user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy người dùng.")
    return user


def _face_errors_to_http(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.phone == payload.phone.strip()).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Số điện thoại hoặc mật khẩu không chính xác.")
    role = user.role or UserRole.USER.value
    return LoginResponse(
        success=True,
        token=create_session_token(user.id, role),
        user=_serialize_user(user),
        redirect_url="/" if role == UserRole.ADMIN.value else "/portal",
    )


@router.get("/me", response_model=UserResponse)
def get_current_user(
    user_id: Optional[int] = None,
    session: Optional[Tuple[int, str]] = Depends(read_session),
    db: Session = Depends(get_db),
):
    resolved_id = session[0] if session else user_id
    if not resolved_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Vui lòng đăng nhập để tiếp tục.")
    return _serialize_user(_get_user(db, resolved_id))


@router.post("/face/toggle", response_model=FaceEnrollResponse)
def toggle_face_auth(
    payload: FaceToggleRequest,
    db: Session = Depends(get_db),
    session: Optional[Tuple[int, str]] = Depends(read_session),
):
    ensure_self(session, payload.user_id)
    user = _get_user(db, payload.user_id)
    if payload.enabled and not user.face_registered:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Bạn cần đăng ký khuôn mặt đa góc độ (5 góc) trước khi kích hoạt."
        )
    user.face_auth_enabled = int(payload.enabled)
    db.add(AccessLog(
        action=AccessAction.FACE_AUTH_TOGGLE.value,
        details=f"User #{user.id} ({user.full_name}) {'enabled' if payload.enabled else 'disabled'} Face ID",
    ))
    db.commit()
    db.refresh(user)
    return _face_status(user, "Đã bật xác thực khuôn mặt." if payload.enabled else "Đã tắt xác thực khuôn mặt.")


@router.post("/face/check-angle", response_model=FaceCheckAngleResponse)
def check_face_angle(payload: FaceCheckAngleRequest):
    """Single-frame YuNet pose check for the guided web enrollment HUD."""
    result = _face_errors_to_http(
        inspect_single_angle, pose=payload.pose, image=payload.image, neutral_pitch=payload.neutral_pitch
    )
    return FaceCheckAngleResponse(**result)


@router.post("/face/enroll", response_model=FaceEnrollResponse)
def enroll_face_multi_angle(
    payload: FaceEnrollMultiAngleRequest,
    db: Session = Depends(get_db),
    session: Optional[Tuple[int, str]] = Depends(read_session),
):
    ensure_self(session, payload.user_id)
    user = _get_user(db, payload.user_id)

    angles = {k: v for k, v in payload.angles.items() if k in REQUIRED_FACE_ANGLES and isinstance(v, str) and v.strip()}
    missing = [a for a in REQUIRED_FACE_ANGLES if a not in angles]
    if missing:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Thiếu dữ liệu góc chụp khuôn mặt: {', '.join(missing)}. Cần đủ 5 góc.",
        )

    model_id, templates = _face_errors_to_http(extract_templates, angles)
    if any(float(templates["front"] @ vector) < FACE_ENROLL_SAME_PERSON_THRESHOLD for vector in templates.values()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Các ảnh đăng ký phải thuộc cùng một người.")

    user.face_data_json = json.dumps(
        {angle: {"model_id": model_id, "embedding": vec.tolist()} for angle, vec in templates.items()},
        ensure_ascii=False,
    )
    user.face_registered = 1
    user.face_auth_enabled = 1
    db.add(AccessLog(
        action=AccessAction.FACE_ENROLLED.value,
        details=f"User #{user.id} ({user.full_name}) enrolled 5-angle Face ID",
    ))
    db.commit()
    db.refresh(user)
    return _face_status(user, "Đăng ký khuôn mặt đa góc độ thành công và đã kích hoạt Face ID!")


@router.get("/face/status/{user_id}", response_model=FaceEnrollResponse)
def get_face_status(user_id: int, db: Session = Depends(get_db)):
    user = _get_user(db, user_id)
    return _face_status(user, "Đã kích hoạt Face ID" if user.face_auth_enabled else "Face ID đang tắt")
