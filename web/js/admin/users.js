(() => {
  const icon = window.faIcon;
  const { escapeHtml } = window.SmartUI;
  const { emptyTableRow } = window.AdminShell;
  const DEFAULT_PASSWORD = "123456";
  const NEUTRAL_BADGE_STYLE = "background:#f1f5f9; color:#64748b;";

  const $ = (id) => document.getElementById(id);

  function telegramBadge(u, isLinked) {
    return isLinked
      ? `<span class="pill-badge REGISTERED" title="Chat ID ${u.telegram_chat_id}">Đã liên kết</span>`
      : `<span class="pill-badge" style="${NEUTRAL_BADGE_STYLE}" title="Kích hoạt: /start ${u.id}">Chưa</span>`;
  }

  function faceBadge(u) {
    if (u.face_auth_enabled) {
      return `<span class="pill-badge COLLECTED">Bật ${(u.face_angles_enrolled || []).length}/5</span>`;
    }
    if (u.face_registered) return `<span class="pill-badge OCCUPIED">Tắt</span>`;
    return `<span class="pill-badge" style="${NEUTRAL_BADGE_STYLE}">Chưa</span>`;
  }

  function telegramAction(u, isLinked) {
    return isLinked
      ? `<button onclick="adminUnlinkUser(${u.id})" class="icon-btn sm danger" title="Gỡ liên kết Telegram" aria-label="Gỡ liên kết Telegram">${icon("link-slash")}</button>`
      : `<a href="/simulator" class="icon-btn sm" title="Test kích hoạt: /start ${u.id}" aria-label="Test kích hoạt Telegram">${icon("paper-plane")}</a>`;
  }

  function renderUsersTable(users) {
    const tbody = document.querySelector("#usersTable tbody");
    if (users.length === 0) {
      tbody.innerHTML = emptyTableRow(5, "Chưa có tài khoản");
      return;
    }

    tbody.innerHTML = users
      .map((u) => {
        const isLinked = u.telegram_chat_id != null;
        const role = u.role || "USER";
        return `
          <tr>
            <td>
              <b>${escapeHtml(u.full_name)}</b>
              <span class="cell-sub">#${u.id}${role !== "USER" ? ` • ${role}` : ""}</span>
            </td>
            <td><code>${escapeHtml(u.phone)}</code></td>
            <td>${faceBadge(u)}</td>
            <td>${telegramBadge(u, isLinked)}</td>
            <td>${telegramAction(u, isLinked)}</td>
          </tr>
        `;
      })
      .join("");
  }

  async function refreshUsersPage() {
    const { users } = await window.AdminShell.refreshData();
    renderUsersTable(users);
  }

  async function handleCreateUser(e) {
    e.preventDefault();
    const nameInput = $("newFullName");
    const phoneInput = $("newPhone");
    const resultBox = $("createUserResult");

    try {
      const user = await window.SmartApi.post("/orders/users", {
        full_name: nameInput.value.trim(),
        phone: phoneInput.value.trim(),
        password: $("newPassword").value.trim() || DEFAULT_PASSWORD,
      });
      resultBox.style.display = "block";
      resultBox.innerHTML = `
        <div style="background:var(--accent-yellow); color:#181816; padding:12px 16px; border-radius:14px; font-weight:600; font-size:0.88rem; margin-top:12px;">
          ${icon("circle-check")} #${user.id} ${escapeHtml(user.full_name)} • Telegram: <code>/start ${user.id}</code>
        </div>
      `;
      nameInput.value = "";
      phoneInput.value = "";
      await refreshUsersPage();
    } catch (err) {
      alert(err.status ? `Lỗi: ${err.message}` : "Lỗi kết nối.");
    }
  }

  async function adminUnlinkUser(userId) {
    if (!confirm(`Gỡ liên kết Telegram của User #${userId}?`)) return;
    try {
      await window.SmartApi.post(`/orders/users/${userId}/unlink-telegram`);
    } catch (err) {
      alert(`Lỗi: ${err.message}`);
    }
    await refreshUsersPage();
  }

  Object.assign(window, { refreshUsersPage, adminUnlinkUser });
  window.AdminShell.start("users", () => {
    $("createUserForm").addEventListener("submit", handleCreateUser);
    refreshUsersPage();
  });
})();
