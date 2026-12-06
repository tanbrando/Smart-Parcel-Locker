"""Orders (screenshot registration, queries) and user management for the dashboard."""
from typing import List, Optional, Tuple

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from contracts.schemas import (
    OrderResponse,
    ScreenshotRegisterData,
    ScreenshotRegisterResponse,
    UserCreateRequest,
    UserNotificationItem,
    UserResponse,
    UserRole,
)
from server.core.deps import read_session, require_admin
from server.core.security import hash_password
from server.db.models import Order, User
from server.db.session import get_db
from server.services import parcel_service
from server.services.ocr_service import ScreenshotOcrService

router = APIRouter(prefix="/orders", tags=["Orders"])

DEFAULT_PASSWORD = "123456"


def _to_response(order: Order) -> OrderResponse:
    return OrderResponse.model_validate(order).model_copy(update={
        "locker_number": order.locker.locker_number if order.locker else None,
        "recipient_name": order.user.full_name if order.user else None,
        "recipient_phone": order.user.phone if order.user else None,
    })


def _get_or_404(db: Session, model, obj_id: int, label: str):
    obj = db.get(model, obj_id)
    if not obj:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} not found")
    return obj


def _resolve_uploader(db: Session, user_id: Optional[int]) -> User:
    """Resolve the uploading user by user_id, falling back to the first seeded user."""
    user = db.get(User, user_id) if user_id else None
    user = user or db.query(User).first()
    if not user:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No user found. Provide a valid user_id.")
    return user


@router.post("/register-screenshot", response_model=ScreenshotRegisterResponse, status_code=status.HTTP_201_CREATED)
def register_order_from_screenshot(
    image: UploadFile = File(...),
    user_id: Optional[int] = Form(None),
    expected_weight: Optional[int] = Form(None),
    db: Session = Depends(get_db),
):
    user = _resolve_uploader(db, user_id)
    parsed = ScreenshotOcrService.parse_screenshot(image.file.read(), filename=image.filename or "")
    weight = expected_weight if expected_weight is not None else parsed.get("expected_weight", 500)
    try:
        order, created = parcel_service.register_order(
            db,
            user,
            parsed["tracking_number"],
            parsed.get("order_code"),
            weight,
            screenshot_url=f"uploads/{image.filename}" if image.filename else None,
        )
    except parcel_service.OrderAlreadyProcessed as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Đơn hàng với mã vận đơn {exc.order.tracking_number} đã ở trạng thái {exc.order.status.value}.",
        ) from exc

    return ScreenshotRegisterResponse(
        success=True,
        data=ScreenshotRegisterData(
            order_id=order.id,
            tracking_number=order.tracking_number,
            order_code=order.order_code,
            detected_recipient=user.full_name,
            status=order.status,
            message=(
                "Đã lưu đơn hàng. Tủ sẽ tự nhận diện khi Shipper giao đến!"
                if created
                else "Đơn hàng đã được cập nhật lại thông tin đăng ký!"
            ),
        ),
    )


@router.get("", response_model=List[OrderResponse])
def list_orders(user_id: Optional[int] = None, db: Session = Depends(get_db)):
    query = db.query(Order)
    if user_id is not None:
        query = query.filter(Order.user_id == user_id)
    return [_to_response(o) for o in query.order_by(Order.created_at.desc()).all()]


@router.get("/user/{user_id}/notifications", response_model=List[UserNotificationItem])
def get_user_notifications(user_id: int, db: Session = Depends(get_db)):
    _get_or_404(db, User, user_id, "User")
    return parcel_service.user_notifications(db, user_id)


@router.get("/users", response_model=List[UserResponse])
def list_users(db: Session = Depends(get_db)):
    return db.query(User).all()


@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreateRequest,
    db: Session = Depends(get_db),
    session: Optional[Tuple[int, str]] = Depends(read_session),
):
    """Anyone may create a USER; creating an ADMIN requires an admin session."""
    if payload.role != UserRole.USER:
        if not session:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ Quản trị viên (ADMIN) mới được tạo tài khoản quản trị.")
        require_admin(session=session, db=db)

    phone = payload.phone.strip()
    user = User(
        full_name=payload.full_name.strip(),
        phone=phone,
        phone_last4=phone[-4:],
        role=payload.role.value,
        password_hash=hash_password((payload.password or "").strip() or DEFAULT_PASSWORD),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.get("/{order_id}", response_model=OrderResponse)
def get_order_by_id(order_id: int, db: Session = Depends(get_db)):
    return _to_response(_get_or_404(db, Order, order_id, "Order"))
