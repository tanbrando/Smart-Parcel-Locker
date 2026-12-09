#!/usr/bin/env bash
# Cài layout OTA (/opt/smart-locker/{releases,current,shared}) và 3 systemd service: server, edge, ota agent.
set -euo pipefail

APP_USER="${SUDO_USER:-$USER}"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE=/opt/smart-locker
AGENT_DIR=/opt/smart-locker-ota
VERSION="$(tr -d '[:space:]' < "$SRC/VERSION" 2>/dev/null || echo 1.0.0)"
RELEASE="$BASE/releases/$VERSION"
SHARED_FILES=(server/.env edge/.env parcel_locker.db)   # dữ liệu giữ nguyên qua mọi bản OTA
SHARED_DIRS=(ota_storage certs edge/models)

echo "Cài OTA cho user $APP_USER, phiên bản $VERSION"
command -v rsync >/dev/null 2>&1 || { echo "Thiếu 'rsync'. Hãy cài: sudo apt install -y rsync" >&2; exit 1; }
if [ ! -d "$SRC/.venv" ] && [ ! -e "$BASE/.venv" ]; then
    echo "Không tìm thấy .venv tại $SRC/.venv. Hãy chạy ./scripts/setup.sh trước." >&2
    exit 1
fi
sudo mkdir -p "$RELEASE" "$BASE/downloads" "$BASE/shared/server" "$BASE/shared/edge" "$AGENT_DIR"
sudo chown -R "$APP_USER:$APP_USER" "$BASE" "$AGENT_DIR"

rsync -a --exclude=.venv --exclude=.git --exclude=__pycache__ "$SRC/" "$RELEASE/"
ln -sfn "$RELEASE" "$BASE/current"
# .venv dùng chung để OTA không phải cài lại OpenCV/PaddleOCR.
[ -d "$SRC/.venv" ] && [ ! -e "$BASE/.venv" ] && ln -s "$SRC/.venv" "$BASE/.venv"

# Chuyển dữ liệu của bản đầu tiên sang shared/ rồi thay bằng symlink.
for item in "${SHARED_FILES[@]}"; do
    if [ -f "$RELEASE/$item" ] && [ ! -L "$RELEASE/$item" ]; then
        [ -e "$BASE/shared/$item" ] || mv "$RELEASE/$item" "$BASE/shared/$item"
        rm -f "$RELEASE/$item"
    fi
    # DB luôn được link (SQLite tự tạo file ở shared/ nếu chưa có).
    if [ -e "$BASE/shared/$item" ] || [ "$item" = parcel_locker.db ]; then
        ln -sfn "$BASE/shared/$item" "$RELEASE/$item"
    fi
done
for dir in "${SHARED_DIRS[@]}"; do
    mkdir -p "$BASE/shared/$dir"
    if [ -d "$RELEASE/$dir" ] && [ ! -L "$RELEASE/$dir" ]; then
        cp -a -n "$RELEASE/$dir/." "$BASE/shared/$dir/" || true  # cp -n trả về lỗi khi bỏ qua file (coreutils >= 9.2)
        rm -rf "${RELEASE:?}/$dir"
    fi
    ln -sfn "$BASE/shared/$dir" "$RELEASE/$dir"
done

# Agent và ota_service nằm ngoài releases/ để vẫn chạy được khi current/ bị lỗi cần rollback.
cp "$SRC/ota/agent.py" "$AGENT_DIR/agent.py"
cp "$SRC/server/services/ota_service.py" "$AGENT_DIR/ota_service.py"

write_unit() {  # write_unit <name> <description> <workdir> <pythonpath> <exec> [extra Environment=...]
    local name="$1" desc="$2" workdir="$3" pypath="$4" exec_start="$5"; shift 5
    {
        printf '[Unit]\nDescription=%s\nAfter=%s\n\n[Service]\n' "$desc" "${UNIT_AFTER:-network-online.target}"
        printf 'User=%s\nWorkingDirectory=%s\n' "$APP_USER" "$workdir"
        printf 'Environment=PYTHONPATH=%s\nEnvironment=PYTHONUNBUFFERED=1\n' "$pypath"
        if [ -n "${UNIT_ENV_FILE:-}" ]; then
            printf 'EnvironmentFile=-%s\n' "$UNIT_ENV_FILE"
        fi
        for env in "$@"; do printf 'Environment=%s\n' "$env"; done
        printf 'ExecStart=%s\nRestart=always\nRestartSec=3\n\n[Install]\nWantedBy=multi-user.target\n' "$exec_start"
    } | sudo tee "/etc/systemd/system/$name.service" >/dev/null
}
PY="$BASE/.venv/bin/python -u"
write_unit smart-locker-server "Smart Parcel Locker server" "$BASE/current" "$BASE/current" \
    "$BASE/.venv/bin/uvicorn server.main:app --host 0.0.0.0 --port 8000"
UNIT_AFTER=smart-locker-server.service write_unit smart-locker-edge "Smart Parcel Locker edge controller" "$BASE/current" "$BASE/current" \
    "$PY $BASE/current/edge/main.py" SERVER_API_URL=http://127.0.0.1:8000
UNIT_ENV_FILE="$BASE/shared/server/.env" write_unit smart-locker-ota "Smart Parcel Locker OTA agent" "$AGENT_DIR" "$AGENT_DIR" \
    "$PY $AGENT_DIR/agent.py" "OTA_BASE_DIR=$BASE" OTA_SERVER_URL=http://127.0.0.1:8000

# Agent chỉ được phép restart đúng 2 service (hỗ trợ cả /usr/bin/systemctl và /bin/systemctl trên Bookworm).
SYSTEMCTL_BIN="$(command -v systemctl || echo /usr/bin/systemctl)"
echo "$APP_USER ALL=(root) NOPASSWD: $SYSTEMCTL_BIN restart smart-locker-server.service, $SYSTEMCTL_BIN restart smart-locker-edge.service, /usr/bin/systemctl restart smart-locker-server.service, /usr/bin/systemctl restart smart-locker-edge.service, /bin/systemctl restart smart-locker-server.service, /bin/systemctl restart smart-locker-edge.service" \
    | sudo tee /etc/sudoers.d/smart-locker-ota >/dev/null
sudo chmod 0440 /etc/sudoers.d/smart-locker-ota

sudo systemctl daemon-reload
sudo systemctl enable --now smart-locker-server smart-locker-edge smart-locker-ota
echo "Xong. Log agent: journalctl -u smart-locker-ota -f"
