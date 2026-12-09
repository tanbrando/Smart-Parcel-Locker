#!/usr/bin/env bash
# Cài đặt Smart Parcel Locker (Server + Edge) trên Raspberry Pi OS (Bookworm/Trixie).
# Chạy lại an toàn: tự bỏ qua bước đã hoàn tất.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$ROOT/.venv"
REQS=("$ROOT/server/requirements.txt" "$ROOT/edge/requirements.txt")
FACE_DIR="$ROOT/edge/models/face"
OPENCV_ZOO="https://github.com/opencv/opencv_zoo/raw/main/models"

UPGRADE=false
FORCE_PIP=false
SKIP_CALIBRATE=false
for arg in "$@"; do
    case "$arg" in
        --upgrade) UPGRADE=true ;;
        --force) FORCE_PIP=true ;;
        --skip-calibrate) SKIP_CALIBRATE=true ;;
        -h|--help)
            echo "Cách dùng: ./scripts/setup.sh [--upgrade] [--force] [--skip-calibrate]"
            echo "  --upgrade         chạy thêm 'apt full-upgrade'"
            echo "  --force           cài lại thư viện Python dù requirements không đổi"
            echo "  --skip-calibrate  bỏ qua bước đo chiều cao rỗng 4 ngăn bằng HC-SR04"
            exit 0 ;;
        *) echo "Tham số không hợp lệ: $arg" >&2; exit 1 ;;
    esac
done

is_installed() { dpkg -s "$1" >/dev/null 2>&1; }
in_repo() { apt-cache show "$1" 2>/dev/null | grep -q '^Package:'; }
is_pi() { grep -qi raspberry /proc/device-tree/model 2>/dev/null; }

echo "[1/6] Gói hệ thống"
PKGS=(git git-lfs curl openssl rsync xauth python3-pip python3-venv python3-dev libzbar-dev python3-opencv
      libopenjp2-7 libjpeg-dev zlib1g-dev tesseract-ocr tesseract-ocr-vie i2c-tools python3-smbus)
# Mỗi nhóm: chọn gói đầu tiên có trong kho (tên gói khác nhau giữa Bookworm và Trixie).
ALTERNATIVES=("libzbar0t64 libzbar0" "libopenblas-dev libatlas-base-dev" "libtiff-dev libtiff6 libtiff5"
              "python3-rpi-lgpio python3-rpi.gpio")
is_pi && ALTERNATIVES+=("python3-picamera2")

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

echo "[2/6] Bật I2C & phân quyền thiết bị (i2c, gpio, video)"
if command -v raspi-config >/dev/null; then
    sudo raspi-config nonint do_i2c 0 || true
else
    echo "  bỏ qua raspi-config (không phải Pi OS)"
fi
TARGET_USER="${SUDO_USER:-$USER}"
for grp in i2c gpio video; do
    if getent group "$grp" >/dev/null 2>&1 && ! id -nG "$TARGET_USER" 2>/dev/null | grep -qw "$grp"; then
        sudo usermod -aG "$grp" "$TARGET_USER" || true
        echo "  đã thêm '$TARGET_USER' vào nhóm $grp (đăng nhập lại để có hiệu lực)"
    fi
done

echo "[3/6] Python venv"
[ -f "$VENV/bin/activate" ] || python3 -m venv --system-site-packages "$VENV"
# shellcheck disable=SC1091
source "$VENV/bin/activate"

echo "[4/6] Thư viện Python"
MARKER="$VENV/.deps_installed.sha256"
HASH="$(cat "${REQS[@]}" | sha256sum | cut -d' ' -f1)"
if $FORCE_PIP || [ "$(cat "$MARKER" 2>/dev/null)" != "$HASH" ]; then
    python -m pip install --upgrade pip
    # Nếu python3-opencv hệ thống đã có đủ YuNet/SFace + GUI X11 thì không cài đè opencv-python-headless
    # (tránh làm hỏng --display / --preview qua MobaXterm).
    if python3 -c "import cv2; assert hasattr(cv2, 'FaceDetectorYN') and hasattr(cv2, 'FaceRecognizerSF')" >/dev/null 2>&1; then
        TMP_REQ="$(mktemp)"
        trap 'rm -f "$TMP_REQ"' EXIT
        grep -h -vi '^opencv-python-headless' "${REQS[0]}" "${REQS[1]}" | grep -v '^[[:space:]]*$' | grep -v '^[[:space:]]*#' > "$TMP_REQ"
        pip install --upgrade-strategy only-if-needed -r "$TMP_REQ"
        pip uninstall -y opencv-python-headless >/dev/null 2>&1 || true
        rm -f "$TMP_REQ"
        trap - EXIT
    else
        pip install --upgrade-strategy only-if-needed -r "${REQS[0]}" -r "${REQS[1]}"
    fi
    if is_pi && ! python -c "import RPi.GPIO" 2>/dev/null; then
        pip install rpi-lgpio || pip install RPi.GPIO
    fi
    echo "$HASH" > "$MARKER"
else
    echo "  requirements không đổi (dùng --force để cài lại)"
fi

echo "[5/6] Cấu hình .env, Database, model Face ID & trọng số OCR"
python "$ROOT/scripts/env_sync.py"
PYTHONPATH="$ROOT" python -c "from server.db.init_db import init_database; init_database(); print('  Database đã sẵn sàng')"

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

echo "[6/6] Hiệu chuẩn chiều cao rỗng cho từng ngăn tủ (HC-SR04)"
if $SKIP_CALIBRATE; then
    echo "  bỏ qua (--skip-calibrate)"
elif ! is_pi; then
    echo "  bỏ qua (không chạy trên Raspberry Pi; dùng: python scripts/calibrate_lockers.py --save-env)"
else
    echo "  ⚠️  LƯU Ý: Hãy BỎ HẾT ĐỒ ra khỏi cả 4 ngăn tủ trước khi đo chiều cao rỗng!"
    if [ -t 0 ]; then
        read -r -p "  Nhấn Enter để bắt đầu đo bằng HC-SR04 (hoặc nhập 's' để bỏ qua): " ans || true
        if [[ "${ans,,}" == "s" ]]; then
            echo "  đã bỏ qua bước hiệu chuẩn"
        else
            PYTHONPATH="$ROOT" python "$ROOT/scripts/calibrate_lockers.py" --save-env || echo "  ⚠️  Hiệu chuẩn chưa hoàn tất (giữ nguyên giá trị hiện tại)"
        fi
    else
        PYTHONPATH="$ROOT" python "$ROOT/scripts/calibrate_lockers.py" --save-env || echo "  ⚠️  Hiệu chuẩn chưa hoàn tất (giữ nguyên giá trị hiện tại)"
    fi
fi

chmod +x "$ROOT/run_all.sh" "$ROOT/scripts"/*.sh "$ROOT/ota/install_systemd.sh"
echo "Hoàn tất. Chạy: ./run_all.sh   (hoặc ./run_all.sh --mock nếu chưa cắm phần cứng)"
