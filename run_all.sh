#!/usr/bin/env bash
# Chạy FastAPI Server (Web Portal + API) và/hoặc Edge Controller. Xem: ./run_all.sh --help
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_FILE="$ROOT/logs/server.log"
CERT_DIR="$ROOT/certs"

MODE=full            # full | server | edge
HOST=0.0.0.0
PORT=8000
HTTPS=false
HTTPS_PORT=8443
RELOAD=false
DISPLAY_PREVIEW=false

usage() {
    cat <<'EOF'
Cách dùng: ./run_all.sh [tùy chọn]
  (mặc định)          Server chạy nền + Edge chạy foreground (Ctrl+C dừng cả hai)
  --server-only       Chỉ chạy Server             (= ./scripts/run_server.sh)
  --edge-only         Chỉ chạy Edge               (= ./scripts/run_edge.sh)
  --test-hw           Chạy công cụ test phần cứng qua Keypad + LCD (+ --display để xem camera)
  --mock              Edge giả lập: MOCK_HARDWARE=true, CAMERA_MODE=test
  --display           Hiện cửa sổ camera qua X11 (MobaXterm)
  --server <url>      URL Server cho Edge (chỉ dùng với --edge-only)
  --port <n>          Cổng HTTP (mặc định 8000)
  --https             Mở thêm HTTPS tự ký để điện thoại dùng camera Face ID qua LAN
  --https-port <n>    Cổng HTTPS (mặc định 8443)
  --reload            uvicorn --reload (không dùng được cùng --https)
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --server-only) MODE=server ;;
        --edge-only) MODE=edge ;;
        --test-hw) MODE=test-hw ;;
        --mock) export MOCK_HARDWARE=true CAMERA_MODE=test ;;
        --display|--preview) DISPLAY_PREVIEW=true ;;
        --server) export SERVER_API_URL="$2"; shift ;;
        --port) PORT="$2"; shift ;;
        --https) HTTPS=true ;;
        --https-port) HTTPS_PORT="$2"; shift ;;
        --reload) RELOAD=true ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Tham số không hợp lệ: $1 (xem --help)" >&2; exit 1 ;;
    esac
    shift
done

cd "$ROOT"
[ -f .venv/bin/activate ] || { echo "Chưa có .venv — hãy chạy ./scripts/setup.sh" >&2; exit 1; }
# shellcheck disable=SC1091
source .venv/bin/activate
export PYTHONPATH="$ROOT" PYTHONUNBUFFERED=1
# server/.env và edge/.env do chính Python (pydantic-settings / python-dotenv) nạp.

# ------------------------------------------------------------------ helpers

port_in_use() { python -c "import socket,sys; sys.exit(socket.socket().connect_ex(('127.0.0.1', $1)) != 0)"; }

lan_ip() { hostname -I 2>/dev/null | awk '{print $1}' | grep . || echo 127.0.0.1; }

# Chứng chỉ tự ký có SAN = IP LAN (iOS yêu cầu SAN, hạn <= 825 ngày, EKU serverAuth).
ensure_dev_cert() {
    local ip="$1" cert="$CERT_DIR/dev-cert.pem" key="$CERT_DIR/dev-key.pem"
    if [ -f "$key" ] && openssl x509 -in "$cert" -noout -text 2>/dev/null | grep -qE "IP Address:${ip}(,|$)"; then
        return
    fi
    command -v openssl >/dev/null || { echo "Cần openssl cho --https" >&2; exit 1; }
    mkdir -p "$CERT_DIR"
    MSYS_NO_PATHCONV=1 openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 825 -subj "/CN=SmartLocker Dev" \
        -addext "subjectAltName=IP:${ip},IP:127.0.0.1,DNS:localhost" -addext "extendedKeyUsage=serverAuth" \
        -keyout "$key" -out "$cert" >/dev/null 2>&1
}

