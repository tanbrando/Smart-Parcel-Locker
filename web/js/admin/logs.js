(() => {
  const { escapeHtml, formatShortDateTime } = window.SmartUI;
  const { emptyTableRow } = window.AdminShell;

  function renderLogsTable(logs) {
    const tbody = document.querySelector("#logsTable tbody");
    if (logs.length === 0) {
      tbody.innerHTML = emptyTableRow(5, "Chưa có nhật ký");
      return;
    }

    tbody.innerHTML = logs
      .map(
        (l) => `
          <tr>
            <td class="text-muted" style="font-size:0.82rem; white-space:nowrap;">${formatShortDateTime(l.created_at)}</td>
            <td><span class="pill-badge ${escapeHtml(l.action)}">${escapeHtml(l.action)}</span></td>
            <td>${l.locker ? `#${l.locker.locker_number}` : "-"}</td>
            <td>${l.order_id ? `#${l.order_id}` : "-"}</td>
            <td class="cell-truncate" title="${escapeHtml(l.details)}">${escapeHtml(l.details || "-")}</td>
          </tr>
        `
      )
      .join("");
  }

  async function refreshLogsPage() {
    const { logs } = await window.AdminShell.refreshData();
    renderLogsTable(logs);
  }

  window.refreshLogsPage = refreshLogsPage;
  window.AdminShell.start("logs", refreshLogsPage);
})();
