#!/usr/bin/env bash
# Cài đặt Server + Edge trên Raspberry Pi OS (Bookworm/Trixie). Chạy lại an toàn: bỏ qua bước đã xong.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$ROOT/.venv"
REQS=("$ROOT/server/requirements.txt" "$ROOT/edge/requirements.txt")
FACE_DIR="$ROOT/edge/models/face"
OPENCV_ZOO="https://github.com/opencv/opencv_zoo/raw/main/models"

UPGRADE=false
FORCE_PIP=false
for arg in "$@"; do
    case "$arg" in
        --upgrade) UPGRADE=true ;;
        --force) FORCE_PIP=true ;;
        -h|--help)
            echo "Cách dùng: ./setup.sh [--upgrade] [--force]"
            echo "  --upgrade  chạy thêm 'apt full-upgrade'"
            echo "  --force    cài lại thư viện Python dù requirements không đổi"
            exit 0 ;;
        *) echo "Tham số không hợp lệ: $arg" >&2; exit 1 ;;
    esac
done

is_installed() { dpkg -s "$1" >/dev/null 2>&1; }
in_repo() { apt-cache show "$1" 2>/dev/null | grep -q '^Package:'; }

echo "[1/5] Gói hệ thống"
PKGS=(git git-lfs curl openssl python3-pip python3-venv python3-dev libzbar-dev python3-opencv
      libopenjp2-7 libjpeg-dev zlib1g-dev tesseract-ocr tesseract-ocr-vie i2c-tools python3-smbus)
# Mỗi nhóm: chọn gói đầu tiên có trong kho (tên gói khác nhau giữa Bookworm và Trixie).
ALTERNATIVES=("libzbar0t64 libzbar0" "libopenblas-dev libatlas-base-dev" "libtiff-dev libtiff6 libtiff5"
              "python3-rpi-lgpio python3-rpi.gpio")
grep -qi raspberry /proc/device-tree/model 2>/dev/null && ALTERNATIVES+=("python3-picamera2")

MISSING=()
for pkg in "${PKGS[@]}"; do is_installed "$pkg" || MISSING+=("$pkg"); done
MISSING_GROUPS=()
for group in "${ALTERNATIVES[@]}"; do
    found=false
    for pkg in $group; do is_installed "$pkg" && { found=true; break; }; done
    $found || MISSING_GROUPS+=("$group")
done

if $UPGRADE || [ ${#MISSING[@]} -gt 0 ] || [ ${#MISSING_GROUPS[@]} -gt 0 ]; then
    sudo apt update
    $UPGRADE && sudo apt full-upgrade -y
    for group in "${MISSING_GROUPS[@]}"; do
        for pkg in $group; do in_repo "$pkg" && { MISSING+=("$pkg"); break; }; done
    done
    [ ${#MISSING[@]} -gt 0 ] && sudo apt install -y "${MISSING[@]}"
else
    echo "  đã đủ"
fi

echo "[2/5] Bật I2C"
if command -v raspi-config >/dev/null; then sudo raspi-config nonint do_i2c 0 || true; else echo "  bỏ qua (không phải Pi OS)"; fi

echo "[3/5] Python venv"
[ -f "$VENV/bin/activate" ] || python3 -m venv --system-site-packages "$VENV"
# shellcheck disable=SC1091
source "$VENV/bin/activate"

echo "[4/5] Thư viện Python"
MARKER="$VENV/.deps_installed.sha256"
HASH="$(cat "${REQS[@]}" | sha256sum | cut -d' ' -f1)"
if $FORCE_PIP || [ "$(cat "$MARKER" 2>/dev/null)" != "$HASH" ]; then
    python -m pip install --upgrade pip
    pip install --upgrade-strategy only-if-needed -r "${REQS[0]}" -r "${REQS[1]}"
    if grep -qi raspberry /proc/device-tree/model 2>/dev/null && ! python -c "import RPi.GPIO" 2>/dev/null; then
        pip install rpi-lgpio || pip install RPi.GPIO
    fi
    echo "$HASH" > "$MARKER"
else
    echo "  requirements không đổi (dùng --force để cài lại)"
fi

echo "[5/5] Cấu hình, model Face ID, trọng số OCR"
python "$ROOT/scripts/env_sync.py"

download() {  # download <url> <file> <min_bytes>
    if [ ! -f "$2" ] || [ "$(wc -c < "$2")" -lt "$3" ]; then
        curl -fSL --retry 3 "$1" -o "$2" || echo "  không tải được $(basename "$2")"
    fi
}
mkdir -p "$FACE_DIR"
download "$OPENCV_ZOO/face_detection_yunet/face_detection_yunet_2023mar.onnx" \
    "$FACE_DIR/face_detection_yunet_2023mar.onnx" 100000
download "$OPENCV_ZOO/face_recognition_sface/face_recognition_sface_2021dec.onnx" \
    "$FACE_DIR/face_recognition_sface_2021dec.onnx" 10000000

# Trọng số PaddleOCR lưu bằng Git LFS: nếu mới chỉ là file pointer thì kéo về.
PADDLE_PARAM="$ROOT/edge/models/paddlex/official_models/PP-OCRv5_mobile_det/inference.pdiparams"
if [ -f "$PADDLE_PARAM" ] && [ "$(wc -c < "$PADDLE_PARAM")" -lt 1024 ]; then
    (cd "$ROOT" && git lfs install >/dev/null && git lfs pull) || echo "  git lfs pull thất bại"
fi

chmod +x "$ROOT"/*.sh
echo "Hoàn tất. Chạy: ./run_all.sh   (hoặc ./run_all.sh --mock nếu chưa cắm phần cứng)"
