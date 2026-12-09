"""Parcel lifecycle: locker allocation, deposit + OTP issuing, pickup by OTP or Face ID."""
import json
import logging
from datetime import datetime, timezone
from typing import List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from contracts.schemas import (
    AccessAction,
    DEFAULT_EMPTY_DISTANCE_CM,
    DepositConfirmationRequest,
    DepositConfirmationResponse,
    LockerStatus,
    OrderStatus,
    OtpVerificationResponse,
    PackageVerificationRequest,
    PackageVerificationResponse,
    PickupConfirmationRequest,
    PickupConfirmationResponse,
    UserNotificationItem,
)
from server.core.config import settings
from server.core.security import generate_otp, is_otp_expired, otp_rate_limiter
from server.db.models import AccessLog, Locker, Order, User
from server.services.face import FACE_MATCH_THRESHOLD, score_against_enrolled

logger = logging.getLogger("server.services.parcel")

ACTIVE_STATUSES = (OrderStatus.REGISTERED, OrderStatus.STORED)
OTP_GENERATION_ATTEMPTS = 50


def _log(db: Session, action: AccessAction, details: str, locker: Optional[Locker] = None, order: Optional[Order] = None):
    db.add(AccessLog(
        action=action.value,
        details=details,
        locker_id=locker.id if locker else None,
        order_id=order.id if order else None,
    ))


def _label(order: Order) -> str:
    return order.tracking_number or f"ORD-{order.id}"


def _has_other_user_parcel(db: Session, locker: Locker, user_id: int, statuses=ACTIVE_STATUSES) -> bool:
    return db.query(Order.id).filter(
        Order.locker_id == locker.id,
        Order.user_id != user_id,
        Order.status.in_(statuses),
    ).first() is not None


# ---------------------------------------------------------------- registration (web upload)

class OrderAlreadyProcessed(Exception):
    def __init__(self, order: Order):
        super().__init__(f"Order {order.tracking_number} is already {order.status.value}")
        self.order = order


def register_order(
    db: Session,
    user: User,
    tracking_number: str,
    order_code: Optional[str],
    expected_weight: int,
    screenshot_url: Optional[str] = None,
) -> Tuple[Order, bool]:
    """Create a REGISTERED order, or refresh one that is still REGISTERED. Returns (order, created)."""
    normalized_tracking = tracking_number.strip().upper()
    order = db.query(Order).filter(Order.tracking_number == normalized_tracking).first()
    created = order is None
    if created:
        order = Order(tracking_number=normalized_tracking, status=OrderStatus.REGISTERED, screenshot_url=screenshot_url)
        db.add(order)
    elif order.status != OrderStatus.REGISTERED:
        raise OrderAlreadyProcessed(order)
    elif order.user_id != user.id:
        raise OrderAlreadyProcessed(order)
    order.user_id = user.id
    order.order_code = order_code
    order.expected_weight = expected_weight
    db.commit()
    db.refresh(order)
    return order, created


# ---------------------------------------------------------------- courier deposit

def find_registered_order(db: Session, tracking_number: Optional[str], phone_last4: Optional[str]) -> Optional[Order]:
    query = db.query(Order).filter(Order.status == OrderStatus.REGISTERED)
    if tracking_number:
        order = query.filter(Order.tracking_number == tracking_number.strip().upper()).first()
        if order:
            return order
    if phone_last4:
        return (
            query.join(User, Order.user_id == User.id)
            .filter(User.phone_last4 == phone_last4.strip())
            .order_by(Order.created_at.desc())
            .first()
        )
    return None


