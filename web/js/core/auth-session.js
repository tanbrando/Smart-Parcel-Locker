/**
 * Login session persistence and role-based page guards.
 */
window.SmartAuth = (() => {
  const SESSION_KEY = "smartlocker_session";

  function getSession() {
    try {
      const session = JSON.parse(localStorage.getItem(SESSION_KEY));
      return session && session.user && session.token ? session : null;
    } catch (_) {
      return null;
    }
  }

  function getToken() {
    const session = getSession();
    return session ? session.token : null;
  }

  function saveSession({ token, user }) {
    const session = { token, user, savedAt: Date.now() };
    localStorage.setItem(SESSION_KEY, JSON.stringify(session));
    return session;
  }

  function updateSessionUser(changes) {
    const session = getSession();
    if (!session) return;
    session.user = { ...session.user, ...changes };
    localStorage.setItem(SESSION_KEY, JSON.stringify(session));
  }

  function isAdmin(user) {
    return (user.role || "USER").toUpperCase() === "ADMIN";
  }

  function homePath(user) {
    return isAdmin(user) ? "/" : "/portal";
  }

  function logout() {
    localStorage.removeItem(SESSION_KEY);
    window.location.href = "/login";
  }

  /**
   * Returns the session, or redirects (to /login, or to the user's own home on
   * a role mismatch) and returns null.
   */
  function requireRole(expectedRole) {
    const session = getSession();
    if (!session) {
      window.location.href = "/login";
      return null;
    }
    if (expectedRole === "ADMIN" && !isAdmin(session.user)) {
      window.location.href = homePath(session.user);
      return null;
    }
    return session;
  }

  return { getSession, getToken, saveSession, updateSessionUser, isAdmin, homePath, logout, requireRole };
})();
