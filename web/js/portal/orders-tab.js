/**
 * Portal "Đơn hàng" tab: KPI counters, status filter, order cards with OTP.
 * Also provides the OTP box markup reused by the notifications tab.
 */
window.PortalOrdersTab = (() => {
  const icon = window.faIcon;
  const { toast, escapeHtml, formatShortDateTime } = window.SmartUI;

  const STATUS_LABELS = {
    REGISTERED: "Chờ giao",
    STORED: "Trong tủ",
    COLLECTED: "Đã nhận",
    REJECTED: "Từ chối",
  };

  let currentFilter = "ALL";
  let cachedOrders = [];

  function otpBox(lockerLabel, otpCode) {
    return `
      <div class="otp-highlight-box">
        <div>
          <div style="font-size:0.78rem; opacity:0.85;">${icon("vault")} Ngăn #${lockerLabel || "-"}</div>
          <div class="otp-code-display">${otpCode}</div>
        </div>
        <button class="otp-copy-btn" data-copy-otp="${otpCode}" title="Sao chép" aria-label="Sao chép OTP">${icon("copy")}</button>
      </div>
    `;
  }

  function copyOtp(otpCode) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard
        .writeText(otpCode)
        .then(() => toast(`Đã sao chép OTP ${otpCode}`))
        .catch(() => toast(`OTP: ${otpCode}`));
    } else {
      toast(`OTP: ${otpCode}`);
    }
  }

  function bindOtpCopy(root) {
    root.querySelectorAll("[data-copy-otp]").forEach((btn) => {
      btn.addEventListener("click", () => copyOtp(btn.getAttribute("data-copy-otp")));
    });
  }

  function renderCounters(orders) {
    const count = (status) => orders.filter((o) => o.status === status).length;
    document.getElementById("userKpiTotal").textContent = orders.length;
    document.getElementById("userKpiStored").textContent = count("STORED");
    document.getElementById("userKpiPending").textContent = count("REGISTERED");
    document.getElementById("userKpiCollected").textContent = count("COLLECTED");
  }

  function orderCard(o, storedPerLocker) {
    const isStored = o.status === "STORED";
    const sharedCount = isStored && o.locker_id ? storedPerLocker[o.locker_id] || 1 : 1;

    const sharedBanner = isStored && sharedCount > 1
      ? `<div class="shared-locker-banner" title="Các đơn trong cùng ngăn dùng chung 1 mã OTP">${icon("boxes-stacked")} <span>${sharedCount} đơn chung ngăn #${o.locker_number}</span></div>`
      : "";
    const distance = o.measured_distance_cm != null
      ? `<span title="Khoảng cách cảm biến HC-SR04">${icon("ruler")} <b>${o.measured_distance_cm} cm</b></span>`
      : "";

    return `
      <div class="order-card ${isStored ? "is-stored" : ""}">
        <div class="order-card-head">
          <div style="min-width:0;">
            <div class="order-tracking">${escapeHtml(o.tracking_number || `Đơn #${o.id}`)}</div>
            <div style="font-size:0.86rem; color:var(--text-muted); margin-top:2px;">
              ${o.order_code ? `${escapeHtml(o.order_code)} • ` : ""}${formatShortDateTime(o.created_at)}
            </div>
          </div>
          <span class="pill-badge ${o.status}">${STATUS_LABELS[o.status] || o.status}</span>
        </div>

        <div class="order-meta">
          <span title="Ngăn tủ">${icon("vault")} <b>${o.locker_number ? `#${o.locker_number}` : "-"}</b></span>
          ${distance}
        </div>

        ${sharedBanner}
        ${isStored && o.otp_code ? otpBox(o.locker_number, o.otp_code) : ""}
      </div>
    `;
  }

  function render(orders) {
    cachedOrders = orders || [];
    renderCounters(cachedOrders);

    const storedPerLocker = {};
    cachedOrders.forEach((o) => {
      if (o.status === "STORED" && o.locker_id) {
        storedPerLocker[o.locker_id] = (storedPerLocker[o.locker_id] || 0) + 1;
      }
    });

    const listEl = document.getElementById("portalOrdersList");
    const filtered = currentFilter === "ALL" ? cachedOrders : cachedOrders.filter((o) => o.status === currentFilter);
    if (filtered.length === 0) {
      listEl.innerHTML = `<div class="empty-state-box">${icon("box-open")}Không có đơn hàng</div>`;
      return;
    }

    listEl.innerHTML = filtered.map((o) => orderCard(o, storedPerLocker)).join("");
    bindOtpCopy(listEl);
  }

  function setFilter(filter) {
    currentFilter = filter;
    document.querySelectorAll("#portalOrdersFilters .filter-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.filter === filter);
    });
    render(cachedOrders);
  }

  function init() {
    document.querySelectorAll("#portalOrdersFilters .filter-pill").forEach((btn) => {
      btn.addEventListener("click", () => setFilter(btn.dataset.filter));
    });
  }

  return { init, render, otpBox, bindOtpCopy };
})();
