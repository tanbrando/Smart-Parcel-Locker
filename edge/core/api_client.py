"""HTTP client for the server's /api/v1/pi endpoints."""
import logging
from typing import Callable, Optional, Type, TypeVar

import requests
from pydantic import BaseModel

from contracts.schemas import (
    DepositConfirmationRequest,
    DepositConfirmationResponse,
    FacePickupRequest,
    OrderStatus,
    OtpVerificationRequest,
    OtpVerificationResponse,
    PackageVerificationRequest,
    PackageVerificationResponse,
    ScanResult,
)
from edge.config import API_TIMEOUT_SECONDS, SERVER_API_URL

logger = logging.getLogger("edge.core.api_client")

ResponseT = TypeVar("ResponseT", bound=BaseModel)
OTP_LENGTH = 6
FACE_TIMEOUT_SECONDS = 30.0


class EdgeApiClient:
    def __init__(self, base_url: str = SERVER_API_URL, timeout: float = API_TIMEOUT_SECONDS):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _post(
        self,
        path: str,
        payload: BaseModel,
        response_model: Type[ResponseT],
        on_error: Callable[[str], ResponseT],
        headers: Optional[dict] = None,
        timeout: Optional[float] = None,
    ) -> ResponseT:
        """POST a contract and parse the reply; 4xx bodies that still match the contract are returned as-is."""
        url = f"{self.base_url}/api/v1/pi{path}"
        try:
            resp = requests.post(url, json=payload.model_dump(), headers=headers, timeout=timeout or self.timeout)
        except requests.RequestException as exc:
            logger.error("POST %s failed: %s", path, exc)
            return on_error("NETWORK_ERROR")
        try:
            body = resp.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and "detail" in body:
            logger.warning("POST %s -> HTTP %d: %s", path, resp.status_code, body["detail"])
            return on_error(str(body["detail"]))
        try:
            return response_model.model_validate(body)
        except ValueError:
            logger.error("POST %s -> HTTP %d: %s", path, resp.status_code, resp.text[:200])
            return on_error(f"HTTP_{resp.status_code}")

    def check_health(self) -> bool:
        try:
            return requests.get(f"{self.base_url}/health", timeout=self.timeout).status_code == 200
        except requests.RequestException as exc:
            logger.warning("Server unreachable: %s", exc)
            return False

    def request_door_unlock(self, scan: ScanResult) -> PackageVerificationResponse:
        """Ask the server which locker to open for a scanned waybill."""
        if not scan.tracking_number:
            return PackageVerificationResponse(reason="NO_TRACKING_NUMBER")
        payload = PackageVerificationRequest(
            tracking_number=scan.tracking_number,
            ocr_weight=int(round(scan.weight_declared or 0)),
            recipient_phone_last4=scan.phone_last4,
            order_code=scan.order_code,
        )
        return self._post(
            "/verify-package",
            payload,
            PackageVerificationResponse,
            lambda reason: PackageVerificationResponse(reason=reason, message=reason),
        )

    def confirm_deposit(
        self,
        order_id: int,
        locker_number: int,
        distance_cm: Optional[float] = None,
        empty_distance_cm: Optional[float] = None,
        image_base64: Optional[str] = None,
    ) -> DepositConfirmationResponse:
        payload = DepositConfirmationRequest(
            order_id=order_id,
            locker_number=locker_number,
            distance_cm=distance_cm,
            empty_distance_cm=empty_distance_cm,
            image_base64=image_base64,
        )
        return self._post(
            "/confirm-deposit",
            payload,
            DepositConfirmationResponse,
            lambda _: DepositConfirmationResponse(success=False, status=OrderStatus.REJECTED),
        )

    def verify_otp(self, otp_code: str) -> OtpVerificationResponse:
        otp_code = otp_code.strip()
        if not (otp_code.isdigit() and len(otp_code) == OTP_LENGTH):
            return OtpVerificationResponse(message=f"OTP must contain exactly {OTP_LENGTH} digits.")
        return self._post(
            "/verify-otp",
            OtpVerificationRequest(otp_code=otp_code),
            OtpVerificationResponse,
            lambda reason: OtpVerificationResponse(message=reason),
        )

    def verify_face(self, image_data_url: str, device_key: str, user_id: Optional[int] = None) -> OtpVerificationResponse:
        return self._post(
            "/verify-face",
            FacePickupRequest(image=image_data_url, user_id=user_id),
            OtpVerificationResponse,
            lambda reason: OtpVerificationResponse(message=reason),
            headers={"X-Face-Device-Key": device_key},
            timeout=max(self.timeout, FACE_TIMEOUT_SECONDS),
        )
