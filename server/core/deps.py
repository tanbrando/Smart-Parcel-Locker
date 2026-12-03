"""FastAPI auth dependencies shared by all routers."""
import hmac
from typing import Optional, Tuple

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from contracts.schemas import UserRole
from server.core.config import settings
from server.core.security import parse_session_token
from server.db.models import User
from server.db.session import get_db
from server.services.ota_service import get_ota_agent_key


def _secret_matches(given: str, expected: Optional[str]) -> bool:
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def read_session(authorization: Optional[str] = Header(None)) -> Optional[Tuple[int, str]]:
    """(user_id, role) from `Authorization: Bearer <token>`, or None when absent/invalid."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    return parse_session_token(authorization[7:])


def require_session(session: Optional[Tuple[int, str]] = Depends(read_session)) -> Tuple[int, str]:
    if session is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Vui lòng đăng nhập để tiếp tục.")
    return session


def require_admin(
    session: Tuple[int, str] = Depends(require_session),
    db: Session = Depends(get_db),
) -> User:
    user = db.get(User, session[0])
    if session[1] != UserRole.ADMIN.value or not user or user.role != UserRole.ADMIN.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ Quản trị viên (ADMIN) mới có quyền thực hiện thao tác này.")
    return user


def ensure_self(session: Optional[Tuple[int, str]], user_id: int) -> None:
    """Allow only the account owner to change its own data."""
    if not session or session[0] != user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Vui lòng đăng nhập bằng tài khoản cần thay đổi.")


def require_face_device(device_key: str = Header("", alias="X-Face-Device-Key")) -> None:
    if not _secret_matches(device_key, settings.FACE_DEVICE_KEY):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Face pickup device is not authorized.")


def require_ota_agent(agent_key: str = Header("", alias="X-OTA-Agent-Key")) -> None:
    if not _secret_matches(agent_key, get_ota_agent_key()):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "OTA Agent không được cấp quyền (sai X-OTA-Agent-Key).")
