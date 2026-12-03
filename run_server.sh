#!/usr/bin/env bash
# Chỉ chạy FastAPI Server. Tùy chọn: --port, --https, --https-port, --reload (xem ./run_all.sh --help)
exec "$(dirname "${BASH_SOURCE[0]}")/run_all.sh" --server-only "$@"
