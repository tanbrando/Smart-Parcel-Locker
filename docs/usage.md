# Hướng Dẫn Sử Dụng Chi Tiết — Smart Parcel Locker

Tài liệu này hướng dẫn chi tiết cách cài đặt, hiệu chuẩn, chạy hệ thống, xem camera qua MobaXterm, kiểm thử toàn bộ phần cứng qua Keypad/LCD và reset hệ thống.

---

## 1. Cài đặt lần đầu (`./scripts/setup.sh`)

> [!IMPORTANT]
> **BỎ HẾT ĐỒ RA KHỎI CẢ 4 NGĂN TỦ TRƯỚC KHI CHẠY `./scripts/setup.sh`!**
> Ở bước cuối (`[6/6]`), script sẽ dùng 4 cảm biến siêu âm **HC-SR04** để đo chính xác **chiều cao rỗng thực tế (`empty_distance_cm`)** cho từng ngăn và lưu vào cơ sở dữ liệu (thay vì dùng giá trị mặc định `35.0 cm`). Nếu còn đồ bên trong tủ, khoảng cách nền của ngăn đó sẽ bị sai lệch, dẫn tới sai phần trăm lấp đầy và sai nhận diện có hàng/lấy hàng.

### Trên Raspberry Pi OS (Bookworm / Trixie)

```bash
./scripts/setup.sh                    # cài đầy đủ + đo chiều cao rỗng 4 ngăn bằng HC-SR04
./scripts/setup.sh --skip-calibrate   # cài môi trường nhưng bỏ qua bước đo HC-SR04
./scripts/setup.sh --upgrade          # chạy thêm apt full-upgrade
./scripts/setup.sh --force            # cài lại thư viện Python dù requirements không đổi
```

Script tự động thực hiện 6 bước (chạy lại an toàn, bỏ qua bước đã xong):
1. Cài gói hệ thống (`apt`, bao gồm `xauth`, `python3-opencv`, `python3-picamera2`, `tesseract-ocr`, `i2c-tools`...).
2. Bật bus I2C và thêm user hiện tại vào nhóm `i2c`, `gpio`, `video`.
3. Tạo môi trường ảo `.venv` (`--system-site-packages`).
4. Cài thư viện Python (giữ nguyên `python3-opencv` có GUI X11 trên Pi, không để `opencv-python-headless` đè lên).
5. Đồng bộ `server/.env` & `edge/.env` (sinh `SECRET_KEY` và `FACE_DEVICE_KEY`), khởi tạo SQLite DB, tải model Face ID (YuNet + SFace) và kéo trọng số PaddleOCR qua Git LFS.
6. Đo chiều cao rỗng thực tế của 4 ngăn bằng HC-SR04 và lưu vào DB + `BASELINE_EMPTY_CM` trong `edge/.env`.

Nếu muốn đo lại chiều cao rỗng bất kỳ lúc nào (nhớ bỏ hết đồ ra trước):
```bash
source .venv/bin/activate && export PYTHONPATH=.
python scripts/calibrate_lockers.py --save-env
```

### Trên máy phát triển (Windows / macOS)

```bash
python -m venv .venv
.venv/Scripts/pip install -r server/requirements.txt -r edge/requirements.txt   # Windows
python scripts/env_sync.py
uvicorn server.main:app --reload
```

---

## 2. Chạy hệ thống

Chỉ có duy nhất `./run_all.sh` ở thư mục gốc repo; các script phụ nằm trong `scripts/`.

```bash
./run_all.sh                     # Server chạy nền + Edge chạy foreground (Ctrl+C dừng cả hai)
./run_all.sh --https             # Bật thêm HTTPS :8443 để điện thoại mở camera đăng ký Face ID qua LAN
./run_all.sh --display           # Bật cửa sổ camera live preview qua X11 (MobaXterm)
./run_all.sh --mock              # Chạy giả lập không cần phần cứng (menu dòng lệnh thay Keypad)
./scripts/run_server.sh --https  # Chỉ chạy Server
./scripts/run_edge.sh --display  # Chỉ chạy Edge Controller
```

---

## 3. Xem Camera qua MobaXterm (`--display` / `--preview`)

1. Trên **MobaXterm**, mở SSH session tới Raspberry Pi và bật tùy chọn **X11-Forwarding** (đảm bảo biểu tượng X server ở góc trên bên phải MobaXterm đang chạy).
2. Chạy ứng dụng kèm cờ `--display`:
   ```bash
   ./run_all.sh --display
   # hoặc chạy test phần cứng kèm camera live preview:
   ./run_all.sh --test-hw --display
   ```
3. Nếu cần chạy với `sudo`, luôn dùng `sudo -E` để giữ biến môi trường `DISPLAY` và `XAUTHORITY`:
   ```bash
   sudo -E ./run_all.sh --display
   ```

---

## 4. Kiểm thử toàn bộ Sensor & Actuator qua Keypad + LCD

Tắt `./run_all.sh` trước khi chạy test để tránh lỗi GPIO đang bị chiếm.

```bash
./run_all.sh --test-hw --display          # khuyến nghị: tự cấu hình X11 MobaXterm + chạy test
# hoặc chạy trực tiếp:
source .venv/bin/activate && export PYTHONPATH=.
python scripts/test_hardware.py --preview
python scripts/test_hardware.py --mock    # chạy thử trên máy tính không cần Pi
```

