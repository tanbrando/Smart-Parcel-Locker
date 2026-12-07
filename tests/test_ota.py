"""
Unit & Integration Tests for OTA Software Update (Service + Standalone Agent).
Verifies:
- Safe ZIP validation (Zip Slip / path traversal rejection, manifest version check)
- SHA-256 hashing & HMAC release signature verification
- Successful OTA update (1.0.0 -> 1.1.0)
- Automatic rollback on failed health check (1.1.0 -> 1.2.0 broken -> rolled back to 1.1.0)
- Tampered package rejection without disturbing active release
"""
import json
import tempfile
import zipfile
from pathlib import Path

from ota.agent import OTAAgent
from server.services.ota_service import (
    compute_file_sha256,
    sign_release_hash,
    validate_zip_archive,
    verify_release_signature,
)


def _make_release_zip(zip_path: Path, version: str, extra_files=None):
    manifest = {"app_name": "smart-parcel-locker", "version": version}
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("VERSION", f"{version}\n")
        zf.writestr("server/app_marker.txt", f"release-{version}\n")
        if extra_files:
            for name, content in extra_files.items():
                zf.writestr(name, content)


def test_zip_validation_and_zip_slip_rejection():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)

        # 1. Valid ZIP
        good_zip = tmp_dir / "good.zip"
        _make_release_zip(good_zip, "1.1.0")
        ok, reason, manifest = validate_zip_archive(good_zip, expected_version="1.1.0")
        assert ok is True, reason
        assert manifest["version"] == "1.1.0"

        # 2. Version mismatch
        ok_ver, _, _ = validate_zip_archive(good_zip, expected_version="2.0.0")
        assert ok_ver is False

        # 3. Path traversal (Zip Slip)
        evil_zip = tmp_dir / "evil.zip"
        _make_release_zip(evil_zip, "1.1.0", extra_files={"../../etc/passwd": "pwned"})
        ok_evil, reason_evil, _ = validate_zip_archive(evil_zip)
        assert ok_evil is False
        assert "path traversal" in reason_evil.lower()


def test_sha256_and_signature_verification():
    with tempfile.TemporaryDirectory() as tmp:
        z = Path(tmp) / "rel.zip"
        _make_release_zip(z, "1.1.0")
        digest = compute_file_sha256(z)
        sig = sign_release_hash(digest, "1.1.0", secret="test-secret")
        assert verify_release_signature(digest, "1.1.0", sig, secret="test-secret") is True
        assert verify_release_signature(digest, "1.1.1", sig, secret="test-secret") is False
        assert verify_release_signature(digest, "1.1.0", "bad-sig", secret="test-secret") is False


def test_agent_update_and_auto_rollback():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "ota_base"
        zips_dir = Path(tmp) / "server_zips"
        zips_dir.mkdir(parents=True)

        # Seed initial release 1.0.0
        rel_100 = base / "releases" / "1.0.0"
        rel_100.mkdir(parents=True)
        (rel_100 / "VERSION").write_text("1.0.0\n", encoding="utf-8")

        statuses = []
        health_behavior = {"pass": True}

        agent = OTAAgent(
            server_url="http://127.0.0.1:8000",
            agent_key="k",
            signing_key="test-secret",
            base_dir=base,
            restart_fn=lambda: True,
            health_check_fn=lambda ver, timeout: health_behavior["pass"],
        )
        agent.switch_current_symlink(rel_100)
        agent.report_status = lambda jid, st, prog, msg: statuses.append((jid, st, prog, msg))

        # --- 1. Successful update 1.0.0 -> 1.1.0 ---
        zip_110 = zips_dir / "release-v1.1.0.zip"
        _make_release_zip(zip_110, "1.1.0")
        sha_110 = compute_file_sha256(zip_110)
        sig_110 = sign_release_hash(sha_110, "1.1.0", secret="test-secret")
        agent._download_zip = lambda path, ver: zips_dir / f"release-v{ver}.zip"

        res1 = agent.process_job(
            {
                "job_id": 1,
                "action": "UPDATE",
                "target_version": "1.1.0",
                "download_path": "/mock/1.1.0",
                "sha256": sha_110,
                "signature": sig_110,
            }
        )
        assert res1 == "SUCCESS"
        assert (agent.current_link / "VERSION").read_text(encoding="utf-8").strip() == "1.1.0"

        # --- 2. Tampered signature rejected without changing current (stays 1.1.0) ---
        zip_bad = zips_dir / "release-v1.1.9.zip"
        _make_release_zip(zip_bad, "1.1.9")
        sha_bad = compute_file_sha256(zip_bad)
        res_tamper = agent.process_job(
            {
                "job_id": 2,
                "action": "UPDATE",
                "target_version": "1.1.9",
                "download_path": "/mock/1.1.9",
                "sha256": sha_bad,
                "signature": "forged-signature",
            }
        )
        assert res_tamper == "FAILED"
        assert (agent.current_link / "VERSION").read_text(encoding="utf-8").strip() == "1.1.0"

        # --- 3. Broken release 1.2.0 fails health check -> auto rollback to 1.1.0 ---
        zip_120 = zips_dir / "release-v1.2.0.zip"
        _make_release_zip(zip_120, "1.2.0")
        sha_120 = compute_file_sha256(zip_120)
        sig_120 = sign_release_hash(sha_120, "1.2.0", secret="test-secret")
        health_behavior["pass"] = False

        res_rb = agent.process_job(
            {
                "job_id": 3,
                "action": "UPDATE",
                "target_version": "1.2.0",
                "download_path": "/mock/1.2.0",
                "sha256": sha_120,
                "signature": sig_120,
            }
        )
        assert res_rb == "ROLLED_BACK"
        assert (agent.current_link / "VERSION").read_text(encoding="utf-8").strip() == "1.1.0"
        # Broken release directory should be cleaned up after rollback
        assert not (base / "releases" / "1.2.0").exists()


