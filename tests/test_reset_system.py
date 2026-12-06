"""Unit tests for scripts/reset_system.py (full reset, keep-users reset, secret rotation)."""
from pathlib import Path
import tempfile

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from contracts.schemas import LockerStatus, OrderStatus
from server.core.security import hash_password, verify_password
from server.db.models import AccessLog, Locker, Order, User
from server.db.session import Base


def _seed_dirty_db(db_path: Path):
    engine = create_engine(f"sqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = Session()
    u1 = User(
        full_name="Custom User",
        phone="0911000111",
        phone_last4="0111",
        role="USER",
        password_hash=hash_password("secret99"),
        face_registered=1,
        face_auth_enabled=1,
        face_data_json='{"front": {"model_id": "m", "embedding": [1.0]}}',
    )
    l1 = Locker(locker_number=1, status=LockerStatus.OCCUPIED, current_distance_cm=14.0, empty_distance_cm=26.5)
    l2 = Locker(locker_number=2, status=LockerStatus.EMPTY, current_distance_cm=26.0, empty_distance_cm=26.0)
    db.add_all([u1, l1, l2])
    db.commit()
    db.refresh(u1)
    db.refresh(l1)
    o1 = Order(user_id=u1.id, locker_id=l1.id, tracking_number="SPX-DIRTY-1", otp_code="123456", status=OrderStatus.STORED)
    db.add(o1)
    db.add(AccessLog(locker_id=l1.id, action="DOOR_OPEN", details="dirty"))
    db.commit()
    db.close()
    engine.dispose()


def _temp_root():
    cache_dir = Path(__file__).resolve().parent.parent / ".pytest_cache"
    cache_dir.mkdir(exist_ok=True)
    return tempfile.TemporaryDirectory(dir=cache_dir)


def test_full_reset_wipes_orders_face_id_custom_users_and_reseeds_defaults():
    from scripts.reset_system import reset_system

    with _temp_root() as tmpdir:
        root = Path(tmpdir)
        db_path = root / "parcel_locker.db"
        _seed_dirty_db(db_path)
        logs_dir = root / "logs"
        logs_dir.mkdir()
        (logs_dir / "server.log").write_text("old log", encoding="utf-8")

        summary = reset_system(db_path=db_path, keep_users=False, rotate_secrets=False, root_dir=root)
        assert summary["mode"] == "full"
        assert summary["db_reset"] is True
        assert not (logs_dir / "server.log").exists()

        engine = create_engine(f"sqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False})
        Session = sessionmaker(bind=engine)
        with Session() as db:
            users = db.query(User).all()
            assert not any(u.phone == "0911000111" for u in users)
            admin = db.query(User).filter(User.phone == "0900000000").one()
            assert verify_password("admin123", admin.password_hash) is True
            assert all(u.face_registered == 0 and u.face_auth_enabled == 0 for u in users)
            assert db.query(Order).count() == 0
            assert db.query(AccessLog).count() == 0
            lockers = db.query(Locker).order_by(Locker.locker_number).all()
            assert [l.locker_number for l in lockers] == [1, 2, 3, 4]
            assert all(l.status == LockerStatus.EMPTY for l in lockers)
        engine.dispose()


def test_keep_users_reset_preserves_accounts_but_clears_orders_and_face_id():
    from scripts.reset_system import reset_system

    with _temp_root() as tmpdir:
        root = Path(tmpdir)
        db_path = root / "parcel_locker.db"
        _seed_dirty_db(db_path)

        summary = reset_system(db_path=db_path, keep_users=True, rotate_secrets=False, root_dir=root)
        assert summary["mode"] == "keep-users"

        engine = create_engine(f"sqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False})
        Session = sessionmaker(bind=engine)
        with Session() as db:
            custom = db.query(User).filter(User.phone == "0911000111").one()
            assert verify_password("secret99", custom.password_hash) is True
            assert custom.face_registered == 0
            assert custom.face_auth_enabled == 0
            assert custom.face_data_json is None
            assert db.query(Order).count() == 0
            assert db.query(AccessLog).count() == 0
            l1 = db.query(Locker).filter(Locker.locker_number == 1).one()
            assert l1.status == LockerStatus.EMPTY
            assert l1.empty_distance_cm == 26.5  # calibrated height preserved!
            assert l1.current_distance_cm == 26.5
        engine.dispose()


def test_rotate_secrets_updates_env_and_keeps_default_admin_login_working():
    from scripts.env_sync import read_env
    from scripts.reset_system import reset_system
    from server.core.config import settings

    orig_secret = settings.SECRET_KEY
    try:
        with _temp_root() as tmpdir:
            root = Path(tmpdir)
            (root / "server").mkdir()
            (root / "edge").mkdir()
            server_env = root / "server" / ".env"
            edge_env = root / "edge" / ".env"
            server_env.write_text("SECRET_KEY=oldsecret\nFACE_DEVICE_KEY=oldface\n", encoding="utf-8")
            edge_env.write_text("FACE_DEVICE_KEY=oldface\n", encoding="utf-8")

            db_path = root / "parcel_locker.db"
            _seed_dirty_db(db_path)

            summary = reset_system(
                db_path=db_path,
                keep_users=False,
                rotate_secrets=True,
                root_dir=root,
                server_env=server_env,
                edge_env=edge_env,
            )
            assert summary["secrets_rotated"] is True
            s_vals = read_env(server_env)
            e_vals = read_env(edge_env)
            assert s_vals["SECRET_KEY"] != "oldsecret"
            assert s_vals["FACE_DEVICE_KEY"] != "oldface"
            assert s_vals["FACE_DEVICE_KEY"] == e_vals["FACE_DEVICE_KEY"]

            engine = create_engine(f"sqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False})
            Session = sessionmaker(bind=engine)
            with Session() as db:
                admin = db.query(User).filter(User.phone == "0900000000").one()
                assert verify_password("admin123", admin.password_hash) is True
            engine.dispose()
    finally:
        settings.SECRET_KEY = orig_secret
