#!/usr/bin/env bash
# Chỉ chạy Edge Controller. Tùy chọn: --mock, --display, --server <url> (xem ./run_all.sh --help)
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec "$ROOT/run_all.sh" --edge-only "$@"
