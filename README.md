# Smart Parcel Locker

Tủ nhận hàng thông minh 4 ngăn trên Raspberry Pi 4B. Shipper quét mã vận đơn để mở ngăn, người nhận lấy hàng bằng OTP (xem trên Web Portal) hoặc Face ID, cảm biến siêu âm HC-SR04 xác nhận cả lúc gửi lẫn lúc lấy hàng. Server FastAPI quản lý đơn hàng, cấp OTP, Web Dashboard/Portal và cập nhật OTA.

## Kiến trúc

```text
contracts/        Pydantic schema dùng chung giữa Edge và Server (nguồn sự thật duy nhất)
edge/             Chạy trên Pi (FSM, Keypad 4x4, Servo, HC-SR04, LCD 1602, Camera QR/OCR & Face ID)
server/           FastAPI (REST API /api/v1, SQLite/SQLAlchemy, Web Portal/Dashboard, OTA)
web/              Dashboard admin + portal người dùng (HTML/JS thuần)
ota/              OTA agent, đóng gói release, systemd installer
scripts/          Shell scripts (setup.sh, run_server.sh, run_edge.sh, reset_system.sh) & công cụ test/hiệu chuẩn
docs/             Tài liệu hướng dẫn chi tiết (usage.md, hardware.md, ota.md)
tests/            pytest
run_all.sh        Điểm vào chính để chạy Server + Edge (hoặc --test-hw)
```

## Luồng chính

1. Người nhận tải ảnh chụp đơn hàng lên Web Portal (`/portal`) → Server OCR mã vận đơn và tạo đơn `REGISTERED`.
2. Shipper bấm `*` trên Keypad, camera quét mã → `POST /api/v1/pi/verify-package` chọn ngăn (ưu tiên ghép cùng người nhận) và mở Servo.
3. Shipper bỏ hàng và bấm `C` → HC-SR04 xác nhận có hàng → khóa Servo, gọi `confirm-deposit`, đơn chuyển `STORED` và hiện OTP trên Web Portal.
4. Người nhận nhập OTP (`#`) hoặc Face ID (`D`) → mở ngăn → sau khi lấy hàng và bấm `C`, HC-SR04 xác nhận ngăn đã trống rồi gọi `confirm-pickup` để chốt `COLLECTED`.

## Bắt đầu nhanh (Quick Start)

> **Lưu ý:** Bỏ hết đồ ra khỏi cả 4 ngăn tủ trước khi chạy `./scripts/setup.sh` để HC-SR04 đo chính xác chiều cao rỗng cho từng ngăn.

```bash
./scripts/setup.sh                # cài môi trường, .env, DB, model Face ID & đo chiều cao 4 ngăn
./run_all.sh --https              # chạy Server (HTTP :8000 + HTTPS :8443) + Edge
./run_all.sh --test-hw --display  # kiểm thử toàn bộ sensor/actuator qua Keypad + LCD + Camera X11
./scripts/reset_system.sh         # reset DB, đơn hàng, Face ID, tài khoản về mặc định
```

- **Web Admin:** `http://<ip>:8000` (`0900000000` / `admin123`) | **Portal:** `/portal` | **Swagger:** `/docs`
- **Kiểm thử tự động:** `pytest tests -q`

## Tài liệu chi tiết

- [docs/usage.md](docs/usage.md): Hướng dẫn cài đặt, các chế độ chạy, xem Camera qua MobaXterm, test phần cứng qua Keypad/LCD, reset hệ thống và xử lý sự cố.
- [docs/hardware.md](docs/hardware.md): Sơ đồ chân GPIO BCM, an toàn điện (HC-SR04 3.3V, nguồn Servo 5V riêng), test từng linh kiện.
- [docs/ota.md](docs/ota.md): Cập nhật phần mềm OTA từ xa và rollback.
