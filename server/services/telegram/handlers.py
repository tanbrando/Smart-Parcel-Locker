"""Telegram bot business logic (no telegram library dependency): linking, queries, screenshot upload."""
import logging
import time
from typing import Any, Callable, Dict, Optional, Tuple

from sqlalchemy.orm import Session

from contracts.schemas import LockerStatus, OrderStatus, compute_fill_percent
from server.db.models import Locker, Order, User
from server.db.session import SessionLocal
from server.services.ocr_service import ScreenshotOcrService
from server.services.parcel_service import OrderAlreadyProcessed, register_order
from server.services.telegram.templates import TelegramTemplates

logger = logging.getLogger("server.services.telegram.handlers")

MEDIA_GROUP_TTL_SEC = 60.0
PROCESSED_MEDIA_GROUPS: Dict[str, float] = {}


def _cleanup_old_media_groups() -> None:
    now = time.time()
    for key in [k for k, ts in PROCESSED_MEDIA_GROUPS.items() if now - ts > MEDIA_GROUP_TTL_SEC]:
        PROCESSED_MEDIA_GROUPS.pop(key, None)


def _user_by_chat(db: Session, chat_id: int) -> Optional[User]:
    return db.query(User).filter(User.telegram_chat_id == chat_id).first()


# ---------------------------------------------------------------- account linking

def link_user_to_chat(db: Session, user_id: int, chat_id: int) -> Tuple[bool, str]:
    """Link an account to this chat; refuses if either side is already bound elsewhere."""
    linked = _user_by_chat(db, chat_id)
    if linked and linked.id != user_id:
        return False, TelegramTemplates.rebinding_conflict_device_already_linked(linked.id, linked.full_name)

    user = db.get(User, user_id)
    if not user:
        return False, TelegramTemplates.user_not_found(user_id)
    if user.telegram_chat_id and user.telegram_chat_id != chat_id:
        return False, TelegramTemplates.rebinding_conflict_account_already_taken()

    user.telegram_chat_id = chat_id
    db.commit()
    return True, TelegramTemplates.activation_success(user.id, user.full_name, user.phone)


def unlink_chat(db: Session, chat_id: int) -> Tuple[bool, str]:
    user = _user_by_chat(db, chat_id)
    if not user:
        return False, TelegramTemplates.unlink_unlinked_device()
    user.telegram_chat_id = None
    db.commit()
    return True, TelegramTemplates.unlink_success(user.id, user.full_name)


# ---------------------------------------------------------------- queries

def get_user_orders_summary(db: Session, chat_id: int) -> str:
    user = _user_by_chat(db, chat_id)
    if not user:
        return TelegramTemplates.unactivated_prompt()
    orders = db.query(Order).filter(Order.user_id == user.id).order_by(Order.created_at.desc()).all()
    if not orders:
        return TelegramTemplates.no_orders()
    by_status = {status: [o for o in orders if o.status == status] for status in OrderStatus}
    return TelegramTemplates.orders_summary(
        user.full_name, by_status[OrderStatus.STORED], by_status[OrderStatus.REGISTERED], by_status[OrderStatus.COLLECTED]
    )


def check_order_detail(db: Session, chat_id: int, tracking_number: str) -> str:
    user = _user_by_chat(db, chat_id)
    if not user:
        return "❌ Bạn chưa kích hoạt tài khoản. Vui lòng nhập `/link <user_id>` trước."

    code = tracking_number.strip().upper()
    order = db.query(Order).filter(Order.user_id == user.id, Order.tracking_number.ilike(f"%{code}%")).first()
    if not order:
        return TelegramTemplates.order_not_found(code)

    return TelegramTemplates.order_detail(
        tracking_number=order.tracking_number,
        order_code=order.order_code,
        status_value=order.status.value,
        locker_info=f"Ngăn tủ số #{order.locker.locker_number}" if order.locker else "Chưa xếp tủ",
        otp_info=f"`{order.otp_code}`" if order.otp_code else "Chưa có (Chờ shipper giao)",
        expected_weight=order.expected_weight,
        created_at_str=order.created_at.strftime("%H:%M %d/%m/%Y") if order.created_at else "-",
    )


def get_lockers_summary(db: Session) -> str:
    lockers = db.query(Locker).order_by(Locker.locker_number).all()
    lines = [
        f"• Ngăn #{l.locker_number}: *{l.status.value}* "
        f"({compute_fill_percent(l.status, l.current_distance_cm, l.empty_distance_cm)}% đầy)"
        for l in lockers
    ]
    empty = sum(1 for l in lockers if l.status == LockerStatus.EMPTY)
    return TelegramTemplates.lockers_summary(empty, len(lockers), lines)


