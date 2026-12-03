/**
 * Shared sidebar markup: left sidebar on desktop, fixed bottom menu on mobile (see layout-responsive.css).
 * Depends on: core/icons.js, core/ui.js, core/auth-session.js
 */
window.SmartLayout = (() => {
  const icon = window.faIcon;
  const { escapeHtml, initials } = window.SmartUI;

  /**
   * Builds one nav entry: a <button data-tab> when `tab` is set, otherwise an <a href>.
   * Pass shortLabel "" to hide the entry's label in the mobile bottom menu.
   */
  function navItem({ label, shortLabel = label, iconName, href, tab, active = false, desktopOnly = false, external = false, trailing = "" }) {
    const cls = ["nav-link", active && "active", desktopOnly && "desktop-only"].filter(Boolean).join(" ");
    const content = `
      <span class="nav-link-content">
        <span class="nav-icon">${icon(iconName)}</span>
        <span class="nav-label-full">${label}</span>
        ${shortLabel ? `<span class="nav-label-short">${shortLabel}</span>` : ""}
      </span>
      ${trailing}`;
    if (tab) return `<button type="button" class="${cls}" data-tab="${tab}">${content}</button>`;
    const target = external ? ` target="_blank" rel="noopener"` : "";
    return `<a href="${href}" class="${cls}"${target}>${content}</a>`;
  }

  function bindLogout(root) {
    root.querySelectorAll('[data-action="logout"]').forEach((btn) => {
      btn.addEventListener("click", () => window.SmartAuth.logout());
    });
  }

  function renderSidebar({ items, user, subtitle }) {
    const container = document.getElementById("sidebarContainer");
    if (!container) return null;

    container.innerHTML = `
      <aside class="sidebar">
        <div class="sidebar-brand">
          <div class="brand-badge">PL</div>
          <div class="brand-name">SmartLocker</div>
        </div>

        <nav class="sidebar-nav">${items.join("")}</nav>

        <div class="sidebar-footer">
          <div class="admin-profile-pill" style="justify-content:space-between;">
            <div style="display:flex; align-items:center; gap:10px; min-width:0;">
              <div class="admin-avatar">${escapeHtml(initials(user.full_name))}</div>
              <div class="admin-info">
                <b>${escapeHtml(user.full_name)}</b>
                <span>${escapeHtml(subtitle)}</span>
              </div>
            </div>
            <button type="button" data-action="logout" class="icon-btn sm danger" title="Đăng xuất" aria-label="Đăng xuất">
              ${icon("right-from-bracket")}
            </button>
          </div>
        </div>
      </aside>
    `;
    bindLogout(container);
    return container;
  }

  return { navItem, renderSidebar, bindLogout };
})();
