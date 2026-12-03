(() => {
  const $ = (id) => document.getElementById(id);

  function appendToConsole(consoleId, text) {
    const box = $(consoleId);
    box.style.display = "block";
    box.textContent += text;
    box.scrollTop = box.scrollHeight;
  }

  // ---- Telegram bot ----

  async function postTelegram(body, errorLabel) {
    try {
      const data = await window.SmartApi.post("/telegram/simulate-command", body);
      appendToConsole("simTgConsole", `< [SmartLocker Bot]:\n${data.response}\n`);
      await window.AdminShell.refreshData();
      return true;
    } catch (err) {
      appendToConsole("simTgConsole", `< [${err.status ? err.message : errorLabel}]\n`);
      return false;
    }
  }

  async function sendTgSimText() {
    const chatId = parseInt($("simTgChatId").value, 10);
    const input = $("simTgText");
    const text = input.value.trim();
    if (!text) return;

    appendToConsole("simTgConsole", `\n> [Khách hàng ${chatId}]: ${text}\n`);
    if (await postTelegram({ chat_id: chatId, text }, "Lỗi kết nối Bot API")) {
      input.value = "";
    }
  }

  function setTgCmd(cmd) {
    $("simTgText").value = cmd;
    sendTgSimText();
  }

  function sendTgSimPhoto() {
    const chatId = parseInt($("simTgChatId").value, 10);
    const fileInput = $("simTgFile");
    const file = fileInput.files && fileInput.files[0];
    if (!file) {
      alert("Vui lòng chọn 1 file ảnh.");
      return;
    }

    const reader = new FileReader();
    reader.onload = async (e) => {
      const photoBase64 = e.target.result.split(",")[1];
      appendToConsole("simTgConsole", `\n> [Khách ${chatId}]: [Gửi ảnh: ${file.name}]\n`);
      const body = { chat_id: chatId, photo_base64: photoBase64, filename: file.name };
      if (await postTelegram(body, "Lỗi bóc tách OCR ảnh")) {
        fileInput.value = "";
      }
    };
    reader.readAsDataURL(file);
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
    await postEdge("/pi/verify-otp", { otp_code: otp }, `[Keypad] POST /pi/verify-otp { otp_code: "${otp}" }`);
  }

  Object.assign(window, { sendTgSimText, setTgCmd, sendTgSimPhoto, simEdgeVerify, simEdgeDeposit, simEdgeOtp });
  window.AdminShell.start("simulator", () => window.AdminShell.refreshData());
})();
