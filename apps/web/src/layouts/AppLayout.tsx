import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import {
  Activity,
  BarChart3,
  Cpu,
  FolderGit2,
  ListChecks,
  LogOut,
  Menu,
  Search,
  X,
} from "lucide-react";
import { useAuth } from "../features/auth/AuthContext";
import { StatusBadge } from "../components/StatusBadge";

export function AppLayout() {
  const { user, logout } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);

  const closeMenu = () => setMenuOpen(false);

  return (
    <div className="app-shell">
      <aside className={`sidebar ${menuOpen ? "open" : ""}`} aria-label="Main navigation">
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <div className="brand-mark">
            <span className="brand-glyph" aria-hidden="true">
              S
            </span>
            <span>STRATUM</span>
          </div>
          <button
            type="button"
            className="btn btn-secondary mobile-menu-btn"
            aria-label="Close navigation"
            onClick={closeMenu}
          >
            <X size={16} />
          </button>
        </div>

        <nav className="sidebar-nav">
          <NavLink
            to="/"
            end
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
            onClick={closeMenu}
          >
            <Activity size={16} aria-hidden="true" />
            <span>Platform Dashboard</span>
          </NavLink>
          <NavLink
            to="/repositories"
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
            onClick={closeMenu}
          >
            <FolderGit2 size={16} aria-hidden="true" />
            <span>Repositories</span>
          </NavLink>
          <NavLink
            to="/search"
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
            onClick={closeMenu}
          >
            <Search size={16} aria-hidden="true" />
            <span>Retrieval Workspace</span>
          </NavLink>
          <NavLink
            to="/jobs"
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
            onClick={closeMenu}
          >
            <ListChecks size={16} aria-hidden="true" />
            <span>Jobs Monitor</span>
          </NavLink>
          <NavLink
            to="/models"
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
            onClick={closeMenu}
          >
            <Cpu size={16} aria-hidden="true" />
            <span>Models</span>
          </NavLink>
          <NavLink
            to="/benchmarks"
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
            onClick={closeMenu}
          >
            <BarChart3 size={16} aria-hidden="true" />
            <span>Benchmark Lab</span>
          </NavLink>
        </nav>

        <div className="sidebar-footer">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            <div style={{ minWidth: 0 }}>
              <div style={{ fontWeight: 600, fontSize: 13 }}>{user?.username}</div>
              <div className="subtle">Role: {user?.global_role}</div>
            </div>
            <StatusBadge variant="neutral">Phase 08</StatusBadge>
          </div>
          <button type="button" className="btn btn-secondary btn-full" onClick={() => void logout()}>
            <LogOut size={15} aria-hidden="true" />
            <span>Sign out</span>
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <button
              type="button"
              className="btn btn-secondary mobile-menu-btn"
              aria-label="Open navigation"
              onClick={() => setMenuOpen(true)}
            >
              <Menu size={16} />
            </button>
            <span className="muted" style={{ fontSize: 13 }}>
              Version-Consistent Continual Generative Retrieval — Research Workbench
            </span>
          </div>
          <span className="subtle mono">api/v1</span>
        </header>

        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
