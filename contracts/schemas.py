"""Shared Pydantic contracts between edge, server and web."""
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_EMPTY_DISTANCE_CM = 35.0


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- Enums

class UserRole(str, Enum):
    USER = "USER"
    ADMIN = "ADMIN"


class LockerStatus(str, Enum):
    EMPTY = "EMPTY"
    OCCUPIED = "OCCUPIED"
    MAINTENANCE = "MAINTENANCE"


class OrderStatus(str, Enum):
    REGISTERED = "REGISTERED"
    STORED = "STORED"
    COLLECTED = "COLLECTED"
    REJECTED = "REJECTED"


class AccessAction(str, Enum):
    SHIPPER_SCAN = "SHIPPER_SCAN"
    DOOR_OPEN = "DOOR_OPEN"
    SENSOR_CHECK_FAIL = "SENSOR_CHECK_FAIL"
    OTP_FAIL = "OTP_FAIL"
    COLLECTED = "COLLECTED"
    FACE_ENROLLED = "FACE_ENROLLED"
    FACE_AUTH_TOGGLE = "FACE_AUTH_TOGGLE"


class SystemState(str, Enum):
    IDLE = "IDLE"
    SCANNING = "SCANNING"
    VERIFYING = "VERIFYING"
    UNLOCKED_DEPOSIT = "UNLOCKED_DEPOSIT"
    CHECKING_OCCUPANCY = "CHECKING_OCCUPANCY"
    DEPOSIT_CONFIRMED = "DEPOSIT_CONFIRMED"
    KEYPAD_INPUT = "KEYPAD_INPUT"
    RETRIEVING = "RETRIEVING"
    ERROR = "ERROR"


class LockState(str, Enum):
    LOCKED = "LOCKED"
    UNLOCKED = "UNLOCKED"


class LockDecision(str, Enum):
    LOCKED = "LOCKED"
    EMPTY_NOT_LOCKED = "EMPTY_NOT_LOCKED"


# ---------------------------------------------------------------- Edge-internal results

class OccupancyResult(BaseModel):
    occupied: bool
    distance_cm: Optional[float] = None
    baseline_cm: float
    confidence: float = Field(1.0, ge=0.0, le=1.0)
    error: Optional[str] = Field(None, description="e.g. SENSOR_TIMEOUT")
    timestamp: datetime = Field(default_factory=_utcnow)


class ScanResult(BaseModel):
    tracking_number: Optional[str] = None
    raw_text: str = ""
    barcode_type: Optional[str] = None
    weight_declared: Optional[float] = Field(None, description="Weight printed on the waybill, grams")
    order_code: Optional[str] = None
    phone_last4: Optional[str] = None
    captured_frame_path: str = ""
    error_code: Optional[str] = Field(None, description="NO_CODE_FOUND | TIMEOUT | CAMERA_ERROR")
    confidence: float = Field(1.0, ge=0.0, le=1.0)
    timestamp: datetime = Field(default_factory=_utcnow)

    @property
    def success(self) -> bool:
        return bool(self.tracking_number)


# ---------------------------------------------------------------- Edge <-> Server (/api/v1/pi)

class PackageVerificationRequest(BaseModel):
    tracking_number: Optional[str] = None
    ocr_weight: int = Field(0, description="Weight read from the waybill, grams")
    recipient_phone_last4: Optional[str] = None
    order_code: Optional[str] = None


class PackageVerificationResponse(BaseModel):
    action: str = Field("REJECT", description="UNLOCK_DOOR | REJECT")
    locker_number: Optional[int] = None
    order_id: Optional[int] = None
    customer_name: Optional[str] = None
    reason: Optional[str] = None
    message: str = ""

    @property
    def is_allowed(self) -> bool:
        return self.action == "UNLOCK_DOOR" and self.locker_number is not None


class DepositConfirmationRequest(BaseModel):
    order_id: int
    locker_number: int
    distance_cm: Optional[float] = Field(None, description="HC-SR04 reading after the door closed")
    empty_distance_cm: Optional[float] = Field(None, description="Reading captured before the door opened")
    image_base64: Optional[str] = None


class DepositConfirmationResponse(BaseModel):
    success: bool
    status: OrderStatus
    otp_generated: str = ""
    distance_cm: Optional[float] = None
    parcel_detected: bool = True


class OtpVerificationRequest(BaseModel):
    otp_code: str


class OtpVerificationResponse(BaseModel):
    """Pickup decision, shared by OTP and Face ID verification."""
    valid: bool = False
    locker_number: Optional[int] = None
    order_id: Optional[int] = None
    remaining_attempts: Optional[int] = None
    is_locked: Optional[bool] = None
    message: str = ""


class PickupConfirmationRequest(BaseModel):
    order_id: int
    locker_number: int
    parcel_taken: bool = True
    distance_cm: Optional[float] = Field(None, description="HC-SR04 reading after pickup attempt")
    empty_distance_cm: Optional[float] = Field(None, description="Empty locker baseline distance")


