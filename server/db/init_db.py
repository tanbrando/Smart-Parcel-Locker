"""Create tables, add columns introduced after the first release (SQLite), and seed demo data."""
import logging

from sqlalchemy import inspect, text

from contracts.schemas import DEFAULT_EMPTY_DISTANCE_CM, LockerStatus, UserRole
from server.core.security import hash_password
from server.db.models import Locker, User
from server.db.session import Base, SessionLocal, engine

logger = logging.getLogger("server.db.init")

LOCKER_NUMBERS = (1, 2, 3, 4)

# Columns added after the initial schema; create_all() does not alter existing tables.
ADDED_COLUMNS = {
    "users": {
        "role": "VARCHAR(20) NOT NULL DEFAULT 'USER'",
        "password_hash": "VARCHAR(128) NOT NULL DEFAULT '123456'",
        "face_auth_enabled": "INTEGER NOT NULL DEFAULT 0",
        "face_registered": "INTEGER NOT NULL DEFAULT 0",
        "face_data_json": "TEXT",
    },
    "lockers": {
        "current_distance_cm": f"FLOAT DEFAULT {DEFAULT_EMPTY_DISTANCE_CM}",
        "empty_distance_cm": f"FLOAT NOT NULL DEFAULT {DEFAULT_EMPTY_DISTANCE_CM}",
    },
    "orders": {
        "measured_distance_cm": "FLOAT",
    },
}

DEMO_USERS = [
    dict(id=1, full_name="Nguyễn Minh Tấn", phone="0912343456", telegram_chat_id=123456789),
    dict(id=2, full_name="Trần Thị Hoa", phone="0987654321", telegram_chat_id=987654321),
]
DEFAULT_ADMIN = dict(full_name="Quản Trị Viên Trạm", phone="0900000000", password="admin123")
DEFAULT_PASSWORD = "123456"


def _add_missing_columns() -> None:
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table, columns in ADDED_COLUMNS.items():
            if not inspector.has_table(table):
                continue
            existing = {col["name"] for col in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
                    logger.info("Added column %s.%s", table, name)


def _seed(db) -> None:
    if db.query(User).count() == 0:
        db.add_all(
            User(
                **u,
                phone_last4=u["phone"][-4:],
                role=UserRole.USER.value,
                password_hash=hash_password(DEFAULT_PASSWORD),
            )
            for u in DEMO_USERS
        )
    if not db.query(User).filter(User.role == UserRole.ADMIN.value).first():
        db.add(
            User(
                full_name=DEFAULT_ADMIN["full_name"],
                phone=DEFAULT_ADMIN["phone"],
                phone_last4=DEFAULT_ADMIN["phone"][-4:],
                role=UserRole.ADMIN.value,
                password_hash=hash_password(DEFAULT_ADMIN["password"]),
            )
        )
    existing = {num for (num,) in db.query(Locker.locker_number).all()}
    db.add_all(
        Locker(locker_number=num, status=LockerStatus.EMPTY) for num in LOCKER_NUMBERS if num not in existing
    )
    db.commit()


def init_database() -> None:
    Base.metadata.create_all(bind=engine)
    _add_missing_columns()
    with SessionLocal() as db:
        _seed(db)