### Bảng phím điều khiển trên Keypad 4×4 (kết quả hiển thị đồng thời trên LCD 1602 & Terminal)

| Phím | Chức năng kiểm thử | Hiển thị trên LCD 1602 |
|---|---|---|
| `1`, `2`, `3`, `4` | **Đóng / Mở cửa** ngăn tương ứng (`0° ↔ 90°`) | `Locker N: OPEN` / `Locker N: LOCK` |
| `*` | **Test tuần tự Servo** cả 4 cửa (`1 → 4`: mở 90° → đóng 0°) | `Test Servo #N` / `OPEN -> 90 deg` |
| `#` | **Test tuần tự HC-SR04** cả 4 ngăn (có nghỉ `60ms` chống nhiễu âm) | `HC-SR04 #N` / `14.2cm OCCUPIED` hoặc `EMPTY` |
| `C` | **Đóng / Mở tất cả cửa** (khóa hết nếu có cửa đang mở; mở hết nếu tất cả đang khóa) | `All Doors LOCK` / `All Doors OPEN` |
| `D` | **Test Camera** (mở cửa sổ live preview qua MobaXterm + đọc QR/Barcode, nhấn `Q`/`Esc` để thoát; tự fallback headless nếu chưa bật X11) | `Camera Test` / `Live Preview...` → `Camera OK` |
| `0` | **Test LCD & Buzzer** (in test pattern 16×2 + phát âm báo) | `LCD & Buzzer OK` / `0123456789ABCDEF` |

---

## 5. Sử dụng Web Portal & Admin Dashboard

- **Admin Dashboard:** `http://<ip-pi>:8000` — tài khoản mặc định `0900000000` / `admin123`.
  - Quản lý đơn hàng (`/orders`), trạng thái 4 ngăn tủ (`/lockers`), tài khoản khách hàng (`/users`), nhật ký truy cập (`/logs`), cập nhật OTA (`/ota`), giả lập luồng Edge (`/simulator`).
- **User Portal:** `http://<ip-pi>:8000/portal` (hoặc `https://<ip-pi>:8443/portal` để mở camera điện thoại đăng ký Face ID 5 góc).
  - Tài khoản demo mặc định: `0912343456` / `123456`.
  - Tải ảnh chụp đơn hàng (tab *Gửi ảnh*) → xem mã OTP 6 số (tab *Thông báo*) → bật & đăng ký Face ID 5 góc (tab *Face ID*).

---

## 6. Reset hệ thống (`./scripts/reset_system.sh`)

Dừng `./run_all.sh` trước khi reset để tránh khóa file SQLite.

```bash
./scripts/reset_system.sh                     # Reset toàn bộ (DB, đơn hàng, đăng ký/tài khoản tạo thêm, Face ID, ngăn tủ, log)
./scripts/reset_system.sh --keep-users        # Giữ tài khoản đăng nhập; chỉ xóa đơn hàng, nhật ký, Face ID & đưa 4 ngăn về EMPTY
./scripts/reset_system.sh --rotate-secrets    # Sinh mới SECRET_KEY & FACE_DEVICE_KEY (đăng xuất mọi phiên cũ, tự re-hash tài khoản mặc định)
./scripts/reset_system.sh --clean-certs       # Xóa thêm chứng chỉ HTTPS tự ký trong certs/
./scripts/reset_system.sh -y                  # Bỏ qua bước hỏi xác nhận
```

> [!TIP]
> Sau khi chạy **full reset** (xóa sạch DB), chiều cao các ngăn trong DB sẽ quay về mặc định `35.0 cm`. Hãy bỏ hết đồ ra khỏi 4 ngăn và chạy `python scripts/calibrate_lockers.py --save-env` để cập nhật lại chiều cao thực tế. (Chế độ `--keep-users` tự động giữ nguyên chiều cao đã hiệu chuẩn.)

---

## 7. Xử lý sự cố thường gặp

- **`GPIO busy` / `Cannot open I2C`:** Đảm bảo đã dừng `./run_all.sh` trước khi chạy `scripts/test_hardware.py` hoặc `scripts/calibrate_lockers.py`. Nếu mới thêm user vào nhóm `i2c/gpio/video`, hãy đăng xuất SSH và đăng nhập lại.
- **Không mở được cửa sổ Camera trên MobaXterm:** Chạy `./scripts/setup.sh --force` để đảm bảo `xauth` đã cài và `opencv-python-headless` không đè lên `python3-opencv`. Luôn dùng `sudo -E` nếu chạy bằng quyền root.
- **Đăng nhập Admin/User báo sai mật khẩu sau khi sửa `SECRET_KEY`:** Chạy `./scripts/reset_system.sh` để tạo lại DB khớp `SECRET_KEY` hiện tại.
- **LCD báo `OTP Timeout` / `Face ID Timeout` / `Deposit Timeout` / `Pickup Timeout!`:** Hệ thống đã tự quay về màn hình chờ hoặc kiểm tra lại cảm biến an toàn; chỉ cần thao tác lại trên bàn phím.