def test_rollback_and_agent_reject_path_traversal_version():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "ota_base"
        rel_100 = base / "releases" / "1.0.0"
        rel_100.mkdir(parents=True)
        (rel_100 / "VERSION").write_text("1.0.0\n", encoding="utf-8")

        shared_marker = base / "shared" / "keep.txt"
        shared_marker.parent.mkdir(parents=True, exist_ok=True)
        shared_marker.write_text("do-not-delete", encoding="utf-8")

        statuses = []
        agent = OTAAgent(
            server_url="http://127.0.0.1:8000",
            agent_key="k",
            signing_key="test-secret",
            base_dir=base,
            restart_fn=lambda: True,
            health_check_fn=lambda ver, timeout: True,
        )
        agent.switch_current_symlink(rel_100)
        agent.report_status = lambda jid, st, prog, msg: statuses.append((jid, st, prog, msg))

        # Path traversal in ROLLBACK target_version must be rejected
        res_rb = agent.process_job({"job_id": 10, "action": "ROLLBACK", "target_version": "../shared"})
        assert res_rb == "FAILED"
        assert shared_marker.is_file()
        assert (agent.current_link / "VERSION").read_text(encoding="utf-8").strip() == "1.0.0"

        # Path traversal in UPDATE target_version must be rejected without touching ../shared
        res_up = agent.process_job(
            {
                "job_id": 11,
                "action": "UPDATE",
                "target_version": "../shared",
                "download_path": "/mock/evil",
                "sha256": "0" * 64,
                "signature": "0" * 64,
            }
        )
        assert res_up == "FAILED"
        assert shared_marker.is_file()

    # Router trigger_rollback must reject non-SemVer / traversal target_version with 400
    import pytest
    from fastapi import HTTPException
    from unittest.mock import MagicMock
    from server.routers.ota import TriggerRollbackRequest, trigger_rollback

    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.order_by.return_value.first.return_value = None
    mock_admin = MagicMock(full_name="Admin")

    with pytest.raises(HTTPException) as exc_info:
        trigger_rollback(TriggerRollbackRequest(target_version="../../shared"), db=mock_db, admin=mock_admin)
    assert exc_info.value.status_code == 400


def test_ota_keys_loaded_from_settings_dotenv(monkeypatch):
    from server.core.config import Settings
    import server.services.ota_service as ota_service

    monkeypatch.delenv("OTA_SIGNING_KEY", raising=False)
    monkeypatch.delenv("OTA_AGENT_KEY", raising=False)

    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp) / ".env"
        env_file.write_text(
            "OTA_SIGNING_KEY=dotenv-signing-secret-123\n"
            "OTA_AGENT_KEY=dotenv-agent-secret-456\n",
            encoding="utf-8",
        )
        loaded = Settings(_env_file=str(env_file))
        assert loaded.OTA_SIGNING_KEY == "dotenv-signing-secret-123"
        assert loaded.OTA_AGENT_KEY == "dotenv-agent-secret-456"

        import server.core.config as cfg_mod
        monkeypatch.setattr(cfg_mod, "settings", loaded)
        assert ota_service.get_ota_signing_key() == "dotenv-signing-secret-123"
        assert ota_service.get_ota_agent_key() == "dotenv-agent-secret-456"


