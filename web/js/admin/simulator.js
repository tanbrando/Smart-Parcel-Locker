(() => {
  const $ = (id) => document.getElementById(id);

  function appendToConsole(consoleId, text) {
    const box = $(consoleId);
    box.style.display = "block";
    box.textContent += text;
    box.scrollTop = box.scrollHeight;
  }

  // ---- Edge (Raspberry Pi) endpoints; non-2xx responses are printed, not thrown ----

  async function postEdge(path, body, requestLabel) {
    appendToConsole("simEdgeConsole", `\n> ${requestLabel}\n`);
    try {
      const res = await window.SmartApi.send("POST", path, body);
      appendToConsole("simEdgeConsole", `< Status ${res.status}: ${JSON.stringify(res.data, null, 2)}\n`);
      await window.AdminShell.refreshData();
      return res;
    } catch (_) {
      appendToConsole("simEdgeConsole", "< Lỗi kết nối!\n");
      return null;
    }
  }

  async function simEdgeVerify() {
    const tracking = $("simTracking").value.trim();
    const res = await postEdge(
      "/pi/verify-package",
      { tracking_number: tracking, recipient_phone_last4: "3456" },
      `[Pi Camera] POST /pi/verify-package { tracking: "${tracking}" }`
    );
    if (res && res.ok && res.data.action === "UNLOCK_DOOR") {
      $("simLockerNum").value = res.data.locker_number;
      if (res.data.order_id) $("simOrderId").value = res.data.order_id;
    }
  }

  async function simEdgeDeposit() {
    const orderId = parseInt($("simOrderId").value, 10);
    const lockerNum = parseInt($("simLockerNum").value, 10);
    const distanceCm = parseFloat($("simDistanceCm").value);
    const res = await postEdge(
      "/pi/confirm-deposit",
      { order_id: orderId, locker_number: lockerNum, distance_cm: distanceCm },
      `[HC-SR04 Ultrasonic] POST /pi/confirm-deposit { order: ${orderId}, locker: ${lockerNum}, distance_cm: ${distanceCm}cm }`
    );
    if (res && res.ok && res.data.otp_generated) {
      $("simOtpCode").value = res.data.otp_generated;
    }
  }

  async function simEdgeOtp() {
    const otp = $("simOtpCode").value.trim();
    const res = await postEdge("/pi/verify-otp", { otp_code: otp }, `[Keypad] POST /pi/verify-otp { otp_code: "${otp}" }`);
    if (res && res.ok && res.data.valid) {
      if (res.data.order_id) $("simOrderId").value = res.data.order_id;
      if (res.data.locker_number) $("simLockerNum").value = res.data.locker_number;
    }
  }

  async function simEdgeConfirmPickup(parcelTaken) {
    const orderId = parseInt($("simOrderId").value, 10);
    const lockerNum = parseInt($("simLockerNum").value, 10);
    const distanceCm = parseFloat($("simPickupDistanceCm").value);
    await postEdge(
      "/pi/confirm-pickup",
      {
        order_id: orderId,
        locker_number: lockerNum,
        parcel_taken: parcelTaken,
        distance_cm: distanceCm,
        empty_distance_cm: 35.0,
      },
      `[HC-SR04 Pickup] POST /pi/confirm-pickup { order: ${orderId}, locker: ${lockerNum}, parcel_taken: ${parcelTaken}, distance_cm: ${distanceCm}cm }`
    );
  }

  Object.assign(window, { simEdgeVerify, simEdgeDeposit, simEdgeOtp, simEdgeConfirmPickup });
  window.AdminShell.start("simulator", () => window.AdminShell.refreshData());
})();