class PickupConfirmationResponse(BaseModel):
    success: bool
    status: OrderStatus
    parcel_taken: bool = True
    distance_cm: Optional[float] = None
    message: str = ""


class FacePickupRequest(BaseModel):
    user_id: Optional[int] = Field(None, description="Claimed account; omit for 1:N matching")
    image: Optional[str] = Field(None, description="Single JPEG data URL from the locker camera")
    angles: Optional[Dict[str, str]] = Field(None, description="Pose -> JPEG data URL (multi-angle probe)")
    embedding: Optional[List[float]] = Field(None, description="Pre-extracted 128-D SFace unit vector from Edge")
    model_id: Optional[str] = Field(None, description="SHA-256 of SFace ONNX model used by Edge")


# ---------------------------------------------------------------- Users & auth

class UserCreateRequest(BaseModel):
    full_name: str
    phone: str
    password: Optional[str] = "123456"
    role: UserRole = UserRole.USER


class UserResponse(BaseModel):
    id: int
    full_name: str
    phone: str
    phone_last4: str
    role: UserRole = UserRole.USER
    face_auth_enabled: bool = False
    face_registered: bool = False
    face_angles_enrolled: List[str] = Field(default_factory=list)
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class LoginRequest(BaseModel):
    phone: str
    password: str


class LoginResponse(BaseModel):
    success: bool
    token: str
    user: UserResponse
    redirect_url: str


class FaceToggleRequest(BaseModel):
    user_id: int
    enabled: bool


class FaceEnrollMultiAngleRequest(BaseModel):
    user_id: int
    angles: Dict[str, str] = Field(..., description="front/left/right/up/down -> JPEG data URL")


class FaceCheckAngleRequest(BaseModel):
    pose: str = Field(..., description="front | left | right | up | down")
    image: str = Field(..., description="JPEG data URL")
    neutral_pitch: Optional[float] = Field(None, description="Pitch captured on the front pose")


class FaceCheckAngleResponse(BaseModel):
    valid: bool
    pose: str
    detected_pose: Optional[str] = None
    neutral_pitch: Optional[float] = None
    nose_x: Optional[float] = None
    nose_y: Optional[float] = None
    message: str


class FaceEnrollResponse(BaseModel):
    success: bool
    user_id: int
    face_auth_enabled: bool
    face_registered: bool
    enrolled_angles: List[str] = Field(default_factory=list)
    message: str


# ---------------------------------------------------------------- Orders, lockers, logs

class ScreenshotRegisterData(BaseModel):
    order_id: int
    tracking_number: Optional[str] = None
    order_code: Optional[str] = None
    detected_recipient: str
    status: OrderStatus
    message: str


class ScreenshotRegisterResponse(BaseModel):
    success: bool
    data: ScreenshotRegisterData


class UserNotificationItem(BaseModel):
    order_id: int
    tracking_number: str
    order_code: Optional[str] = None
    locker_number: Optional[int] = None
    otp_code: Optional[str] = None
    status: OrderStatus
    delivered_at: Optional[datetime] = None
    collected_at: Optional[datetime] = None
    shared_locker_count: int = 1
    message: str


class OrderResponse(BaseModel):
    id: int
    user_id: int
    locker_id: Optional[int] = None
    locker_number: Optional[int] = None
    tracking_number: Optional[str] = None
    order_code: Optional[str] = None
    expected_weight: int = 0
    measured_distance_cm: Optional[float] = None
    otp_code: Optional[str] = None
    otp_expires_at: Optional[datetime] = None
    status: OrderStatus
    screenshot_url: Optional[str] = None
    delivered_photo_url: Optional[str] = None
    created_at: datetime
    delivered_at: Optional[datetime] = None
    collected_at: Optional[datetime] = None
    recipient_name: Optional[str] = None
    recipient_phone: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


def compute_fill_percent(status: LockerStatus, current_cm: Optional[float], empty_cm: Optional[float]) -> int:
    """Fill level from the ultrasonic distance; an OCCUPIED locker shows at least 5%."""
    if status == LockerStatus.EMPTY:
        return 0
    empty = empty_cm if empty_cm and empty_cm > 0 else DEFAULT_EMPTY_DISTANCE_CM
    current = current_cm if current_cm is not None else empty
    floor = 5 if status == LockerStatus.OCCUPIED else 0
    return max(floor, min(100, round((empty - current) / empty * 100)))


class LockerInfo(BaseModel):
    id: int
    locker_number: int
    current_distance_cm: Optional[float] = DEFAULT_EMPTY_DISTANCE_CM
    empty_distance_cm: float = DEFAULT_EMPTY_DISTANCE_CM
    fill_percent: int = 0
    status: LockerStatus
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="after")
    def _fill(self):
        self.fill_percent = compute_fill_percent(self.status, self.current_distance_cm, self.empty_distance_cm)
        return self


class AccessLogResponse(BaseModel):
    id: int
    locker_id: Optional[int] = None
    order_id: Optional[int] = None
    action: str
    details: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
