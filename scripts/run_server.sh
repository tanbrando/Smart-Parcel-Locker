#!/usr/bin/env bash
# Chỉ chạy FastAPI Server. Tùy chọn: --port, --https, --https-port, --reload (xem ./run_all.sh --help)
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec "$ROOT/run_all.sh" --server-only "$@"
