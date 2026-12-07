#!/usr/bin/env python3
"""
Calibrate empty cell heights (empty_distance_cm) for each locker using HC-SR04 and persist to SQLite DB & edge/.env.

Usage:
  python scripts/calibrate_lockers.py [--lockers 1,2,3,4] [--samples 20] [--save-env] [--mock]
"""
import argparse
import math
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy.orm import Session

from contracts.schemas import LockerStatus
from edge.config import (
    ACTIVE_LOCKER_IDS,
    BASELINE_EMPTY_CM,
    MOCK_HARDWARE,
    OCCUPIED_MARGIN_CM,
    ULTRASONIC_ECHO_PINS,
)
from edge.hardware.gpio import GPIO
from edge.hardware.ultrasonic_sensor import VALID_RANGE_CM, UltrasonicSensor
from scripts.env_sync import EDGE_ENV, upsert_env
from server.db.models import Locker


def _parse_locker_ids(raw: str) -> List[int]:
    ids: List[int] = []
    for tok in raw.split(","):
        tok = tok.strip()
        if tok.isdigit():
            lid = int(tok)
            if lid in ULTRASONIC_ECHO_PINS and lid not in ids:
                ids.append(lid)
    return ids or list(ACTIVE_LOCKER_IDS)


def calibrate_and_save_lockers(
    sensor: UltrasonicSensor,
    db: Session,
    locker_ids: Sequence[int] = (1, 2, 3, 4),
    samples: int = 20,
    env_path: Optional[Path] = None,
) -> Dict[int, float]:
    """Measure empty distance per locker with HC-SR04 and save to DB (and optionally BASELINE_EMPTY_CM in .env)."""
    low, high = VALID_RANGE_CM
    measured: Dict[int, float] = {}

    for lid in locker_ids:
        dist = sensor.measure_distance_cm(locker_id=lid, samples=samples, sample_delay_sec=0.03)
        if dist is not None and math.isfinite(dist) and low <= dist <= high:
            dist = round(float(dist), 2)
            measured[lid] = dist
            locker = db.query(Locker).filter(Locker.locker_number == lid).first()
            if locker is not None:
                locker.empty_distance_cm = dist
                if locker.status == LockerStatus.EMPTY:
                    locker.current_distance_cm = dist
            print(f"  Ngăn #{lid}: ✅ Đã lưu chiều cao rỗng = {dist:.2f} cm")
        else:
            print(f"  Ngăn #{lid}: ⚠️  TIMEOUT / không đo được — giữ nguyên giá trị cũ trong DB")
        # 60ms quiet gap between shared-TRIG measurements to avoid acoustic crosstalk
        time.sleep(0.06)

    if measured:
        db.commit()
        if env_path is not None:
            avg_cm = round(sum(measured.values()) / len(measured), 1)
            upsert_env(env_path, {"BASELINE_EMPTY_CM": str(avg_cm)})
            print(f"  Đã cập nhật BASELINE_EMPTY_CM={avg_cm} vào {env_path.name}")

    return measured


def main() -> None:
    parser = argparse.ArgumentParser(description="Calibrate per-locker empty_distance_cm via HC-SR04 and save to DB")
    parser.add_argument("--lockers", default="1,2,3,4", help="Danh sách ngăn cần đo (mặc định: 1,2,3,4)")
    parser.add_argument("--samples", type=int, default=20, help="Số mẫu đo mỗi ngăn (mặc định: 20)")
    parser.add_argument("--save-env", action="store_true", help="Cập nhật BASELINE_EMPTY_CM trung bình vào edge/.env")
    parser.add_argument("--mock", action="store_true", help="Chạy giả lập không cần phần cứng")
    args = parser.parse_args()

    from server.db.init_db import init_database
    from server.db.session import SessionLocal

    init_database()
    use_mock = args.mock or MOCK_HARDWARE
    locker_ids = _parse_locker_ids(args.lockers)

    print("==================================================================")
    print("📏 HIỆU CHUẨN CHIỀU CAO RỖNG TỪNG NGĂN TỦ (HC-SR04 -> DATABASE)")
    print("   ⚠️  Đảm bảo đã BỎ HẾT ĐỒ ra khỏi các ngăn tủ trước khi đo!")
    print("==================================================================")

    sensor = UltrasonicSensor(
        mock_mode=use_mock,
        baseline_empty_cm=BASELINE_EMPTY_CM,
        occupied_margin_cm=OCCUPIED_MARGIN_CM,
        enabled=True,
    )
    db = SessionLocal()
    try:
        measured = calibrate_and_save_lockers(
            sensor,
            db,
            locker_ids=locker_ids,
            samples=args.samples,
            env_path=EDGE_ENV if args.save_env else None,
        )
        if not measured:
            print("⚠️  Không đo được ngăn nào (giữ nguyên giá trị hiện tại trong DB).")
    finally:
        db.close()
        if GPIO is not None and not use_mock:
            try:
                GPIO.cleanup()
            except Exception:
                pass


if __name__ == "__main__":
    main()
