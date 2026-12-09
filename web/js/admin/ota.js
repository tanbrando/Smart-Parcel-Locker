(() => {
  const { escapeHtml, formatBytes, formatDateTime } = window.SmartUI;
  const POLL_INTERVAL_MS = 2500;
  const MSG_COLORS = { error: "#dc2626", info: "#2563eb", success: "#059669" };
  let pollTimer = null;

  const $ = (id) => document.getElementById(id);
  const emptyRow = (text) => `<tr><td colspan="6" style="text-align:center; padding:20px; color:var(--text-muted);">${text}</td></tr>`;

  /** OTA endpoints require an admin token; on 401/403 send the user back to log in. */
  function handleAuthError(err) {
    if (err.status !== 401 && err.status !== 403) return false;
    const detail = err.data && typeof err.data.detail === "string" ? err.data.detail : null;
    alert(detail || "Vui lòng đăng nhập bằng tài khoản Quản trị viên (Admin).");
    window.SmartAuth.logout();
    return true;
  }

  function setPolling(active) {
    if (active && !pollTimer) {
      pollTimer = setInterval(refreshOtaPage, POLL_INTERVAL_MS);
    } else if (!active && pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  /** Renders the device status card; returns true while a job is still running. */
  function renderActiveJob(status) {
    $("otaCurrentVersion").textContent = `v${status.current_version || "1.0.0"}`;
    $("otaTotalReleases").textContent = status.total_releases ?? 0;

    const titleEl = $("otaJobTitle");
    const badgeEl = $("otaJobBadge");
    const msgEl = $("otaJobMessage");
    const barEl = $("otaProgressBar");

    const job = status.active_job || status.latest_job;
    if (!job) {
      titleEl.textContent = "Hệ thống đang ổn định";
      badgeEl.textContent = "IDLE";
      badgeEl.className = "ota-status-badge ota-status-SUCCESS";
      msgEl.textContent = "Chưa có tiến trình cập nhật nào.";
      barEl.style.width = "0%";
      return false;
    }

    titleEl.textContent = `Job #${job.id}: ${job.action} → v${job.target_version}`;
    badgeEl.textContent = job.status;
    badgeEl.className = `ota-status-badge ota-status-${job.status}`;
    msgEl.textContent = job.message || "";
    barEl.style.width = `${Math.max(0, Math.min(100, job.progress || 0))}%`;
    return Boolean(status.active_job);
  }

  function renderReleases(releases, currentVersion) {
    const tbody = document.querySelector("#otaReleasesTable tbody");
    if (!releases || releases.length === 0) {
      tbody.innerHTML = emptyRow("Chưa có gói phát hành nào. Hãy tải lên file .zip ở trên.");
      return;
    }

    tbody.innerHTML = releases
      .map((r) => {
        const version = escapeHtml(r.version);
        const isCurrent = r.version === currentVersion;
        const runningBadge = isCurrent
          ? '<span class="ota-status-badge ota-status-SUCCESS">Đang chạy</span>'
          : "";
        const disabledAttr = isCurrent ? "disabled" : "";
        return `
          <tr>
            <td><b>v${version}</b> ${runningBadge}</td>
            <td>${formatBytes(r.file_size)}</td>
            <td><code title="${escapeHtml(r.sha256)}">${escapeHtml((r.sha256 || "").slice(0, 14))}...</code></td>
            <td>${escapeHtml(r.changelog || "-")}</td>
            <td>${formatDateTime(r.created_at)}</td>
            <td style="display:flex; gap:6px; flex-wrap:wrap;">
              <button class="ota-btn ota-btn-primary" data-ota-action="update" data-release-id="${r.id}" data-version="${version}" ${disabledAttr}>Update</button>
              <button class="ota-btn ota-btn-warning" data-ota-action="rollback" data-version="${version}" ${disabledAttr}>Rollback</button>
              <button class="ota-btn ota-btn-danger" data-ota-action="delete" data-release-id="${r.id}" data-version="${version}">Xóa</button>
            </td>
          </tr>`;
      })
      .join("");
  }

  function renderJobs(jobs) {
    const tbody = document.querySelector("#otaJobsTable tbody");
    if (!jobs || jobs.length === 0) {
      tbody.innerHTML = emptyRow("Chưa có lịch sử cập nhật.");
      return;
    }

    tbody.innerHTML = jobs
      .map(
        (j) => `
          <tr>
            <td>#${j.id}</td>
            <td><b>${escapeHtml(j.action)}</b></td>
            <td>v${escapeHtml(j.previous_version || "?")} → <b>v${escapeHtml(j.target_version)}</b></td>
            <td><span class="ota-status-badge ota-status-${escapeHtml(j.status)}">${escapeHtml(j.status)}</span></td>
            <td>${j.progress || 0}%</td>
            <td>${escapeHtml(j.message || "-")}</td>
          </tr>`
      )
      .join("");
  }

  async function refreshOtaPage() {
    try {
      const [status, releases, jobs] = await Promise.all([
        window.SmartApi.get("/ota/status"),
        window.SmartApi.get("/ota/releases"),
        window.SmartApi.get("/ota/jobs?limit=20"),
      ]);
      const isActive = renderActiveJob(status);
      renderReleases(releases, status.current_version);
      renderJobs(jobs);
      setPolling(isActive);
    } catch (err) {
      if (!handleAuthError(err)) {
        // The server restarts itself during an update, so failed polls are expected.
        console.warn("OTA refresh failed:", err);
      }
    }
  }

  async function sendOtaCommand(path, body, networkErrorMessage) {
    try {
      await window.SmartApi.post(path, body);
    } catch (err) {
      if (!handleAuthError(err)) alert(err.status ? err.message : networkErrorMessage);
      return;
    }
    setPolling(true);
    await refreshOtaPage();
  }

  async function triggerUpdate(releaseId, version) {
    if (!confirm(`Xác nhận cập nhật Raspberry Pi lên phiên bản v${version}?`)) return;
    await sendOtaCommand("/ota/update", { release_id: releaseId }, "Lỗi kết nối khi gửi lệnh Update.");
  }

  async function triggerRollback(targetVersion = null) {
    const label = targetVersion ? `v${targetVersion}` : "phiên bản trước đó";
    if (!confirm(`Xác nhận Rollback Raspberry Pi về ${label}?`)) return;
    await sendOtaCommand("/ota/rollback", { target_version: targetVersion }, "Lỗi kết nối khi gửi lệnh Rollback.");
  }

  async function deleteRelease(releaseId, version) {
    if (!confirm(`Xóa gói release v${version}?`)) return;
    try {
      await window.SmartApi.delete(`/ota/releases/${releaseId}`);
    } catch (err) {
      if (!handleAuthError(err)) alert(err.status ? err.message : "Không thể xóa release.");
      return;
    }
    await refreshOtaPage();
  }

  function handleReleaseAction(e) {
    const btn = e.target.closest("[data-ota-action]");
    if (!btn) return;
    const releaseId = Number(btn.dataset.releaseId);
    const { version } = btn.dataset;
    if (btn.dataset.otaAction === "update") triggerUpdate(releaseId, version);
    else if (btn.dataset.otaAction === "rollback") triggerRollback(version);
    else if (btn.dataset.otaAction === "delete") deleteRelease(releaseId, version);
  }

  async function handleUpload(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const msgEl = $("otaUploadMsg");
    const btn = $("otaUploadBtn");
    const file = $("otaFileInput").files[0];
    const showMessage = (kind, text) => {
      msgEl.style.color = MSG_COLORS[kind];
      msgEl.textContent = text;
    };

    if (!file) {
      showMessage("error", "Vui lòng chọn file .zip.");
      return;
    }

    const fd = new FormData();
    fd.append("version", $("otaVersionInput").value.trim());
    fd.append("changelog", $("otaChangelogInput").value.trim());
    fd.append("file", file);

    btn.disabled = true;
    showMessage("info", "Đang tải lên, kiểm tra ZIP và ký số...");
    try {
      const release = await window.SmartApi.post("/ota/releases", fd);
      showMessage("success", `✅ Đã tải lên thành công v${release.version} (SHA-256: ${release.sha256.slice(0, 12)}...)`);
      form.reset();
      await refreshOtaPage();
    } catch (err) {
      if (!handleAuthError(err)) {
        showMessage("error", err.status ? `❌ ${err.message}` : "❌ Lỗi kết nối khi tải lên.");
      }
    } finally {
      btn.disabled = false;
    }
  }

  Object.assign(window, { refreshOtaPage, triggerRollback });
  window.AdminShell.start("ota", () => {
    $("otaUploadForm").addEventListener("submit", handleUpload);
    document.querySelector("#otaReleasesTable tbody").addEventListener("click", handleReleaseAction);
    window.AdminShell.refreshData();
    refreshOtaPage();
  });
})();
