# Báo Cáo Kiểm Thử Hệ Thống Smart Parcel Locker

- **Ngày kiểm thử:** 08/12/2026
- **Môi trường:** Raspberry Pi 4B (`mode=PI`), FastAPI Server + Edge Controller + OTA Agent (nhánh `dev-viet`)
- **Trạng thái tổng quan:** Các chức năng cốt lõi đã chạy ổn định trên phần cứng thật; đang hoàn thiện kiểm thử thêm luồng cập nhật phiên bản OTA mới.

---

## 1. Tổng Hợp Checklist Kiểm Thử

| STT | Hạng mục kiểm tra | Trạng thái | Ghi chú tóm tắt |
|---|---|---|---|
| 1 | Phần cứng: động cơ Servo, cảm biến HC-SR04, Camera, Keypad, LCD, Buzzer | ✅ Đạt | Đã test qua shell & `test_hardware.py`; đã calibrate 4 ngăn |
| 2 | Quy trình khởi chạy: `setup` → `server` → `edge` | ✅ Đạt | Chạy ổn định ở cả `./run_all.sh` và `systemd` |
| 3 | Độ trễ & trải nghiệm: OCR, quét mã giao hàng, thiết lập & quét Face ID | ⚠️ Cần lưu ý | Chạy đúng logic nhưng còn độ trễ ở lần load model đầu & khó căn góc camera |
| 4 | Giao diện & tính năng Web: User (`/portal`) & Admin (`/`, `/lockers`, `/orders`, `/users`, `/logs`, `/ota`) | ✅ Đạt | Đăng nhập, upload đơn, xem OTP, theo dõi ngăn tủ & log hoạt động đúng |
| 5 | Cập nhật phần mềm từ xa (OTA) | 🔄 Đang test | Đã cài systemd và nâng cấp thành công lên `v1.1.0`; đang test thêm bản OTA mới & rollback |

---

## 2. Chi Tiết Kết Quả Từng Hạng Mục

### 2.1. Kiểm tra phần cứng (`test_hardware` & script rời)
- Đã kiểm tra đầy đủ từng linh kiện qua shell (`i2cdetect`, `rpicam-hello`, `test_camera_scanner.py`, `test_ultrasonic.py`, `calibrate_lockers.py`, `./run_all.sh --test-hw`).
- **Servo 4 ngăn:** Đóng/mở (`0°` / `90°`) đúng thứ tự ngăn 1–4 khi cấp nguồn ngoài 5V và nối chung `GND` với Pi.
- **Cảm biến siêu âm HC-SR04:** Đo ổn định cả 4 ngăn; đã hiệu chuẩn chiều cao rỗng thực tế lưu vào database (`parcel_locker.db`) và `edge/.env`.
- **LCD 1602 I2C (`0x27`), Keypad & Buzzer:** Hiển thị thông báo, nhận phím (`*`, `#`, `C`, `D`, số) và phát còi báo động đúng kịch bản.

### 2.2. Khởi chạy `setup` → `server` → `edge`
- Thiết lập môi trường `.venv`, đồng bộ khóa bảo mật (`SECRET_KEY`, `FACE_DEVICE_KEY`) và khởi chạy Server + Edge thành công.
- Khi Edge khởi động ở `mode=PI`, hệ thống tự động đồng bộ `empty_distance_cm` từng ngăn từ Server DB về cảm biến siêu âm.
- Cả 3 systemd service (`smart-locker-server`, `smart-locker-edge`, `smart-locker-ota`) đã hoạt động ổn định.

### 2.3. Độ trễ & trải nghiệm thực tế (OCR, Quét mã, Face ID)
- **Upload ảnh đơn hàng & OCR (`/portal`):**
  - *Hiện trạng:* Lần upload ảnh đầu tiên sau khi bật Server mất nhiều thời gian hơn do phải nạp model PaddleOCR vào RAM trên CPU Raspberry Pi. Từ lần upload thứ hai trở đi tốc độ nhanh hơn đáng kể.
  - *Cách khắc phục khi demo:* Chủ động upload trước 1 đơn hàng mẫu ngay sau khi khởi động Server để nạp sẵn model vào RAM trước khi demo đơn mới.
- **Quét mã vận đơn lúc Shipper giao hàng (`*`):**
  - *Hiện trạng:* Camera nhận và giải mã QR/barcode hoạt động bình thường. Tuy nhiên bước gửi xác minh (`verify-package`) đôi lúc bị chậm; đồng thời do tủ không có màn hình xem trước trực tiếp (preview), người thao tác khó căn đúng vị trí đặt gói hàng trước camera nên hơi mất thời gian ở khâu đưa mã vào khung hình.
- **Thiết lập & nhận hàng bằng Face ID (`D`):**
  - *Hiện trạng:* Đã đăng ký đủ 5 góc mặt trên `/portal` (qua HTTPS `:8443`) và nhận diện mở tủ được. Tuy nhiên khi đứng trước tủ bấm `D`, người dùng cũng gặp khó khăn tương tự trong việc căn mặt sao cho nằm đúng vùng nhìn của camera.

### 2.4. Kiểm tra trang User (`/portal`) & trang Admin
- **Trang User (`/portal`):** Đăng nhập, upload ảnh đơn hàng, theo dõi trạng thái đơn (`REGISTERED` → `STORED` → `COLLECTED`), xem mã OTP 6 số và thiết lập Face ID hoạt động bình thường.
- **Trang Admin (`/`, `/lockers`, `/orders`, `/users`, `/logs`, `/ota`):** Đăng nhập Admin (`0900000000`), giám sát trạng thái 4 ngăn tủ, độ đầy `%`, danh sách đơn hàng, lịch sử đóng/mở tủ và quản lý bản phát hành OTA hoạt động ổn định.

### 2.5. Cập nhật OTA
- Đã cài đặt thành công layout `/opt/smart-locker/` và 3 systemd service qua `ota/install_systemd.sh`.
- Đã đóng gói và cập nhật OTA thành công lên `v1.1.0` (`Job #1: SUCCESS`), xác nhận `/health` trả về `version: 1.1.0` và giữ nguyên dữ liệu DB/cấu hình trong `shared/`.
- **Đang tiếp tục:** Kiểm tra thêm kịch bản cập nhật phiên bản OTA mới và kiểm tra rollback.

---

## 3. Khuyến Nghị Chuẩn Bị Trước Khi Demo
1. **Làm nóng OCR trước khi demo:** Sau khi bật Server, upload trước 1 ảnh đơn hàng mẫu để model PaddleOCR được nạp sẵn vào RAM.
2. **Đánh dấu vị trí đặt hàng & đứng quét mặt:** Dán ký hiệu/vạch đánh dấu vùng quét tối ưu trước ống kính camera trên thân tủ (khoảng cách và tâm khung hình) để Shipper đặt mã vận đơn và người nhận đứng quét Face ID nhanh, chuẩn ngay lần đầu.
3. **Tránh nghẽn CPU Pi khi demo:** Không bấm upload ảnh OCR nặng cùng lúc với thao tác Shipper quét mã hoặc khách quét Face ID tại tủ.
4. **Hoàn tất bài test OTA:** Thử nốt kịch bản nâng cấp bản mới và rollback trên `/ota` trước khi chốt bàn giao.
