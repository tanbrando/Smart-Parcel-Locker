"""OTA: admin uploads signed ZIP releases and queues update/rollback jobs; the Pi agent polls and reports."""
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from server.core.deps import require_admin, require_ota_agent
from server.db.models import AccessLog, SoftwareRelease, UpdateJob, User
from server.db.session import get_db
from server.services.ota_service import (
    DEFAULT_OTA_STORAGE_DIR,
    MAX_OTA_ZIP_BYTES,
    SEMVER_RE,
    compute_file_sha256,
    get_current_app_version,
    sign_release_hash,
    validate_zip_archive,
)

logger = logging.getLogger("server.routers.ota")
router = APIRouter(prefix="/ota", tags=["OTA Software Update"])
agent_router = APIRouter(prefix="/agent", dependencies=[Depends(require_ota_agent)])

ACTIVE_JOB_STATUSES = {"PENDING", "DOWNLOADING", "VERIFYING", "INSTALLING", "RESTARTING", "HEALTH_CHECK"}
TERMINAL_JOB_STATUSES = {"SUCCESS", "FAILED", "ROLLED_BACK", "DEVICE_OFFLINE"}
UPLOAD_CHUNK_BYTES = 64 * 1024


class TriggerUpdateRequest(BaseModel):
    release_id: int


class TriggerRollbackRequest(BaseModel):
    target_version: Optional[str] = Field(None, description="Empty = version before the last successful update")


OTAJobStatus = Literal[
    "PENDING",
    "DOWNLOADING",
    "VERIFYING",
    "INSTALLING",
    "RESTARTING",
    "HEALTH_CHECK",
    "SUCCESS",
    "FAILED",
    "ROLLED_BACK",
    "DEVICE_OFFLINE",
]


class AgentJobStatusUpdate(BaseModel):
    status: OTAJobStatus
    progress: int = Field(0, ge=0, le=100)
    message: str = ""


# ---------------------------------------------------------------- helpers

def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def _job_logs(job: UpdateJob) -> list:
    try:
        logs = json.loads(job.logs_json or "[]")
    except ValueError:
        return []
    return logs if isinstance(logs, list) else []


def _serialize_release(r: SoftwareRelease) -> dict:
    return {
        "id": r.id,
        "version": r.version,
        "filename": r.filename,
        "file_size": r.file_size,
        "sha256": r.sha256,
        "signature": r.signature,
        "changelog": r.changelog,
        "created_by": r.created_by,
        "created_at": _iso(r.created_at),
    }


def _serialize_job(j: UpdateJob) -> dict:
    return {
        "id": j.id,
        "release_id": j.release_id,
        "action": j.action,
        "target_version": j.target_version,
        "previous_version": j.previous_version,
        "status": j.status,
        "progress": j.progress,
        "message": j.message,
        "logs": _job_logs(j),
        "started_at": _iso(j.started_at),
        "completed_at": _iso(j.completed_at),
        "created_at": _iso(j.created_at),
    }


def _append_job_log(job: UpdateJob, status_val: str, message: str) -> None:
    logs = _job_logs(job)
    logs.append({"time": datetime.now(timezone.utc).isoformat(), "status": status_val, "message": message})
    job.logs_json = json.dumps(logs, ensure_ascii=False)


def _get_release(db: Session, release_id: int, require_file: bool = False) -> SoftwareRelease:
    release = db.get(SoftwareRelease, release_id)
    if not release:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy bản release yêu cầu.")
    if require_file and not Path(release.file_path).is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File ZIP của bản release này không còn trên đĩa.")
    return release


def _active_job(db: Session) -> Optional[UpdateJob]:
    return db.query(UpdateJob).filter(UpdateJob.status.in_(ACTIVE_JOB_STATUSES)).order_by(UpdateJob.id.desc()).first()


def _ensure_no_active_job(db: Session) -> None:
    active = _active_job(db)
    if active:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Đang có tiến trình cập nhật #{active.id} ({active.status}) chạy. Vui lòng chờ hoàn tất.",
        )