server_command() {
    if $HTTPS; then
        ensure_dev_cert "$(lan_ip)"
        $RELOAD && echo "--reload bị bỏ qua khi dùng --https"
        SERVER_CMD=(python -m server.serve --host "$HOST" --port "$PORT" --https-port "$HTTPS_PORT"
                    --ssl-certfile "$CERT_DIR/dev-cert.pem" --ssl-keyfile "$CERT_DIR/dev-key.pem")
    else
        SERVER_CMD=(uvicorn server.main:app --host "$HOST" --port "$PORT")
        $RELOAD && SERVER_CMD+=(--reload)
    fi
    for p in "$PORT" $($HTTPS && echo "$HTTPS_PORT"); do
        if port_in_use "$p"; then
            echo "Cổng $p đang bận (server cũ? pkill -f 'server.main:app|server.serve')" >&2
            exit 1
        fi
    done
    echo "Web: http://$(lan_ip):$PORT"
    $HTTPS && echo "HTTPS (camera): https://$(lan_ip):$HTTPS_PORT/portal"
}

wait_for_health() {
    for _ in $(seq 30); do
        kill -0 "$SERVER_PID" 2>/dev/null || break
        python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$PORT/health', timeout=1)" 2>/dev/null && return
        sleep 1
    done
    echo "Server không khởi động được. Log:" >&2
    tail -n 30 "$LOG_FILE" >&2
    exit 1
}

# Chỉ bật preview khi có X11 và OpenCV có GUI; nếu không thì tắt để tránh crash Qt.
setup_display() {
    # Giữ XAUTHORITY khi chạy qua sudo để X11 forwarding không báo "No authorisation provided".
    if [ -n "${DISPLAY:-}" ] && [ -z "${XAUTHORITY:-}" ] && [ -n "${SUDO_USER:-}" ]; then
        local home; home="$(getent passwd "$SUDO_USER" | cut -d: -f6 || true)"
        [ -f "$home/.Xauthority" ] && export XAUTHORITY="$home/.Xauthority"
    fi
    $DISPLAY_PREVIEW || return 0
    export CAMERA_PREVIEW=false
    if [ -z "${DISPLAY:-}" ]; then
        echo "--display: chưa có DISPLAY. Bật X server + X11-Forwarding trong MobaXterm, và 'sudo apt install xauth' trên Pi."
    elif ! python -c "import cv2; cv2.namedWindow('t'); cv2.destroyAllWindows()" >/dev/null 2>&1; then
        echo "--display: OpenCV không mở được cửa sổ (bản headless? 'pip uninstall -y opencv-python-headless')."
    else
        export CAMERA_PREVIEW=true
    fi
}

run_edge() {
    setup_display
    python -c "from edge.config import FACE_DEVICE_KEY as k, FACE_YUNET_PATH as y, FACE_SFACE_PATH as s
print('Face ID:', 'sẵn sàng' if k and y.exists() and s.exists() else 'thiếu model/FACE_DEVICE_KEY (chạy ./scripts/setup.sh)')"
    python -u edge/main.py
}

# ------------------------------------------------------------------ main

check_systemd_conflict() {
    command -v systemctl >/dev/null 2>&1 || return 0
    for svc in "$@"; do
        if systemctl is-active --quiet "$svc" 2>/dev/null; then
            echo "Service $svc đang chạy nền qua systemd. Hãy tắt trước:" >&2
            echo "  sudo systemctl stop smart-locker-server smart-locker-edge smart-locker-ota" >&2
            exit 1
        fi
    done
}

case "$MODE" in
    server)
        check_systemd_conflict smart-locker-server.service
        server_command
        exec "${SERVER_CMD[@]}"
        ;;
    edge)
        check_systemd_conflict smart-locker-edge.service
        run_edge
        ;;
    test-hw)
        check_systemd_conflict smart-locker-edge.service
        setup_display
        if [ "${CAMERA_PREVIEW:-false}" = "true" ]; then
            python -u scripts/test_hardware.py --preview
        else
            python -u scripts/test_hardware.py --no-preview
        fi
        ;;
    full)
        check_systemd_conflict smart-locker-server.service smart-locker-edge.service
        server_command
        mkdir -p "$(dirname "$LOG_FILE")"
        "${SERVER_CMD[@]}" >"$LOG_FILE" 2>&1 &
        SERVER_PID=$!
        # Server chạy nền không nhận Ctrl+C, nên phải tự dừng khi script kết thúc.
        trap 'kill "$SERVER_PID" 2>/dev/null && wait "$SERVER_PID" 2>/dev/null || true' EXIT
        trap 'exit 130' INT TERM
        wait_for_health
        echo "Server sẵn sàng (PID $SERVER_PID, log: logs/server.log)"
        export SERVER_API_URL="http://127.0.0.1:$PORT"
        run_edge
        ;;
esac