def allocate_locker(db: Session, order: Order) -> Optional[Locker]:
    """Prefer a locker already holding this user's parcels (if it still has room), else an empty one."""
    same_user = (
        db.query(Locker)
        .join(Order, Order.locker_id == Locker.id)
        .filter(
            Order.user_id == order.user_id,
            Order.id != order.id,
            Order.status.in_(ACTIVE_STATUSES),
            Locker.status != LockerStatus.MAINTENANCE,
        )
        .order_by(Locker.locker_number)
        .all()
    )
    for locker in same_user:
        has_room = locker.current_distance_cm is None or locker.current_distance_cm >= settings.MIN_FREE_DISTANCE_CM
        if has_room and not _has_other_user_parcel(db, locker, order.user_id):
            return locker

    empty = db.query(Locker).filter(Locker.status == LockerStatus.EMPTY).order_by(Locker.locker_number).all()
    # Only STORED parcels physically occupy an EMPTY locker; abandoned REGISTERED scans must not block it.
    return next((l for l in empty if not _has_other_user_parcel(db, l, order.user_id, (OrderStatus.STORED,))), None)


def verify_package(db: Session, req: PackageVerificationRequest) -> PackageVerificationResponse:
    order = find_registered_order(db, req.tracking_number, req.recipient_phone_last4)
    locker = allocate_locker(db, order) if order else None
    if not order or not locker:
        _log(db, AccessAction.SHIPPER_SCAN,
             f"REJECT: tracking={req.tracking_number}, last4={req.recipient_phone_last4}, "
             f"order_found={order is not None}, locker_available={locker is not None}")
        db.commit()
        return PackageVerificationResponse(
            action="REJECT",
            reason="ORDER_NOT_FOUND_OR_LOCKER_FULL",
            message="Đơn chưa đăng ký hoặc tủ đã đầy!",
        )

    order.locker_id = locker.id
    if req.ocr_weight > 0:
        order.expected_weight = req.ocr_weight
    _log(db, AccessAction.SHIPPER_SCAN,
         f"Authorized Locker #{locker.locker_number} for Order #{order.id} ({order.tracking_number})", locker, order)
    db.commit()
    return PackageVerificationResponse(
        action="UNLOCK_DOOR",
        locker_number=locker.locker_number,
        order_id=order.id,
        customer_name=order.user.full_name if order.user else "Khách hàng",
        message=f"Mở ngăn số {locker.locker_number}",
    )


def _issue_otp(db: Session, order: Order, locker: Locker) -> Tuple[str, datetime]:
    """Reuse the user's live OTP for a shared locker; otherwise a fresh code unique among stored parcels."""
    siblings = db.query(Order).filter(
        Order.locker_id == locker.id,
        Order.user_id == order.user_id,
        Order.status == OrderStatus.STORED,
        Order.id != order.id,
        Order.otp_code.isnot(None),
    ).all()
    live = next((o.otp_code for o in siblings if not is_otp_expired(o.otp_expires_at)), None)
    code, expires_at = generate_otp(settings.OTP_LENGTH, settings.OTP_VALID_HOURS)
    if live:
        for sibling in siblings:
            sibling.otp_expires_at = expires_at
        return live, expires_at

    # /verify-otp looks codes up globally, so a duplicate would open someone else's locker.
    for _ in range(OTP_GENERATION_ATTEMPTS):
        clash = db.query(Order.id).filter(
            Order.otp_code == code, Order.status == OrderStatus.STORED, Order.id != order.id
        ).first()
        if not clash:
            break
        code, expires_at = generate_otp(settings.OTP_LENGTH, settings.OTP_VALID_HOURS)
    return code, expires_at


