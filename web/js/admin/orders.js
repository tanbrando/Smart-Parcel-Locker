(() => {
  const icon = window.faIcon;
  const { escapeHtml } = window.SmartUI;
  const { recipientName, emptyTableRow } = window.AdminShell;
  let currentFilter = "ALL";

  function distanceCell(o) {
    if (o.measured_distance_cm != null) {
      return `<span class="text-ok">${icon("circle-check")} ${o.measured_distance_cm} cm</span>`;
    }
    return `<span class="text-muted">${o.status === "STORED" ? "Đã xác nhận" : "-"}</span>`;
  }

  function renderOrdersTable() {
    const tbody = document.querySelector("#ordersTable tbody");
    const orders = window.AdminShell.data.orders;
    const filtered = currentFilter === "ALL" ? orders : orders.filter((o) => o.status === currentFilter);

    if (filtered.length === 0) {
      tbody.innerHTML = emptyTableRow(6, "Không có bưu kiện");
      return;
    }

    tbody.innerHTML = filtered
      .map(
        (o) => `
          <tr>
            <td>
              <code>${escapeHtml(o.tracking_number)}</code>
              <span class="cell-sub">#${o.id}${o.order_code ? ` • ${escapeHtml(o.order_code)}` : ""}</span>
            </td>
            <td><b>${escapeHtml(recipientName(o))}</b></td>
            <td><span class="pill-badge ${o.status}">${o.status}</span></td>
            <td>${o.locker_number ? `#${o.locker_number}` : "-"}</td>
            <td style="white-space:nowrap;">${distanceCell(o)}</td>
            <td>${o.otp_code ? `<b><code>${o.otp_code}</code></b>` : "-"}</td>
          </tr>
        `
      )
      .join("");
  }

  function setOrderFilter(filter) {
    currentFilter = filter;
    document.querySelectorAll(".filter-pill").forEach((el) => {
      el.classList.toggle("active", el.dataset.filter === filter);
    });
    renderOrdersTable();
  }

  async function refreshOrdersPage() {
    await window.AdminShell.refreshData();
    renderOrdersTable();
  }

  Object.assign(window, { refreshOrdersPage, setOrderFilter });
  window.AdminShell.start("orders", refreshOrdersPage);
})();