def _create_job(
    db: Session, admin: User, action: str, target: str, release_id: Optional[int], log_action: str
) -> dict:
    current = get_current_app_version()
    job = UpdateJob(
        release_id=release_id,
        action=action,
        target_version=target,
        previous_version=current,
        status="PENDING",
        progress=0,
        message=f"Đã tạo lệnh {action} v{current} -> v{target}. Đang chờ OTA Agent trên Pi...",
    )
    _append_job_log(job, "PENDING", f"Admin {admin.full_name} yêu cầu {action} -> v{target}.")
    db.add(job)
    db.add(AccessLog(action=log_action, details=f"Admin {admin.full_name}: OTA {action} v{current} -> v{target}"))
    db.commit()
    db.refresh(job)
    return _serialize_job(job)


async def _save_upload(file: UploadFile, target: Path) -> int:
    written = 0
    try:
        with target.open("wb") as out:
            while chunk := await file.read(UPLOAD_CHUNK_BYTES):
                written += len(chunk)
                if written > MAX_OTA_ZIP_BYTES:
                    raise HTTPException(
                        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        f"File ZIP vượt quá giới hạn {MAX_OTA_ZIP_BYTES // (1024 * 1024)} MB.",
                    )
                out.write(chunk)
    except HTTPException:
        target.unlink(missing_ok=True)
        raise
    except OSError as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Không thể lưu file tải lên: {exc}") from exc
    return written


# ---------------------------------------------------------------- admin

