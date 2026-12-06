# Cập nhật phần mềm OTA

Admin tải một gói ZIP lên Web Dashboard (`/ota`). Agent trên Pi hỏi Server theo chu kỳ, tải gói về, kiểm tra, cài đặt, rồi khởi động lại dịch vụ. Nếu bản mới không khỏe, agent tự quay về bản cũ.

## Thành phần

| Thành phần | Vai trò |
|---|---|
| `ota/pack_release.py` | Đóng gói `server/ edge/ web/ contracts/`, kèm `VERSION` và `manifest.json`. Không đóng gói `.env`, DB, model và certs. |
| `server/routers/ota.py` | API cho admin (upload, update, rollback, xem job) và API cho agent (`/ota/agent/*`). |
| `server/services/ota_service.py` | Kiểm tra ZIP (SemVer, path traversal, symlink, zip bomb, manifest khớp version), tính SHA-256, ký HMAC. |
| `ota/agent.py` | Chạy bằng systemd, nằm ngoài `releases/`, nên vẫn hoạt động được khi cần rollback. |
| `ota/install_systemd.sh` | Tạo cấu trúc thư mục, 3 service (`smart-locker-server`, `-edge`, `-ota`) và quyền sudo tối thiểu để agent restart. |

## Cấu trúc thư mục trên Pi

```text
/opt/smart-locker/
  current -> releases/<version>     symlink, đổi nguyên tử khi cập nhật
  releases/<version>/               giữ 3 bản gần nhất và bản đang chạy
  shared/                           server/.env, edge/.env, parcel_locker.db, ota_storage/, certs/, edge/models/
  .venv -> <repo>/.venv             dùng chung, không cài lại mỗi lần cập nhật
/opt/smart-locker-ota/agent.py
```

Mỗi bản trong `releases/` trỏ (symlink) tới dữ liệu trong `shared/`, nên cập nhật hay rollback đều không làm mất DB hoặc cấu hình.

## Luồng cập nhật

1. Đóng gói: `python ota/pack_release.py --version 1.1.0 --changelog "..."`. Lệnh này tạo file `release-v1.1.0.zip`.
2. Admin upload gói ở `/ota`. Server kiểm tra gói, lưu vào `ota_storage/releases/`, rồi tính `sha256` và chữ ký `HMAC(key, "<version>:<sha256>")`.
3. Admin bấm **Cập nhật** để tạo job `PENDING`. Mỗi thời điểm chỉ có một job chạy, và Server từ chối cài lại đúng bản đang chạy.
4. Agent lấy job qua `GET /api/v1/ota/agent/pending-job` (mặc định mỗi 5 giây, header `X-OTA-Agent-Key`).
5. Agent tải gói, so SHA-256, kiểm tra chữ ký, giải nén an toàn vào `releases/<version>`, rồi nối các mục trong `shared/` vào bản mới.
6. Agent đổi `current` sang bản mới và restart 2 service.
7. Agent gọi `GET /health` và chờ trường `version` bằng đúng bản mới. Nếu hết thời gian chờ, agent đổi `current` về bản cũ và báo `ROLLED_BACK`.
8. Agent báo tiến độ qua `POST /ota/agent/jobs/{id}/status`, lần lượt `DOWNLOADING → VERIFYING → INSTALLING → RESTARTING → HEALTH_CHECK → SUCCESS`. Web Dashboard hiển thị các bước này.

**Rollback thủ công:** admin chọn một phiên bản, hoặc để trống để quay về bản trước lần cập nhật thành công gần nhất. Agent chỉ đổi symlink sang `releases/<version>` đã có trên Pi.

**Demo auto-rollback:** `python ota/pack_release.py --version 1.2.0 --broken` tạo gói có `VERSION` sai, nên bước health check luôn thất bại và agent tự quay về bản cũ.

## Khóa bảo mật

- `OTA_SIGNING_KEY` dùng để ký gói. Nếu không đặt, Server dùng `SECRET_KEY` trong `server/.env`.
- `OTA_AGENT_KEY` dùng để xác thực agent. Nếu không đặt, Server dùng khóa ký ở trên.
- Agent import `server.services.ota_service`, nên đọc cùng `server/.env` qua `shared/` và không cần cấu hình riêng.

## Cài đặt

```bash
./scripts/setup.sh
./ota/install_systemd.sh           # tự gọi sudo khi cần; không chạy cả script bằng sudo
journalctl -u smart-locker-ota -f
```