def test_safe_extract_zip_enforces_actual_uncompressed_byte_limit(monkeypatch):
    import pytest
    import server.services.ota_service as ota_service

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        z = tmp_dir / "payload.zip"
        _make_release_zip(z, "1.1.0", extra_files={"big.txt": "A" * 4096})
        dest = tmp_dir / "out"

        # Simulate forged ZIP header passing validate_zip_archive, while actual extracted bytes exceed cap
        monkeypatch.setattr(ota_service, "validate_zip_archive", lambda path, expected_version=None: (True, "OK", {}))
        monkeypatch.setattr(ota_service, "MAX_UNZIPPED_BYTES", 512)

        with pytest.raises(ValueError, match="giới hạn|limit|zip bomb"):
            ota_service.safe_extract_zip(z, dest)


def test_agent_recovers_interrupted_job_from_state_json():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "ota_base"
        rel_110 = base / "releases" / "1.1.0"
        rel_120 = base / "releases" / "1.2.0"
        rel_110.mkdir(parents=True)
        rel_120.mkdir(parents=True)
        (rel_110 / "VERSION").write_text("1.1.0\n", encoding="utf-8")
        (rel_120 / "VERSION").write_text("BROKEN\n", encoding="utf-8")

        statuses = []
        agent = OTAAgent(
            server_url="http://127.0.0.1:8000",
            agent_key="k",
            signing_key="test-secret",
            base_dir=base,
            restart_fn=lambda: True,
            health_check_fn=lambda ver, timeout: ver == "1.1.0",
        )
        agent.switch_current_symlink(rel_120)
        agent.report_status = lambda jid, st, prog, msg: statuses.append((jid, st, prog, msg))

        # Simulate power loss right after switching symlink to broken 1.2.0
        agent._save_state(
            {
                "job_id": 9,
                "step": "HEALTH_CHECK",
                "target_version": "1.2.0",
                "previous_dir": str(rel_110),
            }
        )

        recovered = agent.recover_interrupted_job()
        assert recovered == "ROLLED_BACK"
        assert (agent.current_link / "VERSION").read_text(encoding="utf-8").strip() == "1.1.0"
        assert not agent.state_file.exists()
        assert not rel_120.exists()
        assert any(jid == 9 and st == "ROLLED_BACK" for jid, st, _, _ in statuses)


def test_agent_status_endpoint_rejects_invalid_and_terminal_updates():
    import pytest
    from fastapi import HTTPException
    from pydantic import ValidationError
    from unittest.mock import MagicMock
    from server.db.models import UpdateJob
    from server.routers.ota import AgentJobStatusUpdate, agent_report_job_status

    # 1. Unknown status rejected by schema
    with pytest.raises(ValidationError):
        AgentJobStatusUpdate(status="HACKED_STATUS", progress=50, message="bad")

    # 2. Mutating an already-terminal job rejected with 409
    terminal_job = UpdateJob(
        id=5,
        action="UPDATE",
        target_version="1.1.0",
        previous_version="1.0.0",
        status="SUCCESS",
        progress=100,
        message="Done",
        logs_json="[]",
    )
    mock_db = MagicMock()
    mock_db.get.return_value = terminal_job

    with pytest.raises(HTTPException) as exc_info:
        agent_report_job_status(
            job_id=5,
            payload=AgentJobStatusUpdate(status="DOWNLOADING", progress=10, message="overwrite"),
            db=mock_db,
        )
    assert exc_info.value.status_code == 409


