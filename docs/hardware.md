# Phần cứng (Raspberry Pi 4B, 4 ngăn)

Sơ đồ chân dưới đây khớp với [edge/config.py](../edge/config.py). Kiểm tra trùng chân bằng lệnh:
`python -c "from edge.config import validate_gpio_pinout as v; print(v())"`. Kết quả `[]` nghĩa là không có chân nào bị trùng.

## An toàn điện

- Tắt nguồn Pi trước khi cắm hoặc rút dây GPIO.
- **HC-SR04 dùng nguồn 3.3V:** Cảm biến siêu âm HC-SR04 trong hệ thống hoạt động trực tiếp với nguồn **VCC = 3.3V** (từ chân 3.3V của Pi), nên tín hiệu `ECHO` ra mức logic 3.3V an toàn để **nối thẳng vào chân GPIO của Pi** mà không cần cầu chia áp. *(Lưu ý: chỉ cần cầu chia áp 1kΩ/2kΩ trên dây ECHO nếu thay bằng bản HC-SR04 cũ chỉ chạy 5V.)*
- Servo dùng nguồn 4.8–6V. Khi chạy đủ 4 servo có tải, dùng nguồn ngoài 5V 2–3A và **nối chung GND** với Pi. Không nối +5V của nguồn ngoài vào chân 5V của Pi.
- LCD 1602 I2C cấp VCC = 5V.

## Sơ đồ chân (BCM / chân vật lý)

| Linh kiện               | Tín hiệu        | GPIO           | Pin            | Ghi chú                     |
| ------------------------ | ----------------- | -------------- | -------------- | ---------------------------- |
| LCD 1602 (PCF8574, 0x27) | SDA / SCL         | 2 / 3          | 3 / 5          | Bus I2C 1                    |
| Servo ngăn 1–4         | PWM               | 17, 27, 22, 4  | 11, 13, 15, 7  | 50 Hz, 0° khóa, 90° mở   |
| HC-SR04 (cả 4)          | TRIG chung        | 5              | 29             | Đo lần lượt từng ngăn  |
| HC-SR04 ngăn 1–4       | ECHO              | 6, 13, 19, 26  | 31, 33, 35, 37 | VCC = 3.3V, nối thẳng GPIO |
| Buzzer                   | I/O               | 10             | 19             | `BUZZER_ACTIVE_HIGH`       |
| Keypad hàng R1–R4      | Output            | 18, 23, 24, 25 | 12, 16, 18, 22 |                              |
| Keypad cột C1–C4       | Input (pull-down) | 12, 16, 20, 21 | 32, 36, 38, 40 |                              |
| Camera                   | CSI hoặc USB     |                |                | `USE_CSI_CAMERA`           |

## Keypad

|    | C1           | C2          | C3          | C4          |
| -- | ------------ | ----------- | ----------- | ----------- |
| R1 | 1            | 2           | 3           | 4           |
| R2 | 5            | 6           | 7           | 8           |
| R3 | 9            | (S10 hỏng) | 0           | **C** |
| R4 | **\*** | 0           | **#** | **D** |

- `*`: shipper gửi hàng. Khi đang nhập số, `*` là phím xóa.
- `#` hoặc một chữ số: nhập OTP 6 số.
- `C`: đóng và khóa ngăn đang mở.
- `D`: lấy hàng bằng Face ID.

## Cảm biến siêu âm

Cảm biến gắn trên trần ngăn, hướng xuống đáy. Trước mỗi lần gửi hàng, Edge đo lại khoảng cách lúc ngăn rỗng. Ngăn được coi là có hàng khi khoảng cách giảm ít nhất `OCCUPIED_MARGIN_CM` (mặc định 1 cm). `BASELINE_EMPTY_CM` chỉ dùng khi không đo được khoảng cách lúc rỗng.

Nếu chưa lắp đủ linh kiện, đặt các biến sau trong `edge/.env`:

- `ENABLE_ULTRASONIC=false`: luôn coi là có hàng, khoảng cách 14 cm.
- `ACTIVE_LOCKER_IDS=3,4`: chỉ dùng ngăn 3 và 4.

## Test từng linh kiện

Tắt `run_all.sh` trước khi test để tránh lỗi GPIO busy. Kích hoạt môi trường bằng `source .venv/bin/activate && export PYTHONPATH=.`

```bash
./run_all.sh --test-hw --display                       # test hợp nhất toàn bộ phần cứng qua Keypad + LCD + Camera X11
python scripts/test_hardware.py --preview              # chạy trực tiếp công cụ test hợp nhất
python scripts/calibrate_lockers.py --save-env         # đo & lưu chiều cao rỗng thực tế của 4 ngăn vào DB + edge/.env
sudo i2cdetect -y 1                                    # LCD hiện ở địa chỉ 27
python scripts/test_ultrasonic.py [--lockers 1,2] [--once] [--calibrate]
python scripts/test_keypad_servo.py                    # test riêng keypad + servo 3, 4
rpicam-hello --list-cameras && python edge/test/test_camera_scanner.py --mode raspberry
```
