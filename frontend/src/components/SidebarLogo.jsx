import React from "react";

/**
 * Marque de la sidebar. Le PNG officiel reste intact et conserve son ratio.
 * `onNavigate` permet au shell SPA de revenir au dashboard sans rechargement.
 */
export default function SidebarLogo({ onNavigate, collapsed = false }) {
  function handleClick(event) {
    if (!onNavigate) return;
    event.preventDefault();
    onNavigate();
  }

  return (
    <a
      className={`sidebar-logo-link${collapsed ? " is-collapsed" : ""}`}
      href="/dashboard"
      aria-label="MicroCred - revenir au dashboard"
      onClick={handleClick}
    >
      <span className="sidebar-logo-card">
        <img className="sidebar-logo" src="/Logoquadri.png" alt="MicroCred" />
      </span>
      {!collapsed && (
        <>
          <span className="sidebar-logo-divider" aria-hidden="true" />
          <span className="sidebar-logo-copy">
            <strong>Goal Flow</strong>
            <span>Dashboard</span>
          </span>
        </>
      )}
    </a>
  );
}
