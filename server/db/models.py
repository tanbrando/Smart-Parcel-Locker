"""SQLAlchemy ORM models.

Weight columns (lockers.current_weight/max_weight, orders.actual_weight) are left over from the
load-cell design. They are kept so existing SQLite files keep working, but nothing writes them now.
"""
import json
from datetime import datetime, timezone
from sqlalchemy import (
    Column,
    String,
    Integer,
    Float,
    BigInteger,
    Text,
    DateTime,
    ForeignKey,
    Enum as SAEnum,
)
from sqlalchemy.orm import relationship

from contracts.schemas import DEFAULT_EMPTY_DISTANCE_CM, LockerStatus, OrderStatus
from server.db.session import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    full_name = Column(String(100), nullable=False)
    phone = Column(String(15), unique=True, index=True, nullable=False)
    phone_last4 = Column(String(4), index=True, nullable=False)
    role = Column(String(20), default="USER", nullable=False)
    password_hash = Column(String(128), default="123456", nullable=False)
    telegram_chat_id = Column(BigInteger, unique=True, nullable=True)
    face_auth_enabled = Column(Integer, default=0, nullable=False)
    face_registered = Column(Integer, default=0, nullable=False)
    face_data_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    orders = relationship("Order", back_populates="user", cascade="all, delete-orphan")

    @property
    def face_angles_enrolled(self) -> list:
        if not self.face_data_json:
            return []
        try:
            data = json.loads(self.face_data_json)
            if isinstance(data, dict):
                return list(data.keys())
        except Exception:
            pass
        return []


class Locker(Base):
    __tablename__ = "lockers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    locker_number = Column(Integer, unique=True, index=True, nullable=False)
    current_weight = Column(Integer, default=0, nullable=False)
    max_weight = Column(Integer, default=5000, nullable=False)
    current_distance_cm = Column(Float, default=DEFAULT_EMPTY_DISTANCE_CM, nullable=True)
    empty_distance_cm = Column(Float, default=DEFAULT_EMPTY_DISTANCE_CM, nullable=False)
    status = Column(SAEnum(LockerStatus), default=LockerStatus.EMPTY, nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    orders = relationship("Order", back_populates="locker")
    logs = relationship("AccessLog", back_populates="locker")


class Order(Base):
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    locker_id = Column(Integer, ForeignKey("lockers.id", ondelete="SET NULL"), nullable=True)
    tracking_number = Column(String(50), unique=True, index=True, nullable=True)
    order_code = Column(String(50), nullable=True)
    expected_weight = Column(Integer, default=0, nullable=False)
    actual_weight = Column(Integer, nullable=True)
    measured_distance_cm = Column(Float, nullable=True)
    otp_code = Column(String(6), index=True, nullable=True)
    otp_expires_at = Column(DateTime, nullable=True)
    status = Column(SAEnum(OrderStatus), default=OrderStatus.REGISTERED, nullable=False)
    screenshot_url = Column(Text, nullable=True)
    delivered_photo_url = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    delivered_at = Column(DateTime, nullable=True)
    collected_at = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="orders")
    locker = relationship("Locker", back_populates="orders")
    logs = relationship("AccessLog", back_populates="order")


class AccessLog(Base):
    __tablename__ = "access_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    locker_id = Column(Integer, ForeignKey("lockers.id", ondelete="SET NULL"), nullable=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="SET NULL"), nullable=True)
    action = Column(String(50), nullable=False)  # AccessAction value or OTA_* event
    details = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    locker = relationship("Locker", back_populates="logs")
    order = relationship("Order", back_populates="logs")


class SoftwareRelease(Base):
    __tablename__ = "software_releases"

    id = Column(Integer, primary_key=True, autoincrement=True)
    version = Column(String(40), unique=True, index=True, nullable=False)
    filename = Column(String(255), nullable=False)
    file_path = Column(Text, nullable=False)
    file_size = Column(BigInteger, default=0, nullable=False)
    sha256 = Column(String(64), nullable=False)
    signature = Column(String(128), nullable=False)
    changelog = Column(Text, default="", nullable=False)
    created_by = Column(String(100), default="Admin", nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    jobs = relationship("UpdateJob", back_populates="release")


class UpdateJob(Base):
    __tablename__ = "update_jobs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    release_id = Column(Integer, ForeignKey("software_releases.id", ondelete="SET NULL"), nullable=True)
    action = Column(String(20), default="UPDATE", nullable=False)  # UPDATE | ROLLBACK
    target_version = Column(String(40), nullable=False)
    previous_version = Column(String(40), nullable=True)
    status = Column(String(30), default="PENDING", nullable=False)
    progress = Column(Integer, default=0, nullable=False)
    message = Column(Text, default="Đang chờ OTA Agent trên Pi nhận lệnh...", nullable=False)
    logs_json = Column(Text, default="[]", nullable=False)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    release = relationship("SoftwareRelease", back_populates="jobs")
