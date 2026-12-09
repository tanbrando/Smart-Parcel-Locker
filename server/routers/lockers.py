"""Locker status, maintenance toggle and access logs."""
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from contracts.schemas import AccessLogResponse, LockerInfo, LockerStatus, OrderStatus
from server.db.models import AccessLog, Locker, Order
from server.db.session import get_db

router = APIRouter(prefix="/lockers", tags=["Lockers & Admin"])


def _get_locker(db: Session, locker_number: int) -> Locker:
    locker = db.query(Locker).filter(Locker.locker_number == locker_number).first()
    if not locker:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Locker not found")
    return locker


@router.get("", response_model=List[LockerInfo])
def list_lockers(db: Session = Depends(get_db)):
    return db.query(Locker).order_by(Locker.locker_number).all()


@router.get("/logs", response_model=List[AccessLogResponse])
@router.get("/admin/logs", response_model=List[AccessLogResponse])
def get_access_logs(limit: int = 50, db: Session = Depends(get_db)):
    clamped = max(1, min(limit, 200))
    return db.query(AccessLog).order_by(AccessLog.created_at.desc()).limit(clamped).all()


@router.get("/{locker_number}", response_model=LockerInfo)
def get_locker(locker_number: int, db: Session = Depends(get_db)):
    return _get_locker(db, locker_number)


@router.patch("/{locker_number}/maintenance", response_model=LockerInfo)
@router.post("/{locker_number}/maintenance", response_model=LockerInfo)
def toggle_maintenance(locker_number: int, db: Session = Depends(get_db)):
    """Toggle MAINTENANCE; leaving it restores OCCUPIED when parcels are still inside."""
    locker = _get_locker(db, locker_number)
    if locker.status == LockerStatus.MAINTENANCE:
        has_parcels = db.query(Order.id).filter(
            Order.locker_id == locker.id, Order.status == OrderStatus.STORED
        ).first()
        locker.status = LockerStatus.OCCUPIED if has_parcels else LockerStatus.EMPTY
    else:
        locker.status = LockerStatus.MAINTENANCE
    db.commit()
    db.refresh(locker)
    return locker
