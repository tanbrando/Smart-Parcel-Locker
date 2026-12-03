/**
 * Portal "Gửi ảnh" tab: upload or capture an order screenshot for OCR registration.
 */
window.PortalUploadTab = (() => {
  const icon = window.faIcon;
  const { toast, escapeHtml } = window.SmartUI;
  let selectedFile = null;

  function init(user, onOrderRegistered) {
    const $ = (id) => document.getElementById(id);
    const dropzone = $("orderUploadDropzone");
    const fileInput = $("orderImageInput");
    const previewImg = $("orderPreviewImg");
    const fileNameEl = $("orderSelectedFileName");
    const submitBtn = $("orderUploadSubmitBtn");
    const resultBox = $("orderUploadResult");

    dropzone.addEventListener("click", () => fileInput.click());

    fileInput.addEventListener("change", () => {
      if (!fileInput.files || fileInput.files.length === 0) return;
      selectedFile = fileInput.files[0];
      fileNameEl.textContent = selectedFile.name;
      const reader = new FileReader();
      reader.onload = (e) => {
        previewImg.src = e.target.result;
        previewImg.style.display = "inline-block";
      };
      reader.readAsDataURL(selectedFile);
      resultBox.style.display = "none";
    });

    submitBtn.addEventListener("click", async () => {
      if (!selectedFile) {
        toast("Chưa chọn ảnh.", "error");
        return;
      }

      const formData = new FormData();
      formData.append("image", selectedFile);
      formData.append("user_id", String(user.id));

      submitBtn.disabled = true;
      submitBtn.innerHTML = `${icon("rotate-right")} Đang gửi...`;
      try {
        const res = await window.SmartApi.post("/orders/register-screenshot", formData);
        const info = res.data || {};
        resultBox.style.display = "block";
        resultBox.innerHTML = `
          <div style="background:var(--success-bg); color:var(--success); padding:14px 16px; border-radius:14px; font-size:0.95rem; line-height:1.6; overflow-wrap:anywhere;">
            <b>${icon("circle-check")} ${escapeHtml(info.tracking_number || "Đã đăng ký")}</b><br>
            ${icon("user")} ${escapeHtml(info.detected_recipient || user.full_name)}
          </div>
        `;
        toast("Đã gửi ảnh.");
        selectedFile = null;
        fileInput.value = "";
        previewImg.style.display = "none";
        fileNameEl.textContent = "Chọn hoặc chụp ảnh";
        onOrderRegistered();
      } catch (err) {
        toast(err.message || "Không thể gửi ảnh đơn hàng.", "error");
      } finally {
        submitBtn.disabled = false;
        submitBtn.innerHTML = `${icon("cloud-arrow-up")} Gửi ảnh`;
      }
    });
  }

  return { init };
})();
