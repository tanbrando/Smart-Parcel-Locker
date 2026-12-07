"""Create server/.env and edge/.env from the examples and share generated secrets between them.

    python scripts/env_sync.py        # used by scripts/setup.sh; safe to re-run
"""
import secrets
from pathlib import Path
from typing import Dict

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_ENV = REPO_ROOT / "server" / ".env"
EDGE_ENV = REPO_ROOT / "edge" / ".env"
PLACEHOLDER_MARKERS = ("change-in-production", "change-me")


def read_env(path: Path) -> Dict[str, str]:
    if not path.exists():
        return {}
    pairs = (
        line.split("=", 1)
        for line in path.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    return {key.strip(): value.strip() for key, value in pairs}


def upsert_env(path: Path, updates: Dict[str, str]) -> None:
    """Replace KEY=... lines in place and append missing keys; comments and order are kept."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    pending = dict(updates)
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if "=" in line and not line.lstrip().startswith("#") and key in pending:
            lines[i] = f"{key}={pending.pop(key)}"
    lines += [f"{key}={value}" for key, value in pending.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _usable(value: str) -> bool:
    return bool(value) and not any(marker in value for marker in PLACEHOLDER_MARKERS)


def ensure_env_files() -> None:
    for env in (SERVER_ENV, EDGE_ENV):
        example = env.with_name(".env.example")
        if not env.exists() and example.exists():
            env.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
            print(f"Created {env.relative_to(REPO_ROOT)}")


def sync_secrets() -> None:
    server, edge = read_env(SERVER_ENV), read_env(EDGE_ENV)
    secret_key = server.get("SECRET_KEY", "")
    if not _usable(secret_key):
        secret_key = secrets.token_hex(32)
    face_key = next(
        (k for k in (server.get("FACE_DEVICE_KEY", ""), edge.get("FACE_DEVICE_KEY", "")) if _usable(k)),
        secrets.token_hex(32),
    )
    upsert_env(SERVER_ENV, {"SECRET_KEY": secret_key, "FACE_DEVICE_KEY": face_key})
    upsert_env(EDGE_ENV, {"FACE_DEVICE_KEY": face_key})
    print("SECRET_KEY and FACE_DEVICE_KEY are set and shared between server/.env and edge/.env")


if __name__ == "__main__":
    ensure_env_files()
    sync_secrets()
