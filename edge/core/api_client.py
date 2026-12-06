"""HTTP client for the server's /api/v1/pi endpoints."""
import logging
from typing import Callable, List, Optional, Type, TypeVar

import requests
from pydantic import BaseModel

from contracts.schemas import (
    DepositConfirmationRequest,
    DepositConfirmationResponse,
    FacePickupRequest,
    LockerInfo,
    OrderStatus,
    OtpVerificationRequest,
    OtpVerificationResponse,
    PackageVerificationRequest,
    PackageVerificationResponse,
    PickupConfirmationRequest,
    PickupConfirmationResponse,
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
        self.session = requests.Session()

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
            resp = self.session.post(url, json=payload.model_dump(), headers=headers, timeout=timeout or self.timeout)
        except requests.Timeout as exc:
            logger.error("POST %s timed out: %s", path, exc)
            return on_error("SERVER_TIMEOUT")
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
            return self.session.get(f"{self.base_url}/health", timeout=self.timeout).status_code == 200
        except requests.RequestException as exc:
            logger.warning("Server unreachable: %s", exc)
            return False

    def fetch_lockers(self) -> Optional[List[LockerInfo]]:
        """Fetch locker states and empty_distance_cm baselines from the server."""
        url = f"{self.base_url}/api/v1/lockers"
        try:
            resp = self.session.get(url, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
        except (requests.RequestException, ValueError) as exc:
            logger.warning("GET /api/v1/lockers failed: %s", exc)
            return None
        if not isinstance(data, list):
            logger.warning("GET /api/v1/lockers returned non-list payload")
            return None
        lockers: List[LockerInfo] = []
        for item in data:
            try:
                lockers.append(LockerInfo.model_validate(item))
            except ValueError as exc:
                logger.warning("Skipping invalid locker payload %r: %s", item, exc)
        return lockers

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

    def verify_face_embedding(
        self,
        embedding: List[float],
        model_id: str,
        device_key: str,
        user_id: Optional[int] = None,
    ) -> OtpVerificationResponse:
        return self._post(
            "/verify-face",
            FacePickupRequest(embedding=embedding, model_id=model_id, user_id=user_id),
            OtpVerificationResponse,
            lambda reason: OtpVerificationResponse(message=reason),
            headers={"X-Face-Device-Key": device_key},
            timeout=max(self.timeout, FACE_TIMEOUT_SECONDS),
        )

    def confirm_pickup(
        self,
        order_id: int,
        locker_number: int,
        parcel_taken: bool,
        distance_cm: Optional[float] = None,
        empty_distance_cm: Optional[float] = None,
    ) -> PickupConfirmationResponse:
        payload = PickupConfirmationRequest(
            order_id=order_id,
            locker_number=locker_number,
            parcel_taken=parcel_taken,
            distance_cm=distance_cm,
            empty_distance_cm=empty_distance_cm,
        )
        return self._post(
            "/confirm-pickup",
            payload,
            PickupConfirmationResponse,
            lambda reason: PickupConfirmationResponse(
                success=False, status=OrderStatus.STORED, parcel_taken=False, message=reason
            ),
        )