def confirm_deposit(db: Session, req: DepositConfirmationRequest) -> Optional[DepositConfirmationResponse]:
    """Store the parcel and issue an OTP. Returns None when the order/locker pair is not valid."""
    order = db.get(Order, req.order_id)
    locker = db.query(Locker).filter(Locker.locker_number == req.locker_number).first()
    if not order or not locker or order.status != OrderStatus.REGISTERED:
        return None
    if locker.status == LockerStatus.MAINTENANCE:
        return None
    if order.locker_id is not None and order.locker_id != locker.id:
        return None
    if _has_other_user_parcel(db, locker, order.user_id, (OrderStatus.STORED,)):
        return None

    if req.empty_distance_cm and req.empty_distance_cm > 0 and locker.status == LockerStatus.EMPTY:
        locker.empty_distance_cm = req.empty_distance_cm
    reference_cm = req.empty_distance_cm or locker.empty_distance_cm or DEFAULT_EMPTY_DISTANCE_CM
    parcel_detected = req.distance_cm is None or (reference_cm - req.distance_cm) >= 1.0

    otp_code, expires_at = _issue_otp(db, order, locker)
    order.status = OrderStatus.STORED
    order.locker_id = locker.id
    order.measured_distance_cm = req.distance_cm
    order.otp_code = otp_code
    order.otp_expires_at = expires_at
    order.delivered_at = datetime.now(timezone.utc)
    if req.image_base64:
        order.delivered_photo_url = req.image_base64
    if req.distance_cm is not None:
        locker.current_distance_cm = req.distance_cm
    locker.status = LockerStatus.OCCUPIED

    distance_text = f"{req.distance_cm:.1f}cm" if req.distance_cm is not None else "n/a"
    _log(db, AccessAction.DOOR_OPEN,
         f"Parcel stored in Locker #{locker.locker_number}. HC-SR04: {distance_text} "
         f"(reference {reference_cm:.1f}cm), OTP issued", locker, order)
    if not parcel_detected:
        _log(db, AccessAction.SENSOR_CHECK_FAIL,
             f"HC-SR04 saw no change: {distance_text} vs reference {reference_cm:.1f}cm", locker, order)
    db.commit()

    return DepositConfirmationResponse(
        success=True,
        status=OrderStatus.STORED,
        otp_generated=otp_code,
        distance_cm=req.distance_cm,
        parcel_detected=parcel_detected,
    )


# ---------------------------------------------------------------- recipient pickup (2-phase)

def authorize_pickup(
    db: Session, order: Order, candidates: Sequence[Order], verified_message: str = "Mã chính xác"
) -> OtpVerificationResponse:
    """Authorize locker unlock without finalizing COLLECTED until Edge confirms parcel removal."""
    locker = order.locker
    if locker is None:
        return OtpVerificationResponse(valid=False, message="Đơn hàng chưa được gắn ngăn tủ hợp lệ.")
    if locker.status == LockerStatus.MAINTENANCE:
        return OtpVerificationResponse(
            valid=False, message=f"Ngăn số {locker.locker_number} đang bảo trì. Vui lòng liên hệ quản trị viên."
        )
    locker_number = locker.locker_number
    same_locker = [o for o in candidates if o.locker_id == locker.id]
    labels = ", ".join(_label(o) for o in same_locker)
    _log(
        db,
        AccessAction.DOOR_OPEN,
        f"Pickup authorized ({verified_message}) for {len(same_locker)} parcel(s) [{labels}] in Locker #{locker_number}",
        locker,
        order,
    )
    db.commit()
    suffix = f" ({len(same_locker)} kiện hàng)" if len(same_locker) > 1 else ""
    return OtpVerificationResponse(
        valid=True,
        locker_number=locker_number,
        order_id=order.id,
        message=f"{verified_message}. Đang mở ngăn số {locker_number}{suffix}.",
    )


