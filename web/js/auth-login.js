document.addEventListener("DOMContentLoaded", () => {
  const existing = window.SmartAuth.getSession();
  if (existing) {
    window.location.href = window.SmartAuth.homePath(existing.user);
    return;
  }

  const form = document.getElementById("loginForm");
  const phoneInput = document.getElementById("loginPhone");
  const passwordInput = document.getElementById("loginPassword");
  const errorBox = document.getElementById("loginErrorBox");
  const submitBtn = document.getElementById("loginSubmitBtn");

  const showError = (message) => {
    errorBox.textContent = message;
    errorBox.style.display = "block";
  };

  document.querySelectorAll("[data-demo-phone]").forEach((btn) => {
    btn.addEventListener("click", () => {
      phoneInput.value = btn.getAttribute("data-demo-phone") || "";
      passwordInput.value = btn.getAttribute("data-demo-pass") || "";
      errorBox.style.display = "none";
    });
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    errorBox.style.display = "none";
    const phone = phoneInput.value.trim();
    const password = passwordInput.value;

    if (!phone || !password) {
      showError("Vui lòng nhập đầy đủ số điện thoại và mật khẩu.");
      return;
    }

    submitBtn.disabled = true;
    submitBtn.textContent = "Đang xác thực...";
    try {
      const res = await window.SmartApi.post("/auth/login", { phone, password });
      window.SmartAuth.saveSession(res);
      window.location.href = res.redirect_url || "/portal";
    } catch (err) {
      showError(err.message || "Đăng nhập thất bại. Vui lòng thử lại.");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Đăng Nhập";
    }
  });
});
