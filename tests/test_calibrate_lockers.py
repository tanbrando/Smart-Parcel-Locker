"""Unit tests for scripts/calibrate_lockers.py (HC-SR04 per-cell empty height calibration into DB & .env)."""
from pathlib import Path
import tempfile
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from contracts.schemas import LockerStatus
from edge.hardware.ultrasonic_sensor import UltrasonicSensor
from server.db.models import Locker
from server.db.session import Base


def _make_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = Session()
    db.add_all(Locker(locker_number=n, status=LockerStatus.EMPTY) for n in (1, 2, 3, 4))
    db.commit()
    return db


def test_calibrate_updates_each_locker_empty_distance_and_env_baseline():
    from scripts.calibrate_lockers import calibrate_and_save_lockers

    db = _make_db()
    sensor = UltrasonicSensor(mock_mode=True, baseline_empty_cm=35.0)
    expected = {1: 24.5, 2: 25.0, 3: 23.8, 4: 24.7}
    for lid, dist in expected.items():
        sensor.set_mock_distance(dist, locker_id=lid)

    cache_dir = Path(__file__).resolve().parent.parent / ".pytest_cache"
    cache_dir.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache_dir) as tmpdir:
        env_file = Path(tmpdir) / "edge.env"
        env_file.write_text("BASELINE_EMPTY_CM=35.0\nACTIVE_LOCKER_IDS=1,2,3,4\n", encoding="utf-8")

        with patch("time.sleep", return_value=None):
            measured = calibrate_and_save_lockers(sensor, db, locker_ids=(1, 2, 3, 4), samples=5, env_path=env_file)

        assert measured == expected
        for lid, dist in expected.items():
            locker = db.query(Locker).filter(Locker.locker_number == lid).one()
            assert locker.empty_distance_cm == dist
            assert locker.current_distance_cm == dist

        assert "BASELINE_EMPTY_CM=24.5" in env_file.read_text(encoding="utf-8")
    db.close()


def test_calibrate_skips_failed_sensor_and_preserves_occupied_current_distance():
    from scripts.calibrate_lockers import calibrate_and_save_lockers

    db = _make_db()
    locker3 = db.query(Locker).filter(Locker.locker_number == 3).one()
    locker3.status = LockerStatus.OCCUPIED
    locker3.current_distance_cm = 12.0
    db.commit()

    sensor = UltrasonicSensor(mock_mode=True, baseline_empty_cm=35.0)
    sensor.set_mock_distance(26.0, locker_id=1)
    sensor.set_mock_distance(None, locker_id=2)  # simulated timeout
    sensor.set_mock_distance(27.0, locker_id=3)
    sensor.set_mock_distance(25.0, locker_id=4)

    with patch("time.sleep", return_value=None):
        measured = calibrate_and_save_lockers(sensor, db, locker_ids=(1, 2, 3, 4), samples=5, env_path=None)

    assert measured == {1: 26.0, 3: 27.0, 4: 25.0}
    assert db.query(Locker).filter(Locker.locker_number == 2).one().empty_distance_cm == 35.0
    l3 = db.query(Locker).filter(Locker.locker_number == 3).one()
    assert l3.empty_distance_cm == 27.0
    assert l3.current_distance_cm == 12.0  # preserved because locker is OCCUPIED
    db.close()
