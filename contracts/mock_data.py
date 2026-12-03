"""Mock fixtures for offline emulation and tests."""
from datetime import datetime, timezone

from contracts.schemas import (
    DepositConfirmationResponse,
    LockerInfo,
    LockerStatus,
    OrderResponse,
    OrderStatus,
    OtpVerificationResponse,
    PackageVerificationResponse,
    ScanResult,
)

_NOW = datetime.now(timezone.utc)

MOCK_SCAN_VALID_SPX = ScanResult(
    tracking_number="SPXVN048291048",
    raw_text="SPX Express - SPXVN048291048 - Khoi luong: 520g",
    barcode_type="CODE128",
    weight_declared=520.0,
    confidence=0.98,
)

MOCK_SCAN_VALID_GHN = ScanResult(
    tracking_number="GHN78921820",
    raw_text="Giao Hang Nhanh Tracking: GHN78921820 Weight: 1.2kg",
    barcode_type="QRCODE",
    weight_declared=1200.0,
    confidence=0.95,
)

MOCK_SCAN_UNKNOWN = ScanResult(raw_text="Unreadable label blur blur", confidence=0.2)

MOCK_VERIFY_RESPONSE_SUCCESS = PackageVerificationResponse(
    action="UNLOCK_DOOR",
    locker_number=1,
    order_id=105,
    customer_name="Minh Tấn",
    message="Mở ngăn số 1",
)

MOCK_VERIFY_RESPONSE_REJECT = PackageVerificationResponse(
    action="REJECT",
    reason="ORDER_NOT_FOUND_OR_LOCKER_FULL",
    message="Đơn chưa đăng ký hoặc tủ đã đầy!",
)

MOCK_DEPOSIT_RESPONSE_SUCCESS = DepositConfirmationResponse(
    success=True,
    status=OrderStatus.STORED,
    otp_generated="829104",
    distance_cm=18.0,
)

MOCK_OTP_RESPONSE_SUCCESS = OtpVerificationResponse(
    valid=True,
    locker_number=1,
    order_id=105,
    message="Mã chính xác. Đang mở ngăn số 1.",
)

MOCK_LOCKERS = [
    LockerInfo(id=1, locker_number=1, status=LockerStatus.EMPTY, updated_at=_NOW),
    LockerInfo(id=2, locker_number=2, status=LockerStatus.OCCUPIED, current_distance_cm=22.0, updated_at=_NOW),
    LockerInfo(id=3, locker_number=3, status=LockerStatus.MAINTENANCE, updated_at=_NOW),
    LockerInfo(id=4, locker_number=4, status=LockerStatus.EMPTY, updated_at=_NOW),
]

MOCK_ORDERS = [
    OrderResponse(
        id=101,
        user_id=1,
        tracking_number="SPXVN048291048",
        order_code="2610248K9J2L",
        expected_weight=520,
        status=OrderStatus.REGISTERED,
        created_at=_NOW,
        recipient_name="Nguyễn Minh Tấn",
        recipient_phone="0912343456",
    ),
    OrderResponse(
        id=102,
        user_id=2,
        locker_id=2,
        tracking_number="GHN78921820",
        order_code="189201ABCD",
        expected_weight=800,
        otp_code="582194",
        status=OrderStatus.STORED,
        created_at=_NOW,
        recipient_name="Trần Thị Hoa",
        recipient_phone="0987654321",
    ),
]
