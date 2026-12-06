#!/usr/bin/env python3
"""
Reset Smart Parcel Locker runtime state: SQLite DB, accounts/registrations, orders, Face ID, logs, and optionally secrets/certs.

Usage:
  python scripts/reset_system.py [--keep-users] [--rotate-secrets] [--clean-certs]
"""
import argparse
import secrets
import shutil
import sys
from pathlib import Path
from typing import Dict, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from contracts.schemas import DEFAULT_EMPTY_DISTANCE_CM, LockerStatus
from scripts.env_sync import EDGE_ENV, SERVER_ENV, upsert_env
from server.core.config import settings
from server.db import init_db
from server.db.models import AccessLog, Locker, Order, SoftwareRelease, UpdateJob, User
from server.db.session import Base


def _resolve_sqlite_path(root_dir: Path) -> Path:
    url = settings.DATABASE_URL
    if url.startswith("sqlite:///"):
        raw = url[len("sqlite:///") :]
        p = Path(raw)
        return p if p.is_absolute() else (root_dir / p).resolve()
    return (root_dir / "parcel_locker.db").resolve()


def _rotate_secret_keys(server_env: Path, edge_env: Path) -> None:
    new_secret = secrets.token_hex(32)
    new_face_key = secrets.token_hex(32)
    upsert_env(server_env, {"SECRET_KEY": new_secret, "FACE_DEVICE_KEY": new_face_key})
    upsert_env(edge_env, {"FACE_DEVICE_KEY": new_face_key})
    # Update in-process settings so subsequent init_database() hashes passwords with the new SECRET_KEY
    settings.SECRET_KEY = new_secret
    settings.FACE_DEVICE_KEY = new_face_key


def _clean_runtime_files(root_dir: Path, clean_logs: bool, clean_certs: bool) -> Dict[str, int]:
    removed_logs = 0
    if clean_logs:
        logs_dir = root_dir / "logs"
        if logs_dir.is_dir():
            for log_file in logs_dir.glob("*.log"):
                log_file.unlink(missing_ok=True)
                removed_logs += 1
        uploads_dir = root_dir / "uploads"
        if uploads_dir.is_dir():
            shutil.rmtree(uploads_dir, ignore_errors=True)

    certs_removed = 0
    if clean_certs:
        certs_dir = root_dir / "certs"
        if certs_dir.is_dir():
            shutil.rmtree(certs_dir, ignore_errors=True)
            certs_removed = 1

    return {"logs_removed": removed_logs, "certs_removed": certs_removed}


def reset_system(
    db_path: Optional[Path] = None,
    keep_users: bool = False,
    rotate_secrets: bool = False,
    clean_logs: bool = True,
    clean_certs: bool = False,
    root_dir: Path = REPO_ROOT,
    server_env: Optional[Path] = None,
    edge_env: Optional[Path] = None,
) -> Dict[str, object]:
    """Reset DB, orders, Face ID, lockers, logs, and optionally accounts/secrets/certs."""
    target_db = db_path or _resolve_sqlite_path(root_dir)
    s_env = server_env or (root_dir / "server" / ".env" if root_dir != REPO_ROOT else SERVER_ENV)
    e_env = edge_env or (root_dir / "edge" / ".env" if root_dir != REPO_ROOT else EDGE_ENV)

    if rotate_secrets:
        _rotate_secret_keys(s_env, e_env)

    if keep_users and target_db.exists():
        engine = create_engine(f"sqlite:///{target_db.as_posix()}", connect_args={"check_same_thread": False})
        Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        try:
            with Session() as db:
                db.query(Order).delete()
                db.query(AccessLog).delete()
                db.query(UpdateJob).delete()
                db.query(SoftwareRelease).delete()
                for user in db.query(User).all():
                    user.face_registered = 0
                    user.face_auth_enabled = 0
                    user.face_data_json = None
                for locker in db.query(Locker).all():
                    locker.status = LockerStatus.EMPTY
                    locker.current_distance_cm = locker.empty_distance_cm or DEFAULT_EMPTY_DISTANCE_CM
                db.commit()
        finally:
            engine.dispose()
        mode = "keep-users"
    else:
        for suffix in ("", "-wal", "-shm", "-journal"):
            candidate = Path(f"{target_db}{suffix}")
            candidate.unlink(missing_ok=True)

        engine = create_engine(f"sqlite:///{target_db.as_posix()}", connect_args={"check_same_thread": False})
        Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        try:
            Base.metadata.create_all(bind=engine)
            with Session() as db:
                init_db._seed(db)
        finally:
            engine.dispose()
        mode = "full"

    files_summary = _clean_runtime_files(root_dir, clean_logs=clean_logs, clean_certs=clean_certs)
    return {
        "mode": mode,
        "db_path": str(target_db),
        "db_reset": True,
        "secrets_rotated": rotate_secrets,
        **files_summary,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset Smart Parcel Locker database, Face ID, orders, and runtime state")
    parser.add_argument(
        "--keep-users",
        action="store_true",
        help="Giữ lại danh sách tài khoản đăng nhập; chỉ xóa đơn hàng, nhật ký, Face ID và reset 4 ngăn tủ về EMPTY",
    )
    parser.add_argument(
        "--rotate-secrets",
        action="store_true",
        help="Sinh mới SECRET_KEY & FACE_DEVICE_KEY (vô hiệu hóa toàn bộ phiên đăng nhập cũ)",
    )
    parser.add_argument(
        "--clean-certs",
        action="store_true",
        help="Xóa thêm chứng chỉ HTTPS tự ký trong certs/",
    )
    args = parser.parse_args()

    result = reset_system(
        keep_users=args.keep_users,
        rotate_secrets=args.rotate_secrets,
        clean_certs=args.clean_certs,
    )
    print("==================================================================")
    print(f"✅ ĐÃ RESET HỆ THỐNG THÀNH CÔNG (chế độ: {result['mode']})")
    print(f"   • Database       : {result['db_path']}")
    print(f"   • Xoay khóa bí mật: {'CÓ (đã cập nhật server/.env & edge/.env)' if result['secrets_rotated'] else 'Không'}")
    print(f"   • Log đã xóa     : {result['logs_removed']} tệp")
    if result["mode"] == "full":
        print("   • Tài khoản mặc định: Admin 0900000000 / admin123 | User demo 0912343456 / 123456")
        print("   • Lưu ý: Chạy 'python scripts/calibrate_lockers.py --save-env' để đo lại chiều cao 4 ngăn (nếu cần).")
    print("==================================================================")


if __name__ == "__main__":
    main()