def test_agent_installs_requirements_only_when_changed():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "ota_base"
        zips_dir = Path(tmp) / "server_zips"
        zips_dir.mkdir(parents=True)

        # Seed initial release 1.0.0 with server/requirements.txt
        rel_100 = base / "releases" / "1.0.0"
        (rel_100 / "server").mkdir(parents=True)
        (rel_100 / "VERSION").write_text("1.0.0\n", encoding="utf-8")
        (rel_100 / "server" / "requirements.txt").write_text("fastapi==0.115.0\n", encoding="utf-8")

        pip_calls = []
        pip_succeed = {"ok": True}

        def fake_pip_install(req_path: Path) -> bool:
            pip_calls.append(req_path.read_text(encoding="utf-8").strip())
            return pip_succeed["ok"]

        agent = OTAAgent(
            server_url="http://127.0.0.1:8000",
            agent_key="k",
            signing_key="test-secret",
            base_dir=base,
            restart_fn=lambda: True,
            health_check_fn=lambda ver, timeout: True,
            pip_install_fn=fake_pip_install,
        )
        agent.switch_current_symlink(rel_100)
        agent.report_status = lambda jid, st, prog, msg: None
        agent._download_zip = lambda path, ver: zips_dir / f"release-v{ver}.zip"

        # 1. Same requirements.txt -> pip install MUST be skipped
        zip_110 = zips_dir / "release-v1.1.0.zip"
        _make_release_zip(zip_110, "1.1.0", extra_files={"server/requirements.txt": "fastapi==0.115.0\n"})
        sha_110 = compute_file_sha256(zip_110)
        res1 = agent.process_job(
            {
                "job_id": 20,
                "action": "UPDATE",
                "target_version": "1.1.0",
                "download_path": "/mock/1.1.0",
                "sha256": sha_110,
                "signature": sign_release_hash(sha_110, "1.1.0", secret="test-secret"),
            }
        )
        assert res1 == "SUCCESS"
        assert pip_calls == []

        # 2. Changed requirements.txt -> pip install MUST run
        zip_120 = zips_dir / "release-v1.2.0.zip"
        _make_release_zip(
            zip_120,
            "1.2.0",
            extra_files={"server/requirements.txt": "fastapi==0.115.0\nhttpx==0.27.0\n"},
        )
        sha_120 = compute_file_sha256(zip_120)
        res2 = agent.process_job(
            {
                "job_id": 21,
                "action": "UPDATE",
                "target_version": "1.2.0",
                "download_path": "/mock/1.2.0",
                "sha256": sha_120,
                "signature": sign_release_hash(sha_120, "1.2.0", secret="test-secret"),
            }
        )
        assert res2 == "SUCCESS"
        assert len(pip_calls) == 1
        assert "httpx==0.27.0" in pip_calls[0]

        # 3. Failed pip install -> abort before switching symlink, keep 1.2.0 intact
        pip_succeed["ok"] = False
        zip_130 = zips_dir / "release-v1.3.0.zip"
        _make_release_zip(
            zip_130,
            "1.3.0",
            extra_files={"server/requirements.txt": "fastapi==0.115.0\nnonexistent-pkg==9.9.9\n"},
        )
        sha_130 = compute_file_sha256(zip_130)
        res3 = agent.process_job(
            {
                "job_id": 22,
                "action": "UPDATE",
                "target_version": "1.3.0",
                "download_path": "/mock/1.3.0",
                "sha256": sha_130,
                "signature": sign_release_hash(sha_130, "1.3.0", secret="test-secret"),
            }
        )
        assert res3 == "FAILED"
        assert (agent.current_link / "VERSION").read_text(encoding="utf-8").strip() == "1.2.0"
        assert not (base / "releases" / "1.3.0").exists()


def test_decoupled_agent_falls_back_to_secret_key_env(monkeypatch):
    import builtins
    import server.services.ota_service as ota_service

    monkeypatch.delenv("OTA_SIGNING_KEY", raising=False)
    monkeypatch.delenv("OTA_AGENT_KEY", raising=False)
    monkeypatch.setenv("SECRET_KEY", "pi-env-file-secret-key")

    real_import = builtins.__import__

    def block_server_config(name, *args, **kwargs):
        if name == "server.core.config":
            raise ModuleNotFoundError("Simulated decoupled agent without server package")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", block_server_config)
    assert ota_service.get_ota_signing_key() == "pi-env-file-secret-key"
    assert ota_service.get_ota_agent_key() == "pi-env-file-secret-key"


def test_report_status_does_not_retry_on_409_conflict(monkeypatch):
    from unittest.mock import MagicMock
    import ota.agent as agent_mod

    with tempfile.TemporaryDirectory() as tmp:
        agent = OTAAgent(server_url="http://127.0.0.1:8000", agent_key="k", signing_key="s", base_dir=Path(tmp))
        mock_post = MagicMock(return_value=MagicMock(status_code=409))
        monkeypatch.setattr(agent_mod.requests, "post", mock_post)
        agent.report_status(99, "SUCCESS", 100, "already done")
        assert mock_post.call_count == 1


if __name__ == "__main__":
    tests = [
        test_zip_validation_and_zip_slip_rejection,
        test_sha256_and_signature_verification,
        test_agent_update_and_auto_rollback,
    ]
    print(f"Running {len(tests)} OTA Software Update tests...\n")
    for fn in tests:
        fn()
        print(f"  [PASS] {fn.__name__}")
    print("\nAll OTA tests passed successfully!")
