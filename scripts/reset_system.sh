#!/usr/bin/env bash
# Reset hệ thống Smart Parcel Locker (DB, đăng nhập/đăng ký, đơn hàng, Face ID, log, tùy chọn xoay secrets).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AUTO_YES=false
PY_ARGS=()

usage() {
    cat <<'EOF'
Cách dùng: ./scripts/reset_system.sh [tùy chọn]
  (mặc định)        Xóa sạch DB & tạo lại mặc định (đơn hàng, Face ID, tài khoản tạo thêm, nhật ký, ngăn tủ, log)
  --keep-users      Giữ tài khoản đăng nhập; chỉ xóa đơn hàng, nhật ký, Face ID và reset 4 ngăn về EMPTY
  --rotate-secrets  Sinh mới SECRET_KEY & FACE_DEVICE_KEY (đăng xuất toàn bộ phiên cũ)
  --clean-certs     Xóa thêm chứng chỉ HTTPS tự ký trong certs/
  -y, --yes         Không hỏi xác nhận
  -h, --help        Hiển thị hướng dẫn này
EOF
}

for arg in "$@"; do
    case "$arg" in
        -y|--yes) AUTO_YES=true ;;
        --keep-users|--rotate-secrets|--clean-certs) PY_ARGS+=("$arg") ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Tham số không hợp lệ: $arg (xem --help)" >&2; exit 1 ;;
    esac
done

cd "$ROOT"
[ -f .venv/bin/activate ] || { echo "Chưa có .venv — hãy chạy ./scripts/setup.sh" >&2; exit 1; }
# shellcheck disable=SC1091
source .venv/bin/activate
export PYTHONPATH="$ROOT"

if python -c "import socket,sys; sys.exit(socket.socket().connect_ex(('127.0.0.1', 8000)) != 0)" 2>/dev/null; then
    echo "⚠️  Cảnh báo: Server đang chạy trên cổng 8000. Hãy dừng ./run_all.sh trước để tránh khóa file SQLite." >&2
fi

if ! $AUTO_YES; then
    echo "⚠️  Hành động này sẽ RESET dữ liệu hệ thống Smart Parcel Locker (${PY_ARGS[*]:-full reset})."
    read -r -p "Bạn có chắc muốn tiếp tục? [y/N]: " confirm
    case "${confirm,,}" in
        y|yes) ;;
        *) echo "Đã hủy reset."; exit 0 ;;
    esac
fi

python "$ROOT/scripts/reset_system.py" "${PY_ARGS[@]}"
