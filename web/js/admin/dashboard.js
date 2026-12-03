(() => {
  const icon = window.faIcon;
  const { escapeHtml, formatTime } = window.SmartUI;
  const { lockerFill, recipientName } = window.AdminShell;
  const RECENT_LIMIT = 4;

  const $ = (id) => document.getElementById(id);
  const emptyNote = (text) => `<div class="text-muted" style="font-size:0.85rem; padding:10px;">${text}</div>`;

  function countByStatus(items) {
    const counts = {};
    items.forEach(({ status }) => {
      counts[status] = (counts[status] || 0) + 1;
    });
    return counts;
  }

  function listItem({ avatar, title, titleAttr = "", subtitle, subtitleAttr = "", trailing }) {
    return `
      <div class="bento-list-item">
        <div class="item-left">
          <div class="item-avatar">${avatar}</div>
          <div class="item-text">
            <b${titleAttr ? ` title="${escapeHtml(titleAttr)}"` : ""}>${title}</b>
            <span${subtitleAttr ? ` title="${escapeHtml(subtitleAttr)}"` : ""}>${subtitle}</span>
          </div>
        </div>
        ${trailing}
      </div>
    `;
  }

  function renderMetrics(lockers, orders) {
    const lockerCounts = countByStatus(lockers);
    const orderCounts = countByStatus(orders);
    const occupied = lockerCounts.OCCUPIED || 0;
    const occupancyRate = lockers.length > 0 ? Math.round((occupied / lockers.length) * 100) : 0;

    $("kpiTotalOrders").textContent = orders.length;
    $("kpiStoredOrders").textContent = orderCounts.STORED || 0;
    $("kpiPendingOrders").textContent = orderCounts.REGISTERED || 0;
    $("kpiCollectedOrders").textContent = orderCounts.COLLECTED || 0;
    $("kpiOccupancyRate").textContent = `${occupancyRate}%`;
    $("kpiEmptyCount").textContent = `${lockerCounts.EMPTY || 0}/${lockers.length} trống`;
  }

  function renderFunnel(orders) {
    const counts = countByStatus(orders);
    const total = orders.length || 1;
    [
      ["Registered", counts.REGISTERED || 0],
      ["Stored", counts.STORED || 0],
      ["Collected", counts.COLLECTED || 0],
    ].forEach(([stage, count]) => {
      $(`funnel${stage}Count`).textContent = `${count}`;
      $(`funnel${stage}Fill`).style.width = `${Math.min(100, Math.round((count / total) * 100))}%`;
    });
  }

  function renderLockers(lockers) {
    $("dashLockersList").innerHTML = lockers
      .map((l) => {
        const { pct, curDist, emptyDist } = lockerFill(l);
        return listItem({
          avatar: `#${l.locker_number}`,
          title: `Ngăn ${l.locker_number}`,
          subtitle: `HC-SR04: ${curDist} / ${emptyDist} cm (${pct}%)`,
          trailing: `<span class="pill-badge ${l.status}">${l.status}</span>`,
        });
      })
      .join("");
  }

  function renderRecentOrders(orders) {
    const container = $("dashRecentOrdersList");
    if (orders.length === 0) {
      container.innerHTML = emptyNote("Chưa có bưu kiện");
      return;
    }
    container.innerHTML = orders
      .slice(0, RECENT_LIMIT)
      .map((o) => {
        const dist = o.measured_distance_cm != null
          ? ` • <span class="text-ok" style="display:inline;">${o.measured_distance_cm} cm</span>`
          : "";
        return listItem({
          avatar: icon("box-open"),
          title: escapeHtml(o.tracking_number),
          titleAttr: o.tracking_number,
          subtitle: `${escapeHtml(recipientName(o))}${dist}`,
          trailing: `<span class="pill-badge ${o.status}">${o.status}</span>`,
        });
      })
      .join("");
  }

  function renderRecentLogs(logs) {
    const container = $("dashRecentLogsList");
    if (logs.length === 0) {
      container.innerHTML = emptyNote("Chưa có nhật ký");
      return;
    }
    container.innerHTML = logs
      .slice(0, RECENT_LIMIT)
      .map((l) =>
        listItem({
          avatar: icon("clipboard-list"),
          title: escapeHtml(l.action),
          subtitle: escapeHtml(l.details || "-"),
          subtitleAttr: l.details,
          trailing: `<span class="text-muted" style="font-size:0.75rem; font-weight:600;">${formatTime(l.created_at)}</span>`,
        })
      )
      .join("");
  }

  async function refreshDashboardPage() {
    const { lockers, orders, logs } = await window.AdminShell.refreshData();
    renderMetrics(lockers, orders);
    renderFunnel(orders);
    renderLockers(lockers);
    renderRecentOrders(orders);
    renderRecentLogs(logs);
  }

  window.refreshDashboardPage = refreshDashboardPage;
  window.AdminShell.start("dashboard", refreshDashboardPage);
})();
