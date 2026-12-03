/**
 * Portal "Thông báo" tab: delivery notifications with OTP, nav badge, and a toast
 * for each order that newly arrives in a locker between polls.
 * Depends on: portal/orders-tab.js (OTP box)
 */
window.PortalNotificationsTab = (() => {
  const icon = window.faIcon;
  const { toast, escapeHtml, formatDateTime } = window.SmartUI;

  let knownStoredIds = null;

  function announceNewDeliveries(storedAlerts) {
    if (knownStoredIds) {
      storedAlerts
        .filter((n) => !knownStoredIds.has(n.order_id))
        .forEach((n) => {
          toast(`Đơn ${n.tracking_number} đã giao vào Ngăn #${n.locker_number} — OTP: ${n.otp_code}`, "success", 5500);
        });
    }
    knownStoredIds = new Set(storedAlerts.map((n) => n.order_id));
  }

  function renderBadge(count) {
    const badgeEl = document.getElementById("navNotifBadge");
    if (!badgeEl) return;
    badgeEl.textContent = String(count);
    badgeEl.style.display = count > 0 ? "inline-flex" : "none";
  }

  function notificationCard(n) {
    const isStored = n.status === "STORED";
    const timestamp = n.delivered_at || n.collected_at;
    return `
      <div class="notif-card ${isStored ? "unread" : ""}">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
          <span class="pill-badge ${n.status}">${isStored ? "Chờ lấy" : "Đã nhận"}</span>
          <span style="font-size:0.84rem; color:var(--text-muted);">${timestamp ? formatDateTime(timestamp) : "Vừa xong"}</span>
        </div>
        <div style="font-size:0.98rem; font-weight:600; color:var(--text-dark); line-height:1.5;">
          ${escapeHtml(n.message)}
        </div>
        ${isStored && n.otp_code ? window.PortalOrdersTab.otpBox(n.locker_number, n.otp_code) : ""}
      </div>
    `;
  }

  function render(notifications) {
    const list = notifications || [];
    const storedAlerts = list.filter((n) => n.status === "STORED");
    announceNewDeliveries(storedAlerts);
    renderBadge(storedAlerts.length);

    const listEl = document.getElementById("portalNotificationsList");
    if (list.length === 0) {
      listEl.innerHTML = `<div class="empty-state-box">${icon("bell")}Chưa có thông báo</div>`;
      return;
    }
    listEl.innerHTML = list.map(notificationCard).join("");
    window.PortalOrdersTab.bindOtpCopy(listEl);
  }

  return { render };
})();
