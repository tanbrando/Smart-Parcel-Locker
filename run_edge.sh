#!/usr/bin/env bash
# Chỉ chạy Edge Controller. Tùy chọn: --mock, --display, --server <url> (xem ./run_all.sh --help)
exec "$(dirname "${BASH_SOURCE[0]}")/run_all.sh" --edge-only "$@"
