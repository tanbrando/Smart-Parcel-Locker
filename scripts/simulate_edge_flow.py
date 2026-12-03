"""End-to-end API walk-through against a running server: register -> verify -> deposit -> wrong/right OTP."""
import argparse

import requests


def step(title: str, resp: requests.Response, expected_status: int) -> dict:
    body = resp.json()
    print(f"{title}\n   HTTP {resp.status_code}: {body}\n")
    assert resp.status_code == expected_status, f"expected HTTP {expected_status}"
    return body


def run(server: str) -> None:
    api = f"{server}/api/v1"
    requests.get(f"{server}/health", timeout=3).raise_for_status()

    reg = step(
        "1. User uploads a Shopee screenshot",
        requests.post(
            f"{api}/orders/register-screenshot",
            files={"image": ("SPXVN048291048_screenshot.png", b"fake-screenshot", "image/png")},
            data={"telegram_chat_id": 123456789},
        ),
        201,
    )["data"]

    auth = step(
        "2. Courier scans the waybill at the locker",
        requests.post(f"{api}/pi/verify-package", json={"tracking_number": reg["tracking_number"]}),
        200,
    )
    locker = auth["locker_number"]

    dep = step(
        f"3. Parcel placed in locker #{locker}; HC-SR04 reads 14 cm (empty = 35 cm)",
        requests.post(
            f"{api}/pi/confirm-deposit",
            json={"order_id": reg["order_id"], "locker_number": locker, "distance_cm": 14.0, "empty_distance_cm": 35.0},
        ),
        200,
    )

    step("4. Recipient enters a wrong OTP", requests.post(f"{api}/pi/verify-otp", json={"otp_code": "000000"}), 401)

    pickup = step(
        "5. Recipient enters the right OTP",
        requests.post(f"{api}/pi/verify-otp", json={"otp_code": dep["otp_generated"]}),
        200,
    )
    assert pickup["locker_number"] == locker
    print("Flow completed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default="http://localhost:8000")
    run(parser.parse_args().server)
