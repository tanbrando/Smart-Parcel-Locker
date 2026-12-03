# Smart Parcel Locker

Tủ nhận hàng thông minh 4 ngăn trên Raspberry Pi 4B. Shipper quét mã vận đơn để mở ngăn. Người nhận lấy hàng bằng OTP (gửi qua Telegram) hoặc bằng Face ID. Server FastAPI quản lý đơn hàng, cấp OTP, chạy Telegram Bot, Web Dashboard và cập nhật phần mềm OTA.

## Kiến trúc

```text
contracts/        Pydantic schema dùng chung giữa Edge và Server (nguồn sự thật duy nhất)
edge/             Chạy trên Pi
  config.py       Pinout BCM, biến môi trường, hằng số
  main.py         Vòng lặp keypad (hoặc menu mock) -> FSM
  core/           fsm.py (luồng gửi/nhận), keypad.py, api_client.py, face_pickup.py
  cv/             scanner.py (QR/barcode + OCR nhãn), ocr_utils.py, face_verify.py (YuNet + SFace), gui.py
  hardware/       gpio.py, servo_lock.py, ultrasonic_sensor.py (HC-SR04), indicators.py (LCD I2C + buzzer)
server/           FastAPI
  main.py         App, router, trang web, vòng đời Telegram Bot
  core/           config.py, security.py (token, OTP rate limit), deps.py (phân quyền)
  db/             models.py, session.py, init_db.py (migrate cột mới + seed dữ liệu demo)
  routers/        auth, orders, edge (/pi/*), lockers, telegram, ota
  services/       parcel_service.py (nghiệp vụ gửi/nhận), face.py, ocr_service.py, ota_service.py, telegram/
web/              Dashboard admin + portal người dùng (HTML/JS thuần)
ota/              agent.py (chạy trên Pi), pack_release.py, install_systemd.sh
scripts/          env_sync.py, simulate_edge_flow.py, test_ultrasonic.py, test_keypad_servo.py
tests/            pytest
```

Router chỉ nhận request và trả response. Nghiệp vụ nằm trong `server/services/`. Edge chỉ gọi Server qua `edge/core/api_client.py`, và hai bên trao đổi dữ liệu bằng các model trong `contracts/schemas.py`.

## Luồng chính

1. Người nhận gửi ảnh chụp đơn Shopee lên Web Portal hoặc Telegram. Server đọc mã vận đơn và tạo đơn ở trạng thái `REGISTERED`.
2. Shipper bấm `*`, camera quét mã, Edge gọi `POST /api/v1/pi/verify-package`. Server chọn ngăn: ưu tiên ngăn đang chứa hàng của cùng người nhận, nếu không thì ngăn trống.
3. Servo mở ngăn. Shipper bỏ hàng vào và bấm `C`. HC-SR04 xác nhận có hàng thì servo khóa, Edge gọi `confirm-deposit`. Đơn chuyển sang `STORED` và OTP được gửi qua Telegram.
4. Người nhận nhập OTP (`#`) hoặc dùng Face ID (`D`). Server mở ngăn và đánh dấu `COLLECTED` cho mọi kiện của người đó trong ngăn.

## Cài đặt và chạy

```bash
./setup.sh                 # gói hệ thống, .venv, thư viện, model Face ID, sinh SECRET_KEY/FACE_DEVICE_KEY
./run_all.sh               # Server (nền) + Edge
./run_all.sh --mock        # Edge giả lập, không cần phần cứng
./run_all.sh --https       # thêm HTTPS :8443 để điện thoại dùng camera Face ID qua LAN
./run_server.sh            # chỉ Server
./run_edge.sh --display    # chỉ Edge, hiện cửa sổ camera qua X11
```

Trên máy dev (Windows/macOS):

```bash
python -m venv .venv && .venv/Scripts/pip install -r server/requirements.txt -r edge/requirements.txt
python scripts/env_sync.py
uvicorn server.main:app --reload
```

- Web: `http://<ip>:8000` (admin `0900000000` / `admin123`), portal `/portal`, API docs `/docs`.
- Telegram: điền `TELEGRAM_BOT_TOKEN` vào `server/.env`.
- Docker (chỉ Server): `docker compose up --build`.

## Kiểm thử

```bash
pytest tests -q
python scripts/simulate_edge_flow.py --server http://localhost:8000   # chạy thử luồng end-to-end qua HTTP
```

## Tài liệu

- [docs/hardware.md](docs/hardware.md): sơ đồ chân, an toàn điện, test từng linh kiện.
- [docs/ota.md](docs/ota.md): cập nhật phần mềm từ xa và rollback.
- Face ID CLI độc lập: `python -m edge.cv.face_verify --help`.