def confirm_pickup(db: Session, req: PickupConfirmationRequest) -> Optional[PickupConfirmationResponse]:
    """Finalize COLLECTED when HC-SR04 confirms the locker is empty; otherwise keep STORED & OTP intact."""
    order = db.get(Order, req.order_id)
    locker = db.query(Locker).filter(Locker.locker_number == req.locker_number).first()
    if not order or not locker or order.status != OrderStatus.STORED or order.locker_id != locker.id:
        return None

    same_user_stored = (
        db.query(Order)
        .filter(
            Order.locker_id == locker.id,
            Order.user_id == order.user_id,
            Order.status == OrderStatus.STORED,
        )
        .order_by(Order.id)
        .all()
    )
    labels = ", ".join(_label(o) for o in same_user_stored)

    if not req.parcel_taken:
        if req.distance_cm is not None:
            locker.current_distance_cm = req.distance_cm
        _log(
            db,
            AccessAction.SENSOR_CHECK_FAIL,
            f"Parcel still detected in Locker #{locker.locker_number} after pickup attempt "
            f"[{labels}] (HC-SR04: {req.distance_cm}cm vs empty {req.empty_distance_cm}cm)",
            locker,
            order,
        )
        db.commit()
        return PickupConfirmationResponse(
            success=False,
            status=OrderStatus.STORED,
            parcel_taken=False,
            distance_cm=req.distance_cm,
            message="Phát hiện hàng vẫn còn trong ngăn. Đơn hàng được giữ nguyên để bạn lấy lại.",
        )

    ids = {o.id for o in same_user_stored}
    claimed = db.query(Order).filter(Order.id.in_(ids), Order.status == OrderStatus.STORED).update(
        {Order.status: OrderStatus.COLLECTED}, synchronize_session=False
    )
    if claimed != len(ids):
        db.rollback()
        return PickupConfirmationResponse(
            success=False,
            status=OrderStatus.COLLECTED,
            parcel_taken=False,
            distance_cm=req.distance_cm,
            message="Parcel pickup already processed.",
        )

    now = datetime.now(timezone.utc)
    for o in same_user_stored:
        o.status = OrderStatus.COLLECTED
        o.collected_at = now
        o.otp_code = None

    remaining = db.query(Order.id).filter(
        Order.locker_id == locker.id, Order.status == OrderStatus.STORED, ~Order.id.in_(ids)
    ).count()
    if remaining == 0:
        if locker.status != LockerStatus.MAINTENANCE:
            locker.status = LockerStatus.EMPTY
        locker.current_distance_cm = locker.empty_distance_cm or DEFAULT_EMPTY_DISTANCE_CM

    _log(
        db,
        AccessAction.COLLECTED,
        f"Collected {len(same_user_stored)} parcel(s) [{labels}] from Locker #{locker.locker_number}",
        locker,
        order,
    )
    db.commit()
    return PickupConfirmationResponse(
        success=True,
        status=OrderStatus.COLLECTED,
        parcel_taken=True,
        distance_cm=req.distance_cm,
        message=f"Đã xác nhận lấy hàng thành công từ ngăn số {locker.locker_number}.",
    )


def verify_otp(db: Session, otp_code: str) -> OtpVerificationResponse:
    """Checks the station-wide rate limit, then authorizes opening the locker holding this OTP."""
    if otp_rate_limiter.is_locked():
        return OtpVerificationResponse(
            remaining_attempts=0,
            is_locked=True,
            message=f"Hệ thống đang bị khóa tạm thời do nhập sai {settings.MAX_OTP_ATTEMPTS} lần. Vui lòng thử lại sau!",
        )

    code = otp_code.strip()
    matches = (
        db.query(Order)
        .filter(Order.otp_code == code, Order.status == OrderStatus.STORED)
        .order_by(Order.id)
        .all()
    )
    if not matches or is_otp_expired(matches[0].otp_expires_at):
        remaining, locked = otp_rate_limiter.record_failure()
        _log(db, AccessAction.OTP_FAIL, f"Invalid OTP '{code}'. Remaining attempts: {remaining}, locked: {locked}")
        db.commit()
        return OtpVerificationResponse(
            remaining_attempts=remaining, is_locked=locked, message=f"Sai OTP! Còn {remaining} lần thử."
        )

    otp_rate_limiter.reset()
    return authorize_pickup(db, matches[0], matches)


