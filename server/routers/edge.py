"""Endpoints called by the Raspberry Pi edge controller."""
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from contracts.schemas import (
    DepositConfirmationRequest,
    DepositConfirmationResponse,
    FacePickupRequest,
    OtpVerificationRequest,
    OtpVerificationResponse,
    PackageVerificationRequest,
    PackageVerificationResponse,
    PickupConfirmationRequest,
    PickupConfirmationResponse,
)
from server.core.deps import require_face_device
from server.db.session import get_db
from server.services import parcel_service
from server.services.face import extract_probe_vector, extract_templates, validate_probe_embedding

logger = logging.getLogger("server.routers.edge")
router = APIRouter(prefix="/pi", tags=["Edge - Raspberry Pi"])


def _reply(model, ok: bool, error_status: int):
    """Return the contract body with 200 on success, or the same body with `error_status`."""
    return model if ok else JSONResponse(status_code=error_status, content=model.model_dump(mode="json"))


@router.post("/verify-package", response_model=PackageVerificationResponse)
def verify_package(req: PackageVerificationRequest, db: Session = Depends(get_db)):
    result = parcel_service.verify_package(db, req)
    return _reply(result, result.is_allowed, status.HTTP_400_BAD_REQUEST)


@router.post("/confirm-deposit", response_model=DepositConfirmationResponse)
def confirm_deposit(req: DepositConfirmationRequest, db: Session = Depends(get_db)):
    result = parcel_service.confirm_deposit(db, req)
    if result is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid order_id/locker_number or order not awaiting deposit")
    return result


@router.post("/verify-otp", response_model=OtpVerificationResponse)
def verify_otp(req: OtpVerificationRequest, db: Session = Depends(get_db)):
    result = parcel_service.verify_otp(db, req.otp_code)
    return _reply(result, result.valid, status.HTTP_401_UNAUTHORIZED)


@router.post("/verify-face", response_model=OtpVerificationResponse, dependencies=[Depends(require_face_device)])
def verify_face(payload: FacePickupRequest, db: Session = Depends(get_db)):
    try:
        if payload.embedding is not None:
            model_id, vector = validate_probe_embedding(payload.embedding, payload.model_id)
            probes = [vector]
        elif payload.image:
            model_id, vector = extract_probe_vector(payload.image)
            probes = [vector]
        elif payload.angles:
            model_id, templates = extract_templates(payload.angles)
            probes = list(templates.values())
        else:
            return OtpVerificationResponse(message="Thiếu dữ liệu ảnh khuôn mặt.")
    except ValueError as exc:
        logger.warning("Face probe extraction failed: %s", exc)
        return OtpVerificationResponse(message=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    return parcel_service.verify_face(db, model_id, probes, payload.user_id)


@router.post("/confirm-pickup", response_model=PickupConfirmationResponse)
def confirm_pickup(req: PickupConfirmationRequest, db: Session = Depends(get_db)):
    result = parcel_service.confirm_pickup(db, req)
    if result is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid order_id/locker_number or order not stored")
    return result
