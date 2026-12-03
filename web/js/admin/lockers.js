(() => {
  const icon = window.faIcon;
  const { formatTime } = window.SmartUI;
  const { lockerFill } = window.AdminShell;

  function renderLockersGrid(lockers) {
    document.getElementById("lockersFullGrid").innerHTML = lockers
      .map((l) => {
        const { pct, curDist, emptyDist } = lockerFill(l);
        const isMaint = l.status === "MAINTENANCE";
        return `
          <div class="bento-card" style="display:flex; flex-direction:column; gap:14px;">
            <div class="bento-header" style="margin-bottom:0;">
              <div class="bento-title">${icon("vault")} Ngăn #${l.locker_number}</div>
              <span class="pill-badge ${l.status}">${l.status}</span>
            </div>

            <div>
              <div style="display:flex; justify-content:space-between; font-size:0.85rem; font-weight:600; margin-bottom:6px;">
                <span title="Khoảng cách HC-SR04 (trống: ${emptyDist} cm)">${icon("ruler")} ${curDist} cm / ${emptyDist} cm</span>
                <span>${pct}% đầy</span>
              </div>
              <div class="stage-track" style="height:10px; margin-bottom:0;">
                <div class="stage-fill" style="width:${pct}%;"></div>
              </div>
            </div>

            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
              <span class="text-muted" style="font-size:0.82rem;" title="Cập nhật lần cuối">${icon("clock")} ${formatTime(l.updated_at)}</span>
              <button onclick="toggleLockerMaintenance(${l.locker_number})" class="action-pill-btn secondary sm"
                title="${isMaint ? "Bật hoạt động" : "Chuyển sang bảo trì"}">
                ${icon(isMaint ? "power-off" : "wrench")} ${isMaint ? "Hoạt động" : "Bảo trì"}
              </button>
            </div>
          </div>
        `;
      })
      .join("");
  }

  async function refreshLockersPage() {
    const { lockers } = await window.AdminShell.refreshData();
    renderLockersGrid(lockers);
  }

  async function toggleLockerMaintenance(lockerNumber) {
    try {
      await window.SmartApi.patch(`/lockers/${lockerNumber}/maintenance`);
    } catch (err) {
      alert(`Lỗi khi chuyển trạng thái bảo trì: ${err.message}`);
      return;
    }
    await refreshLockersPage();
  }

  Object.assign(window, { refreshLockersPage, toggleLockerMaintenance });
  window.AdminShell.start("lockers", refreshLockersPage);
})();