def verify_face(db: Session, model_id: str, probes: List, user_id: Optional[int] = None) -> OtpVerificationResponse:
    """1:N (or 1:1 when user_id is given) match against enrolled users, prioritizing users with STORED parcels."""
    query = db.query(User).filter(User.face_auth_enabled == 1, User.face_registered == 1)
    if user_id is not None:
        query = query.filter(User.id == user_id)

    users = query.all()
    stored_user_ids = {
        uid for (uid,) in db.query(Order.user_id).filter(
            Order.status == OrderStatus.STORED, Order.locker_id.isnot(None)
        ).distinct().all()
    }
    users.sort(key=lambda u: (0 if u.id in stored_user_ids else 1, u.id))

    scored: List[Tuple[float, User]] = []
    best_score = -1.0
    best_user_id: Optional[int] = None
    for user in users:
        try:
            score = score_against_enrolled(json.loads(user.face_data_json or "{}"), model_id, probes)
        except (TypeError, ValueError):
            continue
        if score > best_score:
            best_score = score
            best_user_id = user.id
        if score >= FACE_MATCH_THRESHOLD:
            scored.append((score, user))
    if not scored:
        logger.info(
            "Face ID no match (best_score=%.3f, user=#%s, threshold=%.2f)",
            best_score,
            best_user_id,
            FACE_MATCH_THRESHOLD,
        )
        _log(db, AccessAction.OTP_FAIL, f"Face ID no match (best_score={best_score:.3f})")
        db.commit()
        return OtpVerificationResponse(message="Không nhận diện được khuôn mặt phù hợp.")

    scored.sort(key=lambda item: item[0], reverse=True)
    # Only authorize the highest-scoring identity (never fall through to a second user's locker).
    score, user = scored[0]
    stored = (
        db.query(Order)
        .filter(Order.user_id == user.id, Order.status == OrderStatus.STORED, Order.locker_id.isnot(None))
        .order_by(Order.id)
        .all()
    )
    for order in stored:
        if (
            order.locker
            and order.locker.status != LockerStatus.MAINTENANCE
            and not _has_other_user_parcel(db, order.locker, user.id, (OrderStatus.STORED,))
        ):
            logger.info("Face ID matched user #%d (score %.3f) -> locker #%d", user.id, score, order.locker.locker_number)
            return authorize_pickup(db, order, stored, verified_message=f"Face ID ({user.full_name})")

    return OtpVerificationResponse(message=f"Xin chào {user.full_name}, hiện không có kiện hàng nào trong tủ.")


# ---------------------------------------------------------------- user notifications

def user_notifications(db: Session, user_id: int) -> List[UserNotificationItem]:
    orders = (
        db.query(Order)
        .filter(Order.user_id == user_id, Order.status.in_([OrderStatus.STORED, OrderStatus.COLLECTED]))
        .order_by(Order.delivered_at.desc(), Order.created_at.desc())
        .all()
    )
    per_locker = {}
    for o in orders:
        if o.status == OrderStatus.STORED and o.locker_id:
            per_locker[o.locker_id] = per_locker.get(o.locker_id, 0) + 1

    items = []
    for o in orders:
        locker_number = o.locker.locker_number if o.locker else o.locker_id
        shared = per_locker.get(o.locker_id, 1) if o.status == OrderStatus.STORED else 1
        name = o.tracking_number or f"#{o.id}"
        if o.status == OrderStatus.COLLECTED:
            message = f"Đơn {name} đã được nhận thành công từ Ngăn #{locker_number or '-'}."
        elif shared > 1:
            message = f"Đơn {name} đã được giao vào Ngăn #{locker_number} (gộp chung {shared} đơn cùng mã OTP {o.otp_code})."
        else:
            message = f"Đơn {name} đã được giao vào Ngăn #{locker_number}. Mã OTP: {o.otp_code}."
        items.append(UserNotificationItem(
            order_id=o.id,
            tracking_number=_label(o),
            order_code=o.order_code,
            locker_number=locker_number,
            otp_code=o.otp_code,
            status=o.status,
            delivered_at=o.delivered_at,
            collected_at=o.collected_at,
            shared_locker_count=shared,
            message=message,
        ))
    return items