@router.get("/status")
def get_ota_status(db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    active = _active_job(db)
    latest = db.query(UpdateJob).order_by(UpdateJob.id.desc()).first()
    return {
        "current_version": get_current_app_version(),
        "total_releases": db.query(SoftwareRelease).count(),
        "active_job": _serialize_job(active) if active else None,
        "latest_job": _serialize_job(latest) if latest else None,
    }


@router.get("/releases")
def list_releases(db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    return [_serialize_release(r) for r in db.query(SoftwareRelease).order_by(SoftwareRelease.created_at.desc())]


@router.post("/releases", status_code=status.HTTP_201_CREATED)
async def upload_release(
    version: str = Form(...),
    changelog: str = Form(""),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Store the ZIP, validate its manifest, then record SHA-256 and HMAC signature."""
    version = version.strip().lstrip("vV")
    if not SEMVER_RE.match(version):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Phiên bản phải theo định dạng SemVer (ví dụ: 1.1.0 hoặc 1.2.0-beta.1)."
        )
    if db.query(SoftwareRelease).filter(SoftwareRelease.version == version).first():
        raise HTTPException(status.HTTP_409_CONFLICT, f"Phiên bản {version} đã tồn tại. Vui lòng tăng số phiên bản.")

    storage_dir = DEFAULT_OTA_STORAGE_DIR
    storage_dir.mkdir(parents=True, exist_ok=True)
    # Resolve through shared/ota_storage symlink so file_path survives old release cleanup
    resolved_storage_dir = storage_dir.resolve()
    filename = f"release-v{version}.zip"
    target = resolved_storage_dir / filename
    size = await _save_upload(file, target)

    ok, reason, _manifest = validate_zip_archive(target, expected_version=version)
    if not ok:
        target.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, reason)

    sha256_hex = compute_file_sha256(target)
    release = SoftwareRelease(
        version=version,
        filename=filename,
        file_path=str(target),
        file_size=size,
        sha256=sha256_hex,
        signature=sign_release_hash(sha256_hex, version),
        changelog=changelog.strip(),
        created_by=admin.full_name or admin.phone,
    )
    db.add(release)
    db.add(AccessLog(
        action="OTA_UPLOAD",
        details=f"Admin {admin.full_name} tải lên gói OTA v{version} (sha256={sha256_hex[:12]}...)",
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        target.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_409_CONFLICT, f"Phiên bản {version} đã tồn tại. Vui lòng tăng số phiên bản.")
    db.refresh(release)
    logger.info("Uploaded OTA release v%s (%d bytes)", version, size)
    return _serialize_release(release)


@router.delete("/releases/{release_id}")
def delete_release(release_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    release = _get_release(db, release_id)
    in_use = db.query(UpdateJob.id).filter(
        UpdateJob.release_id == release_id, UpdateJob.status.in_(ACTIVE_JOB_STATUSES)
    ).first()
    if in_use:
        raise HTTPException(status.HTTP_409_CONFLICT, "Không thể xóa release đang có tiến trình cập nhật chạy.")

    Path(release.file_path).unlink(missing_ok=True)
    version = release.version
    db.delete(release)
    db.add(AccessLog(action="OTA_DELETE", details=f"Admin {admin.full_name} đã xóa gói OTA v{version}"))
    db.commit()
    return {"success": True, "message": f"Đã xóa release v{version}."}


@router.post("/update", status_code=status.HTTP_201_CREATED)
def trigger_update(payload: TriggerUpdateRequest, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    _ensure_no_active_job(db)
    release = _get_release(db, payload.release_id, require_file=True)
    current = get_current_app_version()
    if release.version == current:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Hệ thống đang chạy v{current}. Không thể cài đè lên phiên bản đang hoạt động.",
        )
    return _create_job(db, admin, "UPDATE", release.version, release.id, "OTA_UPDATE_START")


@router.post("/rollback", status_code=status.HTTP_201_CREATED)
def trigger_rollback(
    payload: TriggerRollbackRequest, db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    _ensure_no_active_job(db)
    target = (payload.target_version or "").strip().lstrip("vV")
    if not target:
        last_success = (
            db.query(UpdateJob)
            .filter(UpdateJob.status == "SUCCESS", UpdateJob.previous_version.isnot(None))
            .order_by(UpdateJob.id.desc())
            .first()
        )
        target = last_success.previous_version if last_success else ""
    if not target:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Không xác định được phiên bản trước để rollback. Hãy chọn phiên bản cụ thể.",
        )
    if not SEMVER_RE.match(target):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Phiên bản rollback phải theo định dạng SemVer hợp lệ (ví dụ: 1.0.0).",
        )
    current = get_current_app_version()
    if target == current:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Hệ thống đang chạy sẵn phiên bản v{current}. Hãy chọn phiên bản khác để rollback.",
        )
    return _create_job(db, admin, "ROLLBACK", target, None, "OTA_ROLLBACK_START")


@router.get("/jobs")
def list_jobs(limit: int = 20, db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    jobs = db.query(UpdateJob).order_by(UpdateJob.id.desc()).limit(max(1, min(limit, 100)))
    return [_serialize_job(j) for j in jobs]


@router.get("/jobs/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    job = db.get(UpdateJob, job_id)
    if not job:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy update job.")
    return _serialize_job(job)


# ---------------------------------------------------------------- Pi OTA agent (X-OTA-Agent-Key)

@agent_router.get("/pending-job")
def agent_get_pending_job(db: Session = Depends(get_db)):
    job = db.query(UpdateJob).filter(UpdateJob.status == "PENDING").order_by(UpdateJob.id.asc()).first()
    if not job:
        return {"has_job": False, "job": None}
    release = db.get(SoftwareRelease, job.release_id) if job.release_id else None
    return {
        "has_job": True,
        "job": {
            "job_id": job.id,
            "action": job.action,
            "target_version": job.target_version,
            "previous_version": job.previous_version,
            "release_id": job.release_id,
            "download_path": f"/api/v1/ota/agent/releases/{release.id}/download" if release else None,
            "sha256": release.sha256 if release else None,
            "signature": release.signature if release else None,
        },
    }


@agent_router.get("/releases/{release_id}/download")
def agent_download_release(release_id: int, db: Session = Depends(get_db)):
    release = _get_release(db, release_id, require_file=True)
    return FileResponse(path=release.file_path, media_type="application/zip", filename=release.filename)


@agent_router.post("/jobs/{job_id}/status")
def agent_report_job_status(job_id: int, payload: AgentJobStatusUpdate, db: Session = Depends(get_db)):
    job = db.get(UpdateJob, job_id)
    if not job:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy job.")
    if job.status in TERMINAL_JOB_STATUSES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Job #{job.id} đã kết thúc với trạng thái {job.status}, không thể cập nhật lại.",
        )

    now = datetime.now(timezone.utc)
    if job.started_at is None and payload.status != "PENDING":
        job.started_at = now
    job.status = payload.status
    job.progress = payload.progress
    if payload.message:
        job.message = payload.message
    _append_job_log(job, payload.status, payload.message or payload.status)

    if payload.status in TERMINAL_JOB_STATUSES:
        job.completed_at = now
        db.add(AccessLog(
            action=f"OTA_{payload.status}",
            details=f"OTA Job #{job.id} ({job.action} -> v{job.target_version}): {payload.status} - {payload.message}",
        ))
    db.commit()
    db.refresh(job)
    return _serialize_job(job)


router.include_router(agent_router)
