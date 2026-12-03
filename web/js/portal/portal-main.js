/**
 * User portal entry point: session guard, tab navigation and periodic data refresh.
 * Depends on: core/*, portal/orders-tab.js, upload-tab.js, face-id-tab.js, notifications-tab.js
 */
(() => {
  const REFRESH_INTERVAL_MS = 12000;
  const TABS = [
    { tab: "orders", iconName: "box-open", label: "Đơn hàng" },
    { tab: "upload", iconName: "camera", label: "Gửi ảnh" },
    { tab: "faceid", iconName: "id-card", label: "Face ID" },
    {
      tab: "notifications",
      iconName: "bell",
      label: "Thông báo",
      trailing: `<span class="nav-notif-dot" id="navNotifBadge" style="display:none;">0</span>`,
    },
  ];

  let activeTab = "orders";
  let currentUser = null;

  function renderNavigation(user) {
    const items = TABS.map((t) => window.SmartLayout.navItem({ ...t, active: t.tab === activeTab }));
    if (window.SmartAuth.isAdmin(user)) {
      items.push(window.SmartLayout.navItem({ href: "/", iconName: "gear", label: "Quản trị", shortLabel: "", desktopOnly: true }));
    }

    const container = window.SmartLayout.renderSidebar({ items, user, subtitle: user.phone || `#${user.id}` });
    container.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
    });
  }

  function switchTab(tabName) {
    activeTab = tabName;
    if (tabName !== "faceid") window.PortalFaceIdTab.stopCamera();

    document.querySelectorAll(".portal-tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `tab-${tabName}`);
    });
    document.querySelectorAll("#sidebarContainer [data-tab]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-tab") === tabName);
    });
  }

  async function refreshPortalData() {
    try {
      const [orders, notifications] = await Promise.all([
        window.SmartApi.get(`/orders?user_id=${currentUser.id}`),
        window.SmartApi.get(`/orders/user/${currentUser.id}/notifications`),
      ]);
      window.PortalOrdersTab.render(orders);
      window.PortalNotificationsTab.render(notifications);
    } catch (err) {
      console.error("Failed to refresh portal data:", err);
    }
  }

  document.addEventListener("DOMContentLoaded", async () => {
    const session = window.SmartAuth.requireRole();
    if (!session) return;
    currentUser = session.user;

    document.getElementById("portalUserName").textContent = currentUser.full_name;
    document.getElementById("mobilePortalUserName").textContent = currentUser.full_name;
    document.getElementById("mobileLogoutBtn").addEventListener("click", () => window.SmartAuth.logout());
    document.getElementById("portalRefreshBtn").addEventListener("click", refreshPortalData);

    renderNavigation(currentUser);
    window.PortalOrdersTab.init();
    window.PortalUploadTab.init(currentUser, async () => {
      await refreshPortalData();
      switchTab("orders");
    });
    window.PortalFaceIdTab.init(currentUser);

    await refreshPortalData();
    setInterval(refreshPortalData, REFRESH_INTERVAL_MS);
  });
})();
