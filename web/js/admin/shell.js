/**
 * Admin page shell: ADMIN guard, sidebar + mobile header, and the shared data
 * (lockers, orders, users, logs) that most admin pages and the sidebar badges read.
 * Depends on: core/*
 */
window.AdminShell = (() => {
  const icon = window.faIcon;
  const { escapeHtml } = window.SmartUI;

  const SOURCES = {
    lockers: "/lockers",
    orders: "/orders",
    users: "/orders/users",
    logs: "/lockers/logs",
  };
  const data = { lockers: [], orders: [], users: [], logs: [] };

  function renderSidebar(activePage, user) {
    const page = (key, href, iconName, label, shortLabel, extra = {}) =>
      window.SmartLayout.navItem({ href, iconName, label, shortLabel, active: key === activePage, ...extra });
    const countBadge = (id) => `<span class="nav-badge" id="${id}"></span>`;

    window.SmartLayout.renderSidebar({
      user,
      subtitle: "Admin",
      items: [
        page("dashboard", "/", "chart-pie", "Tổng quan", "Tổng quan"),
        page("orders", "/orders", "box-open", "Đơn hàng", "Đơn hàng", { trailing: countBadge("sideBadgeOrders") }),
        page("lockers", "/lockers", "vault", "Ngăn tủ", "Ngăn tủ"),
        page("users", "/users", "users", "Khách hàng", "Khách", { trailing: countBadge("sideBadgeUsers") }),
        page("logs", "/logs", "clipboard-list", "Nhật ký", "Nhật ký", { desktopOnly: true }),
        page("ota", "/ota", "rotate-right", "Cập nhật OTA", "OTA", { desktopOnly: true }),
        page("simulator", "/simulator", "terminal", "Giả lập", "Giả lập"),
        page("portal", "/portal", "mobile-screen", "Cổng người dùng", "", { desktopOnly: true }),
        page("docs", "/docs", "code", "API Docs", "", {
          desktopOnly: true,
          external: true,
          trailing: `<span class="nav-badge">${icon("arrow-up-right-from-square")}</span>`,
        }),
      ],
    });
  }

  function renderMobileHeader(user) {
    const main = document.querySelector(".main-content");
    if (!main || document.getElementById("adminMobileTopHeader")) return;

    const header = document.createElement("div");
    header.id = "adminMobileTopHeader";
    header.className = "mobile-top-header";
    header.innerHTML = `
      <div class="mobile-top-user">
        <div class="brand-badge">PL</div>
        <div>
          <div style="font-weight:800; font-size:1.02rem;">SmartLocker</div>
          <div style="font-size:0.82rem; color:var(--text-muted);">${escapeHtml(user.full_name)}</div>
        </div>
      </div>
      <div style="display:flex; gap:6px;">
        <a href="/logs" class="icon-btn" title="Nhật ký" aria-label="Nhật ký">${icon("clipboard-list")}</a>
        <a href="/portal" class="icon-btn" title="Cổng người dùng" aria-label="Cổng người dùng">${icon("mobile-screen")}</a>
        <button type="button" data-action="logout" class="icon-btn danger" title="Đăng xuất" aria-label="Đăng xuất">${icon("right-from-bracket")}</button>
      </div>
    `;
    window.SmartLayout.bindLogout(header);
    main.prepend(header);
  }

  function setText(id, value) {
    const el = document.getElementById(id);
    if (el) el.textContent = String(value);
  }

  /** Reloads every shared collection; a failed source keeps its previous value. */
  async function refreshData() {
    const keys = Object.keys(SOURCES);
    const results = await Promise.allSettled(keys.map((key) => window.SmartApi.get(SOURCES[key])));
    results.forEach((result, i) => {
      if (result.status === "fulfilled") data[keys[i]] = result.value;
      else console.error(`Failed to load ${SOURCES[keys[i]]}:`, result.reason);
    });
    setText("sideBadgeOrders", data.orders.length);
    setText("sideBadgeUsers", data.users.length);
    return data;
  }

  /** Runs on DOMContentLoaded: guards the page, renders navigation, then calls onReady(). */
  function start(activePage, onReady) {
    document.addEventListener("DOMContentLoaded", () => {
      const session = window.SmartAuth.requireRole("ADMIN");
      if (!session) return;
      renderSidebar(activePage, session.user);
      renderMobileHeader(session.user);
      if (onReady) onReady();
    });
  }

  function lockerFill(locker) {
    const emptyDist = locker.empty_distance_cm > 0 ? locker.empty_distance_cm : 35.0;
    if (locker.status === "EMPTY") return { pct: 0, curDist: emptyDist, emptyDist };
    const curDist = locker.current_distance_cm ?? emptyDist;
    const pct = locker.fill_percent ?? Math.max(5, Math.min(100, Math.round(((emptyDist - curDist) / emptyDist) * 100)));
    return { pct, curDist, emptyDist };
  }

  function recipientName(order) {
    return order.recipient_name || (order.user ? order.user.full_name : "Khách");
  }

  function emptyTableRow(colspan, text) {
    return `<tr><td colspan="${colspan}" style="text-align:center; padding:24px; color:var(--text-muted);">${text}</td></tr>`;
  }

  return { data, start, refreshData, lockerFill, recipientName, emptyTableRow };
})();
