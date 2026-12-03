/**
 * Shared UI helpers: toast notifications, HTML escaping and display formatting.
 */
window.SmartUI = (() => {
  function toast(message, type = "success", durationMs = 3600) {
    let container = document.getElementById("globalToastContainer");
    if (!container) {
      container = document.createElement("div");
      container.id = "globalToastContainer";
      container.className = "toast-container";
      document.body.appendChild(container);
    }
    const item = document.createElement("div");
    item.className = `toast-item ${type}`;
    const text = document.createElement("span");
    text.textContent = message;
    item.appendChild(text);
    container.appendChild(item);

    setTimeout(() => {
      item.style.opacity = "0";
      item.style.transition = "opacity 0.25s ease";
      setTimeout(() => item.remove(), 260);
    }, durationMs);
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function initials(name) {
    return (name || "")
      .split(" ")
      .map((word) => word[0])
      .join("")
      .slice(-2)
      .toUpperCase();
  }

  function formatTime(iso) {
    return iso ? new Date(iso).toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" }) : "-";
  }

  function formatShortDateTime(iso) {
    return iso
      ? new Date(iso).toLocaleString("vi-VN", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" })
      : "-";
  }

  function formatDateTime(iso) {
    return iso ? new Date(iso).toLocaleString("vi-VN") : "-";
  }

  function formatBytes(bytes) {
    if (!bytes) return "0 B";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  return { toast, escapeHtml, initials, formatTime, formatShortDateTime, formatDateTime, formatBytes };
})();