def get_user_profile(db: Session, chat_id: int) -> str:
    user = _user_by_chat(db, chat_id)
    if not user:
        return "❌ Bạn chưa liên kết tài khoản nào. Hãy liên hệ Admin nhận User ID và gõ `/link <user_id>`."
    return TelegramTemplates.user_profile(
        user_id=user.id,
        full_name=user.full_name,
        phone=user.phone,
        phone_last4=user.phone_last4,
        chat_id=user.telegram_chat_id,
    )


def get_help_message() -> str:
    return TelegramTemplates.help_message()


# ---------------------------------------------------------------- screenshot upload

def process_incoming_photo(
    db: Session,
    chat_id: int,
    photo_bytes: bytes,
    filename: str = "",
    media_group_id: Optional[str] = None,
) -> Tuple[bool, str]:
    """Register an order from a shop screenshot. Only the first photo of an album is processed."""
    _cleanup_old_media_groups()
    if media_group_id:
        if media_group_id in PROCESSED_MEDIA_GROUPS:
            return False, "duplicate_album_ignored"
        PROCESSED_MEDIA_GROUPS[media_group_id] = time.time()

    user = _user_by_chat(db, chat_id)
    if not user:
        return False, TelegramTemplates.photo_upload_unlinked()

    parsed = ScreenshotOcrService.parse_screenshot(photo_bytes, filename=filename)
    try:
        order, created = register_order(
            db, user, parsed["tracking_number"], parsed.get("order_code"), parsed.get("expected_weight", 520)
        )
    except OrderAlreadyProcessed as exc:
        return False, f"⚠️ Đơn hàng với mã vận đơn `{exc.order.tracking_number}` đã ở trạng thái *{exc.order.status.value}*."

    template = TelegramTemplates.order_registered_success if created else TelegramTemplates.order_updated_success
    return True, template(order.tracking_number, order.order_code, user.full_name, order.expected_weight)


# ---------------------------------------------------------------- command dispatcher

def _link_command(example: str) -> Callable[[Session, int, str], Tuple[bool, str]]:
    def handler(db: Session, chat_id: int, arg: str) -> Tuple[bool, str]:
        if not arg.isdigit():
            return False, f"❌ Mã User ID phải là số nguyên (ví dụ: `{example}`)."
        return link_user_to_chat(db, int(arg), chat_id)
    return handler


def _start(db: Session, chat_id: int, arg: str) -> Tuple[bool, str]:
    if arg:
        return _link_command("/start 3")(db, chat_id, arg)
    user = _user_by_chat(db, chat_id)
    if user:
        return True, TelegramTemplates.start_already_linked(user.full_name, user.id)
    return False, TelegramTemplates.start_unlinked_prompt()


def _link(db: Session, chat_id: int, arg: str) -> Tuple[bool, str]:
    if not arg:
        return False, "⚠️ Vui lòng nhập kèm User ID (ví dụ: `/link 3`)."
    return _link_command("/link 3")(db, chat_id, arg)


def _check(db: Session, chat_id: int, arg: str) -> Tuple[bool, str]:
    if not arg:
        return False, "⚠️ Vui lòng nhập mã vận đơn cần tra cứu (ví dụ: `/check SPXVN048291048`)."
    return True, check_order_detail(db, chat_id, arg)


COMMANDS: Dict[str, Callable[[Session, int, str], Tuple[bool, str]]] = {
    "/start": _start,
    "/link": _link,
    "/unlink": lambda db, chat_id, _: unlink_chat(db, chat_id),
    "/orders": lambda db, chat_id, _: (True, get_user_orders_summary(db, chat_id)),
    "/status": lambda db, chat_id, _: (True, get_user_orders_summary(db, chat_id)),
    "/check": _check,
    "/lockers": lambda db, _chat, _arg: (True, get_lockers_summary(db)),
    "/profile": lambda db, chat_id, _: (True, get_user_profile(db, chat_id)),
    "/help": lambda _db, _chat, _arg: (True, get_help_message()),
}


def process_simulated_command(
    chat_id: int,
    text: str,
    photo_bytes: Optional[bytes] = None,
    filename: str = "",
    media_group_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Entry point shared by the live bot, the webhook and the simulator endpoint."""
    with SessionLocal() as db:
        if photo_bytes is not None:
            success, response = process_incoming_photo(db, chat_id, photo_bytes, filename, media_group_id)
        else:
            command, _, arg = text.strip().partition(" ")
            handler = COMMANDS.get(command.lower())
            success, response = (
                handler(db, chat_id, arg.strip()) if handler else (False, TelegramTemplates.invalid_command())
            )
    return {"success": success, "response": response}
